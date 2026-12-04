-- 跟踪反馈 AI 发送额度（滚动 36 小时，最多 2 条实际 WhatsApp 消息）
-- 只服务 followup_ai 来源；不改动任何现有表。
CREATE TABLE IF NOT EXISTS followup_send_log (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  phone_number VARCHAR(64) NOT NULL,
  recipient VARCHAR(100) NOT NULL DEFAULT '',
  task_id VARCHAR(191) NOT NULL,
  part_index INT NOT NULL DEFAULT 0,
  send_source VARCHAR(32) NOT NULL DEFAULT 'followup_ai',
  outbox_id BIGINT UNSIGNED NULL,
  provider_msg_id VARCHAR(191) NULL,
  status VARCHAR(24) NOT NULL DEFAULT 'reserved',
  reserved_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  sent_at DATETIME(3) NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_followup_task_part (task_id, part_index),
  KEY idx_followup_window (phone_number, recipient, status, reserved_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
