"""兼容门面：实现已迁移到 services/ifp_video_service.py。"""
from services.ifp_video_service import (  # noqa: F401
    send_ifp_video, is_ifp, ensure_table, already_sent, mark_sent,
    greeting_age_minutes, is_new_customer, _send_video, _send_text,
    _record, upload_media_to_ultramsg, IFP_VIDEO_TEXT, IFP_VIDEO_URL,
    IFP_RECIPIENTS, IFP_DEFAULT_RECIPIENT,
)
