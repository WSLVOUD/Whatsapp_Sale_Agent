"""Phase 28 · customer_contact_states / new_client 唯一写入 SQL 入口。

只接收调用方传入的 cursor，不自行连接/提交，保证调用方事务边界不变。
"""
from __future__ import annotations


async def set_takeover(cur, phone: str, recipient: str, by: str, reason: str) -> None:
    await cur.execute(
        "INSERT INTO customer_contact_states "
        "(phone_number, recipient, ai_state) VALUES (%s,%s,0) "
        "ON DUPLICATE KEY UPDATE phone_number = phone_number",
        (phone, recipient))
    await cur.execute(
        "UPDATE customer_contact_states SET "
        "takeover_by = COALESCE(takeover_by, %s), "
        "takeover_at = COALESCE(takeover_at, NOW()), "
        "takeover_reason = COALESCE(takeover_reason, %s) "
        "WHERE phone_number = %s AND recipient = %s",
        (by or None, reason or None, phone, recipient))


async def clear_takeover(cur, phone: str, recipient: str) -> None:
    await cur.execute(
        "UPDATE customer_contact_states SET takeover_by = NULL, "
        "takeover_at = NULL, takeover_reason = NULL "
        "WHERE BINARY phone_number=BINARY %s AND BINARY recipient=BINARY %s",
        (phone, recipient))


async def set_takeover_combined(cur, phone: str, recipient: str,
                                by: str, reason: str) -> None:
    """Phase 15 兼容：单条 INSERT + ON DUPLICATE KEY 保首次。"""
    await cur.execute(
        "INSERT INTO customer_contact_states "
        "(phone_number, recipient, ai_state, agent_mode, followup_state, "
        " takeover_by, takeover_at, takeover_reason) "
        "VALUES (%s,%s,0,'turing',0,%s,NOW(),%s) "
        "ON DUPLICATE KEY UPDATE "
        "takeover_at=COALESCE(takeover_at, NOW()), "
        "takeover_by=COALESCE(takeover_by, %s), "
        "takeover_reason=COALESCE(takeover_reason, %s)",
        (phone, recipient, by, reason, by, reason))


async def set_state_ai(cur, phone: str, recipient: str, value: int) -> None:
    await cur.execute(
        "INSERT INTO customer_contact_states "
        "(phone_number, recipient, ai_state, agent_mode, followup_state) "
        "VALUES (%s,%s,%s,'turing',0) "
        "ON DUPLICATE KEY UPDATE ai_state=%s",
        (phone, recipient, value, value))


async def sync_legacy_ai(cur, phone: str) -> None:
    await cur.execute(
        "SELECT MAX(ai_state) AS ai FROM customer_contact_states WHERE phone_number=%s",
        (phone,))
    row = await cur.fetchone()
    raw = row.get("ai") if isinstance(row, dict) else (row[0] if row else None)
    ai = 1 if int(raw or 0) else 0
    await cur.execute(
        "INSERT INTO new_client (phone_number, ai_state) VALUES (%s,%s) "
        "ON DUPLICATE KEY UPDATE ai_state=%s", (phone, ai, ai))


async def set_contact_ai_if_linked(cur, phone: str, recipient: str, value: int) -> bool:
    await cur.execute(
        "SELECT 1 FROM customers c WHERE BINARY c.phone_number=BINARY %s "
        "AND (BINARY c.recipient=BINARY %s OR EXISTS ("
        "SELECT 1 FROM customer_contacts cc "
        "WHERE BINARY cc.phone_number=BINARY c.phone_number "
        "AND BINARY cc.recipient=BINARY %s)) LIMIT 1",
        (phone, recipient, recipient))
    if not await cur.fetchone():
        return False
    await set_state_ai(cur, phone, recipient, value)
    return True


async def set_legacy_ai_single_owner(cur, phone: str, value: int):
    await cur.execute(
        "SELECT DISTINCT recipient FROM customer_contact_states "
        "WHERE BINARY phone_number=BINARY %s "
        "AND recipient IS NOT NULL AND recipient <> '' LIMIT 2",
        (phone,))
    rows = await cur.fetchall()
    owners = [str(r.get("recipient") if isinstance(r, dict) else r[0])
              for r in (rows or [])]
    if len(owners) > 1:
        return False, owners
    await cur.execute(
        "INSERT INTO new_client (phone_number, ai_state) VALUES (%s, %s) "
        "ON DUPLICATE KEY UPDATE ai_state = %s",
        (phone, value, value))
    if owners:
        await cur.execute(
            "UPDATE customer_contact_states SET ai_state=%s "
            "WHERE BINARY phone_number=BINARY %s AND BINARY recipient=BINARY %s",
            (value, phone, owners[0]))
    return True, owners


