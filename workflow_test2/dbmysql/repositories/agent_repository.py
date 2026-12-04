"""myteam / Agent 编排所需的只读与窄写 SQL（Phase 6 · Batch 3）。

只做参数化 SQL，不含业务判断；业务在 `services/agent_data_service.py`。
"""
from typing import Optional

import aiomysql

from dbmysql.connection import get_db_connection
from dbmysql.unit_of_work import UnitOfWork

# Phase 15.7：默认使用进程级共享 CrmClient（测试仍可覆盖本模块变量）。
_AGENT_CRM_CLIENT = None


def _new_uow() -> UnitOfWork:
    """本次事务边界（Phase 34.9）。

    在调用时解析模块级 `get_db_connection`，保持既有测试
    （`patch.object(agent_repository, "get_db_connection", ...)`）注入点有效。
    """
    return UnitOfWork(get_db_connection)


def _get_crm_client():
    global _AGENT_CRM_CLIENT
    if _AGENT_CRM_CLIENT is None:
        from clients.crm_client import get_shared_crm_client
        _AGENT_CRM_CLIENT = get_shared_crm_client()
    return _AGENT_CRM_CLIENT


async def dialog_rows(phone: str, recipient: str, limit: int = 20) -> list[dict]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT role, chat FROM conversations "
                "WHERE phone_number = %s AND recipient = %s "
                "ORDER BY id DESC LIMIT %s",
                (phone, recipient, int(limit)))
            return list(await cur.fetchall() or [])


async def unresolved_alerts(phone: str, recipient: str, limit: int = 6) -> list[dict]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, question, summary, created_at, message_time "
                "FROM ai_alert WHERE phone_number=%s AND recipient=%s AND resolved=0 "
                "ORDER BY id ASC LIMIT %s", (phone, recipient, int(limit)))
            return list(await cur.fetchall() or [])


async def project_info_text(phone: str) -> str:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT project_info FROM client_infos WHERE phone_number = %s LIMIT 1",
                (phone,))
            row = await cur.fetchone()
    return str((row or {}).get("project_info") or "").strip()


async def project_info_cn_cache(phone: str) -> Optional[dict]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT project_info_cn, src_hash FROM client_info_cn "
                "WHERE phone_number = %s LIMIT 1", (phone,))
            return await cur.fetchone()


async def save_project_info_cn(phone: str, text: str, src_hash: str,
                               uow_factory=None) -> None:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "INSERT INTO client_info_cn (phone_number, project_info_cn, src_hash) "
                "VALUES (%s,%s,%s) ON DUPLICATE KEY UPDATE "
                "project_info_cn=VALUES(project_info_cn), "
                "src_hash=VALUES(src_hash), updated_at=NOW()",
                (phone, text, src_hash))
        await uow.commit()


async def save_customer_profile(phone: str, profile_type: str, stage: str,
                                concern: str, risk: str, next_action: str,
                                manual: int, uow_factory=None) -> None:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "INSERT INTO customer_profile "
                "(phone_number, profile_type, stage, concern, risk, next_action, manual, confidence) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,1) "
                "ON DUPLICATE KEY UPDATE "
                "profile_type=IF(%s<>'',%s,profile_type), "
                "stage=IF(%s<>'',%s,stage), "
                "concern=IF(%s<>'',%s,concern), "
                "risk=IF(%s<>'',%s,risk), "
                "next_action=IF(%s<>'',%s,next_action), "
                "manual=%s, updated_at=NOW()",
                (phone, profile_type, stage, concern, risk, next_action, manual,
                 profile_type, profile_type, stage, stage, concern, concern,
                 risk, risk, next_action, next_action, manual))
        await uow.commit()


