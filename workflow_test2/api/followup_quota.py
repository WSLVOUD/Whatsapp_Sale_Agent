"""兼容门面：跟踪反馈额度实现已迁移到 `services/followup_quota_service.py`。

Phase 21 §7.3：去掉实现，只保留显式导出；旧 `from api import followup_quota`
调用方（`dbmysql/outbox_worker.py`、`api/followup_scheduler.py`）无需改动。
"""
from services.followup_quota_service import (  # noqa: F401
    COUNTED_STATUSES,
    ENABLED,
    MAX_PER_WINDOW,
    SOURCE,
    WINDOW_HOURS,
    earliest_expiry,
    ensure_table,
    mark_result,
    reserve,
    verify,
)
