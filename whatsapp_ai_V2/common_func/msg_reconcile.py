"""
消息对账（补回 webhook 丢失的消息）

背景：UltraMsg 把新消息 POST 到我们的 webhook，如果那一刻 6001/6003 正在停机/升级，
webhook 收不到，这条消息就永久丢了（UltraMsg 不保证重试）。

做法：每 5 分钟主动去 UltraMsg 拉一次
    ① GET /{instance}/chats            → 每个会话的最后消息时间
    ② 和本地 chat_history_archive 里该客户最后一条时间比较
    ③ 本地落后的会话 → GET /{instance}/chats/messages?chatId=xxx
    ④ 逐条按消息 id 去重，缺的补进 chat_history_archive + conversations
       （只补记录，不触发 AI 回复、不写 AI 提醒、不动轮询指针）

可调参数（.env，全部可选）：
    MSG_RECONCILE_ENABLED=1          开关，0 关闭
    MSG_RECONCILE_INTERVAL=300       间隔秒数（默认 5 分钟）
    MSG_RECONCILE_MAX_AGE_HOURS=48   只看最近 N 小时活跃的会话
    MSG_RECONCILE_MAX_CHATS=40       每一轮最多补多少个会话
    MSG_RECONCILE_LIMIT=60           每个会话最多拉多少条消息
"""
import asyncio
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone

import aiohttp
import aiomysql

from config.settings import load_settings

_R = load_settings().reconcile

from common_func.client_data import canonical_recipient, get_db_connection

# ---------------- 配置 ----------------
ENABLED = _R.enabled
BUSINESS_TIMEZONE = timezone(timedelta(hours=8))
INTERVAL = _R.interval
MAX_AGE_HOURS = _R.max_age_hours
MAX_CHATS = _R.max_chats
LIMIT = _R.limit
# 本地时间比远端只差这么多秒以内，认为没丢
TOLERANCE_SEC = _R.tolerance_sec

API = "https://api.ultramsg.com"

def _accounts() -> dict:
    """业务员账号 ``{name: (instance, token)}``。

    Phase 21 §4.3/§8.3：Token 不再硬编码在本文件，统一由
    ``common_func.ultramsg_provider`` 从环境变量读取：

    * ``ULTRAMSG_ACCOUNTS`` JSON（``{"name": ["instance", "token"]}``），或
    * 逐账号 ``ULTRAMSG_TOKEN_<NAME>``（instance 可用
      ``ULTRAMSG_INSTANCE_<NAME>`` 覆盖）。

    凭证缺失的账号会被跳过；不会使用明文默认值。没有可用账号时对账循环
    自然空转（不发起任何请求），并在启动日志中提示配置。
    """
    from common_func.ultramsg_provider import accounts as provider_accounts
    return provider_accounts()


# 已处理过的会话（避免重复请求同一个 chat）
_last_check = {}      # chatId -> unix ts
_task = None


def _norm_phone(chat_id: str) -> str:
    return (chat_id or "").strip()


async def _http_get(session, url, params):
    async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=30)) as r:
        if r.status != 200:
            return None
        try:
            return await r.json()
        except Exception:
            return None


