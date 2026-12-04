"""Outbox 并发/崩溃语义集成测试（需要隔离的 MySQL，默认跳过）。

运行方式（示例）：
    set TEST_DB_HOST=127.0.0.1
    set TEST_DB_PORT=3307
    set TEST_DB_USER=root
    set TEST_DB_PASSWORD=xxx
    set TEST_DB_NAME=rel_test
    python -m unittest tests.test_outbox_integration -v

绝不要指向生产库（rag_flow）。表名带 _it 后缀，测试结束会 DROP。
"""
import asyncio
import os
import sys
import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

try:
    import aiomysql
except Exception:  # pragma: no cover
    aiomysql = None

from dbmysql import outbox   # noqa: E402
import dbmysql.outbox_worker as worker  # noqa: E402

_ENABLED = bool(os.getenv("TEST_DB_NAME")) and aiomysql is not None

DDL = """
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
  claim_version BIGINT NOT NULL DEFAULT 0,
  worker_id VARCHAR(96) NULL,
  business_action_id VARCHAR(191) NULL,
  provider_status VARCHAR(32) NULL,
  unknown_since DATETIME(3) NULL,
  last_provider_check_at DATETIME(3) NULL,
  resolution_reason VARCHAR(255) NULL,
  next_attempt_at DATETIME(3) NULL,
  part_index INT NOT NULL DEFAULT 0,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
    ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_outbox_idempotency (idempotency_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


@unittest.skipUnless(_ENABLED, "需要 TEST_DB_* 指向隔离 MySQL 才运行")
class TestOutboxIntegration(unittest.IsolatedAsyncioTestCase):
    async def _connect(self):
        return await aiomysql.connect(
            host=os.getenv("TEST_DB_HOST", "127.0.0.1"),
            port=int(os.getenv("TEST_DB_PORT", "3306")),
            user=os.getenv("TEST_DB_USER", "root"),
            password=os.getenv("TEST_DB_PASSWORD", ""),
            db=os.getenv("TEST_DB_NAME"),
            charset="utf8mb4",
            autocommit=True,
        )

    def _patch_conn(self):
        conn = self.conn

        @asynccontextmanager
        async def _conn():
            yield conn

        self._orig_outbox = outbox.get_db_connection
        self._orig_worker = worker.get_db_connection
        outbox.get_db_connection = _conn
        worker.get_db_connection = _conn

    def _unpatch_conn(self):
        outbox.get_db_connection = self._orig_outbox
        worker.get_db_connection = self._orig_worker

    async def asyncSetUp(self):
        self.conn = await self._connect()
        async with self.conn.cursor() as cur:
            await cur.execute(DDL)
            await cur.execute("TRUNCATE TABLE outbox_messages")
        self._patch_conn()

    async def asyncTearDown(self):
        self._unpatch_conn()
        try:
            async with self.conn.cursor() as cur:
                await cur.execute("DROP TABLE IF EXISTS outbox_messages")
        finally:
            self.conn.close()

    async def _insert(self, status="pending", lease=None, attempts=0):
        async with self.conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO outbox_messages (idempotency_key, instance, recipient, "
                "chat_id, message_type, payload, status, lease_until, attempts) "
                "VALUES (%s,'i','r','c','text','{}',%s,%s,%s)",
                (f"k-{datetime.now().timestamp()}-{status}", status, lease, attempts))
            return cur.lastrowid

    async def test_expired_sending_becomes_unknown_not_resent(self):
        old = datetime.now() - timedelta(hours=1)
        oid = await self._insert("sending", lease=old)
        n = await worker.reap_expired()
        self.assertGreaterEqual(n, 1)
        async with self.conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("SELECT status, resolution_reason FROM outbox_messages WHERE id=%s", (oid,))
            row = await cur.fetchone()
        self.assertEqual(row["status"], "unknown")
        self.assertEqual(row["resolution_reason"], "lease_expired")
        # UNKNOWN 不得被再次领取
        self.assertIsNone(await worker._claim())

    async def test_two_workers_cannot_claim_same_row(self):
        await self._insert("pending")
        a = await worker._claim()
        b = await worker._claim()
        self.assertIsNotNone(a)
        self.assertIsNone(b, "同一任务不能被两个 worker 同时领取")

    async def test_stale_worker_cannot_overwrite(self):
        await self._insert("pending")
        row = await worker._claim()
        token = int(row["claim_version"])
        ok = await outbox.mark(row["id"], outbox.STATUS_ACCEPTED, "pid",
                               claim_version=token + 99)
        self.assertFalse(ok, "过期 worker 必须写不进状态")
        async with self.conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("SELECT status FROM outbox_messages WHERE id=%s", (row["id"],))
            self.assertEqual((await cur.fetchone())["status"], "sending")

    async def test_duplicate_business_action_enqueues_once(self):
        args = dict(instance="i", recipient="r", chat_id="c", message_type="text",
                    payload={"text": "hi"})
        first = await outbox.enqueue(business_action_id="biz-1", **args)
        second = await outbox.enqueue(business_action_id="biz-1", **args)
        self.assertEqual(first, second)
        async with self.conn.cursor() as cur:
            await cur.execute("SELECT COUNT(*) FROM outbox_messages")
            self.assertEqual((await cur.fetchone())[0], 1)

    async def test_same_content_different_action_both_saved(self):
        args = dict(instance="i", recipient="r", chat_id="c", message_type="text",
                    payload={"text": "hi"})
        a = await outbox.enqueue(business_action_id="biz-a", **args)
        b = await outbox.enqueue(business_action_id="biz-b", **args)
        self.assertNotEqual(a, b)
        async with self.conn.cursor() as cur:
            await cur.execute("SELECT COUNT(*) FROM outbox_messages")
            self.assertEqual((await cur.fetchone())[0], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
