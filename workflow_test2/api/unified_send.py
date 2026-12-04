"""兼容门面：实现已迁移到 services/unified_send_service.py。"""
from services.unified_send_service import (  # noqa: F401
    send_via_unified, split_outgoing, _sender_type_for, _resolve_lid_phone,
    SYSTEM_SOURCES, HUMAN_SOURCES, SPLIT_MARK, SPLIT_GAP_SEC,
    SPLIT_MAX_PARTS,
)
