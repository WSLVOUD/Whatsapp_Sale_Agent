"""6003 侧的我方发送来源登记（阶段八）。

与 6001 的 `common_func/outbound_origin.py` 共用同一张表 `outbound_origin`。
6003 发送成功后拿到 provider 消息号，立刻登记 `origin='ai'`；
之后 6001 收到这条消息的 `message_create` 回显时按 msgid 判定为 AI，
不再需要靠文本或时间窗口猜。

只登记「程序化发送」：unified_send / 问候 / 跟进 / 工具发送都由系统代发，
不是业务员在手机上打的字，因此统一记 ai。
"""

from __future__ import annotations

from dbmysql.caozuo import get_db_connection
from dbmysql.unit_of_work import UnitOfWork

MAX_MSGID_LEN = 191
_VALID = ("ai", "human")


async def record(provider_msg_id: str, phone: str, recipient: str, origin: str = "ai",
                 uow_factory=None) -> bool:
    """登记一条发送来源。失败返回 False（不阻断发送）。

    Phase 34.9：事务边界交给 UnitOfWork；默认工厂使用本模块符号，保持注入点可用。
    """
    msgid = (provider_msg_id or "").strip()
    phone = (phone or "").strip()
    recipient = (recipient or "").strip().lower()
    origin = (origin or "").strip().lower()
    if not msgid or not phone or not recipient or origin not in _VALID:
        return False
    if len(msgid) > MAX_MSGID_LEN:
        msgid = msgid[:MAX_MSGID_LEN]

    def _new_uow():
        return UnitOfWork(get_db_connection)

    try:
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor() as cur:
                await cur.execute(
                    "INSERT INTO outbound_origin "
                    "(provider_msg_id, phone_number, recipient, origin) "
                    "VALUES (%s,%s,%s,%s) "
                    "ON DUPLICATE KEY UPDATE origin = %s",
                    (msgid, phone, recipient, origin, origin))
            await uow.commit()
        return True
    except Exception as e:
        print(f"[来源登记] 6003 写入失败 {msgid}: {type(e).__name__}: {e}")
        return False
