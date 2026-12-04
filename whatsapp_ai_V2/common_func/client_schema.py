"""Phase 25 · 客户隔离 schema 初始化（从 client_data 抽出）。"""
import os

import aiomysql

from common_func.db_infra import get_db_connection, register_schema_initializer
from config.settings import load_settings


def _archive_instance_enabled() -> bool:
    """Phase 17.5：archive.instance 列是否已迁移并开启写入。

    默认关闭，保证"代码先于 Migration 部署"时旧库不报 Unknown column；
    生产顺序必须是：先执行 Migration → 再设置 `ARCHIVE_INSTANCE_COLUMN=1` → 重启。
    """
    return load_settings().misc.archive_instance_column

async def ensure_contact_isolation_schema():
    """Create per-account conversation and customer-contact storage."""
    async with get_db_connection() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute("""
                CREATE TABLE IF NOT EXISTS customer_contacts (
                    phone_number VARCHAR(64) NOT NULL,
                    recipient VARCHAR(100) NOT NULL,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (phone_number, recipient),
                    KEY idx_customer_contacts_recipient (recipient, phone_number)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            await cursor.execute("""
                SELECT COUNT(*) AS column_exists
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'conversations'
                  AND COLUMN_NAME = 'recipient'
            """)
            row = await cursor.fetchone()
            if not row or not row["column_exists"]:
                await cursor.execute(
                    "ALTER TABLE conversations ADD COLUMN recipient VARCHAR(100) NULL"
                )

            await cursor.execute("""
                SELECT COUNT(*) AS index_exists
                FROM INFORMATION_SCHEMA.STATISTICS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'conversations'
                  AND INDEX_NAME = 'idx_conversations_phone_recipient_time'
            """)
            row = await cursor.fetchone()
            if not row or not row["index_exists"]:
                await cursor.execute(
                    "ALTER TABLE conversations "
                    "ADD INDEX idx_conversations_phone_recipient_time "
                    "(phone_number, recipient, time)"
                )

            await cursor.execute("""
                CREATE TABLE IF NOT EXISTS app_schema_migrations (
                    version VARCHAR(100) NOT NULL PRIMARY KEY,
                    applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            version = "conversation-recipient-backfill-v1"
            await cursor.execute(
                "SELECT 1 FROM app_schema_migrations WHERE version = %s",
                (version,),
            )
            if not await cursor.fetchone():
                await cursor.execute("""
                    INSERT IGNORE INTO customer_contacts (phone_number, recipient)
                    SELECT phone_number, recipient
                    FROM customers
                    WHERE recipient IS NOT NULL AND recipient <> ''
                """)
                await cursor.execute("""
                    INSERT IGNORE INTO customer_contacts (phone_number, recipient)
                    SELECT DISTINCT phone_number, recipient
                    FROM chat_history_archive
                    WHERE recipient IS NOT NULL AND recipient <> ''
                """)
                await cursor.execute("""
                    UPDATE conversations c
                    JOIN (
                        SELECT phone_number, MIN(recipient) AS recipient
                        FROM customer_contacts
                        GROUP BY phone_number
                        HAVING COUNT(*) = 1
                    ) single_contact
                      ON CONVERT(single_contact.phone_number USING utf8mb4)
                             COLLATE utf8mb4_unicode_ci
                       = CONVERT(c.phone_number USING utf8mb4)
                             COLLATE utf8mb4_unicode_ci
                    SET c.recipient = single_contact.recipient
                    WHERE c.recipient IS NULL
                """)
                await cursor.execute("""
                    UPDATE conversations c
                    JOIN (
                        SELECT c.id, MIN(a.recipient) AS recipient
                        FROM conversations c
                        JOIN chat_history_archive a
                          ON CONVERT(a.phone_number USING utf8mb4)
                                 COLLATE utf8mb4_unicode_ci
                           = CONVERT(c.phone_number USING utf8mb4)
                                 COLLATE utf8mb4_unicode_ci
                         AND a.message_time BETWEEN c.time - INTERVAL 30 SECOND
                                                AND c.time + INTERVAL 30 SECOND
                         AND (
                              CONVERT(c.chat USING utf8mb4) COLLATE utf8mb4_unicode_ci
                                = CONVERT(a.chat USING utf8mb4) COLLATE utf8mb4_unicode_ci
                           OR CONVERT(c.chat USING utf8mb4) COLLATE utf8mb4_unicode_ci
                                = CONVERT(CONCAT('user: ', a.chat) USING utf8mb4)
                                    COLLATE utf8mb4_unicode_ci
                           OR CONVERT(c.chat USING utf8mb4) COLLATE utf8mb4_unicode_ci
                                = CONVERT(CONCAT('ai: ', a.chat) USING utf8mb4)
                                    COLLATE utf8mb4_unicode_ci
                           OR CONVERT(c.chat USING utf8mb4) COLLATE utf8mb4_unicode_ci
                                = CONVERT(CONCAT('assistant: ', a.chat) USING utf8mb4)
                                    COLLATE utf8mb4_unicode_ci
                         )
                        WHERE c.recipient IS NULL
                          AND a.recipient IS NOT NULL
                          AND a.recipient <> ''
                        GROUP BY c.id
                        HAVING COUNT(DISTINCT a.recipient) = 1
                    ) matched ON matched.id = c.id
                    SET c.recipient = matched.recipient
                    WHERE c.recipient IS NULL
                """)
                await cursor.execute(
                    "INSERT INTO app_schema_migrations (version) VALUES (%s)",
                    (version,),
                )
            await cursor.execute("""
                CREATE TABLE IF NOT EXISTS customer_contact_states (
                    phone_number VARCHAR(64) CHARACTER SET utf8mb4
                        COLLATE utf8mb4_unicode_ci NOT NULL,
                    recipient VARCHAR(100) CHARACTER SET utf8mb4
                        COLLATE utf8mb4_unicode_ci NOT NULL,
                    ai_state TINYINT NOT NULL DEFAULT 1,
                    agent_mode VARCHAR(32) NOT NULL DEFAULT 'turing',
                    followup_state TINYINT NOT NULL DEFAULT 0,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                        ON UPDATE CURRENT_TIMESTAMP,
                    PRIMARY KEY (phone_number, recipient)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """)
            await cursor.execute("""
                INSERT IGNORE INTO customer_contact_states
                    (phone_number, recipient, ai_state, agent_mode, followup_state)
                SELECT c.phone_number, c.recipient,
                       COALESCE(n.ai_state, 1),
                       COALESCE(n.agent_mode, 'turing'),
                       COALESCE(n.followup_state, 0)
                FROM customers c
                LEFT JOIN new_client n
                  ON BINARY n.phone_number = BINARY c.phone_number
                WHERE c.recipient IS NOT NULL AND c.recipient <> ''
            """)
            await cursor.execute("""
                INSERT IGNORE INTO customer_contact_states
                    (phone_number, recipient, ai_state, agent_mode, followup_state)
                SELECT cc.phone_number, cc.recipient, 1, 'turing', 0
                FROM customer_contacts cc
                WHERE cc.recipient IS NOT NULL AND cc.recipient <> ''
            """)
            await connection.commit()

# 把 schema 初始化回调注册给 db_infra（避免 db_infra 反向 import 本模块）。

register_schema_initializer(ensure_contact_isolation_schema)
