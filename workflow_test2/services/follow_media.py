"""Phase 25 · Follow System 媒体发送辅助（从 follow_system_service 抽出）。"""
import base64
from pathlib import Path

from wa_send import WHATSAPP_ACCOUNTS


def get_file_type_by_extension(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"]:
        return "image"
    if ext in [".mp4", ".3gp", ".mov", ".avi", ".mkv", ".flv"]:
        return "video"
    return "document"


class _SvcResponse:
    """兼容旧代码的 Provider 响应外观（status_code / text / json）。"""

    def __init__(self, res, client_id: str = ""):
        ok = res.status in ("sent", "queued", "duplicate")
        self.status_code = 200 if ok else (502 if res.status == "failed" else 0)
        self.text = res.provider_id or res.reason or res.status
        self.client_id = client_id or ""
        self._data = {"id": res.provider_id,
                      "sent": res.status in ("sent", "queued"),
                      "duplicate": res.status == "duplicate",
                      "message": res.reason,
                      # 发送方稳定身份：调用方要把它带回前端，
                      # 前端本地乐观气泡用同一个 id，才能和推送/回显合并
                      "client_id": self.client_id}
        if res.status == "queued":
            self._data["queued"] = True

    def json(self):
        return dict(self._data)


async def _send_media_via_service(*, to: str, recipient: str, instanceid: str,
                                  file_type: str, media_url: str,
                                  filename: str = "", caption: str = "",
                                  action_id: str = "") -> "_SvcResponse":
    from services.message_send_service import MessageSendRequest, MessageSendService
    key = {"image": "image", "video": "video", "document": "document"}[file_type]
    req = MessageSendRequest(
        phone=to, recipient=recipient, message_type=file_type,
        media={key: media_url, "filename": filename or "file"},
        content=caption or "", source="media_file_url", origin="follow_system",
        sender_type="human", action_id=(action_id or ""),
        instance=instanceid, dispatch="inline")
    if not req.action_id:
        import uuid as _uuid
        req.action_id = f"media_file:{to}:{filename}:{caption or ''}:{_uuid.uuid4().hex}"
    res = await MessageSendService().send(req, instance=instanceid)
    return _SvcResponse(res, client_id=req.action_id)


async def _insert_sent_file_row(to: str, media_url: str, filename: str,
                                msg_id: str = "", recipient: str = "") -> None:
    from services.media_record_service import MediaRecordService
    await MediaRecordService().insert_sent_file_row(
        to, media_url, filename, msg_id, recipient)


async def _save_sent_file_to_db(to: str, media_url: str, filename: str,
                                sender_name: str = "", msg_id: str = "") -> None:
    from services.media_record_service import MediaRecordService
    await MediaRecordService().save_sent_file_to_db(
        to, media_url, filename, sender_name, msg_id)


def _recipient_from_internal_token(raw: str) -> str:
    if not raw:
        return ""
    try:
        text = base64.b64decode(raw + "===").decode("utf-8", "ignore")
        user = text.split(":", 1)[0].strip()
        if user in WHATSAPP_ACCOUNTS:
            return user
    except Exception:
        pass
    return ""
