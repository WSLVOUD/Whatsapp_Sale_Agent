-- 20261113_takeover.sql
-- 目的：
--   1) 新增「人工接管」持久状态（实施计划 §5.2），与 AI 开关解耦（§5.3）。
--   2) 新增「我方发送来源」登记表，用 provider 消息号区分 AI / 人工（§5.1）。
-- 原则：纯新增（列 + 表），可重复执行，不改既有列与索引，不删历史数据。

-- ============ 1. 人工接管状态（按 客户 + 业务员 隔离）============
SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE customer_contact_states ADD COLUMN takeover_by VARCHAR(100) NULL COMMENT ''接管/主动发起的业务员账号''',
    'DO 0')
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'customer_contact_states'
    AND COLUMN_NAME = 'takeover_by'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE customer_contact_states ADD COLUMN takeover_at DATETIME NULL COMMENT ''接管时间''',
    'DO 0')
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'customer_contact_states'
    AND COLUMN_NAME = 'takeover_at'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql := (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE customer_contact_states ADD COLUMN takeover_reason VARCHAR(255) NULL COMMENT ''接管原因：human_initiated/manual/...''',
    'DO 0')
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'customer_contact_states'
    AND COLUMN_NAME = 'takeover_reason'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- ============ 2. 我方发送来源登记 ============
-- 写入方：任何「确定知道自己发出的是什么」的路径（6003 发送、后续 n8n）。
-- 读取方：6001 收到 message_create 时按 provider 消息号反查。
-- 只有登记过的消息才敢标 ai/human；没登记的保持 outbound_unresolved（不猜）。
CREATE TABLE IF NOT EXISTS outbound_origin (
    provider_msg_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    phone_number    VARCHAR(64)  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    recipient       VARCHAR(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    origin          VARCHAR(16)  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (provider_msg_id),
    KEY idx_outbound_origin_phone (phone_number, recipient, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
