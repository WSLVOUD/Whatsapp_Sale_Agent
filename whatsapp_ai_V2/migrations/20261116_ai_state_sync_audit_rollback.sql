-- Phase 3 · Task 3.17：AI 状态同步审计表（rollback）
-- 仅删除本阶段新增的审计表；不影响任何业务表与历史数据。

DROP TABLE IF EXISTS ai_state_sync_audit;
