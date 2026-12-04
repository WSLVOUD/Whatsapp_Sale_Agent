"""统一消息发送服务（Phase 4 · Task 4.8–4.11 / 4.13 / 4.19）。

职责边界（严格按计划 §Task 4.9）：
- 负责：参数校验、发送权限、幂等键、Outbox 入队/直发、结果归类、可追踪 ID。
- 不负责：客户是否该进入 AI（AI Gate）、36 小时跟踪额度（followup_quota）、
  报价 hand_off、业务发送意图。

位置说明：本阶段把服务放在 **6003**（真正持有 UltraMsg 适配器与 Outbox
worker 的一侧）。6001 没有 WhatsApp 文本发送实现，若在 6001 另建一份会
产生第二套发送实现，违反"避免重复造轮子"。差异已在最终报告记录。
"""
from __future__ import annotations

import asyncio
import os
from config.settings import load_settings
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from services import message_idempotency_service as idem
from services import message_status_service as status
from services.send_permission_service import SendPermissionService

VALID_TYPES = ("text", "image", "video", "document")
TYPE_KEYS = {"image": "image", "video": "video", "document": "document"}

# 这些来源是「同一业务动作」，action_id 稳定；重试/重复触发时不能再次请求
# Provider。Outbox 里已有 accepted/unknown/进行中的记录 → 直接返回 duplicate。
# （文本不在这里：同一段文字在不同时间重发可能是合法业务行为）
_DEDUPE_MEDIA_SOURCES = frozenset({
    "case_card", "case_video", "myteam_case_video", "ifp_pdf", "brochure",
    "testimonial", "follow_media",
})
_DEDUPE_MEDIA_STATUSES = frozenset({
    "accepted", "delivered", "read", "unknown",
    "sending", "inline_sending",
})
_MEDIA_TYPES = frozenset({"image", "video", "document"})


@dataclass
class MessageSendRequest:
    phone: str = ""
    recipient: str = ""
    message_type: str = "text"
    content: str = ""
    media: dict = field(default_factory=dict)
    source: str = "backend"
    origin: str = "message_send_service"
    sender_type: str = "system"
    sender_id: str = ""
    customer_id: Optional[int] = None
    conversation_id: str = ""
    business_context: dict = field(default_factory=dict)
    idempotency_key: str = ""
    action_id: str = ""
    message_id: str = ""
    instance: str = ""
    part_index: int = 0
    dispatch: str = ""
    # Provider 发送地址（@lid 时是解析后的 @c.us）；存储仍用 phone（chat_id）
    provider_phone: str = ""

    def validate(self) -> str:
        self.phone = (self.phone or "").strip()
        self.recipient = (self.recipient or "").strip()
        self.message_type = (self.message_type or "text").strip().lower()
        if not self.phone:
            return "no_identity"
        if not self.recipient:
            return "no_recipient"
        if self.phone.lower().endswith("@lid"):
            # @lid 是隐私 ID：存储/会话身份保留 @lid，Provider 目标用数字 @c.us。
            # 以前直接把 self.phone 改成 @c.us，导致归档落到另一个会话，
            # UI 查 @lid 仍然看不到（库里有、界面没有）。
            _digits = "".join(ch for ch in self.phone.split("@", 1)[0] if ch.isdigit())
            if _digits:
                self.provider_phone = _digits + "@c.us"
            else:
                return "unresolved_lid"
        if self.message_type not in VALID_TYPES:
            return "unsupported_message_type"
        if self.message_type == "text":
            if not (self.content or "").strip():
                return "empty_content"
        else:
            key = TYPE_KEYS[self.message_type]
            if not (self.media or {}).get(key):
                return f"empty_{self.message_type}"
        return ""

    def payload(self, action_id: str) -> dict:
        base = {"source": self.source, "origin": self.origin,
                "sender_type": self.sender_type, "task_id": action_id,
                "part": int(self.part_index or 0) + 1,
                "business_context": self.business_context or {}}
        if self.message_type == "text":
            base["text"] = self.content
        elif self.message_type == "image":
            base["image"] = self.media.get("image")
            base["filename"] = self.media.get("filename") or ""
            base["caption"] = self.content or ""
        elif self.message_type == "video":
            base["video"] = self.media.get("video")
            base["filename"] = self.media.get("filename") or ""
            base["caption"] = self.content or ""
        elif self.message_type == "document":
            base["document"] = self.media.get("document")
            base["filename"] = self.media.get("filename") or "document.pdf"
            base["caption"] = self.content or ""
        return base