async def ensure_deal_customer(phone: str, recipient: str, product: str) -> None:
    """成交客户落库（Phase 13 · Batch 2：经 6001
    `POST /internal/crm/deal_customer_batch2`）。

    6001 侧保持原 SQL：存在则置 state_follow=3 / product / 清感谢信标记，
    不存在则插入；同一连接一次 commit。失败不向上抛。
    """
    try:
        result = await _get_crm_client().ensure_deal_customer(
            phone, recipient, product)
        if not isinstance(result, dict):
            print(f"[crm-write] deal_customer_batch2 响应非法: {phone}")
            return None
        if not result.get("ok"):
            print(f"[crm-write] deal_customer_batch2 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
        return None
    except Exception as e:
        print(f"[crm-write] deal_customer_batch2 失败: {type(e).__name__}: {e}")
        return None


async def plan_steps(phone: str, recipient: str) -> list[dict]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT s.step_no, s.send_at, s.content, s.content_zh, s.status "
                "FROM followup_plan_steps s "
                "WHERE s.phone_number=%s AND s.recipient=%s "
                "AND s.status <> 'superseded' "
                "AND (s.status='sent' OR s.plan_id=( "
                "SELECT current_plan.plan_id "
                "FROM followup_plan_steps current_plan "
                "WHERE current_plan.phone_number=%s "
                "AND current_plan.recipient=%s "
                "AND current_plan.status <> 'superseded' "
                "ORDER BY current_plan.id DESC LIMIT 1)) "
                "ORDER BY s.send_at ASC, s.id ASC",
                (phone, recipient, phone, recipient))
            return list(await cur.fetchall() or [])


async def customer_recipient(phone: str) -> str:
    """解析客户当前负责人。

    优先 customers；但首次建联往往发生在 sync_to_customers 写 customers 之前，
    此时 customers 还没这一行，会返回空 → first_contact.recipient 变空。
    @lid 客户尤其明显（n8n 记建联节点传的 recipient 为空）。
    所以再回退到已经落库的 archive / conversations，取最后一条非空 recipient。
    """
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT recipient FROM customers WHERE phone_number = %s LIMIT 1",
                (phone,))
            row = await cur.fetchone()
            recipient = str((row or {}).get("recipient") or "").strip()
            if recipient:
                return recipient
            for table in ("chat_history_archive", "conversations"):
                await cur.execute(
                    f"SELECT recipient FROM {table} "
                    "WHERE phone_number = %s AND recipient IS NOT NULL "
                    "AND recipient <> '' ORDER BY id DESC LIMIT 1",
                    (phone,))
                row = await cur.fetchone()
                recipient = str((row or {}).get("recipient") or "").strip()
                if recipient:
                    return recipient
    return ""


async def count_user_messages_since(phone: str, since) -> int:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT COUNT(*) AS c FROM chat_history_archive "
                "WHERE phone_number = %s AND role = 'user' AND message_time >= %s",
                (phone, since))
            row = await cur.fetchone()
    return int((row or {}).get("c", 0) or 0)


async def recent_user_chats(phone: str, limit: int = 120) -> list[str]:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT chat FROM chat_history_archive WHERE phone_number=%s "
                "AND role='user' ORDER BY id DESC LIMIT %s", (phone, int(limit)))
            rows = await cur.fetchall() or []
    return [str(r[0] or "") for r in rows]


async def burst_user_chats(phone: str, limit: int) -> list[str]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT chat FROM chat_history_archive "
                "WHERE phone_number=%s AND role='user' "
                "ORDER BY id DESC LIMIT %s", (phone, int(limit)))
            rows = await cur.fetchall() or []
    return [str(r["chat"]).strip() for r in reversed(rows) if str(r["chat"]).strip()]


async def insert_first_contact(phone: str, recipient: str, source: str,
                               uow_factory=None):
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "INSERT IGNORE INTO first_contact "
                "(phone_number, recipient, first_message_time, source, first_role) "
                "VALUES (%s, %s, NOW(), %s, 'user')",
                (phone, recipient, source))
            new_id = cur.lastrowid or 0
            inserted = cur.rowcount
        await uow.commit()
    return inserted, new_id


async def update_alert_summary(alert_id: int, phone: str, recipient: str,
                               summary: str, uow_factory=None) -> None:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "UPDATE ai_alert SET summary = %s "
                "WHERE id = %s AND phone_number = %s AND recipient = %s",
                (summary[:2000], int(alert_id), phone, recipient))
        await uow.commit()


