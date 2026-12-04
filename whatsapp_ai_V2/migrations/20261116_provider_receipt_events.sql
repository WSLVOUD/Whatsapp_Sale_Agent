-- Phase 5 · Task 5.20：Provider 回执去重表（forward）
-- 注意：本阶段只提交 SQL，不执行 DDL（测试账号为 root，权限隔离未完成）。

CREATE TABLE IF NOT EXISTS provider_receipt_events (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  event_key       CHAR(64)        NOT NULL,
  instance        VARCHAR(64)     NOT NULL DEFAULT '',
  provider_msg_id VARCHAR(191)    NOT NULL,
  event_type      VARCHAR(32)     NOT NULL,
  created_at      DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_receipt_event (event_key),
  KEY idx_receipt_msg (provider_msg_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
