-- WhatsApp CRM message reliability: Phase 1 schema
-- Forward migration. Safe to run repeatedly.

CREATE TABLE IF NOT EXISTS inbox_messages (
  id BIGINT NOT NULL AUTO_INCREMENT,
  instance VARCHAR(64) NOT NULL,
  provider_msg_id VARCHAR(191) NOT NULL,
  chat_id VARCHAR(191) NOT NULL,
  recipient VARCHAR(100) NULL,
  direction ENUM('inbound','outbound','unknown') NOT NULL DEFAULT 'unknown',
  message_type VARCHAR(32) NOT NULL DEFAULT 'unknown',
  content LONGTEXT NULL,
  media_url TEXT NULL,
  provider_timestamp DATETIME(3) NULL,
  raw_payload JSON NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_inbox_instance_msg (instance, provider_msg_id),
  KEY idx_inbox_chat_time (chat_id, provider_timestamp)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS inbox_events (
  id BIGINT NOT NULL AUTO_INCREMENT,
  event_key CHAR(64) NOT NULL,
  event_type VARCHAR(64) NOT NULL,
  instance VARCHAR(64) NOT NULL,
  provider_msg_id VARCHAR(191) NULL,
  chat_id VARCHAR(191) NULL,
  correlation_id VARCHAR(64) NULL,
  payload JSON NULL,
  status ENUM('received','processing','processed','failed','dlq') NOT NULL DEFAULT 'received',
  attempts INT NOT NULL DEFAULT 0,
  lease_until DATETIME(3) NULL,
  worker_id VARCHAR(100) NULL,
  last_error TEXT NULL,
  received_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  processed_at DATETIME(3) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_inbox_event_key (event_key),
  KEY idx_inbox_event_status (status, received_at),
  KEY idx_inbox_event_msg (instance, provider_msg_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS outbox_messages (
  id BIGINT NOT NULL AUTO_INCREMENT,
  idempotency_key CHAR(64) NOT NULL,
  instance VARCHAR(64) NOT NULL,
  recipient VARCHAR(100) NOT NULL,
  chat_id VARCHAR(191) NOT NULL,
  message_type VARCHAR(32) NOT NULL DEFAULT 'text',
  payload JSON NOT NULL,
  status ENUM('pending','sending','accepted','unknown','failed','delivered','read') NOT NULL DEFAULT 'pending',
  provider_msg_id VARCHAR(191) NULL,
  attempts INT NOT NULL DEFAULT 0,
  lease_until DATETIME(3) NULL,
  last_error TEXT NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_outbox_idem (idempotency_key),
  KEY idx_outbox_status (status, lease_until)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ai_runs (
  id BIGINT NOT NULL AUTO_INCREMENT,
  run_key CHAR(64) NOT NULL,
  conversation_key VARCHAR(191) NOT NULL,
  trigger_message_key VARCHAR(191) NOT NULL,
  status ENUM('pending','running','done','failed','superseded') NOT NULL DEFAULT 'pending',
  lease_until DATETIME(3) NULL,
  fencing_token BIGINT NOT NULL DEFAULT 0,
  result LONGTEXT NULL,
  last_error TEXT NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_ai_run_key (run_key),
  KEY idx_ai_run_conv (conversation_key, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS conversation_locks (
  conversation_key VARCHAR(191) NOT NULL,
  holder VARCHAR(100) NOT NULL,
  lease_until DATETIME(3) NOT NULL,
  fencing_token BIGINT NOT NULL DEFAULT 0,
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (conversation_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
