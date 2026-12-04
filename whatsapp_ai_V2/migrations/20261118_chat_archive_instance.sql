-- Phase 17.5：chat_history_archive 增加 instance 身份范围（forward）
-- 约束：生产不执行；只在隔离 MySQL 验证。历史数据不回填、不猜测归属。
-- 幂等：列/索引已存在则跳过。

SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS _p17_add_column;
DROP PROCEDURE IF EXISTS _p17_add_index;
DELIMITER $$
CREATE PROCEDURE _p17_add_column(
  IN p_table VARCHAR(64), IN p_column VARCHAR(64), IN p_ddl TEXT)
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_table
      AND COLUMN_NAME = p_column
  ) THEN
    SET @ddl = CONCAT('ALTER TABLE `', p_table, '` ADD COLUMN `', p_column, '` ', p_ddl);
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$
CREATE PROCEDURE _p17_add_index(
  IN p_table VARCHAR(64), IN p_index VARCHAR(64), IN p_ddl TEXT)
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_table
      AND INDEX_NAME = p_index
  ) THEN
    SET @ddl = CONCAT('ALTER TABLE `', p_table, '` ADD ', p_ddl);
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$
DELIMITER ;

CALL _p17_add_column('chat_history_archive', 'instance',
  "VARCHAR(32) NULL COMMENT 'WhatsApp 实例号；历史数据保留 NULL'");
CALL _p17_add_index('chat_history_archive', 'idx_archive_instance_msgid',
  "KEY idx_archive_instance_msgid (instance, msgid)");

DROP PROCEDURE IF EXISTS _p17_add_column;
DROP PROCEDURE IF EXISTS _p17_add_index;

SELECT '20261118_chat_archive_instance applied' AS result;
