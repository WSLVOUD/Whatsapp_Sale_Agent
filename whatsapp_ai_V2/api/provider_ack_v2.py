"""Provider 回执去重 + 状态单调接口（Phase 5 · Task 5.20；Phase 16 P0 修复）。

为什么不直接改 `/db/provider_ack`：
`api/dbchat.py` 属于 Phase 5 §2.1 的轮询保护文件，当时未获批准修改，
因此新增独立路由 `/db/provider_ack_v2`，旧接口保持不变。

Phase 16 修复（缺陷 2 / 5）：
  * 去重记录与状态更新放在**同一个事务**里：任何一步失败都会一起回滚，
    重试时不会因为"去重已写入"而永久丢掉状态推进；
  * delivered/read 允许从 pending/sending/inline_sending/unknown 推进，
    不再丢弃先于本地 sent 状态到达的 ACK；
  * delivered/read 仍单调推进；accepted/failed 只写 provider_status。
"""
from typing import Optional

from fastapi import APIRouter

from api.dbchat import map_provider_ack
from common_func.client_data import get_db_connection

db_ack_router = APIRouter(prefix="/db", tags=["消息回执 v2"])

# Phase 16：sending 阶段（pending/sending/inline_sending）也可能先收到 ACK
_ACK_ALLOWED_FROM = {
    "delivered": ("accepted", "delivered", "unknown", "pending",
                  "sending", "inline_sending"),
    "read": ("accepted", "delivered", "read", "unknown", "pending",
             "sending", "inline_sending"),
}


@db_ack_router.post("/provider_ack_v2")
async def provider_ack_v2(instance: str = "", msg_id: str = "", status: str = ""):
    """回执去重 + 单调推进。

    - 相同 (instance, msg_id, status) 只处理一次；
    - delivered 只允许 accepted/delivered/unknown/sending 等 → delivered；
    - read 只允许 accepted/delivered/read/unknown/sending 等 → read；
    - accepted/failed 只写 provider_status，不倒退主状态；
    - 去重表不存在时降级为"仅单调规则"，不丢回执；
    - 去重与状态更新同一事务，更新失败可安全重试。
    """
    target = map_provider_ack(status)
    if not msg_id or not target:
        return {"ok": False, "reason": "invalid_args", "msg_id": msg_id,
                "status": status}

    allowed = _ACK_ALLOWED_FROM.get(target)
    try:
        from common_func.receipt_dedupe import record_tx as _record_tx, receipt_key
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                first = await _record_tx(cur, instance, msg_id, target)
                if first is False:
                    await conn.commit()
                    return {"ok": True, "updated": 0, "msg_id": msg_id,
                            "state": target, "duplicate": True}

                if allowed:
                    placeholders = ",".join(["%s"] * len(allowed))
                    await cur.execute(
                        f"UPDATE outbox_messages SET status=%s, provider_status=%s, "
                        f"last_provider_check_at=NOW(3) "
                        f"WHERE provider_msg_id=%s AND status IN ({placeholders})",
                        (target, target, msg_id, *allowed))
                else:
                    await cur.execute(
                        "UPDATE outbox_messages SET provider_status=%s, "
                        "last_provider_check_at=NOW(3) WHERE provider_msg_id=%s",
                        (target, msg_id))
                affected = cur.rowcount or 0

                # Phase 16 · P1：ACK 可能早于 outbox 记录落库。此时不能留下
                # "已处理" 的去重记录，否则记录出现后重试会被当成重复而永久丢 ACK。
                if affected == 0 and first is not None:
                    await cur.execute(
                        "SELECT id FROM outbox_messages WHERE provider_msg_id=%s LIMIT 1",
                        (msg_id,))
                    if not await cur.fetchone():
                        await cur.execute(
                            "DELETE FROM provider_receipt_events WHERE event_key=%s",
                            (receipt_key(instance, msg_id, target),))
            await conn.commit()
        return {"ok": True, "updated": affected, "msg_id": msg_id,
                "state": target, "duplicate": False}
    except Exception as e:
        print(f"[回执v2] 更新失败: {type(e).__name__}: {e}")
        from fastapi.responses import JSONResponse
        return JSONResponse(
            {"ok": False, "reason": "db_error", "detail": str(e)[:200]},
            status_code=503)
