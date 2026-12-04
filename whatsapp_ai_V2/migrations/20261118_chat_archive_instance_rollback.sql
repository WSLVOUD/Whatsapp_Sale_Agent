-- Phase 17.5 rollback：移除 archive.instance（仅在隔离环境验证）
-- 注意：DROP COLUMN 会丢失新版本写入的 instance 数据，生产回滚必须先备份。

SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS _p17_drop_index;
DELIMITER $$
CREATE PROCEDURE _p17_drop_index(IN p_table VARCHAR(64), IN p_index VARCHAR(64))
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_table
      AND INDEX_NAME = p_index
  ) THEN
    SET @ddl = CONCAT('ALTER TABLE `', p_table, '` DROP INDEX `', p_index, '`');
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$
DELIMITER ;

CALL _p17_drop_index('chat_history_archive', 'idx_archive_instance_msgid');

DROP PROCEDURE IF EXISTS _p17_drop_column;
DELIMITER $$
CREATE PROCEDURE _p17_drop_column(IN p_table VARCHAR(64), IN p_column VARCHAR(64))
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_table
      AND COLUMN_NAME = p_column
  ) THEN
    SET @ddl = CONCAT('ALTER TABLE `', p_table, '` DROP COLUMN `', p_column, '`');
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$
DELIMITER ;

CALL _p17_drop_column('chat_history_archive', 'instance');

DROP PROCEDURE IF EXISTS _p17_drop_index;
DROP PROCEDURE IF EXISTS _p17_drop_column;

SELECT '20261118_chat_archive_instance rolled back' AS result;
