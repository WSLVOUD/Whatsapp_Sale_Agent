"""Phase 25 · 消息主入库（从 client_data 抽出）。"""
import aiomysql
from datetime import datetime, timedelta, timezone

from common_func.media_naming import filename_from_chat

BUSINESS_TIMEZONE = timezone(timedelta(hours=8))


async def save_to_mysql_async(message_data):
    """插入聊天记录到 chat_history_archive；返回 True/duplicate/False。"""
    from common_func import client_data as _cd

    canonical_recipient = _cd.canonical_recipient
    _archive_instance_enabled = _cd._archive_instance_enabled
    get_db_connection = _cd.get_db_connection
    resolve_quoted_text = _cd.resolve_quoted_text
    _mirror_to_conversations = _cd._mirror_to_conversations
    _auto_capture_contact = _cd._auto_capture_contact
    _kick_profile_analyze = _cd._kick_profile_analyze
    advance_round_if_website_lead = _cd.advance_round_if_website_lead

    try:
        message_data["recipient"] = canonical_recipient(
            message_data.get("recipient") or ""
        ) or None
        if message_data["recipient"]:
            message_data["conversation_id"] = (
                f"{message_data['phone_number']}+{message_data['recipient']}"
            )
        msg_id = message_data["msg_id"]

        message_time = message_data.get("time")
        if isinstance(message_time, str):
            try:
                message_time = datetime.fromisoformat(message_time)
            except ValueError:
                message_time = None
        if message_time and message_time.tzinfo:
            message_time = message_time.astimezone(
                BUSINESS_TIMEZONE).replace(tzinfo=None)

        msgid_value = msg_id if msg_id.startswith(("true", "false")) else None
        instance_value = str(message_data.get("instance") or "").strip()[:32]
        archive_instance = bool(instance_value) and _archive_instance_enabled()

        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                if message_data.get("recipient"):
                    await cursor.execute(
                        "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
                        "VALUES (%s, %s)",
                        (message_data["phone_number"], message_data["recipient"]),
                    )

                if msgid_value:
                    where = ["msgid = %s"]
                    args = [msgid_value]
                    if archive_instance:
                        where.append("instance = %s")
                        args.append(instance_value)
                    if message_data.get("conversation_id"):
                        where.append("conversation_id = %s")
                        args.append(message_data["conversation_id"])
                    await cursor.execute(
                        "SELECT 1 FROM chat_history_archive WHERE "
                        + " AND ".join(where) + " LIMIT 1",
                        tuple(args))
                    if await cursor.fetchone():
                        return "duplicate"

                _exts = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic",
                         ".mp4", ".mov", ".webm", ".pdf", ".ogg", ".mp3", ".m4a")
                _chat0 = str(message_data.get("chat") or "").split("\n")[0].strip()
                _low0 = _chat0.lower()
                _has_ext = any(_low0.endswith(e) for e in _exts)
                _fname0 = str(message_data.get("filename") or "").strip()
                _is_echo = ("ultramsgmedia" in _low0) and not _has_ext and not _fname0
                # 只有「我方发出的媒体」才可能是 UltraMsg 的回显。
                # 客户发来的图片/语音同样是 ultramsgmedia 无后缀无 filename；
                # 不加 role 判断会把客户媒体当成回显吞掉（永不入库）。
                _is_outbound = str(message_data.get("role") or "").lower() != "user"
                if message_time:
                    if _is_echo and _is_outbound:
                        # 我们发送媒体时会先写一条带 filename 的出站记录。
                        # UltraMsg 随后回显一条无后缀 S3 链接，属于同一条消息，
                        # 不能再落一行（否则 CRM 会同时出现原图 + 回显/重复）。
                        # 统一发送服务保证所有出站媒体都有 filename；这里仍保
                        # 留 30 秒窗口和出站方向判断，避免误吞客户自己发的媒体。
                        # 同一客户 30 秒内连发两个文件时，这里必须挑「离这条回显
                        # 最近、且仍未确认（msgid 为空）」的那一条：
                        #   · 不加 msgid IS NULL，会把已经确认过的前一个文件再选中，
                        #     UPDATE 变成空操作，第二个文件永远拿不到真实 msgid；
                        #   · 不按时间取最近，会固定选中最早那一条（同样的后果）。
                        await cursor.execute(
                            "SELECT id FROM chat_history_archive WHERE phone_number=%s "
                            "AND recipient=%s AND role<>'user' "
                            "AND (filename IS NOT NULL AND filename<>'') "
                            "AND msgid IS NULL "
                            "AND message_time BETWEEN %s - INTERVAL 30 SECOND "
                            "AND %s + INTERVAL 30 SECOND "
                            "ORDER BY ABS(TIMESTAMPDIFF(SECOND, message_time, %s)) ASC, "
                            "id DESC LIMIT 1",
                            (message_data["phone_number"], message_data["recipient"],
                             message_time, message_time, message_time))
                        _echo_row = await cursor.fetchone()
                        if _echo_row:
                            # 发送方记录先落库（msgid 为空）。回显带来的是
                            # WhatsApp 真实消息 ID，补上它，后续引用/回复才能
                            # 找到这条媒体，而不是只丢掉回显。
                            if msgid_value:
                                await cursor.execute(
                                    "UPDATE chat_history_archive SET msgid=%s "
                                    "WHERE id=%s AND msgid IS NULL",
                                    (msgid_value, _echo_row["id"]))
                                await connection.commit()
                            print(f"[去重] {message_data['phone_number']} 回显媒体已存在，跳过")
                            return "duplicate"
                    elif _is_outbound and (_has_ext or _fname0):
                        await cursor.execute(
                            "DELETE FROM chat_history_archive WHERE phone_number=%s "
                            "AND recipient=%s AND role<>'user' "
                            "AND msgid IS NULL "
                            "AND chat LIKE '%%ultramsgmedia%%' "
                            "AND (filename IS NULL OR filename='') "
                            "AND message_time BETWEEN %s - INTERVAL 30 SECOND "
                            "AND %s + INTERVAL 30 SECOND",
                            (message_data["phone_number"], message_data["recipient"],
                             message_time, message_time))
                        if cursor.rowcount:
                            print(f"[去重] 清理回显 {cursor.rowcount} 条")

                # Phase 35：入库前把「正文第二行的文件名」补进 filename 字段。
                # UltraMsg 回调大多不带文件名，但名字其实就在消息正文里；
                # 在这里归一化一次，后面「合并回显」和「插入」都用同一个值，
                # 数据库从此是自洽的（前端读取侧也做了同样的兜底）。
                _row_filename = (str(message_data.get("filename") or "").strip()
                                 or filename_from_chat(message_data.get("chat")))

                _qt = str(message_data.get("quoted_text") or "").strip()
                if _qt.startswith(("true_", "false_")):
                    _resolved = await resolve_quoted_text(
                        cursor, _qt,
                        message_data.get("phone_number") or "",
                        message_data.get("recipient") or "",
                        message_time)
                    message_data["quoted_text"] = _resolved or ""
                    if _resolved:
                        print(f"[引用] 还原: {_resolved[:60]}")

                duplicate_outgoing_id = None
                if msgid_value and message_data.get("role") != "user" and message_time:
                    await cursor.execute(
                        "SELECT id, client_id FROM chat_history_archive "
                        "WHERE phone_number=%s AND recipient=%s AND role<>'user' "
                        "AND chat=%s AND msgid IS NULL "
                        "AND message_time BETWEEN %s - INTERVAL 30 SECOND "
                        "AND %s + INTERVAL 30 SECOND "
                        "ORDER BY message_time DESC LIMIT 1",
                        (message_data["phone_number"], message_data["recipient"],
                         message_data["chat"], message_time, message_time))
                    duplicate = await cursor.fetchone()
                    if duplicate:
                        duplicate_outgoing_id = duplicate["id"]
                        # 回显要带上发送方那一行已有的 client_id，
                        # 前端才能把「即时推送」和「回显」认出是同一条。
                        if duplicate.get("client_id"):
                            message_data["client_id"] = duplicate["client_id"]
                        _sets = [
                            "msgid=%s",
                            "sender_name=COALESCE(%s,sender_name)",
                            "filename=COALESCE(%s,filename)",
                            "quoted_sender=COALESCE(%s,quoted_sender)",
                            "quoted_text=COALESCE(%s,quoted_text)",
                        ]
                        _args = [msgid_value, message_data.get("sender_name") or None,
                                 _row_filename or None,
                                 message_data.get("quoted_sender") or None,
                                 message_data.get("quoted_text") or None]
                        if archive_instance:
                            _sets.append("instance=COALESCE(instance,%s)")
                            _args.append(instance_value)
                        _args.append(duplicate_outgoing_id)
                        await cursor.execute(
                            "UPDATE chat_history_archive SET " + ", ".join(_sets) +
                            " WHERE id=%s AND msgid IS NULL", tuple(_args))

                if not duplicate_outgoing_id:
                    _cols = ["msgid", "conversation_id", "phone_number", "recipient",
                             "chat", "role", "message_time", "sender_name",
                             "filename", "quoted_sender", "quoted_text", "origin"]
                    _vals = [
                        msgid_value,
                        message_data["conversation_id"],
                        message_data["phone_number"],
                        message_data["recipient"],
                        message_data["chat"],
                        message_data["role"],
                        message_data["time"],
                        message_data.get("sender_name") or None,
                        _row_filename or None,
                        message_data.get("quoted_sender") or None,
                        message_data.get("quoted_text") or None,
                        message_data.get("origin") or None,
                    ]
                    if archive_instance:
                        _cols.insert(1, "instance")
                        _vals.insert(1, instance_value)
                    insert_sql = (
                        "INSERT INTO chat_history_archive (" + ", ".join(_cols) + ") "
                        "VALUES (" + ", ".join(["%s"] * len(_vals)) + ")")
                    try:
                        await cursor.execute(insert_sql, tuple(_vals))
                    except Exception as _ie:
                        if getattr(_ie, "args", [None])[0] == 1062:
                            print(f"[去重] archive 唯一键冲突，按重复消息处理: "
                                  f"{message_data['phone_number']}")
                            return "duplicate"
                        raise
                if not duplicate_outgoing_id:
                    await _mirror_to_conversations(cursor, message_data)
                await _auto_capture_contact(cursor, message_data)
                if (message_data.get("role") or "") == "user":
                    _kick_profile_analyze(message_data.get("phone_number") or "")
                await advance_round_if_website_lead(cursor, message_data)
                await connection.commit()
                return True
    except Exception as e:
        print(f"插入记录失败: {e}")
        return False
