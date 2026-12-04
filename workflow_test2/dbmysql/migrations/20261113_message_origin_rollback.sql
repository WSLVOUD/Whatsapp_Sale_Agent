-- 20261113_message_origin_rollback.sql
-- 回滚 20261113_message_origin.sql：删除新增的 origin 列。
-- 安全性：删除前确认已回滚代码（旧代码不读该列，先删列再回滚代码也安全）。
-- 注意：列内的来源数据会被丢弃。如需保留，先执行：
--   CREATE TABLE _origin_backup AS
--     SELECT 'archive' AS src, id, phone_number, recipient, role, origin
--     FROM chat_history_archive WHERE origin IS NOT NULL
--     UNION ALL
--     SELECT 'conversations', id, phone_number, recipient, role, origin
--     FROM conversations WHERE origin IS NOT NULL;

SET @sql := (
  SELECT IF(
    COUNT(*) > 0,
    'ALTER TABLE chat_history_archive DROP COLUMN origin',
    'DO 0'
  )
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'chat_history_archive'
    AND COLUMN_NAME = 'origin'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(
    COUNT(*) > 0,
    'ALTER TABLE conversations DROP COLUMN origin',
    'DO 0'
  )
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'conversations'
    AND COLUMN_NAME = 'origin'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;
