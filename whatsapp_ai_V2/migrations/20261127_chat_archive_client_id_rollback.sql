-- 回滚：移除发送方稳定身份列
ALTER TABLE chat_history_archive
  DROP INDEX idx_archive_client_id,
  DROP COLUMN client_id;
