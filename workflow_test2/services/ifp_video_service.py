"""
IFP 账号（sam / OMNIAI）的「开场后发一个视频」

和主链路的区别只有一个：
    主链路开场后发 2 个案例视频；
    IFP 账号只发 1 个（放在 /opt/nginx/video 下，nginx 走 /video/ 路径）。

两个触发点：
    ① 客户回了消息（n8n 的「是否发案例视频」为真时调 /agents/ifp_video）
    ② 客户 2 分钟没回（greeting_autovideo 的定时器兜底，同样调这里）

去重靠 ifp_video_log 表（一人只发一次），并发/重复触发都安全。
"""
import asyncio

import aiomysql  # noqa: F401  (仅旧调用点兼容；连接统一由 connection_helpers 提供)
import requests

# 视频地址：默认假设文件叫 IFP_Case.mp4，文件名不一样就在 .env 里改
from config.settings import load_settings
from dbmysql.repositories.connection_helpers import (
    DictCursor, open_autocommit_connection,
)
_VCFG = load_settings().ifp_video
IFP_VIDEO_URL = _VCFG.url
# 客户看到的说明文字（客户是英文就英文，和主链路口径一致）
IFP_VIDEO_TEXT = _VCFG.text

# 只对「新客户」发视频：
#   ① 开场白必须是这个客户在这个号上的第一条消息（之前聊过 = 老客户，不发）
#   ② 开场白必须在 IFP_VIDEO_MAX_AGE_HOURS 小时内（太久的旧客户，不发）
IFP_GREETING_MARK = _VCFG.greeting_mark
IFP_VIDEO_MAX_AGE_HOURS = _VCFG.max_age_hours

# 哪些业务员名下的客户属于 IFP 链路（Phase 6：共享配置放中性模块）
from services.agent_config import (  # noqa: E402
    IFP_RECIPIENTS, IFP_DEFAULT_RECIPIENT,
)
# 「客户一回复就立刻发视频」的生效窗口（分钟）：超过这个时间的老对话不再补发
IFP_REPLY_VIDEO_MAX_MINUTES = _VCFG.reply_max_minutes