# ==================== 对账跳过名单 ====================
# 有些号码已经清理成"新客户"，但 UltraMsg 那边还留着历史消息，
# 对账会把它们又拉回来。
# 现在只跳过 created_at 之前的历史；之后的新消息仍然对账，
# 否则号码一旦进表，之后 webhook 丢的消息就永远补不回来。
SKIP_DDL = """
CREATE TABLE IF NOT EXISTS reconcile_skip (
  phone_number VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
  reason VARCHAR(120) NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (phone_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


async def _load_skip(cursor) -> dict:
    """
    跳过名单：phone_number -> created_at。

    以前是「这个号码整段不再回补」，本意是防止清理过的测试账号把老历史拉回来。
    但号码一旦被加进去，**之后的新消息也永远不会回补** —— 测试账号在用的时候，
    webhook 一丢消息就再也找不回来。
    现在改成只跳过 created_at 之前的历史；之后的新消息照常对账。
    """
    try:
        await cursor.execute(SKIP_DDL)
        await cursor.execute("SELECT phone_number, created_at FROM reconcile_skip")
        rows = await cursor.fetchall()
        out = {}
        for r in rows:
            if isinstance(r, (tuple, list)):
                v, created = r[0], (r[1] if len(r) > 1 else None)
            else:
                v, created = r.get("phone_number"), r.get("created_at")
            if v:
                out[v] = created
        return out
    except Exception as e:
        print(f"[对账] 读取跳过名单失败（忽略）: {e}")
        return {}


async def _local_last_time(cursor, phone: str, recipient: str):
    await cursor.execute(
        "SELECT MAX(message_time) AS t FROM chat_history_archive "
        "WHERE phone_number = %s AND recipient = %s",
        (phone, recipient),
    )
    row = await cursor.fetchone()
    return (row or {}).get("t")


async def _local_last_times(recipient: str, phones: list) -> dict:
    """一次查出多条会话的本地最后时间，避免逐条查库"""
    out = {}
    if not phones:
        return out
    phones = list(phones)
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                for i in range(0, len(phones), 200):
                    chunk = phones[i:i + 200]
                    marks = ",".join(["%s"] * len(chunk))
                    await cur.execute(
                        "SELECT phone_number, MAX(message_time) AS t "
                        "FROM chat_history_archive "
                        f"WHERE recipient = %s AND phone_number IN ({marks}) "
                        "GROUP BY phone_number",
                        [recipient, *chunk],
                    )
                    for r in await cur.fetchall():
                        if isinstance(r, (tuple, list)):
                            out[r[0]] = r[1]
                        else:
                            out[r.get("phone_number")] = r.get("t")
    except Exception as e:
        print(f"[对账] 查本地时间失败（本轮跳过该账号）: {e}")
    return out


async def _msg_exists(cursor, msgid: str, recipient: str) -> bool:
    if not msgid:
        return False
    await cursor.execute(
        "SELECT 1 FROM chat_history_archive "
        "WHERE msgid = %s AND recipient = %s LIMIT 1",
        (msgid, recipient),
    )
    return bool(await cursor.fetchone())


async def _content_exists(cursor, phone: str, recipient: str, text: str, t) -> bool:
    """
    同一条话已经有人写过（后端发送时写一行、这里又会补一行）就不再补，
    避免 CRM 里同一条消息出现两条。
    """
    try:
        await cursor.execute(
            "SELECT 1 FROM chat_history_archive "
            "WHERE phone_number=%s AND recipient=%s AND chat=%s "
            "AND message_time BETWEEN %s - INTERVAL 5 SECOND AND %s + INTERVAL 5 SECOND "
            "LIMIT 1",
            (phone, recipient, text, t, t))
        return bool(await cursor.fetchone())
    except Exception as e:
        print(f"[对账] 判重失败（放行）: {e}")
        return False


# 业务员显示名（archive.role 用，CRM 里显示在气泡上）
_DISPLAY = {
    "elian.zhu": "Elian", "ethan.dai": "Ethan", "flori.fan": "Flori",
    "johnny": "Johnny", "sam": "Sam",
}


def _msg_text(m: dict) -> str:
    """
    把 UltraMsg 的一条消息转成我们要存的 chat 文本。

    注意：/chats/messages 对图片/视频/文件只返回 body（说明文字），
    **不返回媒体 URL**（URL 只在 webhook 回调里）。所以补回来的媒体消息
    只能保留一条 `[image] 说明文字` 的痕迹，内容本身拿不到。
    """
    body = (m.get("body") or "").strip()
    mtype = (m.get("type") or "chat").strip().lower()

    if mtype in ("chat", "text", ""):
        return body

    # 万一某些版本返回了媒体地址，也一起存
    media = ""
    for k in ("media", "url", "file", "link"):
        v = m.get(k)
        if isinstance(v, str) and v.startswith("http"):
            media = v
            break

    tag = f"[{mtype}]"
    if media and body:
        return f"{tag} {body}\n{media}"
    if media:
        return f"{tag} {media}"
    if body:
        return f"{tag} {body}"
    return tag


async def _reconcile_chat(session, cursor, recipient, phone, msgs, stats, not_before=None):
    """把一个会话里缺的消息补进库。not_before 之前的历史跳过（测试账号清理过的旧数据）。"""
    recipient = canonical_recipient(recipient)
    if recipient:
        await cursor.execute(
            "INSERT IGNORE INTO customer_contacts (phone_number, recipient) VALUES (%s, %s)",
            (phone, recipient),
        )
    inserted = 0
    for m in msgs:
        msgid = str(m.get("id") or "").strip()
        if not msgid:
            continue
        if await _msg_exists(cursor, msgid, recipient):
            continue

        from_me = bool(m.get("fromMe"))
        ts = int(m.get("timestamp") or 0)
        if ts <= 0:
            continue
        t = datetime.fromtimestamp(ts, BUSINESS_TIMEZONE).replace(tzinfo=None)
        # 跳过名单里的老历史（清理前）不再回补；创建时间之后的新消息照常补
        if not_before:
            try:
                if t <= not_before:
                    continue
            except Exception:
                pass

        text = _msg_text(m)
        if not text:
            continue

        if from_me:
            role = _DISPLAY.get(recipient, recipient or "ai")
            conv_role = "ai"
        else:
            role = "user"
            conv_role = "user"

        chat = text if text.lower().startswith(("user:", "ai:")) else f"{conv_role}: {text}"
        conversation_id = f"{phone}+{recipient}"

        # 客户消息没有「发送时先写一条临时记录」的机制，同一个 msgid 不存在就是新消息；
        # 不能按正文去重，否则客户连发 "1"、"1" 会被吃掉。
        # 只有我方消息才需要防「临时记录 + 回显」重复。
        if from_me and await _content_exists(cursor, phone, recipient, text, t):
            continue

        await cursor.execute(
            """
            INSERT INTO chat_history_archive
                (msgid, conversation_id, phone_number, recipient, chat, role,
                 message_time, sender_name, filename, quoted_sender, quoted_text)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (msgid, conversation_id, phone, recipient, text, role, t,
             m.get("author") or None, None, None, None),
        )

        # 同步进 conversations（AI 的上下文读这张表）
        await cursor.execute(
            "SELECT id FROM conversations WHERE phone_number = %s AND recipient = %s AND role = %s "
            "AND chat = %s AND time = %s LIMIT 1",
            (phone, recipient, conv_role, chat, t),
        )
        if not await cursor.fetchone():
            await cursor.execute(
                "INSERT INTO conversations (phone_number, chat, time, role, recipient) "
                "VALUES (%s, %s, %s, %s, %s)",
                (phone, chat, t, conv_role, recipient),
            )
        inserted += 1

    if inserted:
        stats["inserted"] += inserted
        print(f"[对账] {phone} 补回 {inserted} 条（负责人 {recipient}）")
    return inserted


