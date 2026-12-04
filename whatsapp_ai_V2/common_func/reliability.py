"""Message reliability helpers: normalize provider webhooks and build stable keys."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Optional


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _unwrap(payload: dict) -> dict:
    if isinstance(payload.get("body"), dict):
        return payload["body"]
    return payload


def _to_dt(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            ts = int(value)
            if ts > 10_000_000_000:
                ts //= 1000
            return datetime.fromtimestamp(ts, timezone.utc).replace(tzinfo=None)
    except Exception:
        pass
    try:
        text = str(value).replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        if dt.tzinfo:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except Exception:
        return None


def normalize_event(payload: dict) -> dict:
    body = _unwrap(payload or {})
    # Flat n8n payloads put type/content/media at body level; nested UltraMsg
    # webhooks put them under data. Falling back to body prevents empty canonical
    # records (which projection cannot display).
    data = body.get("data") if isinstance(body.get("data"), dict) else body
    event_type = str(body.get("event_type") or body.get("type") or data.get("event_type") or "message")
    instance = str(body.get("instance") or body.get("instanceId") or payload.get("instance") or "unknown")
    msgid = str(data.get("id") or data.get("msgid") or body.get("id") or body.get("msgid") or "")
    from_me = bool(data.get("fromMe")) or event_type == "message_create"
    direction = "outbound" if from_me else (
        "unknown" if event_type in ("message_ack", "message_reaction") else "inbound")
    chat_id = str(
        body.get("ChatID")
        or data.get("chatId")
        or (data.get("to") if from_me else data.get("from"))
        or data.get("from")
        or data.get("to")
        or ""
    )
    if not chat_id:
        chat_id = str(body.get("ChatID") or "")
    content = data.get("body") or data.get("text") or data.get("caption") or data.get("content") or ""
    media_url = data.get("media") or data.get("url") or ""
    recipient = str(body.get("recipient") or data.get("recipient") or "")
    event_discriminator = data.get("status") or data.get("ack") or ""
    key_src = "|".join([instance, event_type, msgid, str(event_discriminator), str(data.get("timestamp") or data.get("time") or body.get("timestamp") or body.get("time") or "")])
    event_key = _sha(key_src)
    provider_msg_id = msgid or f"unknown:{event_key[:32]}"
    return {
        "event_key": event_key,
        "event_type": event_type,
        "instance": instance,
        "provider_msg_id": provider_msg_id,
        "chat_id": chat_id,
        "recipient": recipient,
        "direction": direction,
        "message_type": str(data.get("type") or "unknown"),
        "content": str(content),
        "media_url": str(media_url),
        "provider_timestamp": _to_dt(data.get("timestamp") or data.get("time") or body.get("timestamp") or body.get("time")),
        "correlation_id": str(body.get("correlation_id") or payload.get("correlation_id") or event_key[:16]),
        "raw": body,
    }


def canonical_payload(norm: dict) -> str:
    return json.dumps(norm.get("raw") or {}, ensure_ascii=False)[:200000]