async def ensure_shared_contact_state(cur, phone: str, recipient: str) -> None:
    await cur.execute(
        "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
        "VALUES (%s,%s)", (phone, recipient))
    await cur.execute(
        "INSERT IGNORE INTO customer_contact_states "
        "(phone_number, recipient, ai_state, agent_mode, followup_state) "
        "VALUES (%s,%s,1,'turing',0)", (phone, recipient))
    await cur.execute(
        "SELECT MAX(ai_state) ai FROM customer_contact_states "
        "WHERE phone_number=%s", (phone,))
    row = await cur.fetchone() or {}
    ai = 1 if int(row.get("ai") or 0) else 0
    await cur.execute(
        "INSERT INTO new_client (phone_number, ai_state) VALUES (%s,%s) "
        "ON DUPLICATE KEY UPDATE ai_state=%s", (phone, ai, ai))


async def relink_main_contact(cur, phone: str, recipient: str) -> None:
    """交接后补回主负责人的关系行。

    `customer_contacts` 同时是「谁能看到这个客户」的依据（6001 客户列表对非管理员
    用 EXISTS customer_contacts 过滤）。交接会清空全部旧关系，这里只补新主负责人
    自己这一行，不恢复旧协同关系。
    """
    await cur.execute(
        "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
        "VALUES (%s,%s)", (phone, recipient))


async def clear_recipient_state_follow(cur, phone: str) -> None:
    """清掉该客户所有「按业务员」的状态覆盖（state_follow → NULL）。

    客户级状态（customers.state_follow）发生变更时（尤其掉公海=4），
    工作台列表读的是 `COALESCE(cs.state_follow, c.state_follow)`。
    若不清掉按人状态，客户已经进公海，原业务员的页签仍会显示它，
    点「掉落公海」也会看起来"没成功"。
    """
    await cur.execute(
        "UPDATE customer_contact_states SET state_follow=NULL "
        "WHERE phone_number=%s", (phone,))


async def reset_states_for_transfer(cur, phone: str, recipient: str) -> int:
    await cur.execute(
        "DELETE FROM customer_contact_states WHERE phone_number=%s", (phone,))
    deleted = cur.rowcount or 0
    await cur.execute(
        "INSERT INTO customer_contact_states "
        "(phone_number, recipient, ai_state, agent_mode, followup_state) "
        "VALUES (%s, %s, 0, 'turing', 0) "
        "ON DUPLICATE KEY UPDATE ai_state=0, agent_mode='turing', followup_state=0",
        (phone, recipient))
    return deleted


async def reset_new_client_ai(cur, phone: str) -> None:
    await cur.execute(
        "INSERT INTO new_client (phone_number, ai_state) VALUES (%s, 0) "
        "ON DUPLICATE KEY UPDATE ai_state=0", (phone,))


async def set_ai_state_simple(cur, phone: str, recipient: str, value: int) -> None:
    await cur.execute(
        "INSERT INTO customer_contact_states (phone_number, recipient, ai_state) "
        "VALUES (%s,%s,%s) ON DUPLICATE KEY UPDATE ai_state=%s",
        (phone, recipient, value, value))


async def set_agent_mode(cur, phone: str, recipient: str, mode: str, followup: int) -> None:
    await cur.execute(
        "INSERT INTO customer_contact_states "
        "(phone_number, recipient, agent_mode, followup_state) "
        "VALUES (%s,%s,%s,%s) "
        "ON DUPLICATE KEY UPDATE agent_mode=%s, followup_state=%s",
        (phone, recipient, mode, followup, mode, followup))


async def set_agent_mode_global(cur, phone: str, mode: str, followup: int) -> None:
    await cur.execute(
        "INSERT INTO new_client (phone_number, agent_mode, followup_state) "
        "VALUES (%s, %s, %s) "
        "ON DUPLICATE KEY UPDATE agent_mode = %s, followup_state = %s",
        (phone, mode, followup, mode, followup))
    await cur.execute(
        "UPDATE customer_contact_states "
        "SET agent_mode=%s, followup_state=%s WHERE phone_number=%s",
        (mode, followup, phone))


async def set_followup_global(cur, phone: str, value: int) -> None:
    await cur.execute(
        "INSERT INTO new_client (phone_number, followup_state) VALUES (%s, %s) "
        "ON DUPLICATE KEY UPDATE followup_state = %s", (phone, value, value))
    await cur.execute(
        "UPDATE customer_contact_states SET followup_state=%s WHERE phone_number=%s",
        (value, phone))


async def set_followup_state(cur, phone: str, recipient: str, value: int) -> None:
    await cur.execute(
        "INSERT INTO customer_contact_states "
        "(phone_number, recipient, followup_state) VALUES (%s,%s,%s) "
        "ON DUPLICATE KEY UPDATE followup_state=%s",
        (phone, recipient, value, value))