# ==================== 对账检查点（Phase 3） ====================
# 旧逻辑只有「最后一条消息时间 + 容差」，既发现不了中间缺口，也没有续查位置。
# 现在每个会话维护一条 checkpoint：扫到哪一页、上次完整扫描边界、失败原因。
CHECKPOINT_DDL = """
CREATE TABLE IF NOT EXISTS reconcile_checkpoints (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  provider VARCHAR(32) NOT NULL DEFAULT 'ultramsg',
  instance VARCHAR(32) NOT NULL DEFAULT '',
  conversation_id VARCHAR(191) NOT NULL DEFAULT '',
  phone_number VARCHAR(64) NOT NULL DEFAULT '',
  recipient VARCHAR(15) NOT NULL DEFAULT '',
  cursor_ts DATETIME(3) NULL,
  cursor_msgid VARCHAR(191) NULL,
  page_no INT NOT NULL DEFAULT 0,
  last_page_fingerprint VARCHAR(64) NULL,
  scan_started_at DATETIME(3) NULL,
  last_success_at DATETIME(3) NULL,
  last_attempt_at DATETIME(3) NULL,
  fail_count INT NOT NULL DEFAULT 0,
  last_error VARCHAR(2000) NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_reconcile_scope (provider, instance, conversation_id),
  KEY idx_reconcile_pending (recipient, last_success_at),
  KEY idx_reconcile_fail (fail_count, last_attempt_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

MAX_PAGES_PER_RUN = _R.max_pages_per_run
MAX_CHAT_PAGES = _R.max_chat_pages
RATE_SLEEP = _R.rate_sleep
PAUSE_FLAG = _R.pause_flag


def _paused() -> bool:
    """支持人工暂停：环境变量或工作目录下的暂停文件。"""
    if load_settings().reconcile.paused:
        return True
    if PAUSE_FLAG and os.path.exists(PAUSE_FLAG):
        return True
    return False


async def _load_checkpoints(recipient: str) -> dict:
    out = {}
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(CHECKPOINT_DDL)
                await cur.execute(
                    "SELECT conversation_id, page_no, cursor_ts, last_success_at, "
                    "fail_count, cursor_msgid, last_page_fingerprint "
                    "FROM reconcile_checkpoints "
                    "WHERE provider='ultramsg' AND recipient=%s", (recipient,))
                for r in await cur.fetchall():
                    out[r.get("conversation_id")] = r
    except Exception as e:
        print(f"[对账] 读取 checkpoint 失败（按全新会话处理）: {e}")
    return out


async def _save_checkpoint(instance, conversation_id, phone, recipient, *,
                           page_no=None, cursor_ts=None, cursor_msgid=None,
                           success=False, error=None, fingerprint=None):
    """失败时只记录错误、不前移检查点。"""
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO reconcile_checkpoints
                      (provider, instance, conversation_id, phone_number, recipient,
                       page_no, cursor_ts, cursor_msgid, last_page_fingerprint,
                       scan_started_at, last_success_at, last_attempt_at, fail_count, last_error)
                    VALUES ('ultramsg',%s,%s,%s,%s,%s,%s,%s,%s,NOW(3),
                            IF(%s,NOW(3),NULL),NOW(3),IF(%s,0,1),%s)
                    ON DUPLICATE KEY UPDATE
                      page_no=VALUES(page_no),
                      cursor_ts=COALESCE(VALUES(cursor_ts), cursor_ts),
                      cursor_msgid=COALESCE(VALUES(cursor_msgid), cursor_msgid),
                      last_page_fingerprint=COALESCE(VALUES(last_page_fingerprint), last_page_fingerprint),
                      scan_started_at=NOW(3),
                      last_attempt_at=NOW(3),
                      last_success_at=IF(%s, NOW(3), last_success_at),
                      fail_count=IF(%s, 0, fail_count+1),
                      last_error=VALUES(last_error)
                    """,
                    (instance or "", conversation_id, phone, recipient,
                     int(page_no or 0), cursor_ts, cursor_msgid, fingerprint,
                     success, success, (error or "")[:2000], success, success),
                )
            await conn.commit()
    except Exception as e:
        print(f"[对账] 写 checkpoint 失败（忽略）: {e}")


