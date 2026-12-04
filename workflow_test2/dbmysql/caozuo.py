
import os
import json
import pathlib
import re
import aiomysql
from aiomysql import Error
from datetime import datetime
from typing import Optional
from dotenv import load_dotenv

try:
    import config as _config
    _local = pathlib.Path(__file__).resolve().parents[1] / "config"
    if _local.is_dir() and str(_local) not in _config.__path__:
        _config.__path__.insert(0, str(_local))
except Exception:
    pass

from dbmysql.connection import (  # noqa: F401
    init_db_pool,
    close_db_pool,
    get_db_connection,
)
from dbmysql.state_helpers import (  # noqa: F401
    _ensure_customer_contact_states,
    _resolve_recipient,
)
from dbmysql.unit_of_work import UnitOfWork


def _new_uow() -> UnitOfWork:
    """本次事务边界（Phase 34.9）；默认工厂在调用时解析模块级连接符号。"""
    return UnitOfWork(get_db_connection)


_contact_state_schema_ready = False


async def _has_customer_contact(phone: str, recipient: str) -> bool:
    from dbmysql.repositories import customer_state_aux_repository as _repo
    return await _repo.has_customer_contact(phone, recipient)


async def _sync_legacy_state(phone: str) -> None:
    """
    把 customer_contact_states 的汇总状态回写到 new_client（老表）。

    为什么需要：
      · CRM 的开关（AI 接入 / 暂停 / 跟踪反馈）只写 customer_contact_states
      · 但 n8n 工作流、6001 的部分判断仍然读 new_client
      · 两张表长期不同步 → 界面显示「AI 已接入」，n8n 却按 ai_state=0 把 AI 拦掉，
        客户发消息 AI 不回复（2026-11-05 Krunal 就是这个原因）

    汇总规则：同一号码只要有一个负责人开着（=1），老表就记 1。
    """
    try:
        from dbmysql.repositories.customer_repository import _get_crm_client
        result = await _get_crm_client().sync_legacy_state(phone)
        if not isinstance(result, dict) or not result.get("ok"):
            raise RuntimeError("legacy_state_sync failed")
        print(f"[状态同步] {phone} → new_client 已同步")
    except Exception as e:
        print(f"[状态同步] 回写 new_client 失败（忽略）: {type(e).__name__}: {e}")


# 数据库配置统一来自 config.settings（Phase 29）
from config.settings import load_settings
_db = load_settings().database
DB_CONFIG = {
    'host': _db.host,
    'port': _db.port,
    'db': _db.name,
    'user': _db.user,
    'password': _db.password,
    'charset': 'utf8mb4',
}