async def set_pinned_state(cur, phone: str, recipient: str, value: int) -> None:
    await cur.execute(
        "INSERT INTO customer_contact_states "
        "(phone_number, recipient, is_pinned) VALUES (%s,%s,%s) "
        "ON DUPLICATE KEY UPDATE is_pinned=%s",
        (phone, recipient, value, value))


async def set_state_follow(cur, phone: str, recipient: str, state: int) -> None:
    await cur.execute(
        "INSERT INTO customer_contact_states "
        "(phone_number, recipient, state_follow) VALUES (%s,%s,%s) "
        "ON DUPLICATE KEY UPDATE state_follow=%s",
        (phone, recipient, int(state), int(state)))


async def ensure_contact_and_sync(cur, phone: str, recipient: str) -> None:
    await cur.execute(
        "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
        "VALUES (%s,%s)", (phone, recipient))
    await cur.execute(
        "INSERT IGNORE INTO customer_contact_states "
        "(phone_number, recipient, ai_state, agent_mode, followup_state) "
        "VALUES (%s,%s,1,'turing',0)", (phone, recipient))
    await cur.execute(
        "SELECT MAX(ai_state) AS ai, MAX(followup_state) AS fu "
        "FROM customer_contact_states WHERE phone_number=%s", (phone,))
    row = await cur.fetchone() or {}
    ai = 1 if int(row.get("ai") or 0) else 0
    fu = 1 if int(row.get("fu") or 0) else 0
    await cur.execute(
        "INSERT INTO new_client (phone_number, ai_state, followup_state) "
        "VALUES (%s,%s,%s) "
        "ON DUPLICATE KEY UPDATE ai_state=%s, followup_state=%s",
        (phone, ai, fu, ai, fu))


async def disable_ai_state(cur, phone: str, recipient: str) -> None:
    await cur.execute(
        "INSERT INTO customer_contact_states "
        "(phone_number, recipient, ai_state, agent_mode, followup_state) "
        "VALUES (%s, %s, 0, 'turing', 0) "
        "ON DUPLICATE KEY UPDATE ai_state=0", (phone, recipient))


async def force_ai_state(cur, phone: str, recipient: str) -> None:
    await cur.execute(
        "INSERT INTO customer_contact_states "
        "(phone_number, recipient, ai_state) VALUES (%s, %s, 1) "
        "ON DUPLICATE KEY UPDATE ai_state=1", (phone, recipient))


async def sync_legacy_full(cur, phone: str) -> None:
    await cur.execute(
        "SELECT MAX(ai_state) AS ai, MAX(followup_state) AS fu "
        "FROM customer_contact_states WHERE phone_number=%s", (phone,))
    row = await cur.fetchone() or {}
    ai = 1 if int(row.get("ai") or 0) else 0
    fu = 1 if int(row.get("fu") or 0) else 0
    await cur.execute(
        "INSERT INTO new_client (phone_number, ai_state, followup_state) "
        "VALUES (%s,%s,%s) "
        "ON DUPLICATE KEY UPDATE ai_state=%s, followup_state=%s",
        (phone, ai, fu, ai, fu))


async def set_profile_confirmed(cur, phone: str, value: int) -> None:
    await cur.execute(
        "INSERT INTO new_client (phone_number, profile_confirmed) VALUES (%s,%s) "
        "ON DUPLICATE KEY UPDATE profile_confirmed=%s", (phone, value, value))


async def set_pinned_global(cur, phone: str, value: int) -> None:
    await cur.execute(
        "INSERT INTO new_client (phone_number, is_pinned) VALUES (%s,%s) "
        "ON DUPLICATE KEY UPDATE is_pinned=%s", (phone, value, value))


async def set_business_card(cur, phone: str) -> None:
    await cur.execute(
        "UPDATE new_client SET business_card=1 WHERE phone_number=%s", (phone,))


async def upsert_business_card(cur, phone: str, value: str) -> int:
    await cur.execute(
        "UPDATE new_client SET business_card = %s WHERE phone_number = %s",
        (value, phone))
    return cur.rowcount or 0


async def ensure_new_client(cur, phone: str) -> None:
    await cur.execute(
        "INSERT INTO new_client (phone_number) VALUES (%s)", (phone,))


async def upsert_business_card_required(cur, phone: str, value: str) -> int:
    res = await cur.execute(
        "INSERT INTO new_client (phone_number, business_card) "
        "VALUES (%s, %s) "
        "ON DUPLICATE KEY UPDATE business_card = VALUES(business_card)",
        (phone, value))
    return res if res is not None else (cur.rowcount or 0)


async def set_business_card_if_empty(cur, phone: str, value: str) -> None:
    await cur.execute(
        "UPDATE new_client SET business_card = %s "
        "WHERE phone_number = %s AND (business_card IS NULL OR business_card = '')",
        (value, phone))
