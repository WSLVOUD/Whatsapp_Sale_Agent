"""客户归属只读查询（Phase 6 · Batch 4）。只做 SQL，不做业务判断。"""
import aiomysql

from dbmysql.connection import get_db_connection

# Phase 15.7：AI 状态与联系人写入使用进程级共享 CrmClient（测试仍可覆盖本模块变量）。
_CRM_CLIENT = None


def _get_crm_client():
    global _CRM_CLIENT
    if _CRM_CLIENT is None:
        from clients.crm_client import get_shared_crm_client
        _CRM_CLIENT = get_shared_crm_client()
    return _CRM_CLIENT


async def list_primary_owners(phone: str) -> list[str]:
    """customers.recipient（主负责人，去重，最多 5 个）。"""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT DISTINCT recipient FROM customers "
                "WHERE phone_number=%s AND recipient IS NOT NULL "
                "AND recipient <> '' LIMIT 5", (phone,))
            rows = await cur.fetchall() or []
    return [str(r[0]) for r in rows if r and r[0]]


async def get_primary_recipient(phone: str) -> str:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT recipient FROM customers WHERE phone_number=%s LIMIT 1",
                (phone,))
            row = await cur.fetchone()
    return str((row[0] if row else "") or "").strip()


async def get_state_follow(phone: str):
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT state_follow FROM customers WHERE phone_number=%s LIMIT 1",
                (phone,))
            row = await cur.fetchone()
    return None if not row else row[0]


async def disable_ai_state(phone: str, recipient: str) -> None:
    """AI 状态置 0（Phase 14：经 6001 `POST /internal/crm/customer_ai_disable`）。"""
    result = await _get_crm_client().disable_ai_state(phone, recipient)
    if not isinstance(result, dict):
        raise RuntimeError("invalid crm response")
    if not result.get("ok"):
        raise RuntimeError(str(result.get("reason") or "disable_ai_state failed"))


async def force_ai_state(phone: str, recipient: str) -> None:
    """AI 状态强制置 1（Phase 14：经 6001 `POST /internal/crm/customer_ai_force`）。"""
    result = await _get_crm_client().force_ai_state(phone, recipient)
    if not isinstance(result, dict):
        raise RuntimeError("invalid crm response")
    if not result.get("ok"):
        raise RuntimeError(str(result.get("reason") or "force_ai_state failed"))


async def link_contact(phone: str, recipient: str) -> None:
    """补联系人关系（Phase 14：复用 6001 `POST /internal/crm/contact`）。

    6001 `crm_write_repository.link_contact` 与本函数原 SQL 完全一致：
    customer_contacts + customer_contact_states 各一条 INSERT IGNORE。
    """
    result = await _get_crm_client().link_contact(phone, recipient)
    if not isinstance(result, dict):
        raise RuntimeError("invalid crm response")
    if not result.get("ok"):
        raise RuntimeError(str(result.get("reason") or "link_contact failed"))
