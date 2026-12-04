-- Rollback for 20261112_message_reliability.sql
--
-- ⚠️ 危险：本脚本会 DROP 掉 inbox/outbox/ai_runs/conversation_locks，
-- 也就是删除全部可靠性事件与发送记录。生产环境不要执行。
-- 线上回滚请使用：20261113_message_reliability_phase2_rollback.sql
-- （只回退新增列/索引，保留数据）。
--
-- 本文件仅用于「全新测试库」的清理。
-- Only run after Phase 1 shadow data is no longer needed.

DROP TABLE IF EXISTS conversation_locks;
DROP TABLE IF EXISTS ai_runs;
DROP TABLE IF EXISTS outbox_messages;
DROP TABLE IF EXISTS inbox_events;
DROP TABLE IF EXISTS inbox_messages;
