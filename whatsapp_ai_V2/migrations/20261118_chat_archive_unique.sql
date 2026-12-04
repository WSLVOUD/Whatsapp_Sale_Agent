-- Phase 17.6：chat_history_archive 并发唯一性（forward，仅在隔离 MySQL 验证）
--
-- 身份范围：(instance, conversation_id, msgid)。
-- 安全规则：
--   * msgid 为空 → msg_identity 为 NULL（MySQL 唯一索引允许多个 NULL）
--   * instance 为空/NULL（历史数据或旧 n8n 未传）→ msg_identity 为 NULL，
--     不对无法确定实例范围的数据强制唯一，避免误合并合法消息；
--   * 新数据必须同时带 instance + msgid 才受唯一约束保护。
-- 幂等：列/索引存在则跳过；存在重复数据时 SIGNAL 中止，不自动删除任何记录。

SET NAMES utf8mb4;

-- 先决条件：instance 列必须已由 20261118_chat_archive_instance.sql 添加
SET @has_instance = (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'chat_history_archive'
    AND COLUMN_NAME = 'instance'
);
DROP PROCEDURE IF EXISTS _p17_require_instance;
DELIMITER $$
CREATE PROCEDURE _p17_require_instance(IN p_ok INT)
BEGIN
  IF p_ok = 0 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'chat_history_archive.instance missing; run 20261118_chat_archive_instance.sql first';
  END IF;
END$$
DELIMITER ;
CALL _p17_require_instance(@has_instance);
DROP PROCEDURE IF EXISTS _p17_require_instance;

DROP PROCEDURE IF EXISTS _p17_add_generated;
DELIMITER $$
CREATE PROCEDURE _p17_add_generated(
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
DELIMITER ;

CALL _p17_add_generated('chat_history_archive', 'msg_identity',
  "VARCHAR(512) GENERATED ALWAYS AS (
     CASE
       WHEN msgid IS NULL OR msgid = '' THEN NULL
       WHEN instance IS NULL OR instance = '' THEN NULL
       ELSE CONCAT(instance, '|', COALESCE(conversation_id, ''), '|', msgid)
     END
   ) STORED COMMENT 'Phase 17 唯一身份：仅 instance+msgid 齐全时生效'");
DROP PROCEDURE IF EXISTS _p17_add_generated;

-- 唯一索引建立前检查重复（只检查会进入身份范围的记录）
DROP PROCEDURE IF EXISTS _p17_guard_archive_dup;
DELIMITER $$
CREATE PROCEDURE _p17_guard_archive_dup()
BEGIN
  DECLARE dup_cnt INT DEFAULT 0;
  SELECT COUNT(*) INTO dup_cnt FROM (
    SELECT msg_identity
    FROM chat_history_archive
    WHERE msg_identity IS NOT NULL
    GROUP BY msg_identity HAVING COUNT(*) > 1
  ) t;
  IF dup_cnt > 0 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'chat_history_archive has duplicate (instance,conversation_id,msgid); audit before adding unique index';
  END IF;
END$$
DELIMITER ;
CALL _p17_guard_archive_dup();
DROP PROCEDURE IF EXISTS _p17_guard_archive_dup;

DROP PROCEDURE IF EXISTS _p17_add_unique;
DELIMITER $$
CREATE PROCEDURE _p17_add_unique(IN p_table VARCHAR(64), IN p_index VARCHAR(64), IN p_ddl TEXT)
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
CALL _p17_add_unique('chat_history_archive', 'uk_archive_msg_identity',
  "UNIQUE KEY uk_archive_msg_identity (msg_identity)");
DROP PROCEDURE IF EXISTS _p17_add_unique;

SELECT '20261118_chat_archive_unique applied' AS result;
