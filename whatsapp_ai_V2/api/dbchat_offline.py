"""Phase 25 · dbchat 离线消息路由（领取 + ACK）。"""
import json
import os
import uuid
from typing import Optional

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from common_func.message_utils import offline_batch_key as _offline_batch_key_impl
from common_func.redis_client import get_redis
from config.settings import load_settings

OFFLINE_MAX_LEASE_SECONDS = load_settings().misc.offline_lease_seconds

db_offline_router = APIRouter(
    prefix="/db",
    tags=["测试用聊天相关接口"],
    responses={404: {"description": "Not found"}},
)


def _offline_batch_key(recipient: str, batch_id: str) -> str:
    return _offline_batch_key_impl(recipient, batch_id)


@db_offline_router.get("/offline-messages")
async def get_offline_messages(recipient: str, consumer: str = "",
                               lease_seconds: int = 60):
    """领取指定业务员的离线消息；未 ACK 的消息租约到期后可再领取。"""
    try:
        r = await get_redis()
        offline_queue_key = f"offline_queue:{recipient}"
        raw_messages = await r.lrange(offline_queue_key, 0, -1)

        messages = []
        raw_texts = []
        for raw in raw_messages:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            try:
                messages.append(json.loads(text))
                raw_texts.append(text)
            except json.JSONDecodeError:
                continue

        lease = max(10, min(int(lease_seconds or 60), OFFLINE_MAX_LEASE_SECONDS))
        batch_id = ""
        if messages:
            batch_id = uuid.uuid4().hex
            await r.set(
                _offline_batch_key(recipient, batch_id),
                json.dumps({"ids": raw_texts, "consumer": consumer or ""}),
                ex=lease,
            )

        return {
            "status": "success",
            "recipient": recipient,
            "messages": messages,
            "total": len(messages),
            "batch_id": batch_id,
            "mode": "claim",
            "lease_seconds": lease,
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@db_offline_router.post("/offline-messages/ack")
async def ack_offline_messages(request: Request,
                               x_internal_token: Optional[str] = Header(None)):
    """客户端本地持久化成功后 ACK；服务端只删除已 ACK 的消息。"""
    from common_func.internal_token import check_crm_token
    check_crm_token(x_internal_token)
    try:
        data = await request.json()
    except Exception:
        return JSONResponse({"status": "error", "message": "invalid_json"},
                            status_code=400)
    recipient = str(data.get("recipient") or "")
    batch_id = str(data.get("batch_id") or "")
    msg_ids = [str(x) for x in (data.get("msg_ids") or []) if x]
    if not recipient:
        return JSONResponse({"status": "error", "message": "recipient required"},
                            status_code=400)
    try:
        r = await get_redis()
        queue = f"offline_queue:{recipient}"
        batch_key = _offline_batch_key(recipient, batch_id) if batch_id else ""

        raw_texts: list = []
        if batch_key:
            blob = await r.get(batch_key)
            if blob:
                try:
                    raw_texts = json.loads(blob).get("ids") or []
                except Exception:
                    raw_texts = []

        if not raw_texts and msg_ids:
            wanted = set(msg_ids)
            for raw in await r.lrange(queue, 0, -1):
                text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
                try:
                    obj = json.loads(text)
                except Exception:
                    continue
                if str(obj.get("msg_id") or obj.get("id") or "") in wanted:
                    raw_texts.append(text)

        removed = 0
        for text in raw_texts:
            removed += await r.lrem(queue, 1, text)
        if batch_key:
            await r.delete(batch_key)
        return {"status": "success", "acked": removed, "batch_id": batch_id}
    except Exception as e:
        return JSONResponse({"status": "error", "message": str(e)}, status_code=503)
