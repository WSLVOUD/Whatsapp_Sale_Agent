"""Phase 28 · customers 表唯一写入入口（增量迁移中）。

接收调用方 cursor，不自行连接/提交。
"""
from __future__ import annotations

# Phase 28 · state_follow 客户级权威值（business approved）
STATE_DEAL = 3          # 成交
STATE_PUBLIC_SEA = 4    # 退回公海
STATE_NEW = 0           # 待跟进


def _state(value: int) -> int:
    return int(value)


async def upsert_customer_profile(cur, phone: str, profile_type: str = "",
                                  confidence: float = 0, stage: str = "",
                                  concern: str = "", risk: str = "",
                                  next_action: str = "", reason: str = "",
                                  msg_count=None) -> None:
    """customer_profile 唯一写入入口（Phase 31：从 service 迁入）。

    无 profile_type 时只更新 msg_count；否则整行 upsert。
    """
    if not profile_type:
        await cur.execute(
            "UPDATE customer_profile SET msg_count=%s, updated_at=NOW() "
            "WHERE BINARY phone_number=BINARY %s",
            (int(msg_count), phone))
        return
    await cur.execute(
        "INSERT INTO customer_profile "
        "(phone_number, profile_type, confidence, stage, concern, risk, "
        " next_action, reason, msg_count) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON DUPLICATE KEY UPDATE "
        "profile_type=VALUES(profile_type), confidence=VALUES(confidence), "
        "stage=VALUES(stage), concern=VALUES(concern), risk=VALUES(risk), "
        "next_action=VALUES(next_action), reason=VALUES(reason), "
        "msg_count=VALUES(msg_count), updated_at=NOW()",
        (phone, profile_type, float(confidence), stage[:32],
         concern[:128], risk[:128], next_action[:255],
         reason[:500], int(msg_count or 0)))


async def set_pushname_if_empty(cur, phone: str, pushname: str) -> None:
    await cur.execute(
        "UPDATE customers SET pushname = %s "
        "WHERE phone_number = %s AND (pushname IS NULL OR TRIM(pushname) = '')",
        (pushname, phone))


async def mark_returned(cur, phone: str, recipient: str, reason, when) -> None:
    await cur.execute(
        "UPDATE customers "
        "SET state_follow = %s, return_reason = %s, return_time = %s, "
        "return_counts = COALESCE(return_counts, 0) + 1 "
        "WHERE phone_number = %s AND recipient = %s",
        (STATE_PUBLIC_SEA, reason, when, phone, recipient))


async def transfer_owner(cur, phone: str, recipient: str, state: int) -> None:
    await cur.execute(
        "UPDATE customers SET recipient=%s, state_follow=%s "
        "WHERE phone_number=%s", (recipient, int(state), phone))


async def insert_customer(cur, phone: str, recipient: str, pushname) -> int:
    await cur.execute(
        "INSERT INTO customers (phone_number, recipient, pushname, time) "
        "VALUES (%s, %s, %s, CURRENT_TIMESTAMP)",
        (phone, recipient, pushname))
    return int(cur.lastrowid)


async def insert_sync_customer(cur, phone: str, name, email, company, recipient) -> None:
    await cur.execute(
        "INSERT INTO customers "
        "(phone_number, pushname, email, company, recipient, state_follow) "
        "VALUES (%s, %s, %s, %s, %s, 0)",
        (phone, name, email, company, recipient))


async def update_by_id(cur, customer_id: int, fields: dict) -> int:
    from repositories.sql_utils import build_update
    sql, values = build_update("customers", fields, "id = %s", [customer_id])
    res = await cur.execute(sql, values)
    return res if res is not None else (cur.rowcount or 0)


async def set_pushname_by_recipient(cur, phone: str, recipient: str,
                                    pushname: str) -> None:
    await cur.execute(
        "UPDATE customers SET pushname = %s "
        "WHERE phone_number = %s AND recipient = %s",
        (pushname, phone, recipient))


async def set_email_if_empty(cur, phone: str, email: str) -> None:
    await cur.execute(
        "UPDATE customers SET email=%s "
        "WHERE phone_number=%s AND (email IS NULL OR TRIM(email)='')",
        (email, phone))


async def set_pushname_chat(cur, phone: str, name: str) -> None:
    await cur.execute(
        "UPDATE customers SET pushname=%s, "
        "pushname_source = 'chat', remarks = NULL "
        "WHERE phone_number=%s", (name, phone))


async def set_company_if_empty(cur, phone: str, company: str) -> None:
    await cur.execute(
        "UPDATE customers SET company=%s "
        "WHERE phone_number=%s AND (company IS NULL OR TRIM(company)='')",
        (company, phone))


async def update_by_phone(cur, phone: str, fields: dict) -> int:
    if not fields:
        return 0
    from repositories.sql_utils import build_update
    sql, values = build_update("customers", fields, "phone_number = %s", [phone])
    res = await cur.execute(sql, values)
    return res if res is not None else (cur.rowcount or 0)


async def set_country(cur, phone: str, country) -> None:
    await cur.execute(
        "UPDATE customers SET country = %s WHERE phone_number=%s",
        (country, phone))