def detect_gaps(remote_ids, local_ids):
    """返回远端有、本地缺失的消息 ID 列表（能发现中间缺口）。"""
    local = set(local_ids or [])
    return [mid for mid in (remote_ids or []) if mid and mid not in local]


async def _local_ids(cursor, phone: str, recipient: str, msgids: list) -> set:
    """本库里已存在的 msgid 集合（用于发现中间缺口）。"""
    out = set()
    if not msgids:
        return out
    for i in range(0, len(msgids), 200):
        chunk = msgids[i:i + 200]
        marks = ",".join(["%s"] * len(chunk))
        await cursor.execute(
            f"SELECT msgid FROM chat_history_archive WHERE recipient=%s AND msgid IN ({marks})",
            [recipient, *chunk])
        for r in await cursor.fetchall():
            v = r[0] if isinstance(r, (tuple, list)) else r.get("msgid")
            if v:
                out.add(v)
    return out


async def _scan_conversation(session, recipient, instance, token, phone,
                             checkpoint, skip_before, stats) -> bool:
    """扫描一个会话的一页；返回 True 表示本轮该会话已扫完。"""
    page = int((checkpoint or {}).get("page_no") or 0) + 1
    conversation_id = f"{phone}+{recipient}"

    params = {"token": token, "chatId": phone, "limit": LIMIT}
    if page > 1:
        params["page"] = page
    msgs = await _http_get(session, f"{API}/{instance}/chats/messages", params)
    if not isinstance(msgs, list):
        # HTTP/解析失败：检查点不前移
        await _save_checkpoint(instance, conversation_id, phone, recipient,
                               page_no=page - 1, success=False,
                               error="fetch_failed")
        return False

    await asyncio.sleep(RATE_SLEEP)
    msgs.sort(key=lambda x: int(x.get("timestamp") or 0))
    stats["pages"] += 1
    stats["scanned"] += len(msgs)

    if not msgs:
        await _save_checkpoint(instance, conversation_id, phone, recipient,
                               page_no=0, cursor_ts=datetime.now(BUSINESS_TIMEZONE).replace(tzinfo=None),
                               success=True)
        return True

    # 同一页重复返回（Provider 不支持 page 参数）→ 认为已扫完
    fp = hashlib.sha1(
        "|".join(str(m.get("id") or "") for m in msgs).encode("utf-8")).hexdigest()[:40]
    if page > 1 and fp and fp == (checkpoint or {}).get("last_page_fingerprint"):
        print(f"[对账] {phone} 第 {page} 页与上一页相同，判定 Provider 忽略 page，结束本窗口")
        await _save_checkpoint(instance, conversation_id, phone, recipient,
                               page_no=0, cursor_ts=datetime.now(BUSINESS_TIMEZONE).replace(tzinfo=None),
                               success=True)
        return True

    remote_ids = [str(m.get("id")) for m in msgs if m.get("id")]

    # 按真实 msgid 比对，能发现"中间缺一条、最后一条存在"
    local_ids = set()
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cursor:
                local_ids = await _local_ids(cursor, phone, recipient, remote_ids)
                await _reconcile_chat(session, cursor, recipient, phone, msgs, stats,
                                      not_before=skip_before)
                await conn.commit()
    except Exception as e:
        print(f"[对账] 写库失败（{phone}）: {e}")
        await _save_checkpoint(instance, conversation_id, phone, recipient,
                               page_no=page - 1, success=False, error=f"db:{e}"[:200])
        return False

    gaps = detect_gaps(remote_ids, local_ids)
    if gaps:
        stats["gaps_found"] += len(gaps)
        print(f"[对账] {phone} 发现缺口 {len(gaps)} 条（已尝试补齐）")

    full_page = len(msgs) >= LIMIT
    if full_page and page < MAX_PAGES_PER_RUN:
        # 还没扫完：保存页号与页指纹，下一轮继续；检查点时间边界不前移
        await _save_checkpoint(instance, conversation_id, phone, recipient,
                               page_no=page, success=True, fingerprint=fp)
        return False

    # 本窗口扫完 → 推进边界
    oldest = int(msgs[0].get("timestamp") or 0)
    cursor_ts = None
    if oldest > 0:
        cursor_ts = datetime.fromtimestamp(oldest, BUSINESS_TIMEZONE).replace(tzinfo=None)
    await _save_checkpoint(
        instance, conversation_id, phone, recipient,
        page_no=0, cursor_ts=cursor_ts,
        cursor_msgid=str(msgs[0].get("id") or ""), success=True)
    return True