async def customer_product_project(phone: str) -> dict:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT c.product AS product, i.project_info AS project_info "
                "FROM customers c LEFT JOIN client_infos i "
                "ON BINARY i.phone_number = BINARY c.phone_number "
                "WHERE c.phone_number = %s LIMIT 1", (phone,))
            return await cur.fetchone() or {}


async def last_user_message_time(phone: str):
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT MAX(message_time) t FROM chat_history_archive "
                "WHERE phone_number=%s AND role='user'", (phone,))
            row = await cur.fetchone() or {}
    return row.get("t")


async def company_research_table_data(phone: str):
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT table_data FROM company_research "
                "WHERE phone_number = %s AND status = 'done' "
                "ORDER BY id DESC LIMIT 1", (phone,))
            row = await cur.fetchone()
    return (row or {}).get("table_data")


async def conversation_chat_rows(phone: str, recipient: str,
                                 limit: int = 40) -> list[dict]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT chat FROM conversations "
                "WHERE phone_number=%s AND recipient=%s "
                "ORDER BY time DESC LIMIT %s", (phone, recipient, int(limit)))
            return list(await cur.fetchall() or [])


async def pending_step_count(phone: str, recipient: str) -> int:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT COUNT(*) n FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s AND status='pending'",
                (phone, recipient))
            row = await cur.fetchone() or {}
    return int(row.get("n", 0) or 0)


async def contact_history_rows(phone: str) -> list[dict]:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT recipient, COUNT(*) AS n, MIN(message_time) AS first_t, "
                "MAX(message_time) AS last_t FROM chat_history_archive "
                "WHERE phone_number = %s AND role <> 'user' "
                "AND recipient IS NOT NULL AND recipient <> '' "
                "GROUP BY recipient ORDER BY last_t DESC", (phone,))
            return list(await cur.fetchall() or [])


async def find_archive_by_url(phone: str, media_url: str):
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id FROM chat_history_archive WHERE chat=%s "
                "AND phone_number=%s LIMIT 1", (media_url, phone))
            return await cur.fetchone()


async def find_archive_by_msgid(msgid: str, recipient: str) -> str:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT chat FROM chat_history_archive "
                "WHERE msgid=%s AND recipient=%s LIMIT 1", (msgid, recipient))
            row = await cur.fetchone()
    return (row[0] if row else "") or ""


async def find_archive_by_chat(chat: str, recipient: str) -> str:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT chat FROM chat_history_archive "
                "WHERE chat=%s AND recipient=%s LIMIT 1", (chat, recipient))
            row = await cur.fetchone()
    return (row[0] if row else "") or ""


async def find_latest_unnamed_media(phone: str, recipient: str, since) -> str:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT chat FROM chat_history_archive "
                "WHERE phone_number=%s AND (filename IS NULL OR filename='') "
                "  AND chat LIKE 'http%%' AND role <> 'user' "
                "  AND SUBSTRING_INDEX(chat,'/',-1) NOT LIKE '%%.%%' "
                "  AND recipient=%s AND message_time >= %s "
                "ORDER BY id DESC LIMIT 1", (phone, recipient, since))
            row = await cur.fetchone()
    return (row[0] if row else "") or ""


async def update_archive_filename(phone: str, recipient: str, chat_url: str,
                                  filename: str, uow_factory=None) -> int:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "UPDATE chat_history_archive SET filename=%s "
                "WHERE phone_number=%s AND recipient=%s "
                "  AND (filename IS NULL OR filename='') AND chat=%s",
                (filename, phone, recipient, chat_url))
            n = cur.rowcount
        await uow.commit()
    return int(n or 0)


async def update_conversation_filename(phone: str, recipient: str, chat_url: str,
                                       filename: str, uow_factory=None) -> int:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "UPDATE conversations SET filename=%s "
                "WHERE phone_number=%s AND recipient=%s "
                "  AND (filename IS NULL OR filename='') "
                "  AND (chat=%s OR chat LIKE CONCAT('%%', %s))",
                (filename, phone, recipient, chat_url, chat_url))
            n = cur.rowcount
        await uow.commit()
    return int(n or 0)