async def set_state_follow(cur, phone: str, state: int) -> None:
    await cur.execute(
        "UPDATE customers SET state_follow=%s WHERE phone_number=%s",
        (int(state), phone))


async def set_post_deal_stage(cur, phone: str, stage: int) -> None:
    await cur.execute(
        "UPDATE customers SET post_deal_stage=%s WHERE phone_number=%s",
        (int(stage), phone))


async def mark_thanks_sent(cur, phone: str) -> None:
    await cur.execute(
        "UPDATE customers SET thanks_sent_at = NOW() WHERE phone_number=%s",
        (phone,))


async def insert_whatsapp_customer(cur, phone: str, recipient: str,
                                   pushname, country) -> None:
    await cur.execute(
        "INSERT INTO customers "
        "(phone_number, recipient, pushname, country, state_follow, pushname_source) "
        "VALUES (%s, %s, %s, %s, 0, 'whatsapp')",
        (phone, recipient, pushname, country))


async def update_whatsapp_customer(cur, phone: str, recipient: str,
                                   pushname) -> None:
    await cur.execute(
        "UPDATE customers "
        "SET pushname = CASE "
        "        WHEN pushname IS NULL OR TRIM(pushname) = '' THEN COALESCE(%s, '') "
        "        ELSE pushname END, "
        "    pushname_source = CASE "
        "        WHEN pushname_source IS NULL "
        "             AND (pushname IS NULL OR TRIM(pushname) = '') "
        "             AND COALESCE(%s, '') <> '' THEN 'whatsapp' "
        "        ELSE pushname_source END, "
        "    recipient = %s "
        "WHERE phone_number = %s",
        (pushname, pushname, recipient, phone))


async def set_pushname_manual(cur, phone: str, pushname: str) -> None:
    await cur.execute(
        "UPDATE customers SET pushname = %s, pushname_source = 'manual', remarks = NULL "
        "WHERE phone_number=%s", (pushname, phone))


async def update_info_manual(cur, phone: str, email=None, company=None,
                             pushname=None, country=None) -> None:
    fields, params = [], []
    if email is not None:
        fields.append("email = %s")
        params.append(email)
    if company is not None:
        fields.append("company = %s")
        params.append(company)
    if pushname is not None:
        fields.append("pushname = %s")
        params.append(pushname)
        fields.append("pushname_source = 'manual'")
        fields.append("remarks = NULL")
    if country is not None:
        fields.append("country = %s")
        params.append(country)
    if fields:
        await cur.execute(
            "UPDATE customers SET " + ", ".join(fields) + " WHERE phone_number = %s",
            params + [phone])


async def insert_email_customer(cur, phone: str, pushname: str,
                                recipient: str, email: str) -> None:
    await cur.execute(
        "INSERT INTO customers "
        "(phone_number, pushname, recipient, state_follow, email, country) "
        "VALUES (%s, %s, %s, 0, %s, NULL)",
        (phone, pushname, recipient, email))


async def update_by_phone_and_recipient(cur, phone: str, recipient: str,
                                        fields: dict) -> int:
    if not fields:
        return 0
    from repositories.sql_utils import build_update
    sql, values = build_update("customers", fields,
                               "phone_number = %s AND recipient = %s",
                               [phone, recipient])
    res = await cur.execute(sql, values)
    return res if res is not None else (cur.rowcount or 0)


async def ensure_deal_customer(cur, phone: str, recipient: str,
                               product: str) -> None:
    await cur.execute(
        "UPDATE customers SET state_follow = 3, recipient = %s, "
        "product = %s, post_deal_stage = 0, thanks_sent_at = NULL "
        "WHERE phone_number = %s",
        (recipient, product[:14], phone))


async def insert_deal_customer(cur, phone: str, recipient: str,
                               product: str) -> None:
    await cur.execute(
        "INSERT INTO customers "
        "(phone_number, state_follow, recipient, product, post_deal_stage) "
        "VALUES (%s, 3, %s, %s, 0)",
        (phone, recipient, product[:14]))


async def insert_ifp_customer(cur, phone: str, recipient: str,
                              pushname) -> None:
    await cur.execute(
        "INSERT INTO customers (phone_number, recipient, pushname, state_follow) "
        "VALUES (%s, %s, %s, 0)",
        (phone, recipient, pushname or None))


async def coalesce_fields(cur, phone: str, values: dict) -> None:
    if not values:
        return
    from repositories.sql_utils import coalesce_set_clause
    clause, params = coalesce_set_clause(values)
    await cur.execute(
        "UPDATE customers SET " + clause + " WHERE phone_number=%s",
        tuple(params + [phone]))


async def insert_customer_full(cur, phone: str, recipient: str, pushname,
                               state: int, country) -> None:
    await cur.execute(
        "INSERT INTO customers (phone_number, recipient, pushname, "
        "state_follow, country) VALUES (%s, %s, %s, %s, %s)",
        (phone, recipient, pushname, int(state), country))


async def update_state_and_recipient(cur, phone: str, state: int,
                                     recipient: str) -> None:
    await cur.execute(
        "UPDATE customers SET state_follow=%s, recipient=%s "
        "WHERE phone_number=%s", (int(state), recipient, phone))