async def scan_once():
    """
    跑一轮对账。

    ⚠️ 这里绝不能「开着数据库连接去调 UltraMsg HTTP」——
    连接池只有 8 个，被对账占住后前端请求全部排队。
    HTTP 和数据库操作严格分开，每段占用连接都是毫秒级。
    """
    if not ENABLED or _paused():
        return

    accounts = _accounts()
    if not accounts:
        return

    cutoff = datetime.now(BUSINESS_TIMEZONE).replace(tzinfo=None) - timedelta(hours=MAX_AGE_HOURS)
    stats = {"chats": 0, "checked": 0, "inserted": 0, "pages": 0,
             "scanned": 0, "gaps_found": 0}

    skip_map = {}
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cursor:
                skip_map = await _load_skip(cursor)
    except Exception as e:
        print(f"[对账] 读跳过名单失败（忽略）: {e}")

    async with aiohttp.ClientSession() as session:
        for recipient, (inst, token) in accounts.items():
            # ① 会话列表也分页，避免只看到前 100 个会话
            chats = []
            for chat_page in range(1, MAX_CHAT_PAGES + 1):
                page_chats = await _http_get(
                    session, f"{API}/{inst}/chats",
                    {"token": token, "limit": 100, "page": chat_page})
                await asyncio.sleep(RATE_SLEEP)
                if not isinstance(page_chats, list) or not page_chats:
                    break
                chats.extend(page_chats)
                if len(page_chats) < 100:
                    break

            checkpoints = await _load_checkpoints(recipient)
            stats["chats"] += len(chats)

            candidates = []
            for ch in chats:
                if ch.get("isGroup"):
                    continue
                phone = _norm_phone(ch.get("id"))
                last = int(ch.get("last_time") or 0)
                if not phone or last <= 0:
                    continue
                remote_t = datetime.fromtimestamp(last, BUSINESS_TIMEZONE).replace(tzinfo=None)
                if remote_t < cutoff:
                    continue
                candidates.append((phone, remote_t, skip_map.get(phone)))

            if not candidates:
                continue

            local_map = await _local_last_times(recipient, [p for p, _, _ in candidates])

            lagging = []
            for phone, remote_t, skip_before in candidates:
                local_t = local_map.get(phone)
                cp = checkpoints.get(f"{phone}+{recipient}") or {}
                # 有未扫完的页 / 上一轮失败 → 必须继续
                pending_pages = int(cp.get("page_no") or 0) > 0
                failing = int(cp.get("fail_count") or 0) > 0
                if (not pending_pages and not failing and local_t
                        and (remote_t - local_t).total_seconds() <= TOLERANCE_SEC):
                    continue
                if skip_before and local_t:
                    try:
                        skip_before = max(skip_before, local_t)
                    except Exception:
                        pass
                lagging.append((phone, skip_before, cp))
                if len(lagging) >= MAX_CHATS:
                    break
            if not lagging:
                continue

            # ② 逐会话扫描（HTTP 与 DB 交替，但每次 DB 连接都很短）
            for phone, skip_before, cp in lagging:
                try:
                    await _scan_conversation(session, recipient, inst, token,
                                             phone, cp, skip_before, stats)
                    stats["checked"] += 1
                except Exception as e:
                    print(f"[对账] 会话扫描失败 {phone}: {type(e).__name__}: {e}")
                    await _save_checkpoint(inst, f"{phone}+{recipient}", phone, recipient,
                                           success=False, error=f"{type(e).__name__}: {e}"[:200])

    if stats["scanned"]:
        print(f"[对账] 本轮完成：会话 {stats['checked']}/{stats['chats']}，"
              f"扫描 {stats['scanned']} 条，页 {stats['pages']}，"
              f"补回 {stats['inserted']} 条，缺口 {stats['gaps_found']} 条")
    return stats


