"""跟进计划兼容门面（Phase 6 · Batch 4）。

实现已迁移到 `services/followup_plan_service.py`，本模块保留兼容入口。
Phase 21 §7.3：去掉 `import *`，只导出服务层的公开函数。
"""
from services.followup_plan_service import (  # noqa: F401
    align_after_sent,
    bootstrap_missing,
    cancel_pending_steps,
    consume_first_step,
    decide_and_save,
    due_customers,
    due_steps,
    ensure_steps_table,
    ensure_table,
    fail_stale_steps,
    mark_matching_step_sent,
    mark_sent_by_content,
    mark_step_cancelled,
    mark_step_failed,
    mark_step_sent,
    normalize_steps,
    pause_pending_steps,
    pending_plan_hint,
    purge_stale_plan_steps,
    reconcile_sent_steps,
    resume_paused_steps,
    save_steps,
    take_due_step,
)
