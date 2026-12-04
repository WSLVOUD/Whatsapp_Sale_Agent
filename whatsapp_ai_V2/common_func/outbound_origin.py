"""我方发送来源登记（实施计划 §5.1）。

解决的问题：
    UltraMsg 的 `message_create` 只说明「己方发出」，不区分是业务员在手机上
    发的，还是 AI 通过 API 发的。仅凭 role 或文本推断都会出错。

做法：
    谁发送、谁登记。发送方在拿到 provider 消息号后写一行：
        (provider_msg_id, phone, recipient, origin)
    6001 收到 message_create 时按 msgid 反查：
        * 查到 ai    → origin=ai
        * 查到 human → origin=human
        * 查不到     → 保持 outbound_unresolved（**不猜**）

为什么不在 6001 侧推断：
    * 按文本匹配：实施计划明确禁止"仅凭消息文本"判断来源。
    * 按时间窗口：客户连发/重试会误判。
    * 按 role：role 已被上层改写成业务员显示名。

容量与清理：
    该表只用于短期反查（消息回显通常在秒级）。当前不做自动清理；
    后续可加定时任务按 created_at 删除 30 天前的记录。删除不影响历史消息
    （origin 已写入 chat_history_archive / conversations）。
"""

from __future__ import annotations

from common_func.client_data import canonical_recipient, get_db_connection
from common_func.message_origin import normalize

MAX_MSGID_LEN = 191


async def record(
    provider_msg_id: str, phone: str, recipient: str, origin: str,
) -> bool:
    """登记一条己方发送的来源。失败返回 False（不阻断发送）。"""
    msgid = (provider_msg_id or "").strip()
    origin_n = normalize(origin)
    phone = (phone or "").strip()
    recipient = canonical_recipient(recipient)
    if not msgid or not phone or not recipient or not origin_n:
        return False
    if len(msgid) > MAX_MSGID_LEN:
        msgid = msgid[:MAX_MSGID_LEN]
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "INSERT INTO outbound_origin "
                    "(provider_msg_id, phone_number, recipient, origin) "
                    "VALUES (%s,%s,%s,%s) "
                    "ON DUPLICATE KEY UPDATE origin = %s",
                    (msgid, phone, recipient, origin_n, origin_n))
            await conn.commit()
        return True
    except Exception as e:
        print(f"[来源登记] 失败 {msgid}: {type(e).__name__}: {e}")
        return False


async def resolve(provider_msg_id: str) -> str:
    """按 provider 消息号查来源。查不到或失败都返回空串（调用方保持不猜）。"""
    msgid = (provider_msg_id or "").strip()
    if not msgid:
        return ""
    if len(msgid) > MAX_MSGID_LEN:
        msgid = msgid[:MAX_MSGID_LEN]
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT origin FROM outbound_origin WHERE provider_msg_id = %s",
                    (msgid,))
                row = await cur.fetchone()
        if not row:
            return ""
        value = row.get("origin") if isinstance(row, dict) else row[0]
        return normalize(value)
    except Exception as e:
        print(f"[来源登记] 查询失败 {msgid}: {type(e).__name__}: {e}")
        return ""
