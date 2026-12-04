"""Phase 28 · sales 表唯一写入 SQL 入口。

接收调用方 cursor，不自行连接/提交，保留原事务边界。
"""
from __future__ import annotations


async def update_pushname_pair(cur, phone: str, pushname: str, recipient) -> None:
    await cur.execute(
        "UPDATE sales SET time = time, pushname = %s "
        "WHERE phone_number = %s and recipient = %s",
        (pushname, phone, recipient))


async def insert_record(cur, phone: str, conversation_id: str, record_time,
                        recipient: str, pushname) -> None:
    await cur.execute(
        "INSERT INTO sales (phone_number, conversation_id, time, recipient, pushname) "
        "VALUES (%s, %s, %s, %s, %s)",
        (phone, conversation_id, record_time, recipient, pushname))


async def update_fields_by_conversation(cur, conversation_id: str, fields: dict) -> None:
    from repositories.sql_utils import set_clause
    clause, values = set_clause(fields)
    values.append(conversation_id)
    await cur.execute(
        "UPDATE sales SET time = time, " + clause + " WHERE conversation_id = %s",
        values)


async def set_state_follow_by_phone(cur, phone: str, state: int) -> int:
    await cur.execute(
        "UPDATE sales SET state_follow = %s WHERE phone_number = %s",
        (int(state), phone))
    return cur.rowcount or 0


async def update_fields_by_phone(cur, phone: str, fields: dict) -> int:
    from repositories.sql_utils import set_clause
    clause, values = set_clause(fields)
    values.append(phone)
    await cur.execute(
        "UPDATE sales SET time = time, " + clause + " WHERE phone_number = %s",
        values)
    return cur.rowcount or 0


async def update_pushname_by_phone(cur, phone: str, pushname: str,
                                   spaced: bool = False) -> None:
    sql = ("UPDATE sales SET pushname = %s WHERE phone_number = %s"
           if spaced else "UPDATE sales SET pushname=%s WHERE phone_number=%s")
    await cur.execute(sql, (pushname, phone))


async def delete_other_recipients(cur, phone: str, recipient: str) -> None:
    await cur.execute(
        "DELETE FROM sales WHERE phone_number=%s AND recipient<>%s",
        (phone, recipient))


async def read_transfer_info(cur, phone: str) -> dict:
    """交接前读取即将被删掉的 sales 里的客户资料/项目信息。

    优先取「客户当前负责人」那一行（`customers.recipient`），其次按 id 最新；
    每个字段取第一个非空值。返回 `{"user_info": str, "project_info": str}`。
    """
    await cur.execute(
        "SELECT s.user_info, s.project_info FROM sales s "
        "LEFT JOIN customers c ON c.phone_number = s.phone_number "
        "WHERE s.phone_number = %s "
        "ORDER BY (s.recipient = c.recipient) DESC, s.id DESC", (phone,))
    rows = list(await cur.fetchall() or [])
    user_info = project_info = ""
    for row in rows:
        if isinstance(row, dict):
            ui, pj = row.get("user_info"), row.get("project_info")
        else:
            ui, pj = (row[0], row[1]) if len(row) > 1 else ("", "")
        if not user_info and ui and str(ui).strip():
            user_info = str(ui)
        if not project_info and pj and str(pj).strip():
            project_info = str(pj)
        if user_info and project_info:
            break
    return {"user_info": user_info, "project_info": project_info}


async def fill_transfer_info_if_empty(cur, phone: str, recipient: str,
                                      user_info: str, project_info: str) -> None:
    """把交接带过来的资料补进新负责人的 sales 行（只补空，不覆盖）。"""
    sets, params = [], []
    if user_info:
        sets.append("user_info=COALESCE(NULLIF(TRIM(user_info), ''), %s)")
        params.append(user_info)
    if project_info:
        sets.append("project_info=COALESCE(NULLIF(TRIM(project_info), ''), %s)")
        params.append(project_info)
    if not sets:
        return
    params.extend([phone, recipient])
    await cur.execute(
        "UPDATE sales SET " + ", ".join(sets) +
        " WHERE phone_number=%s AND recipient=%s", tuple(params))


async def update_state_follow_by_recipient(cur, phone: str, recipient: str,
                                           state: int) -> None:
    await cur.execute(
        "UPDATE sales SET state_follow=%s, time=NOW() "
        "WHERE phone_number=%s AND recipient=%s",
        (int(state), phone, recipient))


async def insert_transfer_record(cur, phone: str, recipient: str, state: int) -> None:
    await cur.execute(
        "INSERT INTO sales (phone_number, conversation_id, time, "
        "recipient, state_follow) VALUES (%s, %s, NOW(), %s, %s)",
        (phone, f"{phone}+{recipient}", recipient, int(state)))


async def update_project_info_by_phone(cur, phone: str, project_info: str) -> None:
    await cur.execute(
        "UPDATE sales SET time = time, project_info = %s WHERE phone_number = %s",
        (project_info, phone))


async def update_state_follow_phone(cur, phone: str, state: int) -> None:
    await cur.execute(
        "UPDATE sales SET time=time, state_follow=%s WHERE phone_number=%s",
        (state, phone))


async def update_state_follow_recipient(cur, phone: str, recipient: str,
                                         state: int) -> None:
    await cur.execute(
        "UPDATE sales SET time=time, state_follow=%s, recipient=%s "
        "WHERE phone_number=%s AND recipient=%s",
        (state, recipient, phone, recipient))


async def insert_record_with_state(cur, phone: str, conversation_id: str,
                                   record_time, recipient: str, pushname: str,
                                   state: int) -> None:
    await cur.execute(
        "INSERT INTO sales (phone_number, conversation_id, time, "
        "recipient, pushname, state_follow) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (phone, conversation_id, record_time, recipient, pushname, state))