async def _loop():
    # 启动先等 30 秒（避免和正常启动抢资源），然后每 INTERVAL 秒跑一次
    await asyncio.sleep(30)
    from common_func.task_lease import acquire, renew, release
    owner = await acquire("msg_reconcile", ttl_seconds=300)
    if not owner:
        print("[对账] 跨主机租约未获取，跳过")
        return
    try:
        while True:
            if not await renew("msg_reconcile", owner, ttl_seconds=300):
                print("[对账] 租约失效，停止")
                return
            try:
                await scan_once()
            except Exception as e:
                print(f"[对账] 本轮失败（忽略）: {type(e).__name__}: {e}")
            await asyncio.sleep(max(60, INTERVAL))
    finally:
        await release("msg_reconcile", owner)


def start():
    """在 app 启动时调用"""
    global _task
    if not ENABLED:
        print("[对账] 已关闭（MSG_RECONCILE_ENABLED=0）")
        return
    if _task and not _task.done():
        return
    try:
        from common_func.task_lock import acquire
        if not acquire("msg_reconcile"):
            print("[对账] 已有实例持有锁，跳过启动")
            return
    except Exception as e:
        print(f"[对账] 任务锁不可用，跳过启动: {e}")
        return
    _task = asyncio.create_task(_loop())
    print(f"[对账] 已启动：每 {INTERVAL} 秒检查一次（只看最近 {MAX_AGE_HOURS} 小时的会话）")
