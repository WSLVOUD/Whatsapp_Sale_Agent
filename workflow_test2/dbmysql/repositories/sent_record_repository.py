"""发送记录持久化 Repository（Phase 21 §9.2 A）。

职责：只负责把「已发送成功」的文本写入聊天记录相关表：

1. `chat_history_archive`：优先合并 webhook 先行到达的 echo（只更新 role），
   否则插入一行（msgid=NULL）；
2. `conversations`：同内容 `ai: text` 不存在时插入；
3. `customer_contacts`：补齐业务员-客户关联。

边界约定：

* 调用方负责打开/关闭连接、决定业务员显示名与时间；
* 本模块不 commit、不 rollback、不推送 WebSocket；
* SQL 顺序与拆分前完全一致（由服务层按顺序调用本函数）。
"""
from __future__ import annotations

import aiomysql


async def record_sent(conn, chat_id: str, recipient: str, text: str,
                      now, role_name: str, conv_id: str,
                      client_id: str = "", quoted_msgid: str = "") -> None:
    """在给定连接上写入一条已发送文本的聊天记录。

    client_id：发送方稳定身份（action_id / outbox oid）。
    有它前端才能把「即时推送」「UltraMsg 回显」「历史拉取」三条路径精确合并；
    没有它就只能靠内容+时间猜（会误合并，也会漏合并）。

    quoted_msgid：被引用消息的主键。引用条只有显示文本时，同一文件名/同一句话
    会跳到最近的同名消息；带上它之后点击引用条按 id 精确跳转。
    """
    async with conn.cursor(aiomysql.DictCursor) as cur:
        await cur.execute(
            "SELECT id FROM chat_history_archive "
            "WHERE phone_number=%s AND recipient=%s AND role<>'user' AND chat=%s "
            "AND message_time BETWEEN %s - INTERVAL 30 SECOND "
            "AND %s + INTERVAL 30 SECOND "
            "ORDER BY message_time DESC LIMIT 1",
            (chat_id, recipient, text, now, now))
        echo = await cur.fetchone()
        if echo:
            # The webhook echo arrived before this sender-side history write.
            # 顺手把 client_id / quoted_msgid 补上（回显行原本没有）
            await cur.execute(
                "UPDATE chat_history_archive "
                "SET role=%s, client_id=COALESCE(client_id, %s), "
                "    quoted_msgid=COALESCE(quoted_msgid, %s) WHERE id=%s",
                (role_name, client_id or None, quoted_msgid or None, echo["id"]))
        else:
            await cur.execute(
                "INSERT INTO chat_history_archive "
                "(msgid, client_id, conversation_id, phone_number, recipient, "
                " chat, role, message_time, quoted_msgid) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (None, client_id or None, conv_id, chat_id, recipient, text,
                 role_name, now, quoted_msgid or None))

        await cur.execute(
            "SELECT id FROM conversations "
            "WHERE phone_number=%s AND recipient=%s AND role='ai' AND chat=%s "
            "AND time BETWEEN %s - INTERVAL 30 SECOND "
            "AND %s + INTERVAL 30 SECOND LIMIT 1",
            (chat_id, recipient, f"ai: {text}", now, now))
        if not await cur.fetchone():
            await cur.execute(
                "INSERT INTO conversations (phone_number, chat, time, role, recipient) "
                "VALUES (%s,%s,%s,%s,%s)",
                (chat_id, f"ai: {text}", now, "ai", recipient))
        await cur.execute(
            "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
            "VALUES (%s, %s)",
            (chat_id, recipient),
        )
