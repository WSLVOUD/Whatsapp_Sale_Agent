-- 20261113_takeover_rollback.sql
-- 回滚 20261113_takeover.sql。
-- 顺序要求：先回滚代码（旧代码不读这些列/表），再执行本脚本。
-- 数据丢失提醒：outbound_origin 用于来源判定，删除后无法追溯历史；
--   如需保留，先 CREATE TABLE _outbound_origin_backup AS SELECT * FROM outbound_origin;

SET @sql := (
  SELECT IF(COUNT(*) > 0,
    'ALTER TABLE customer_contact_states DROP COLUMN takeover_reason',
    'DO 0')
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'customer_contact_states'
    AND COLUMN_NAME = 'takeover_reason'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) > 0,
    'ALTER TABLE customer_contact_states DROP COLUMN takeover_at',
    'DO 0')
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'customer_contact_states'
    AND COLUMN_NAME = 'takeover_at'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) > 0,
    'ALTER TABLE customer_contact_states DROP COLUMN takeover_by',
    'DO 0')
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'customer_contact_states'
    AND COLUMN_NAME = 'takeover_by'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

DROP TABLE IF EXISTS outbound_origin;
