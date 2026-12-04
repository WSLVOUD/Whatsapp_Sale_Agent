"""人工接管状态（实施计划 §5.2 / §5.3）。

三个概念必须分开，不能合并成一个字段：
    * 客户归属  customers.recipient / customer_contact_states.recipient
    * AI 开关   customer_contact_states.ai_state
    * 人工接管  customer_contact_states.takeover_by / takeover_at / takeover_reason

设计约束（对应实施计划）：
    * 持久化：落库，不是内存标记。
    * 按 客户 + 业务员 隔离：主键 (phone_number, recipient)。
    * 幂等更新：重复写入不改变首次接管时间与首次接管人。
    * 可审计：记录接管人与原因。
    * 不受 Webhook 重试 / n8n 重复执行影响：只由明确的业务动作写入或解除。
    * 只能由业务员明确操作解除：本模块不提供任何"自动过期"逻辑。

失败语义：
    * 写失败返回 False（调用方必须记录/告警，不能当作成功）。
    * 读失败返回 None（调用方必须按"未知"处理，绝不能当作"未接管"放行）。
    * 查无记录返回 {}（表示明确没有接管）。
"""

from __future__ import annotations

from typing import Optional

from common_func.client_data import canonical_recipient, get_db_connection

# 接管原因（写库值）
REASON_HUMAN_INITIATED = "human_initiated"   # 业务员主动发起对话（无客户历史）
REASON_MANUAL = "manual"                     # 业务员手动接管
REASON_HUMAN_MESSAGE = "human_message"       # 业务员从手机发出了消息

_COLUMNS = "takeover_by, takeover_at, takeover_reason"


def _norm(phone: str, recipient: str) -> tuple[str, str]:
    return (phone or "").strip(), canonical_recipient(recipient)


async def set_takeover(
    phone: str, recipient: str, *, by: str = "", reason: str = "",
) -> bool:
    """标记为人工接管。幂等：重复调用保留首次的时间与接管人。"""
    phone, recipient = _norm(phone, recipient)
    if not phone or not recipient:
        return False
    try:
        from repositories.crm_state_write_repository import set_takeover as _set
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await _set(cur, phone, recipient, by or "", reason or "manual")
            await conn.commit()
        return True
    except Exception as e:
        print(f"[接管] 写入失败 {phone}/{recipient}: {type(e).__name__}: {e}")
        return False


async def clear_takeover(phone: str, recipient: str) -> bool:
    """解除接管。只能由明确的业务动作调用。"""
    phone, recipient = _norm(phone, recipient)
    if not phone or not recipient:
        return False
    try:
        from repositories.crm_state_write_repository import clear_takeover as _clear
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await _clear(cur, phone, recipient)
                changed = cur.rowcount or 0
            await conn.commit()
        return changed > 0
    except Exception as e:
        print(f"[接管] 解除失败 {phone}/{recipient}: {type(e).__name__}: {e}")
        return False


async def get_takeover(phone: str, recipient: str) -> Optional[dict]:
    """读取接管状态。

    返回：
        dict（可能为空 {}）—— 查询成功；空表示没有接管
        None             —— 查询失败，调用方必须按"未知"处理
    """
    phone, recipient = _norm(phone, recipient)
    if not phone or not recipient:
        return {}
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"SELECT {_COLUMNS} FROM customer_contact_states "
                    "WHERE phone_number = %s AND recipient = %s",
                    (phone, recipient))
                row = await cur.fetchone()
        if not row:
            return {}
        # 兼容 tuple 与 dict 两种 cursor
        if isinstance(row, dict):
            by = row.get("takeover_by")
            at = row.get("takeover_at")
            why = row.get("takeover_reason")
        else:
            by, at, why = row[0], row[1], row[2]
        if not by:
            return {}
        return {"by": by, "at": at, "reason": why or ""}
    except Exception as e:
        text = str(e)
        if "1054" in text or "Unknown column" in text:
            # 迁移尚未执行：列不存在 ≠ 读失败。按"未接管"处理，
            # 否则部署顺序会把所有客户的 AI 停掉。
            print("[接管] takeover 列不存在（迁移未执行），按未接管处理")
            return {}
        print(f"[接管] 读取失败 {phone}/{recipient}: {type(e).__name__}: {e}")
        return None


async def is_taken_over(phone: str, recipient: str) -> Optional[bool]:
    """是否处于人工接管。

    返回 True / False / None（读取失败）。**None 不得当作 False 使用。**
    """
    state = await get_takeover(phone, recipient)
    if state is None:
        return None
    return bool(state)
