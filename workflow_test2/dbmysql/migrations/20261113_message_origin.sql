-- 20261113_message_origin.sql
-- 目的：为消息增加「来源」字段（实施计划 §5.1 四分类）。
-- 原则：纯新增列、可重复执行、不改任何既有列与索引。
-- 影响：旧代码不读该列 → 回滚窗口内可安全共存。
--
-- 取值约定（见 whatsapp_ai_V2/common_func/message_origin.py）：
--   customer / human / ai / system / outbound_unresolved / unresolved
-- 历史数据保持 NULL，不猜测、不回填。

-- 1) chat_history_archive.origin
SET @sql := (
  SELECT IF(
    COUNT(*) = 0,
    'ALTER TABLE chat_history_archive ADD COLUMN origin VARCHAR(16) NULL COMMENT ''消息来源：customer/human/ai/system/outbound_unresolved/unresolved''',
    'DO 0'
  )
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'chat_history_archive'
    AND COLUMN_NAME = 'origin'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 2) conversations.origin
SET @sql := (
  SELECT IF(
    COUNT(*) = 0,
    'ALTER TABLE conversations ADD COLUMN origin VARCHAR(16) NULL COMMENT ''消息来源：customer/human/ai/system/outbound_unresolved/unresolved''',
    'DO 0'
  )
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'conversations'
    AND COLUMN_NAME = 'origin'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 3) 兜底放宽长度：`outbound_unresolved` 有 19 个字符，VARCHAR(16) 会报 1406。
--    MODIFY 本身可重复执行；旧库执行到这里即可修正历史建表。
ALTER TABLE chat_history_archive
  MODIFY COLUMN origin VARCHAR(32) NULL
  COMMENT '消息来源：customer/human/ai/system/outbound_unresolved/unresolved';

ALTER TABLE conversations
  MODIFY COLUMN origin VARCHAR(32) NULL
  COMMENT '消息来源：customer/human/ai/system/outbound_unresolved/unresolved';

-- 4) 只读校验（执行后人工确认）
-- SELECT 'chat_history_archive' AS t, COUNT(*) AS c FROM chat_history_archive WHERE origin IS NOT NULL
-- UNION ALL SELECT 'conversations', COUNT(*) FROM conversations WHERE origin IS NOT NULL;
