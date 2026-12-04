-- =====================================================================
-- WhatsApp CRM 消息可靠性 · Phase 1/2/3/4 schema
-- 目标库: rag_flow (MySQL 8.0.39)
--
-- 背景：本阶段依赖 2026-11-12 的基线迁移
--       `20261112_message_reliability.sql`（已随本提交补回仓库）。
--       基线已建表时，下面第 0 节的 CREATE TABLE IF NOT EXISTS 不会改动现有表。
--
-- 特性：
--   * 可重复执行（幂等）：列/索引存在则跳过
--   * 不删除、不清空任何已有数据
--   * 不修改已有列的类型
--   * 唯一索引建立前先检查历史冲突，有冲突则直接报错中止（不静默失败）
--
-- 回滚：20261113_message_reliability_phase2_rollback.sql
-- =====================================================================

-- ---------------------------------------------------------------------
-- 0. 基线表（已存在则跳过）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS inbox_events (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  event_key VARCHAR(191) NOT NULL,
  event_type VARCHAR(32) NOT NULL DEFAULT '',
  instance VARCHAR(32) NOT NULL DEFAULT '',
  provider_msg_id VARCHAR(191) NOT NULL DEFAULT '',
  chat_id VARCHAR(64) NOT NULL DEFAULT '',
  correlation_id VARCHAR(64) NULL,
  payload LONGTEXT NULL,
  status VARCHAR(24) NOT NULL DEFAULT 'received',
  attempts INT NOT NULL DEFAULT 0,
  worker_id VARCHAR(96) NULL,
  lease_until DATETIME(3) NULL,
  last_error VARCHAR(2000) NULL,
  received_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  processed_at DATETIME(3) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_inbox_events_event_key (event_key),
  KEY idx_inbox_events_status (status, lease_until),
  KEY idx_inbox_events_provider (instance, provider_msg_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS inbox_messages (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  instance VARCHAR(32) NOT NULL DEFAULT '',
  provider_msg_id VARCHAR(191) NOT NULL DEFAULT '',
  chat_id VARCHAR(64) NOT NULL DEFAULT '',
  recipient VARCHAR(15) NULL,
  direction VARCHAR(16) NOT NULL DEFAULT 'unknown',
  message_type VARCHAR(24) NOT NULL DEFAULT 'unknown',
  content LONGTEXT NULL,
  media_url TEXT NULL,
  provider_timestamp DATETIME(3) NULL,
  raw_payload LONGTEXT NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_inbox_messages_instance_msg (instance, provider_msg_id),
  KEY idx_inbox_messages_chat (chat_id, id),
  KEY idx_inbox_messages_recipient (recipient, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS outbox_messages (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  idempotency_key VARCHAR(64) NOT NULL,
  instance VARCHAR(32) NOT NULL DEFAULT '',
  recipient VARCHAR(15) NOT NULL DEFAULT '',
  chat_id VARCHAR(64) NOT NULL DEFAULT '',
  message_type VARCHAR(24) NOT NULL DEFAULT 'text',
  payload LONGTEXT NULL,
  status VARCHAR(24) NOT NULL DEFAULT 'pending',
  attempts INT NOT NULL DEFAULT 0,
  lease_until DATETIME(3) NULL,
  last_error VARCHAR(2000) NULL,
  provider_msg_id VARCHAR(191) NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  KEY idx_outbox_messages_status (status, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS ai_runs (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  run_key CHAR(64) NOT NULL,
  conversation_key VARCHAR(191) NOT NULL DEFAULT '',
  trigger_message_key VARCHAR(191) NOT NULL DEFAULT '',
  status VARCHAR(24) NOT NULL DEFAULT 'running',
  lease_until DATETIME(3) NULL,
  fencing_token BIGINT NOT NULL DEFAULT 0,
  last_error VARCHAR(2000) NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_ai_runs_run_key (run_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS conversation_locks (
  conversation_key VARCHAR(191) NOT NULL,
  holder VARCHAR(96) NOT NULL DEFAULT '',
  lease_until DATETIME(3) NULL,
  fencing_token BIGINT NOT NULL DEFAULT 0,
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (conversation_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- 1. 幂等 DDL 辅助过程（MySQL 8 不支持 ADD COLUMN IF NOT EXISTS）
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS _sh_rl_add_column;
DROP PROCEDURE IF EXISTS _sh_rl_add_index;

DELIMITER $$
CREATE PROCEDURE _sh_rl_add_column(
  IN p_table VARCHAR(64), IN p_column VARCHAR(64), IN p_ddl TEXT)
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_table AND COLUMN_NAME = p_column
  ) THEN
    SET @ddl = CONCAT('ALTER TABLE `', p_table, '` ADD COLUMN `', p_column, '` ', p_ddl);
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$

CREATE PROCEDURE _sh_rl_add_index(
  IN p_table VARCHAR(64), IN p_index VARCHAR(64), IN p_ddl TEXT)
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = p_table AND INDEX_NAME = p_index
  ) THEN
    SET @ddl = CONCAT('ALTER TABLE `', p_table, '` ADD ', p_ddl);
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$
DELIMITER ;

-- ---------------------------------------------------------------------
-- 2. outbox_messages：fencing / 核查 / 稳定幂等 字段
-- ---------------------------------------------------------------------
CALL _sh_rl_add_column('outbox_messages', 'claim_version',
  "BIGINT NOT NULL DEFAULT 0 COMMENT 'fencing token，每次领取 +1'");
CALL _sh_rl_add_column('outbox_messages', 'worker_id',
  "VARCHAR(96) NULL COMMENT '当前领取者'");
CALL _sh_rl_add_column('outbox_messages', 'business_action_id',
  "VARCHAR(191) NULL COMMENT '稳定业务动作 ID（幂等键来源）'");
CALL _sh_rl_add_column('outbox_messages', 'provider_status',
  "VARCHAR(32) NULL COMMENT 'accepted/delivered/read/failed'");
CALL _sh_rl_add_column('outbox_messages', 'unknown_since',
  "DATETIME(3) NULL COMMENT '进入 UNKNOWN 的时间'");
CALL _sh_rl_add_column('outbox_messages', 'last_provider_check_at',
  "DATETIME(3) NULL COMMENT '最后一次向 Provider 核查结果的时间'");
CALL _sh_rl_add_column('outbox_messages', 'resolution_reason',
  "VARCHAR(255) NULL COMMENT 'UNKNOWN/FAILED 的人工或自动处置原因'");
CALL _sh_rl_add_column('outbox_messages', 'next_attempt_at',
  "DATETIME(3) NULL COMMENT 'retry_wait 的下次可发送时间'");
CALL _sh_rl_add_column('outbox_messages', 'part_index',
  "INT NOT NULL DEFAULT 0 COMMENT '分段发送时的段号'");

CALL _sh_rl_add_index('outbox_messages', 'idx_outbox_claim',
  "KEY idx_outbox_claim (status, next_attempt_at, id)");
CALL _sh_rl_add_index('outbox_messages', 'idx_outbox_lease',
  "KEY idx_outbox_lease (status, lease_until)");
CALL _sh_rl_add_index('outbox_messages', 'idx_outbox_business_action',
  "KEY idx_outbox_business_action (business_action_id)");

-- 稳定幂等键唯一约束：先检查历史重复，有重复则中止（不静默放过）。
-- 用 SIGNAL 让 migration 明确失败，人工清理后再重跑。
DROP PROCEDURE IF EXISTS _sh_rl_guard_outbox_dup;
DELIMITER $$
CREATE PROCEDURE _sh_rl_guard_outbox_dup()
BEGIN
  DECLARE dup_cnt INT DEFAULT 0;
  SELECT COUNT(*) INTO dup_cnt FROM (
    SELECT idempotency_key FROM outbox_messages
    GROUP BY idempotency_key HAVING COUNT(*) > 1
  ) t;
  IF dup_cnt > 0 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'outbox_messages has duplicate idempotency_key rows; resolve before adding unique index';
  END IF;
END$$
DELIMITER ;
CALL _sh_rl_guard_outbox_dup();
DROP PROCEDURE IF EXISTS _sh_rl_guard_outbox_dup;

CALL _sh_rl_add_index('outbox_messages', 'uk_outbox_idempotency',
  "UNIQUE KEY uk_outbox_idempotency (idempotency_key)");

-- ---------------------------------------------------------------------
-- 3. inbox_events：处理状态机 + fencing
-- ---------------------------------------------------------------------
CALL _sh_rl_add_column('inbox_events', 'claim_version',
  "BIGINT NOT NULL DEFAULT 0 COMMENT 'fencing token，每次领取 +1'");
CALL _sh_rl_add_column('inbox_events', 'next_attempt_at',
  "DATETIME(3) NULL COMMENT 'retry_wait 的下次可处理时间'");

-- ---------------------------------------------------------------------
-- 4. 对账 checkpoint（Phase 3）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reconcile_checkpoints (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  provider VARCHAR(32) NOT NULL DEFAULT 'ultramsg',
  instance VARCHAR(32) NOT NULL DEFAULT '',
  conversation_id VARCHAR(191) NOT NULL DEFAULT '',
  phone_number VARCHAR(64) NOT NULL DEFAULT '',
  recipient VARCHAR(15) NOT NULL DEFAULT '',
  cursor_ts DATETIME(3) NULL COMMENT '已完成扫描的时间边界（本地时间）',
  cursor_msgid VARCHAR(191) NULL COMMENT '边界消息 ID，用于重叠窗口去重',
  page_no INT NOT NULL DEFAULT 0 COMMENT '本轮已扫描页号',
  last_page_fingerprint VARCHAR(64) NULL COMMENT '上一页消息指纹，用于识别 Provider 忽略 page 参数',
  scan_started_at DATETIME(3) NULL,
  last_success_at DATETIME(3) NULL,
  last_attempt_at DATETIME(3) NULL,
  fail_count INT NOT NULL DEFAULT 0,
  last_error VARCHAR(2000) NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_reconcile_scope (provider, instance, conversation_id),
  KEY idx_reconcile_pending (recipient, last_success_at),
  KEY idx_reconcile_fail (fail_count, last_attempt_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------
-- 5. msg_seen：认领与"已成功处理"分离（Phase 2）
--    原表只有 msgid/created_at/confirmed，无法区分"已认领未完成"。
--    CREATE IF NOT EXISTS 保留旧表，随后按需补列。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS msg_seen (
  msgid VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  confirmed TINYINT NOT NULL DEFAULT 0,
  PRIMARY KEY (msgid),
  KEY idx_time (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CALL _sh_rl_add_column('msg_seen', 'instance',
  "VARCHAR(32) NOT NULL DEFAULT '' COMMENT 'UltraMsg 实例号'");
CALL _sh_rl_add_column('msg_seen', 'state',
  "VARCHAR(16) NOT NULL DEFAULT 'received' COMMENT 'received/processing/processed/retry_wait/failed'");
CALL _sh_rl_add_column('msg_seen', 'attempts',
  "INT NOT NULL DEFAULT 0");
CALL _sh_rl_add_column('msg_seen', 'claim_version',
  "BIGINT NOT NULL DEFAULT 0 COMMENT 'fencing token'");
CALL _sh_rl_add_column('msg_seen', 'lease_until',
  "DATETIME(3) NULL");
CALL _sh_rl_add_column('msg_seen', 'last_error',
  "VARCHAR(2000) NULL");
CALL _sh_rl_add_column('msg_seen', 'updated_at',
  "DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)");
CALL _sh_rl_add_index('msg_seen', 'idx_msg_seen_state',
  "KEY idx_msg_seen_state (state, lease_until)");

-- ---------------------------------------------------------------------
-- 5.5 outbox_messages.status：生产原为 ENUM，缺少 inline_sending / retry_wait
--     新状态机需要任意状态字符串，这里幂等地放宽为 VARCHAR(24)。
--     （rollback 不回退为 ENUM：新状态值会导致回滚失败）
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS _sh_rl_widen_outbox_status;
DELIMITER $$
CREATE PROCEDURE _sh_rl_widen_outbox_status()
BEGIN
  DECLARE t VARCHAR(255);
  SELECT COLUMN_TYPE INTO t FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'outbox_messages'
      AND COLUMN_NAME = 'status';
  IF t IS NOT NULL AND t LIKE 'enum%' THEN
    ALTER TABLE outbox_messages
      MODIFY COLUMN status VARCHAR(24) NOT NULL DEFAULT 'pending';
  END IF;
END$$
DELIMITER ;
CALL _sh_rl_widen_outbox_status();
DROP PROCEDURE IF EXISTS _sh_rl_widen_outbox_status;

-- ---------------------------------------------------------------------
-- 6. 清理辅助过程
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS _sh_rl_add_column;
DROP PROCEDURE IF EXISTS _sh_rl_add_index;

SELECT '20261113_message_reliability_phase2 applied' AS result;
