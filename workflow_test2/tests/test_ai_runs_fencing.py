"""ai_runs fencing 测试（离线 + 可选隔离库）。"""
import os
import sys
import unittest
from contextlib import asynccontextmanager

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import ai_reliability  # noqa: E402

try:
    import aiomysql
except Exception:  # pragma: no cover
    aiomysql = None


class _Cursor:
    def __init__(self, store):
        self.store = store
        self.rowcount = 0

    async def execute(self, sql, params=None):
        self.store.setdefault("sql", []).append(" ".join(str(sql).split()))
        self.store.setdefault("params", []).append(list(params or []))
        self.rowcount = self.store.get("rowcount", 0)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Conn:
    def __init__(self, store):
        self.store = store

    def cursor(self, *a, **k):
        return _Cursor(self.store)

    async def commit(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class TestFinishRunFencing(unittest.IsolatedAsyncioTestCase):
    def _patch(self, store):
        @asynccontextmanager
        async def factory():
            yield _Conn(store)

        self._orig = ai_reliability.get_db_connection
        ai_reliability.get_db_connection = factory

    def tearDown(self):
        ai_reliability.get_db_connection = self._orig
        ai_reliability._LOCKS.clear()

    async def test_token_is_used_in_where(self):
        store = {"rowcount": 1}
        self._patch(store)
        ok = await ai_reliability.finish_run("rk", True, token=7)
        self.assertTrue(ok)
        self.assertIn("fencing_token=%s", store["sql"][-1])
        self.assertEqual(store["params"][-1][-1], 7)

    async def test_stale_token_write_is_rejected(self):
        store = {"rowcount": 0}
        self._patch(store)
        ok = await ai_reliability.finish_run("rk", True, token=3)
        self.assertFalse(ok, "过期执行必须写不回")

    async def test_stale_finish_does_not_release_lock(self):
        store = {"rowcount": 0}
        self._patch(store)
        ai_reliability._LOCKS["rk"] = "phone|recipient"
        released = []

        async def fake_release(key):
            released.append(key)

        orig = ai_reliability._release_lock
        ai_reliability._release_lock = fake_release
        try:
            await ai_reliability.finish_run("rk", True, token=3)
        finally:
            ai_reliability._release_lock = orig
        self.assertEqual(released, [], "过期执行不能解开新持有者的锁")

    async def test_successful_finish_releases_lock(self):
        store = {"rowcount": 1}
        self._patch(store)
        ai_reliability._LOCKS["rk"] = "phone|recipient"
        released = []

        async def fake_release(key):
            released.append(key)

        orig = ai_reliability._release_lock
        ai_reliability._release_lock = fake_release
        try:
            await ai_reliability.finish_run("rk", True, token=1)
        finally:
            ai_reliability._release_lock = orig
        self.assertEqual(released, ["phone|recipient"])

    async def test_legacy_without_token_still_works(self):
        store = {"rowcount": 1}
        self._patch(store)
        ok = await ai_reliability.finish_run("rk", True)
        self.assertTrue(ok)
        self.assertNotIn("fencing_token", store["sql"][-1])


_ENABLED = bool(os.getenv("TEST_DB_NAME")) and aiomysql is not None
DDL = """
CREATE TABLE IF NOT EXISTS ai_runs (
  id BIGINT NOT NULL AUTO_INCREMENT,
  run_key CHAR(64) NOT NULL,
  conversation_key VARCHAR(191) NOT NULL DEFAULT '',
  trigger_message_key VARCHAR(191) NOT NULL DEFAULT '',
  status VARCHAR(24) NOT NULL DEFAULT 'running',
  lease_until DATETIME(3) NULL,
  fencing_token BIGINT NOT NULL DEFAULT 0,
  last_error VARCHAR(2000) NULL,
  created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
    ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_ai_runs_run_key (run_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


@unittest.skipUnless(_ENABLED, "需要 TEST_DB_* 指向隔离 MySQL 才运行")
class TestAiRunsFencingIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.conn = await aiomysql.connect(
            host=os.getenv("TEST_DB_HOST", "127.0.0.1"),
            port=int(os.getenv("TEST_DB_PORT", "3306")),
            user=os.getenv("TEST_DB_USER", "root"),
            password=os.getenv("TEST_DB_PASSWORD", ""),
            db=os.getenv("TEST_DB_NAME"), charset="utf8mb4", autocommit=True)
        async with self.conn.cursor() as cur:
            await cur.execute(DDL)
            await cur.execute("TRUNCATE TABLE ai_runs")
            await cur.execute(
                "INSERT INTO ai_runs (run_key,conversation_key,trigger_message_key,"
                "status,fencing_token) VALUES ('rk-int','c|r','t','running',5)")

        @asynccontextmanager
        async def factory():
            yield self.conn

        self._orig = ai_reliability.get_db_connection
        ai_reliability.get_db_connection = factory

    async def asyncTearDown(self):
        ai_reliability.get_db_connection = self._orig
        ai_reliability._LOCKS.clear()
        async with self.conn.cursor() as cur:
            await cur.execute("DROP TABLE IF EXISTS ai_runs")
        self.conn.close()

    async def test_expired_worker_cannot_commit(self):
        ok = await ai_reliability.finish_run("rk-int", True, token=1)
        self.assertFalse(ok)
        async with self.conn.cursor() as cur:
            await cur.execute("SELECT status FROM ai_runs WHERE run_key='rk-int'")
            self.assertEqual((await cur.fetchone())[0], "running")

    async def test_current_worker_can_commit(self):
        ok = await ai_reliability.finish_run("rk-int", True, token=5)
        self.assertTrue(ok)
        async with self.conn.cursor() as cur:
            await cur.execute("SELECT status FROM ai_runs WHERE run_key='rk-int'")
            self.assertEqual((await cur.fetchone())[0], "done")


if __name__ == "__main__":
    unittest.main(verbosity=2)
