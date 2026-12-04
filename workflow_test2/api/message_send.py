"""统一消息发送 API（Phase 4 · Task 4.11）。

`POST /message/send` 只负责转发到 `services.message_send_service`；
不承载业务规则（AI 准入、36h 额度、hand_off 仍在各自业务模块）。
"""
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api.internal_auth import require_internal_token
from services.message_send_service import (
    MessageSendRequest, MessageSendService,
)

message_router = APIRouter(prefix="/message", tags=["统一消息发送"])


class SendBody(BaseModel):
    phone: str = ""
    recipient: str = ""
    message_type: str = "text"
    content: str = ""
    media: dict = {}
    source: str = "backend"
    origin: str = "message_send_api"
    sender_type: str = "system"
    sender_id: str = ""
    customer_id: Optional[int] = None
    conversation_id: str = ""
    business_context: dict = {}
    idempotency_key: str = ""
    action_id: str = ""
    message_id: str = ""
    instance: str = ""
    part_index: int = 0
    dispatch: str = ""


@message_router.get("/health")
async def health():
    return {"ok": True, "service": "message-send", "phase": "4"}


@message_router.post("/send", dependencies=[Depends(require_internal_token)])
async def send(body: SendBody):
    from application.send_message import SendMessageUseCase
    req = MessageSendRequest(**body.model_dump())
    result = await SendMessageUseCase(MessageSendService()).execute(req)
    return result.to_dict()


@message_router.get("/status/{outbox_id}")
async def status(outbox_id: int):
    """只读查询 Outbox 记录状态（不发送）。"""
    from dbmysql import outbox
    row = await outbox.get(outbox_id)
    if not row:
        return {"ok": False, "reason": "not_found"}
    return {"ok": True, **{k: str(v) if k in ("provider_msg_id",)
                           else v for k, v in row.items()}}


@message_router.get("/counts")
async def counts():
    """只读：各 Outbox 状态数量（监控用）。"""
    from dbmysql import outbox
    return {"ok": True, "counts": await outbox.count_by_status()}
