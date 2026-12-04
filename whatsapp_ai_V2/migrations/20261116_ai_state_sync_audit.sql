-- Phase 3 · Task 3.17：AI 状态同步审计表（forward）
-- 目的：把「states → new_client」同步的成功/失败从日志+内存计数变成可查询记录。
-- 只记录写入结果，不修复历史数据、不自动覆盖状态。
-- 客户标识用 SHA-256(phone_number)，不落明文号码。

CREATE TABLE IF NOT EXISTS ai_state_sync_audit (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  phone_hash   CHAR(64)        NOT NULL,
  recipient    VARCHAR(100)    NOT NULL DEFAULT '',
  action       VARCHAR(32)     NOT NULL,
  ok           TINYINT(1)      NOT NULL DEFAULT 1,
  reason       VARCHAR(255)    NOT NULL DEFAULT '',
  created_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_sync_audit_created (created_at),
  KEY idx_sync_audit_ok_created (ok, created_at),
  KEY idx_sync_audit_phone (phone_hash, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