@dataclass
class SendResult:
    status: str
    reason: str = ""
    message_id: str = ""
    outbox_id: Optional[int] = None
    provider_id: str = ""
    idempotency_key: str = ""
    sender_type: str = ""
    mode: str = ""
    retryable: bool = False

    @property
    def ok(self) -> bool:
        return self.status in (status.LOGICAL_SENT, status.LOGICAL_QUEUED,
                               status.LOGICAL_DELIVERED, status.LOGICAL_READ)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["ok"] = self.ok
        return data


def _message_mode_dry_run() -> bool:
    try:
        from services.send_mode import is_dry_run
        return bool(is_dry_run())
    except Exception:
        return True


def _obs_code(**kwargs) -> str:
    try:
        from services.error_codes import classify
        return classify(kwargs.get("reason", ""))
    except Exception:
        return "UNKNOWN"


class _DefaultGateway:
    """默认走已有的 `api.outbox_send` 登记层（不复制 Outbox 逻辑）。

    调用时按模块属性解析，方便测试替换与后续灰度。
    """

    async def begin(self, req: MessageSendRequest, action_id: str,
                    payload: dict, dispatch: str) -> dict:
        from services import outbox_service as outbox_send
        return await outbox_send.begin(
            req.source, req.instance, req.recipient, req.phone,
            req.message_type, payload,
            business_action_id=(action_id or None),
            idempotency_key=(req.idempotency_key or None),
            part_index=req.part_index,
            dispatch=(dispatch or None))

    async def end(self, oid, outcome, provider_id="", error=""):
        from services import outbox_service as outbox_send
        await outbox_send.end(oid, outcome, provider_id, error)


async def _default_text_sender(req: MessageSendRequest) -> dict:
    from services.message_port import send_text_detailed
    return await asyncio.to_thread(
        send_text_detailed, req.recipient, (req.provider_phone or req.phone),
        req.content, "", req.action_id)


async def _default_media_sender(req: MessageSendRequest) -> tuple:
    from integrations import ultramsg_client as ug
    from wa_send import WHATSAPP_ACCOUNTS
    account = WHATSAPP_ACCOUNTS.get(req.recipient) or {}
    if not account:
        return "failed", "", "no_account"
    target = req.provider_phone or req.phone
    if req.message_type == "image":
        return await ug.send_image_async(account, target,
                                         req.media.get("image"),
                                         req.content or "",
                                         action_id=req.action_id)
    if req.message_type == "video":
        return await ug.send_video_async(account, target,
                                         req.media.get("video"),
                                         req.content or "",
                                         action_id=req.action_id)
    if req.message_type == "document":
        return await ug.send_document_async(
            account, target, req.media.get("document"),
            req.media.get("filename") or "document.pdf", req.content or "",
            action_id=req.action_id)
    return "failed", "", f"unsupported_media:{req.message_type}"