DDL = """
CREATE TABLE IF NOT EXISTS ifp_video_log (
  phone_number VARCHAR(64) NOT NULL,
  sent_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (phone_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


async def _db():
    # Phase 31：连接构造统一收敛到 connection_helpers（行为不变）。
    return await open_autocommit_connection()


def is_ifp(recipient: str) -> bool:
    """这个客户是不是 IFP 链路（按归属业务员判断）"""
    return (recipient or "").strip().lower() in IFP_RECIPIENTS


async def ensure_table():
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await cur.execute(DDL)
    finally:
        conn.close()


async def _greeting_time(cur, phone: str):
    """当前这一轮开场白的时间（archive 优先，conversations 兜底）。"""
    await cur.execute(
        "SELECT MAX(message_time) t FROM chat_history_archive "
        "WHERE phone_number=%s AND chat LIKE %s",
        (phone, "%" + IFP_GREETING_MARK + "%"))
    g = (await cur.fetchone() or {}).get("t")
    if not g:
        await cur.execute(
            "SELECT MAX(time) t FROM conversations "
            "WHERE phone_number=%s AND chat LIKE %s",
            (phone, "%" + IFP_GREETING_MARK + "%"))
        g = (await cur.fetchone() or {}).get("t")
    return g


async def greeting_age_minutes(phone: str):
    """开场白距今多少分钟；没有开场白记录返回 None。

    用途：「客户一回复就立刻发视频」只对刚开场的新客户生效，
    过了窗口（默认 30 分钟）的老对话不再补发，避免突然插一条视频进来。
    """
    conn = await _db()
    try:
        async with conn.cursor(DictCursor) as cur:
            g = await _greeting_time(cur, phone)
        if not g:
            return None
        from datetime import datetime
        return (datetime.now() - g).total_seconds() / 60.0
    finally:
        conn.close()


async def already_sent(phone: str) -> bool:
    """这轮开场白里有没有已经发过案例视频。

    注意：不能只看「这个客户历史上发过一次」——客户隔天再来、或者记录被清过重测时，
    会被永远挡住。这里按「开场白时间」判断：
        · 视频发送时间 >= 本次开场白时间  → 这一轮已发过，跳过
        · 视频发送时间 <  本次开场白时间  → 是上一轮发的，这一轮可以再发
    """
    conn = await _db()
    try:
        async with conn.cursor(DictCursor) as cur:
            greet = await _greeting_time(cur, phone)

            await cur.execute(
                "SELECT sent_at FROM ifp_video_log WHERE phone_number = %s "
                "ORDER BY sent_at DESC LIMIT 1", (phone,))
            row = await cur.fetchone()
            if row and row.get("sent_at"):
                if not greet:
                    # 没有开场白记录（历史遗留），保守认为发过
                    return True
                if row["sent_at"] >= greet:
                    return True
                # 旧日志行比本轮开场白还旧 → 是本轮之前发的，不能直接放行；
                # 必须继续查本轮聊天记录（否则 INSERT IGNORE 留下的旧行会让去重失效）。

            # 再看聊天记录里有没有发过（防止表被清过 / 日志行停在上一轮）
            # 注意：conversations 表的时间列叫 time，不是 message_time
            await cur.execute(
                "SELECT time FROM conversations WHERE phone_number = %s "
                "AND chat LIKE %s ORDER BY time DESC LIMIT 1",
                (phone, "%" + IFP_VIDEO_TEXT[:20] + "%"))
            row2 = await cur.fetchone()
            if row2 and row2.get("time"):
                if not greet:
                    return True
                return row2["time"] >= greet
            return False
    finally:
        conn.close()


async def claim_send(phone: str):
    """原子抢占本轮视频发送权。

    返回 (claimed, greeting_time, reason)。claimed=False 表示这一轮已经发过，
    或另一个触发点正在发。check-and-set 由 ifp_video_repository.claim_send
    的单条 upsert 完成，不再有「检查通过后、mark 之前」的竞态。
    """
    conn = await _db()
    try:
        async with conn.cursor(DictCursor) as cur:
            greet = await _greeting_time(cur, phone)
            if not greet:
                return False, None, "no_greeting"
            # 防止日志表被清过：本轮聊天里已经有视频说明文字 → 本轮已发
            await cur.execute(
                "SELECT time FROM conversations WHERE phone_number=%s "
                "AND time >= %s AND chat LIKE %s LIMIT 1",
                (phone, greet, "%" + IFP_VIDEO_TEXT[:20] + "%"))
            if await cur.fetchone():
                return False, greet, "already_sent_chat"
            from dbmysql.repositories import ifp_video_repository as _repo
            claimed = await _repo.claim_send(cur, phone, greet)
            return (True, greet, "") if claimed else (False, greet, "already_sent_log")
    except Exception as e:
        print(f"[IFP视频] 预占失败（按已发处理，避免重复）: {type(e).__name__}: {e}")
        return False, None, f"claim_error:{type(e).__name__}"
    finally:
        conn.close()


async def release_claim(phone: str, greeting_time) -> None:
    """发送明确失败时释放预占，让本轮还能重试。"""
    if not greeting_time:
        return
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            from dbmysql.repositories import ifp_video_repository as _repo
            await _repo.release_claim(cur, phone, greeting_time)
    except Exception as e:
        print(f"[IFP视频] 释放预占失败（忽略）: {type(e).__name__}: {e}")
    finally:
        conn.close()


async def mark_sent(phone: str):
    from dbmysql.repositories.ifp_video_repository import mark_sent as _mark
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await _mark(cur, phone)
    finally:
        conn.close()


def upload_media_to_ultramsg(instance: str, token: str, url: str,
                             filename: str = "case.mp4") -> str:
    """把视频先上传到 UltraMsg 自己的存储，返回它给的 S3 链接。

    Phase 5：HTTP 细节收敛到 `integrations.ultramsg_client`。
    """
    from integrations import ultramsg_client as ug
    account = {"instance_id": instance, "ultramsg_token": token}
    try:
        resp = requests.get(url, timeout=90)
        if resp.status_code != 200 or not resp.content:
            print(f"[视频上传] 拉取源文件失败 HTTP {resp.status_code}")
            return ""
        size_mb = len(resp.content) / 1024 / 1024
        if size_mb > 30:
            print(f"[视频上传] 文件 {size_mb:.1f}MB 太大，跳过上传")
            return ""
        link, err = ug.upload_media_bytes(account, resp.content, filename)
        if link:
            print(f"[视频上传] 成功 {size_mb:.1f}MB → {link[:80]}")
            return link
        print(f"[视频上传] 失败: {err[:150]}")
        return ""
    except Exception as e:
        print(f"[视频上传] 异常: {type(e).__name__}: {str(e)[:120]}")
        return ""


def _send_video(instance: str, token: str, phone: str) -> tuple:
    """发一个视频，返回 (ok, info, provider_id, sent_url, status)。

    发送顺序（第一成功即返回）：
        ① 先上传到 UltraMsg S3，用它的链接发
        ② 不行再用原始 URL 直发
    Phase 5：统一走 MessageSendService（含权限/Outbox）。
    """
    from services.async_utils import run_coro_sync as _run_coro_sync
    from services.message_send_service import MessageSendRequest, MessageSendService
    origin = IFP_VIDEO_URL.split("?")[0]
    host_link = upload_media_to_ultramsg(instance, token, origin,
                                         filename="sent_case.mp4")
    targets = [host_link, origin] if host_link else [origin]
    last = ""
    last_status = "failed"
    for i, url in enumerate(targets, 1):
        req = MessageSendRequest(
            phone=phone, recipient=IFP_DEFAULT_RECIPIENT, message_type="video",
            media={"video": url, "filename": "IFP_Case.mp4"},
            source="ifp_video", origin="ifp_video",
            sender_type="ai", action_id=f"ifp_video:{phone}:{i}",
            instance=instance, dispatch="inline")

        async def _run(_req=req):
            return await MessageSendService().send(_req, instance=instance)

        try:
            res = _run_coro_sync(_run())
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
            last_status = "unknown"
            print(f"[IFP视频] 发给 {phone}（第{i}种方式）失败: {last[:120]}")
            continue
        print(f"[IFP视频] 发给 {phone}（第{i}种方式）status={res.status} {res.reason[:100]}")
        if res.status in ("sent", "duplicate"):
            return True, res.provider_id[:200], res.provider_id, url, res.status
        if res.status == "queued":
            return True, "queued", "", url, res.status
        last = f"{res.status}: {res.reason}"
        last_status = res.status
    return False, last[:200], "", "", last_status


def _send_text(instance: str, token: str, phone: str):
    """返回 (ok, outcome, provider_id, error)，outcome 用于 Outbox 状态。"""
    from services.async_utils import run_coro_sync as _run_coro_sync
    from services.message_send_service import MessageSendRequest, MessageSendService
    req = MessageSendRequest(
        phone=phone, recipient=IFP_DEFAULT_RECIPIENT, message_type="text",
        content=IFP_VIDEO_TEXT, source="ifp_video_text", origin="ifp_video",
        sender_type="ai", action_id=f"ifp_video_text:{phone}",
        instance=instance, dispatch="inline")

    async def _run():
        return await MessageSendService().send(req, instance=instance)

    try:
        res = _run_coro_sync(_run())
        print(f"[IFP视频] 说明文字发给 {phone} status={res.status}")
        outcome = {"sent": "accepted", "unknown": "unknown",
                   "failed": "failed"}.get(res.status, "failed")
        return res.status in ("sent", "queued"), outcome, res.provider_id, res.reason
    except Exception as e:
        print(f"[IFP视频] 说明文字失败 {phone}: {e}")
        return False, "unknown", "", str(e)[:200]


async def _record(phone: str, recipient: str, video_url: str = ""):
    """
    写进聊天记录，CRM 里能看到。

    注意：以前只记了「Here is a short video...」这句说明文字，
    视频本身没落库 → CRM 里一直是个空框，业务员以为没发出去。
    现在先记视频（带 URL，前端能直接播放），再记说明文字。
    """
    url = (video_url or IFP_VIDEO_URL).split("?")[0]
    # conversations 用 "ai: " 前缀（内部上下文格式）
    chat = f"ai: {IFP_VIDEO_TEXT}"
    # archive 存纯文本：CRM 直接显示这一列，带前缀会被业务看到 "ai: ..."
    archive_chat = IFP_VIDEO_TEXT
    conn = await _db()
    try:
        async with conn.cursor(DictCursor) as cur:
            from dbmysql.repositories import ifp_video_repository as _repo
            # ① 视频本体（比说明文字早 1 秒，客户是先收到视频）
            #    统一发送服务已经写过一条带 filename 的出站媒体记录；
            #    这里只在缺失时补写，避免同一个视频落两行。
            has_video = False
            if url:
                await cur.execute(
                    "SELECT 1 FROM chat_history_archive WHERE phone_number=%s "
                    "AND (recipient=%s OR %s='') AND chat=%s "
                    "AND message_time >= NOW() - INTERVAL 60 SECOND LIMIT 1",
                    (phone, recipient, recipient, url))
                has_video = bool(await cur.fetchone())
            if url and not has_video:
                await _repo.insert_conversation_video(
                    cur, phone, url, recipient)
                if recipient:
                    await _repo.insert_archive_video(
                        cur, f"{phone}+{recipient}", phone, recipient, url)
            # ② 说明文字
            await _repo.insert_conversation_text(cur, phone, chat, recipient)
            if recipient:
                await _repo.insert_archive_text(
                    cur, f"{phone}+{recipient}", phone, recipient, archive_chat)
    finally:
        conn.close()


async def is_new_customer(phone: str) -> tuple:
    """
    判断这个客户是不是"新客户"，返 (是否可发, 原因)。

    老客户也会收到开场白（n8n 对任何来消息的人都发），
    如果只看"有没有发过视频"，就会给聊了好几天的老客户重复发案例视频。
    """
    from datetime import datetime, timedelta

    conn = await _db()
    try:
        async with conn.cursor(DictCursor) as cur:
            await cur.execute(
                "SELECT MAX(message_time) t FROM chat_history_archive "
                "WHERE phone_number=%s AND chat LIKE %s",
                (phone, "%" + IFP_GREETING_MARK + "%"))
            greeting = (await cur.fetchone() or {}).get("t")

            if not greeting:
                await cur.execute(
                    "SELECT MAX(time) t FROM conversations "
                    "WHERE phone_number=%s AND chat LIKE %s",
                    (phone, "%" + IFP_GREETING_MARK + "%"))
                greeting = (await cur.fetchone() or {}).get("t")

            if not greeting:
                return False, "没有开场白记录"

            await cur.execute(
                "SELECT MIN(message_time) t FROM chat_history_archive "
                "WHERE phone_number=%s", (phone,))
            earliest = (await cur.fetchone() or {}).get("t")
    finally:
        conn.close()

    if greeting < datetime.now() - timedelta(hours=IFP_VIDEO_MAX_AGE_HOURS):
        return False, f"开场白已超过 {IFP_VIDEO_MAX_AGE_HOURS} 小时"

    # 开场白之前就有消息 → 老客户（已经在聊了，不该再发新人视频）
    if earliest and earliest < greeting - timedelta(minutes=2):
        return False, "老客户（开场白之前已有聊天记录）"

    return True, "新客户"


async def send_ifp_video(phone: str, instance: str, token: str,
                         recipient: str = "", reason: str = "") -> dict:
    """
    给 IFP 客户发那一个视频 + 说明文字。已发过就直接返回 skipped。
    返回 {"state": "sent"/"skipped"/"failed", ...}
    """
    if not phone:
        return {"state": "failed", "reason": "no_phone"}
    if not instance or not token:
        return {"state": "failed", "reason": "no_account"}
    recipient = (recipient or IFP_DEFAULT_RECIPIENT).strip().lower()

    ok_new, why = await is_new_customer(phone)
    if not ok_new:
        print(f"[IFP视频] {phone} 不是新客户，跳过（{why}）")
        return {"state": "skipped", "reason": why}

    # 先原子抢占本轮发送权，再真正发送：
    # ① 避免 n8n 触发和 IFP Agent 兜底触发同时 check 通过；
    # ② 旧日志行 / 旧聊天记录不会让本轮被误判成「已发」。
    claimed, _greet, _why = await claim_send(phone)
    if not claimed:
        print(f"[IFP视频] {phone} 本轮已发/正在发，跳过（{_why}）")
        return {"state": "skipped", "reason": _why or "already_sent"}

    # 同步 requests → 线程池：UltraMsg 慢的时候不能把 6003 的事件循环堵死
    # Phase 5：Outbox 由统一发送服务负责，这里不再单独登记/回写
    ok, info, _pid, sent_url, send_status = await asyncio.to_thread(
        _send_video, instance, token, phone)
    if not ok:
        # 明确 failed / rejected（请求没到 Provider）才释放；
        # unknown 可能已经发出去，保留预占避免重复
        if send_status in ("failed", "rejected"):
            await release_claim(phone, _greet)
        return {"state": "failed", "reason": info}

    _txt_ok, _txt_outcome, _txt_pid, _txt_err = await asyncio.to_thread(
        _send_text, instance, token, phone)
    await mark_sent(phone)
    await _record(phone, recipient, sent_url or IFP_VIDEO_URL)
    print(f"[IFP视频] {phone} 已发送（{reason}）")
    return {"state": "sent", "reason": reason, "url": sent_url or IFP_VIDEO_URL}