async def insert_conversation_media(phone: str, media_url: str, recipient: str,
                                    sender_name: str, filename: str,
                                    uow_factory=None) -> None:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "INSERT INTO conversations "
                "(phone_number, chat, time, role, recipient, sender_name, filename) "
                "VALUES (%s, %s, NOW(), 'ai', %s, %s, %s)",
                (phone, media_url, recipient, sender_name, filename))
        await uow.commit()


async def insert_archive_media(conv_id: str, phone: str, recipient: str,
                               media_url: str, msg_id: str, sender_name: str,
                               filename: str, uow_factory=None) -> None:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "INSERT INTO chat_history_archive "
                "(conversation_id, phone_number, recipient, chat, role, message_time, "
                " msgid, sender_name, filename) "
                "VALUES (%s, %s, %s, %s, 'ai', NOW(), %s, %s, %s)",
                (conv_id, phone, recipient, media_url, msg_id, sender_name, filename))
        await uow.commit()


async def archive_filename(phone: str, media_url: str):
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT filename FROM chat_history_archive "
                "WHERE chat=%s AND phone_number=%s LIMIT 1", (media_url, phone))
            row = await cur.fetchone()
    return (row[0] if row else "") or ""


async def set_archive_filename(phone: str, media_url: str, filename: str,
                               uow_factory=None) -> bool:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "UPDATE chat_history_archive SET filename=%s "
                "WHERE chat=%s AND phone_number=%s", (filename, media_url, phone))
        await uow.commit()
    return True


async def filename_by_url(url: str) -> str:
    # 媒体行的 chat 可能是「URL + 换行 + 说明文字」。只按整段 chat 精确匹配的话，
    # 这类行永远查不到（发送后补文件名也就一直静默失败），所以再按第一行匹配一次。
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT filename FROM chat_history_archive "
                "WHERE (chat = %s OR SUBSTRING_INDEX(chat, '\\n', 1) = %s) "
                "AND filename IS NOT NULL AND filename <> '' "
                "ORDER BY id DESC LIMIT 1", (url, url))
            row = await cur.fetchone()
    return (row[0] if row else "") or ""


async def set_filename_by_url(url: str, filename: str, uow_factory=None) -> int:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "UPDATE chat_history_archive SET filename = %s "
                "WHERE (chat = %s OR SUBSTRING_INDEX(chat, '\\n', 1) = %s) "
                "AND (filename IS NULL OR filename = '')",
                (filename, url, url))
            n = cur.rowcount or 0
        await uow.commit()
    return int(n)


VOICE_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS voice_transcripts (
  url        VARCHAR(255) NOT NULL,
  phone_number VARCHAR(64) DEFAULT '',
  text       TEXT,
  provider   VARCHAR(32) DEFAULT '',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (url)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


async def voice_text(url: str, uow_factory=None) -> str:
    """读取语音转写；首次调用顺带建表。

    Phase 34.9 说明：`CREATE TABLE IF NOT EXISTS` 属 DDL，MySQL 会隐式提交，
    因此这里的 UoW 只是把「建表 + 读取」收敛到同一连接、同一显式提交点，
    并不提供跨语句原子性（DDL 本就不可回滚）。SQL 顺序与改造前完全一致。
    """
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(VOICE_TABLE_DDL)
            await cur.execute(
                "SELECT text FROM voice_transcripts WHERE url=%s LIMIT 1", (url,))
            row = await cur.fetchone()
        await uow.commit()
    return (row[0] if row else "") or ""


async def save_voice_text(url: str, phone: str, text: str, provider: str,
                          uow_factory=None) -> None:
    async with (uow_factory or _new_uow)() as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "INSERT INTO voice_transcripts (url, phone_number, text, provider) "
                "VALUES (%s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE text=VALUES(text), provider=VALUES(provider)",
                (url, phone or "", text, provider))
        await uow.commit()
