"""Canonical inbox_messages -> legacy chat tables projection.

The legacy n8n path is still authoritative for AI, but it can claim a message
and then fail to write the legacy tables. This projector repairs that gap from
the durable inbox without creating a second copy when the old path succeeded.
"""
from __future__ import annotations

import aiomysql
import datetime as _dt
import json

from common_func.client_data import get_db_connection, _archive_instance_enabled

INSTANCE_MAP = {
    "163251": ("ethan.dai", "Ethan"),
    "165793": ("elian.zhu", "Elian"),
    "180338": ("johnny", "Johnny"),
    "186910": ("flori.fan", "Flori"),
    "195048": ("sam", "Sam"),
}

# Raw UltraMsg event types are included for messages where UltraMsg omitted
# data.id (the event_type is then chat/image/video, not message_received).
PROJECT_EVENTS = (
    "message_received", "message_create",
    "chat", "image", "video", "document", "audio", "ptt", "sticker",
    "album", "unknown",
)


def _norm_instance(instance: str) -> str:
    return str(instance or "").replace("instance", "").strip()


def _clip(value, length: int) -> str:
    return str(value or "")[:length]


async def project_event(event: dict) -> bool:
    """Return True when the event is projected or intentionally skipped."""
    if event.get("event_type") not in PROJECT_EVENTS:
        return True
    raw_instance = str(event.get("instance") or "")
    instance = _norm_instance(raw_instance)
    provider_msg_id = str(event.get("provider_msg_id") or "")
    if not provider_msg_id:
        return True
    synthetic = provider_msg_id.startswith("unknown:")

    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT chat_id, recipient, direction, message_type, content, "
                "media_url, provider_timestamp, provider_msg_id, raw_payload, created_at "
                "FROM inbox_messages "
                "WHERE instance IN (%s,%s) AND provider_msg_id=%s LIMIT 1",
                (raw_instance, instance, provider_msg_id),
            )
            msg = await cur.fetchone()
            if not msg:
                return False

            phone = _clip(msg.get("chat_id"), 35)
            mapped_recipient, display = INSTANCE_MAP.get(instance, ("", ""))
            recipient = _clip(msg.get("recipient") or mapped_recipient, 15)
            if not recipient:
                await cur.execute(
                    "SELECT recipient FROM customers WHERE phone_number=%s LIMIT 1",
                    (phone,),
                )
                recipient = _clip(((await cur.fetchone()) or {}).get("recipient"), 15)
            if not recipient:
                return False

            direction = str(msg.get("direction") or "unknown")
            content = str(msg.get("content") or "").strip()
            media_url = str(msg.get("media_url") or "").strip()
            chat = content or media_url
            if not chat:
                # Do not create "[empty message]" junk rows.
                return True

            sender_name = ""
            if phone.endswith("@g.us") and direction == "inbound":
                try:
                    raw = json.loads(msg.get("raw_payload") or "{}")
                    d = raw.get("data") if isinstance(raw.get("data"), dict) else raw
                    author = str((d or {}).get("author") or "").strip()
                    push = str((d or {}).get("pushname") or "").strip()
                    if author:
                        digits = author.split("@", 1)[0]
                        if digits and not push:
                            await cur.execute(
                                "SELECT pushname FROM customers WHERE phone_number=%s LIMIT 1",
                                (author if "@" in author else author + "@c.us",))
                            push = str(((await cur.fetchone()) or {}).get("pushname") or "").strip()
                        sender_name = f"{push or 'Member'} ({digits})"[:255]
                except Exception as _se:
                    print(f"[projection] sender_name 解析失败（忽略）: {_se}")
            role = "user" if direction == "inbound" else (display or recipient)
            conv_role = "user" if direction == "inbound" else "ai"
            ts = msg.get("provider_timestamp")
            if ts is not None:
                # inbox_messages stores naive UTC; archive uses local time.
                ts = ts + _dt.timedelta(hours=8)
            if ts is None:
                # created_at is local DB time; do not apply the UTC +8 shift.
                ts = msg.get("created_at")
            if ts is None:
                await cur.execute("SELECT NOW(3) AS n")
                ts = (await cur.fetchone())["n"]

            archive_msgid = None if synthetic else provider_msg_id
            archive_instance = (_clip(raw_instance, 32)
                                if raw_instance and _archive_instance_enabled() else None)
            # Match by id first, then by chat/content/time. The second check
            # covers both normal echo rows and synthetic-id events.
            _instance_guard = ""
            _instance_args: tuple = ()
            if archive_instance:
                _instance_guard = " AND (instance IS NULL OR instance=%s)"
                _instance_args = (archive_instance,)
            await cur.execute(
                """
                SELECT id FROM chat_history_archive
                WHERE ((%s IS NOT NULL AND msgid=%s)
                   OR (phone_number=%s AND recipient=%s AND chat=%s
                       AND message_time BETWEEN DATE_SUB(%s, INTERVAL 10 MINUTE)
                                           AND DATE_ADD(%s, INTERVAL 10 MINUTE)))
                """ + _instance_guard + " LIMIT 1",
                (archive_msgid, archive_msgid, phone, recipient, chat, ts, ts,
                 *_instance_args),
            )
            if await cur.fetchone():
                return True

            _cols = ["conversation_id", "phone_number", "recipient", "chat", "role",
                     "message_time", "msgid", "sender_name"]
            _vals = [_clip(f"{phone}+{recipient}", 100), phone, recipient, chat,
                     role, ts, archive_msgid, sender_name or None]
            if archive_instance:
                _cols.append("instance")
                _vals.append(archive_instance)
            await cur.execute(
                "INSERT INTO chat_history_archive (" + ", ".join(_cols) + ") "
                "VALUES (" + ", ".join(["%s"] * len(_vals)) + ")",
                tuple(_vals),
            )
            # Keep AI context table in sync only when the old path has no matching row.
            await cur.execute(
                "SELECT id FROM conversations WHERE phone_number=%s AND recipient=%s "
                "AND chat=%s AND time BETWEEN DATE_SUB(%s, INTERVAL 3 SECOND) "
                "AND DATE_ADD(%s, INTERVAL 3 SECOND) LIMIT 1",
                (phone, recipient, chat, ts, ts),
            )
            if not await cur.fetchone():
                await cur.execute(
                    "INSERT INTO conversations "
                    "(phone_number, chat, time, role, recipient, sender_name) "
                    "VALUES (%s,%s,%s,%s,%s,%s)",
                    (phone, chat, ts, conv_role, recipient, sender_name or None),
                )
            await conn.commit()
            print(f"[projection] {provider_msg_id} -> legacy {phone}/{recipient} {direction}")
            return True