class MessageSendService:
    def __init__(self, permission: Optional[SendPermissionService] = None,
                 gateway: Any = None, text_sender=None, media_sender=None,
                 mode: str = ""):
        self.permission = permission or SendPermissionService()
        self.gateway = gateway or _DefaultGateway()
        self._text_sender = text_sender or _default_text_sender
        self._media_sender = media_sender or _default_media_sender
        self.mode = mode or load_settings().message.send_mode

    async def send(self, req: MessageSendRequest, *, bypass_permission: bool = False,
                   instance: str = "") -> SendResult:
        err = req.validate()
        if err:
            return SendResult(status.LOGICAL_REJECTED, reason=err,
                              sender_type=req.sender_type, mode=self.mode)

        if not req.message_id:
            req.message_id = idem.new_message_id()
        if instance and not req.instance:
            req.instance = instance
        if not req.instance:
            req.instance = _instance_for(req.recipient)

        if bypass_permission:
            # Phase 27：只允许 n8n 入口在已完成自身 Gate 后使用，其他来源一律拒绝。
            if req.source != "n8n_text":
                return SendResult(status.LOGICAL_REJECTED,
                                  reason="bypass_not_allowed",
                                  sender_type=req.sender_type, mode=self.mode)
            perm_ok, perm_reason = True, "bypass:n8n_gate_checked"
        else:
            perm = await self.permission.check(req)
            perm_ok, perm_reason = perm.allow, perm.reason
        if not perm_ok:
            print(f"[send-service] 拒绝 {req.phone}/{req.recipient}: {perm_reason}")
            return SendResult(status.LOGICAL_REJECTED, reason=perm_reason,
                              message_id=req.message_id,
                              sender_type=req.sender_type, mode=self.mode)

        # Phase 5 · Task 5.9：幂等键优先级
        # 1) 业务 action_id  2) 显式 idempotency_key  3) 由上下文派生
        if req.action_id:
            action_id = req.action_id
            key = req.idempotency_key or idem.outbound_key(
                action_id, req.instance, req.recipient, req.phone,
                req.message_type, req.part_index)
        elif req.idempotency_key:
            action_id = ""
            key = req.idempotency_key
        else:
            action_id = idem.new_action_id(
                req.source, req.instance, req.recipient, req.phone,
                req.message_type, req.part_index)
            key = idem.outbound_key(action_id, req.instance, req.recipient,
                                    req.phone, req.message_type, req.part_index)

        dispatch = (req.dispatch or self.mode or "inline").strip().lower()
        try:
            from services import observability as _obs
            _obs.event("send.start", message_type=req.message_type,
                       sender_type=req.sender_type,
                       phone=_obs.mask_phone(req.phone),
                       action_id=action_id, mode=dispatch)
        except Exception:
            pass
        payload = req.payload(action_id)
        try:
            prep = await self.gateway.begin(req, action_id, payload, dispatch)
        except Exception as e:
            print(f"[send-service] Outbox 登记失败: {type(e).__name__}: {e}")
            return SendResult(status.LOGICAL_FAILED, reason="outbox_error",
                              message_id=req.message_id, idempotency_key=key,
                              sender_type=req.sender_type, mode=dispatch,
                              retryable=True)

        oid = prep.get("oid")
        if (not prep.get("created", True)
                and req.message_type in _MEDIA_TYPES
                and req.source in _DEDUPE_MEDIA_SOURCES):
            _existing = str(prep.get("status") or "").strip().lower()
            if _existing in _DEDUPE_MEDIA_STATUSES:
                print(f"[send-service] 媒体动作已存在，抑制重复 {req.source} "
                      f"{req.phone} status={_existing} oid={oid}")
                return SendResult(status.LOGICAL_DUPLICATE,
                                  reason=f"duplicate_media:{_existing}",
                                  message_id=req.message_id, outbox_id=oid,
                                  idempotency_key=key,
                                  sender_type=req.sender_type, mode=dispatch)
        if not prep.get("proceed", True):
            reason = str(prep.get("reason") or "")
            if reason.startswith("duplicate"):
                return SendResult(status.LOGICAL_DUPLICATE, reason=reason,
                                  message_id=req.message_id, outbox_id=oid,
                                  idempotency_key=key,
                                  sender_type=req.sender_type, mode=dispatch)
            if reason == "queued_for_worker":
                return SendResult(status.LOGICAL_QUEUED, reason=reason,
                                  message_id=req.message_id, outbox_id=oid,
                                  idempotency_key=key,
                                  sender_type=req.sender_type, mode=dispatch)
            # 只有"没做成登记"的原因才继续直发；其它（被抑制等）一律不发送
            return SendResult(status.LOGICAL_FAILED, reason=f"outbox_blocked:{reason}",
                              message_id=req.message_id, outbox_id=oid,
                              idempotency_key=key,
                              sender_type=req.sender_type, mode=dispatch,
                              retryable=True)

        _mode_dry = _message_mode_dry_run()
        _dry_flag = load_settings().message.send_dry_run
        _dry = _mode_dry or bool(_dry_flag)
        _live = load_settings().message.mode == "LIVE"
        if _live and not _dry:
            try:
                from config.phase27_approval import authorize
                from config.phase27_guard import provider_content
                _approval_content = provider_content(
                    req.payload(action_id), req.message_type)
                _ok, _why = authorize(
                    req.phone, req.message_type, _approval_content, action_id)
            except Exception as _ae:
                _ok, _why = False, f"approval_error:{type(_ae).__name__}"
            if not _ok:
                return SendResult(status.LOGICAL_REJECTED,
                                  reason=f"approval:{_why}",
                                  message_id=req.message_id, outbox_id=oid,
                                  idempotency_key=key,
                                  sender_type=req.sender_type, mode=dispatch)
        if _dry:
            # 隔离联调：只走权限/幂等/Outbox，不请求 Provider
            outcome, provider_id, error = "accepted", f"dryrun:{req.message_id}", ""
            print(f"[send-service] DRY-RUN {req.message_type} -> {req.phone}/{req.recipient}")
        else:
            try:
                outcome, provider_id, error = await self._dispatch(req)
            except Exception as _de:  # noqa: BLE001
                print(f"[send-service] 发送异常 {req.message_type} -> "
                      f"{req.phone}/{req.recipient}: {type(_de).__name__}: {_de}")
                try:
                    await self.gateway.end(
                        oid, "failed", "", f"dispatch_exception:{type(_de).__name__}")
                except Exception as _ee:  # noqa: BLE001
                    print(f"[send-service] 异常状态回写失败: {type(_ee).__name__}: {_ee}")
                raise
        try:
            await self.gateway.end(oid, outcome, provider_id, error)
        except Exception as e:
            print(f"[send-service] 状态写回失败: {type(e).__name__}: {e}")
            # Provider 可能已接受；本地状态未知，不能返回成功
            if outcome == "accepted":
                outcome = "unknown"
                error = f"state_writeback:{type(e).__name__}"
        logical = status.from_provider_outcome(outcome, provider_id)
        if (logical == status.LOGICAL_SENT and req.message_type in _MEDIA_TYPES
                and not _dry):
            # 出站媒体统一在发送服务落库：调用方不必各自记得写
            # chat_history_archive / conversations。带 filename 落库后，
            # UltraMsg 的 S3 回显会被 webhook 识别为同一条媒体而跳过，
            # 前端也不会再出现「原图 + 无后缀回显」两条。
            await self._record_sent_media(req, provider_id)
        try:
            from services import observability as _obs
            _obs.event("send.result", status=logical, code=_obs_code(reason=error or ""),
                       sender_type=req.sender_type,
                       phone=_obs.mask_phone(req.phone),
                       action_id=action_id, outbox_id=oid, mode=dispatch,
                       provider_id=provider_id or "")
        except Exception:
            pass
        return SendResult(logical, reason=(error or "")[:200],
                          message_id=req.message_id, outbox_id=oid,
                          provider_id=provider_id or "", idempotency_key=key,
                          sender_type=req.sender_type, mode=dispatch,
                          retryable=(outcome == "retryable"))

    async def _record_sent_media(self, req: MessageSendRequest, provider_id: str = "") -> None:
        """发送成功后写入出站媒体记录（含 filename）。

        失败只记录日志，不改变发送结果：Provider 已经接受消息，DB 写入失败
        不应把发送降级为失败。媒体写入本身按 URL 幂等，重复调用安全。
        """
        key = TYPE_KEYS.get(req.message_type)
        if not key:
            return
        media_url = str((req.media or {}).get(key) or "").split("?")[0]
        if not media_url:
            return
        name = str((req.media or {}).get("filename") or "").strip()
        if not name:
            name = media_url.rsplit("/", 1)[-1]
        try:
            from agents_tools.media_record import _record_outbound_media
            await _record_outbound_media(
                req.phone, media_url, name[:255], req.recipient,
                client_id=(req.action_id or "")[:64])
        except Exception as e:  # noqa: BLE001
            print(f"[send-service] 媒体落库失败（不影响发送） "
                  f"{req.phone}/{req.recipient}: {type(e).__name__}: {e}")

    async def _dispatch(self, req: MessageSendRequest):
        try:
            if req.message_type == "text":
                r = await self._text_sender(req) or {}
                return (r.get("outcome") or "unknown",
                        r.get("provider_id") or "", r.get("error") or "")
            return await self._media_sender(req)
        except Exception as e:
            # 请求可能已经到达 Provider：一律 unknown，不能当失败重发
            print(f"[send-service] 发送异常 {type(e).__name__}: {e}")
            return "unknown", "", f"{type(e).__name__}: {e}"


def _instance_for(recipient: str) -> str:
    try:
        from wa_send import WHATSAPP_ACCOUNTS
        acc = WHATSAPP_ACCOUNTS.get(recipient) or {}
        return acc.get("instance_id", "") if isinstance(acc, dict) else ""
    except Exception:
        return ""
