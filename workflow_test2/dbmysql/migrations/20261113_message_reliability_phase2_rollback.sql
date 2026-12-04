-- =====================================================================
-- 回滚：20261113_message_reliability_phase2.sql
--
-- 原则（与文档第 7 章一致）：只回滚 schema 附加物，
-- 不删除任何消息/任务记录，不清空业务数据。
-- 回滚前请先确认新版本没有再写入旧版本无法识别的数据。
-- =====================================================================

DROP PROCEDURE IF EXISTS _sh_rl_drop_index;
DROP PROCEDURE IF EXISTS _sh_rl_drop_column;
DROP PROCEDURE IF EXISTS _sh_rl_add_column;
DROP PROCEDURE IF EXISTS _sh_rl_add_index;

DELIMITER $$
CREATE PROCEDURE _sh_rl_drop_index(IN p_table VARCHAR(64), IN p_index VARCHAR(64))
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_table AND INDEX_NAME = p_index
  ) THEN
    SET @ddl = CONCAT('ALTER TABLE `', p_table, '` DROP INDEX `', p_index, '`');
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$

CREATE PROCEDURE _sh_rl_drop_column(IN p_table VARCHAR(64), IN p_column VARCHAR(64))
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_table AND COLUMN_NAME = p_column
  ) THEN
    SET @ddl = CONCAT('ALTER TABLE `', p_table, '` DROP COLUMN `', p_column, '`');
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$
DELIMITER ;

-- outbox 索引
CALL _sh_rl_drop_index('outbox_messages', 'uk_outbox_idempotency');
CALL _sh_rl_drop_index('outbox_messages', 'idx_outbox_business_action');
CALL _sh_rl_drop_index('outbox_messages', 'idx_outbox_lease');
CALL _sh_rl_drop_index('outbox_messages', 'idx_outbox_claim');

-- outbox 列
CALL _sh_rl_drop_column('outbox_messages', 'part_index');
CALL _sh_rl_drop_column('outbox_messages', 'next_attempt_at');
CALL _sh_rl_drop_column('outbox_messages', 'resolution_reason');
CALL _sh_rl_drop_column('outbox_messages', 'last_provider_check_at');
CALL _sh_rl_drop_column('outbox_messages', 'unknown_since');
CALL _sh_rl_drop_column('outbox_messages', 'provider_status');
CALL _sh_rl_drop_column('outbox_messages', 'business_action_id');
CALL _sh_rl_drop_column('outbox_messages', 'worker_id');
CALL _sh_rl_drop_column('outbox_messages', 'claim_version');

-- inbox_events 列
CALL _sh_rl_drop_column('inbox_events', 'next_attempt_at');
CALL _sh_rl_drop_column('inbox_events', 'claim_version');

-- msg_seen 列（保留 confirmed/created_at 原字段）
CALL _sh_rl_drop_index('msg_seen', 'idx_msg_seen_state');
CALL _sh_rl_drop_column('msg_seen', 'updated_at');
CALL _sh_rl_drop_column('msg_seen', 'last_error');
CALL _sh_rl_drop_column('msg_seen', 'lease_until');
CALL _sh_rl_drop_column('msg_seen', 'claim_version');
CALL _sh_rl_drop_column('msg_seen', 'attempts');
CALL _sh_rl_drop_column('msg_seen', 'state');
CALL _sh_rl_drop_column('msg_seen', 'instance');

-- 对账 checkpoint：只停用，不删（保留观测数据）。
-- 如需彻底删除，人工确认无对账任务在跑后执行：
--   DROP TABLE reconcile_checkpoints;
SELECT '20261113_message_reliability_phase2 rolled back (reconcile_checkpoints kept)' AS result;

DROP PROCEDURE IF EXISTS _sh_rl_drop_index;
DROP PROCEDURE IF EXISTS _sh_rl_drop_column;
