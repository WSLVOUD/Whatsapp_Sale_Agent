"""客户状态 Repository（Phase 2 · 6001 侧，Task 2.10）。

唯一职责：对 customer_contact_states / new_client 执行参数化读写。
不包含业务判断；业务规则放在 customer_state_service。
"""
from typing import Optional

import aiomysql

from common_func import db_infra


async def ensure_shared_contact_state(phone: str, recipient: str) -> None:
    """补齐第二业务员联系人、独立状态和 new_client 汇总状态。"""
    from repositories.crm_state_write_repository import ensure_shared_contact_state as _ensure
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await _ensure(cur, phone, recipient)
        await conn.commit()


async def get_state_ai(phone: str, recipient: str) -> Optional[int]:
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT ai_state FROM customer_contact_states "
                "WHERE BINARY phone_number=BINARY %s AND BINARY recipient=BINARY %s",
                (phone, recipient))
            row = await cur.fetchone()
    if not row or row.get("ai_state") is None:
        return None
    return 1 if int(row["ai_state"]) else 0


async def get_legacy_ai(phone: str) -> Optional[int]:
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("SELECT ai_state FROM new_client WHERE phone_number=%s", (phone,))
            row = await cur.fetchone()
    if not row or row.get("ai_state") is None:
        return None
    return 1 if int(row["ai_state"]) else 0


async def resolve_recipient(phone: str, explicit: str = "") -> str:
    """Phase 28：无 recipient 时的只读解析链（不改变归属）。"""
    explicit = (explicit or "").strip()
    if explicit:
        return explicit
    try:
        async with db_infra.get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                async def _valid(candidate: str) -> bool:
                    candidate = (candidate or "").strip()
                    if not candidate:
                        return False
                    await cur.execute(
                        "SELECT 1 FROM customers c WHERE c.phone_number=%s "
                        "AND (c.recipient=%s OR EXISTS ("
                        "SELECT 1 FROM customer_contacts cc "
                        "WHERE cc.phone_number=c.phone_number AND cc.recipient=%s)) LIMIT 1",
                        (phone, candidate, candidate))
                    return bool(await cur.fetchone())

                await cur.execute(
                    "SELECT recipient FROM customers WHERE phone_number=%s LIMIT 1",
                    (phone,))
                primary = str((await cur.fetchone() or {}).get("recipient") or "")

                # 3.A：优先使用最近 inbound instance 对应业务员。
                try:
                    await cur.execute(
                        "SELECT instance FROM inbox_messages "
                        "WHERE chat_id=%s AND direction='inbound' "
                        "ORDER BY id DESC LIMIT 1", (phone,))
                    instance = str((await cur.fetchone() or {}).get("instance") or "")
                    if instance:
                        from common_func.ultramsg_provider import INSTANCES
                        mapped = next((name for name, inst in INSTANCES.items()
                                       if inst == instance), "")
                        if await _valid(mapped):
                            return mapped
                except Exception as _ie:
                    print(f"[crm-state] inbound instance 解析失败: {type(_ie).__name__}")

                candidates = [
                    primary,
                    await _latest_conversation(cur, phone),
                    await _business_card(cur, phone),
                ]
                for candidate in candidates:
                    if await _valid(candidate):
                        return candidate.strip()
    except Exception as e:
        print(f"[crm-state] 解析 recipient 失败: {type(e).__name__}")
    return ""


async def _latest_conversation(cur, phone: str) -> str:
    await cur.execute(
        "SELECT recipient FROM conversations WHERE phone_number=%s "
        "ORDER BY time DESC, id DESC LIMIT 1", (phone,))
    return str((await cur.fetchone() or {}).get("recipient") or "")


async def _business_card(cur, phone: str) -> str:
    await cur.execute(
        "SELECT business_card FROM new_client WHERE phone_number=%s LIMIT 1",
        (phone,))
    return str((await cur.fetchone() or {}).get("business_card") or "")


async def set_state_ai(phone: str, recipient: str, enabled: int) -> bool:
    v = 1 if int(enabled) else 0
    from repositories.crm_state_write_repository import set_state_ai as _set
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor() as cur:
            await _set(cur, phone, recipient, v)
        await conn.commit()
    return True


async def sync_legacy_ai(phone: str) -> None:
    from repositories.crm_state_write_repository import sync_legacy_ai as _sync
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await _sync(cur, phone)
        await conn.commit()


async def set_contact_ai_if_linked(phone: str, recipient: str, enabled: int) -> bool:
    """设置某联系人 AI 状态；未与客户关联时拒绝。"""
    v = 1 if int(enabled) else 0
    from repositories.crm_state_write_repository import set_contact_ai_if_linked as _set
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor() as cur:
            ok = await _set(cur, phone, recipient, v)
        if ok:
            await conn.commit()
        return ok


async def set_legacy_ai_single_owner(phone: str, enabled: int) -> tuple[bool, list]:
    """无 recipient 的写入；多负责人时不写。"""
    v = 1 if int(enabled) else 0
    from repositories.crm_state_write_repository import set_legacy_ai_single_owner as _set
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            ok, owners = await _set(cur, phone, v)
        if ok:
            await conn.commit()
        return ok, owners


async def get_takeover(phone: str, recipient: str) -> Optional[dict]:
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT takeover_by, takeover_at, takeover_reason "
                "FROM customer_contact_states "
                "WHERE BINARY phone_number=BINARY %s AND BINARY recipient=BINARY %s",
                (phone, recipient))
            row = await cur.fetchone()
    if not row or not row.get("takeover_by"):
        return None
    return row


async def set_takeover(phone: str, recipient: str, by: str, reason: str = "manual") -> bool:
    from repositories.crm_state_write_repository import set_takeover_combined as _set
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor() as cur:
            await _set(cur, phone, recipient, by, reason)
        await conn.commit()
    return True


async def clear_takeover(phone: str, recipient: str) -> bool:
    from repositories.crm_state_write_repository import clear_takeover as _clear
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor() as cur:
            await _clear(cur, phone, recipient)
        await conn.commit()
    return True


async def get_agent_mode(phone: str, recipient: str) -> str:
    async with db_infra.get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT agent_mode FROM customer_contact_states "
                "WHERE BINARY phone_number=BINARY %s AND BINARY recipient=BINARY %s",
                (phone, recipient))
            row = await cur.fetchone()
    return str((row or {}).get("agent_mode") or "turing")
