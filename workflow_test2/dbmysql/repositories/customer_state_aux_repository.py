"""客户状态/归属辅助 SQL（Phase 6 · Batch 5）。只读写，不做业务决策。"""
import aiomysql

from dbmysql.connection import get_db_connection


def _cm():
    """运行时解析连接，保留测试/替换能力。"""
    return get_db_connection()


async def has_customer_contact(phone: str, recipient: str) -> bool:
    async with _cm() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT 1 FROM customers c WHERE c.phone_number=%s "
                "AND (c.recipient=%s OR EXISTS ("
                "SELECT 1 FROM customer_contacts cc "
                "WHERE cc.phone_number=c.phone_number "
                "AND cc.recipient=%s)) LIMIT 1",
                (phone, recipient, recipient))
            return bool(await cur.fetchone())


async def get_state_aggregate(phone: str) -> dict:
    async with _cm() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT MAX(ai_state) AS ai, MAX(followup_state) AS fu "
                "FROM customer_contact_states WHERE phone_number=%s", (phone,))
            return await cur.fetchone() or {}


async def list_owner_candidates(phone: str, limit: int = 2) -> list[str]:
    async with _cm() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT DISTINCT recipient FROM customers "
                "WHERE phone_number=%s AND recipient IS NOT NULL "
                "AND recipient <> '' LIMIT %s", (phone, int(limit)))
            rows = await cur.fetchall() or []
    return [str(r.get("recipient") or "") for r in rows if r and r.get("recipient")]


async def get_primary_recipient(phone: str) -> str:
    async with _cm() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT recipient FROM customers WHERE phone_number=%s LIMIT 1",
                (phone,))
            row = await cur.fetchone() or {}
    return str(row.get("recipient") or "").strip()


async def get_latest_inbound_instance(phone: str) -> str:
    try:
        async with _cm() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT instance FROM inbox_messages "
                    "WHERE chat_id=%s AND direction='inbound' "
                    "ORDER BY id DESC LIMIT 1", (phone,))
                row = await cur.fetchone() or {}
        return str(row.get("instance") or "").strip()
    except Exception:
        return ""


async def get_latest_conversation_recipient(phone: str) -> str:
    try:
        async with _cm() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT recipient FROM conversations WHERE phone_number=%s "
                    "ORDER BY time DESC, id DESC LIMIT 1", (phone,))
                row = await cur.fetchone() or {}
        return str(row.get("recipient") or "").strip()
    except Exception:
        return ""


async def get_business_card(phone: str) -> str:
    try:
        async with _cm() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT business_card FROM new_client WHERE phone_number=%s LIMIT 1",
                    (phone,))
                row = await cur.fetchone() or {}
        return str(row.get("business_card") or "").strip()
    except Exception:
        return ""