# 根据phone_number查询所有字段
async def get_client_by_phone(phone_number: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_client_by_phone(phone_number)
        

# 根据phone_number查询所有字段
async def get_recipient_by_email(phone_number: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_recipient_by_email(phone_number)

async def get_card(phone_number: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_card(phone_number)


# 根据phone_number查询sales所有字段
async def get_sales_by_phone(phone_number: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_sales_by_phone(phone_number)

async def get_customer_by_sales(recipient: str, state: int):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_customer_by_sales(recipient, state)
    
#查询公海客户表
async def get_highseas_by_phone(phone: str):
    
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_highseas_by_phone(phone)




async def get_expired_customer():
    
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_expired_customer()


async def insert_sales_record(phone_number: str, pushname: str, recipient: str, state: int):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.insert_sales_record(phone_number, pushname, recipient, state)



async def insert_highseas(phone_number: str, recipient: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.insert_highseas(phone_number, recipient)


# 3. 更新记录函数
def _extract_name_from_user_info(user_info) -> str:
    """
    从 AI 写的 user_info 里取出客户姓名。
    支持 JSON（{"Name": "..."}）和 key:value 文本（Name: xxx）两种格式。
    取不到返回空串。
    """
    if not user_info:
        return ""
    text = str(user_info).strip()
    if not text:
        return ""

    # ① JSON
    try:
        import json as _json
        data = _json.loads(text)
        if isinstance(data, dict):
            for k in ("Name", "name", "姓名", "pushname"):
                v = data.get(k)
                if v and str(v).strip():
                    return str(v).strip()
            return ""
    except Exception:
        pass

    # ② key: value 文本（每行一条）
    import re as _re
    for line in text.splitlines():
        m = _re.match(r"\s*(?:Name|name|姓名|pushname)\s*[:：]\s*(.+)", line)
        if m:
            return m.group(1).strip().strip("\"'")
    # ③ 模型只传了一个纯名字：没有邮箱、链接、冒号，1~5 个词
    plain = text.strip().strip("\"'")
    if plain and "@" not in plain and "http" not in plain.lower() and ":" not in plain:
        words = plain.split()
        if 1 <= len(words) <= 5 and len(plain) <= 80:
            return plain
    return ""


async def update_client_info(
    phone_number,
    user_info=None,
    project_info=None,
    country=None,
    tool_mode=False
):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_client_info(phone_number, user_info, project_info, country, tool_mode)


async def update_client_email_by_phone(phone: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_client_email_by_phone(phone)
    

async def update_stars_by_phone(
        phone: str, 
        follow_lable: Optional[str] = None, 
        star_rating: Optional[str] = None, 
        remarks: Optional[str] = None,
        recipient: Optional[str] = None):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_stars_by_phone(phone, follow_lable, star_rating, remarks, recipient)




async def update_pushname_by_phone(phone: str, pushname: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_pushname_by_phone(phone, pushname)




async def update_client_images_by_phone(phone: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_client_images_by_phone(phone)
    




async def update_email_images_by_phone(image_path: str,phone: str):


    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_email_images_by_phone(image_path, phone)
    


async def update_email_args_by_phone(order_args: str,phone: str):


    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_email_args_by_phone(order_args, phone)

async def transfer_customer(phone: str, new_recipient: str, state: int = 0) -> dict:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.transfer_customer(phone, new_recipient, state)


#这个函数需要同步更新到customers
async def update_state_by_phone(state: int, phone: str, recipient: Optional[str] = None):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_state_by_phone(state, phone, recipient)


async def update_client_send_video(phone: str, value: int):


    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_client_send_video(phone, value)
    
async def update_visitor_video(phone: str, value: int):


    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_visitor_video(phone, value)
    

async def update_client_business_card(phone: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_client_business_card(phone)


async def get_primary_recipient(phone: str) -> str:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_primary_recipient(phone)


async def ensure_recipient_state(phone: str, recipient: str) -> bool:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.ensure_recipient_state(phone, recipient)


async def set_ai_state(phone: str, enabled: int, recipient: Optional[str] = None):
    """设置 AI 接入状态。Phase 13 起经 6001 `POST /internal/crm/ai_state`。"""
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.set_ai_state(phone, enabled, recipient)


# ==================== 跟踪反馈 AI（画像确认 + 开关）====================

async def get_followup_flags(phone: str, recipient: Optional[str] = None):
    from dbmysql.repositories import followup_repository as _repo
    return await _repo.get_followup_flags(phone, recipient)


async def set_profile_confirmed(phone: str, confirmed: int = 1):
    from dbmysql.repositories import followup_repository as _repo
    return await _repo.set_profile_confirmed(phone, confirmed)


async def set_followup_state(
    phone: str, enabled: int = 1, recipient: Optional[str] = None,
):
    from dbmysql.repositories import followup_repository as _repo
    return await _repo.set_followup_state(phone, enabled, recipient)


async def is_followup_enabled(phone: str, recipient: Optional[str] = None) -> bool:
    from dbmysql.repositories import followup_repository as _repo
    return await _repo.is_followup_enabled(phone, recipient)


# ==================== 三个 Agent 的互斥开关（agent_mode）====================
# turing / followup / post_deal —— 同一时刻只有一个生效

async def get_agent_mode(phone: str, recipient: Optional[str] = None) -> str:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_agent_mode(phone, recipient)


async def set_agent_mode(
    phone: str, mode: str, recipient: Optional[str] = None,
):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.set_agent_mode(phone, mode, recipient)


async def get_ai_state(phone: str, recipient: Optional[str] = None):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_ai_state(phone, recipient)


async def is_taken_over(phone: str, recipient: str) -> Optional[bool]:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.is_taken_over(phone, recipient)


async def get_takeover(phone: str, recipient: str) -> Optional[dict]:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_takeover(phone, recipient)


async def set_takeover(phone: str, recipient: str, by: str = "",
                       reason: str = "manual") -> bool:
    """写入人工接管。Phase 13 起经 6001 `POST /internal/crm/takeover`。"""
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.set_takeover(phone, recipient, by, reason)


async def clear_takeover(phone: str, recipient: str) -> bool:
    """解除人工接管。Phase 13 起经 6001 `POST /internal/crm/takeover`。"""
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.clear_takeover(phone, recipient)


async def insert_customer_record(phone_number: str, recipient: str, pushname: str = None,
                                 state: int = 0, country: str = None):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.insert_customer_record(phone_number, recipient, pushname, state, country)


# ===== 成交感谢信相关 =====

async def get_customer_state(phone: str, recipient: Optional[str] = None):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_customer_state(phone, recipient)


async def get_customer_thanks_info(phone: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_customer_thanks_info(phone)


async def mark_thanks_sent(phone: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.mark_thanks_sent(phone)


async def get_case_video_rows(phone: str):
    from dbmysql.repositories import message_repository as _repo
    return await _repo.get_case_video_rows(phone)


async def create_case_video_task(phone: str, video_type: str, source: str = 'system', state: str = 'pending'):
    from dbmysql.repositories import message_repository as _repo
    return await _repo.create_case_video_task(phone, video_type, source, state)


async def mark_case_video_state(phone: str, video_type: str, state: str):
    from dbmysql.repositories import message_repository as _repo
    return await _repo.mark_case_video_state(phone, video_type, state)


async def get_dbchat_history(
    userID: str,
    recipient: str,
    limit: Optional[int] = 30,
    time: bool = False,
):
    from dbmysql.repositories import message_repository as _repo
    return await _repo.get_dbchat_history(userID, recipient, limit, time)


async def insert_email_record(phone_number: str, recipient: str = None):
    from dbmysql.repositories import message_repository as _repo
    return await _repo.insert_email_record(phone_number, recipient)



async def update_customer_info(
    phone: str,
    email: Optional[str] = None,
    company: Optional[str] = None,
    pushname: Optional[str] = None,
    project_info: Optional[str] = None,
    country: Optional[str] = None,
):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.update_customer_info(phone, email, company, pushname, project_info, country)


async def query_customers(phone_number: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.query_customers(phone_number)


# ==================== 客户公司背景调研（Tavily 全网搜索） ====================

COMPANY_RESEARCH_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS company_research (
    id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    phone_number VARCHAR(35) NOT NULL,
    company VARCHAR(150) NOT NULL,
    website VARCHAR(200) DEFAULT '',
    status VARCHAR(16) DEFAULT 'done',
    summary TEXT,
    table_data JSON,
    raw_report LONGTEXT,
    sources JSON,
    searched_by VARCHAR(32) DEFAULT '',
    confidence TINYINT DEFAULT 0,
    confidence_label VARCHAR(8) DEFAULT '',
    confidence_reasons JSON,
    created_at DATETIME,
    updated_at DATETIME,
    UNIQUE KEY uk_phone_company (phone_number, company),
    KEY idx_phone (phone_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

# 老表补列（表已存在时用 ALTER 补齐，幂等）
COMPANY_RESEARCH_EXTRA_COLUMNS = [
    ("confidence", "TINYINT DEFAULT 0"),
    ("confidence_label", "VARCHAR(8) DEFAULT ''"),
    ("confidence_reasons", "JSON"),
]

_table_ready = False


async def ensure_company_research_table():
    """首次使用时自动建表，并对已存在的老表补齐新增列（幂等），避免手工执行 DDL

    Phase 34.9：建表/改列都是 DDL，MySQL 会隐式提交，因此不需要再额外提交一次。
    """
    global _table_ready
    if _table_ready:
        return True
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(COMPANY_RESEARCH_TABLE_SQL)

                # 已存在的表补齐缺的列
                await cursor.execute(
                    "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'company_research'",
                    (os.environ.get("WORKFLOW_DB_NAME"),)
                )
                existing = {row["COLUMN_NAME"] for row in await cursor.fetchall()}
                for column, ddl in COMPANY_RESEARCH_EXTRA_COLUMNS:
                    if column not in existing:
                        await cursor.execute(f"ALTER TABLE company_research ADD COLUMN {column} {ddl}")
                        print(f"company_research 表已补充列: {column}")
        _table_ready = True
        return True
    except Exception as e:
        print(f"创建 company_research 表失败: {e}")
        return False


async def save_company_research(
    phone_number: str,
    company: str,
    website: str = "",
    status: str = "done",
    summary: str = "",
    table_data=None,
    raw_report: str = "",
    sources=None,
    searched_by: str = "",
    confidence: int = 0,
    confidence_label: str = "",
    confidence_reasons=None
):
    """保存/更新一家公司的调研结果（同一客户+同一公司则覆盖）"""
    try:
        if not await ensure_company_research_table():
            return False

        table_json = json.dumps(table_data or [], ensure_ascii=False)
        sources_json = json.dumps(sources or [], ensure_ascii=False)
        reasons_json = json.dumps(confidence_reasons or [], ensure_ascii=False)
        now = datetime.now()

        sql = """
            INSERT INTO company_research
                (phone_number, company, website, status, summary, table_data,
                 raw_report, sources, searched_by, confidence, confidence_label,
                 confidence_reasons, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                website = VALUES(website),
                status = VALUES(status),
                summary = VALUES(summary),
                table_data = VALUES(table_data),
                raw_report = VALUES(raw_report),
                sources = VALUES(sources),
                searched_by = VALUES(searched_by),
                confidence = VALUES(confidence),
                confidence_label = VALUES(confidence_label),
                confidence_reasons = VALUES(confidence_reasons),
                updated_at = VALUES(updated_at)
        """
        params = (
            phone_number, company[:150], (website or "")[:200], status, summary,
            table_json, raw_report, sources_json, searched_by,
            int(confidence or 0), (confidence_label or "")[:8], reasons_json, now, now
        )

        async with _new_uow() as uow:
            async with uow.cursor() as cursor:
                await cursor.execute(sql, params)
            await uow.commit()
        return True

    except Exception as e:
        print(f"保存公司调研结果失败: {e}")
        return False


async def get_user_info_by_phone(phone_number: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_user_info_by_phone(phone_number)


async def get_contact_name(phone_number: str):
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_contact_name(phone_number)


async def get_company_research(phone_number: str):
    """取该客户最近一次的公司调研结果，没有则返回 None"""
    try:
        if not await ensure_company_research_table():
            return None

        sql = """
            SELECT company, website, status, summary, table_data, raw_report,
                   sources, searched_by, confidence, confidence_label,
                   confidence_reasons, updated_at
            FROM company_research
            WHERE phone_number = %s
            ORDER BY updated_at DESC, id DESC
            LIMIT 1
        """
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(sql, (phone_number,))
                row = await cursor.fetchone()

        if not row:
            return None

        # JSON 字段反序列化，前端直接用
        for key in ("table_data", "sources", "confidence_reasons"):
            value = row.get(key)
            if isinstance(value, (str, bytes)):
                try:
                    row[key] = json.loads(value)
                except Exception:
                    row[key] = []
            elif value is None:
                row[key] = []

        if row.get("updated_at"):
            row["updated_at"] = row["updated_at"].strftime("%Y-%m-%d %H:%M:%S")
        return row

    except Exception as e:
        print(f"查询公司调研结果失败: {e}")
        return None



# ==================== 成交后流程阶段（post_deal_stage）====================
# 0 = 还没开始（刚成交，感谢信刚发）
# 1 = 品类拓展阶段（推控制器 → 推另一个品类）
# 2 = 转介绍阶段
# 9 = 全部做完，不再重复

async def get_post_deal_stage(phone: str) -> int:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_post_deal_stage(phone)


async def set_post_deal_stage(phone: str, stage: int) -> bool:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.set_post_deal_stage(phone, stage)

# ==================== 客户置顶（重点客户）====================

async def get_pinned(phone: str, recipient: Optional[str] = None) -> int:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_pinned(phone, recipient)


async def set_pinned(phone: str, pinned: int = 1, recipient: Optional[str] = None) -> bool:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.set_pinned(phone, pinned, recipient)


async def get_business_states(phones: list[str]) -> dict:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.business_states(phones)
