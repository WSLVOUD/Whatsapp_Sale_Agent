"""Phase 14：6001 剩余 CRM 写边界 repository / 端点测试。

覆盖：ensure_recipient_state、disable/force AI、highseas、customers 创建、
多表 state、sales 记录、legacy new_client 同步；以及端点鉴权/失败分型。
不连数据库。
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

from pymysql import Error

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(_HERE)
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_PORT", "3306")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.crm_internal_write import crm_write_router  # noqa: E402
from repositories import crm_write_repository as repo  # noqa: E402

app = FastAPI()
app.include_router(crm_write_router)
client = TestClient(app)

_MODULE = "repositories.crm_write_repository"


def _run(coro):
    return asyncio.run(coro)


class FakeCursor:
    def __init__(self, fetchone_seq=None, raise_at=None):
        self.executed = []
        self._fetchone_seq = (list(fetchone_seq)
                              if fetchone_seq is not None else None)
        self.rowcount = 1
        self._raise_at = raise_at

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self._raise_at is not None and len(self.executed) == self._raise_at:
            raise Error("db down")
        return self.rowcount

    async def fetchone(self):
        if self._fetchone_seq is not None:
            return self._fetchone_seq.pop(0) if self._fetchone_seq else None
        return None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.commits = 0
        self.rolled_back = False

    def cursor(self, *args, **kwargs):
        return self._cursor

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rolled_back = True


class FakeCM:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


def _patch(cursor):
    conn = FakeConnection(cursor)
    return patch(f"{_MODULE}.get_db_connection", lambda: FakeCM(conn)), conn


class TestEnsureRecipientState(unittest.TestCase):
    def test_contacts_states_and_legacy_sync_one_commit(self):
        cur = FakeCursor(fetchone_seq=[{"ai": 1, "fu": 0}])
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.ensure_recipient_state(
                "861@c.us", "sam")))
        self.assertEqual(len(cur.executed), 4)
        self.assertIn("INSERT IGNORE INTO customer_contacts", cur.executed[0][0])
        self.assertEqual(cur.executed[0][1], ("861@c.us", "sam"))
        self.assertIn("INSERT IGNORE INTO customer_contact_states",
                      cur.executed[1][0])
        self.assertIn("VALUES (%s,%s,1,'turing',0)", cur.executed[1][0])
        self.assertIn("SELECT MAX(ai_state) AS ai, MAX(followup_state) AS fu",
                      cur.executed[2][0])
        self.assertIn("INSERT INTO new_client", cur.executed[3][0])
        self.assertEqual(cur.executed[3][1],
                         ("861@c.us", 1, 0, 1, 0))
        self.assertEqual(conn.commits, 1)

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.ensure_recipient_state("861@c.us", "sam"))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestAiStateWrites(unittest.TestCase):
    def test_disable(self):
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            _run(repo.disable_ai_state("861@c.us", "sam"))
        sql, params = cur.executed[0]
        self.assertIn("INSERT INTO customer_contact_states", sql)
        self.assertIn("VALUES (%s, %s, 0, 'turing', 0)", sql)
        self.assertIn("ON DUPLICATE KEY UPDATE ai_state=0", sql)
        self.assertEqual(params, ("861@c.us", "sam"))
        self.assertEqual(conn.commits, 1)

    def test_force(self):
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            _run(repo.force_ai_state("861@c.us", "sam"))
        sql, params = cur.executed[0]
        self.assertIn("VALUES (%s, %s, 1)", sql)
        self.assertIn("ON DUPLICATE KEY UPDATE ai_state=1", sql)
        self.assertEqual(params, ("861@c.us", "sam"))
        self.assertEqual(conn.commits, 1)

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.disable_ai_state("861@c.us", "sam"))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestHighseas(unittest.TestCase):
    def test_insert(self):
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.insert_highseas("861@c.us", "sam")))
        self.assertIn("INSERT INTO highseas (phone_number, recipient)",
                      cur.executed[0][0])
        self.assertEqual(cur.executed[0][1], ("861@c.us", "sam"))
        self.assertEqual(conn.commits, 1)

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.insert_highseas("861@c.us", "sam"))
        self.assertTrue(conn.rolled_back)


class TestInsertCustomerRecord(unittest.TestCase):
    def test_existing_customer_returns_true_without_insert(self):
        cur = FakeCursor(fetchone_seq=[{"id": 1}])
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.insert_customer_record(
                "861", "sam", "Bob")))
        self.assertEqual(len(cur.executed), 1)
        self.assertIn("SELECT id FROM customers", cur.executed[0][0])
        self.assertEqual(conn.commits, 0)

    def test_new_customer_normalizes_and_truncates(self):
        cur = FakeCursor(fetchone_seq=[None])
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.insert_customer_record(
                "861", "recipient-name-too-long", "N" * 100, 2, "US")))
        insert_sql, params = cur.executed[1]
        self.assertIn("INSERT INTO customers", insert_sql)
        self.assertEqual(params[0], "861@c.us")
        self.assertEqual(params[1], "recipient-name-")
        self.assertEqual(params[2], "N" * 70)
        self.assertEqual(params[3], 2)
        self.assertEqual(params[4], "US")
        self.assertEqual(conn.commits, 1)

    def test_already_has_suffix(self):
        cur = FakeCursor(fetchone_seq=[None])
        p, _ = _patch(cur)
        with p:
            _run(repo.insert_customer_record("861@c.us", "sam"))
        self.assertEqual(cur.executed[1][1][0], "861@c.us")

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=2)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.insert_customer_record("861", "sam"))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestUpdateStateByPhone(unittest.TestCase):
    def test_with_recipient_updates_three_tables_one_commit(self):
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.update_state_by_phone(3, "861@c.us", "sam")))
        self.assertEqual(len(cur.executed), 3)
        self.assertIn("INSERT INTO customer_contact_states", cur.executed[0][0])
        self.assertEqual(cur.executed[0][1], ("861@c.us", "sam", 3, 3))
        self.assertIn("UPDATE sales SET time=time, state_follow=%s, recipient=%s",
                      cur.executed[1][0])
        self.assertEqual(cur.executed[1][1], (3, "sam", "861@c.us", "sam"))
        self.assertIn("UPDATE customers SET state_follow=%s, recipient=%s",
                      cur.executed[2][0])
        self.assertEqual(cur.executed[2][1], (3, "sam", "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_without_recipient_updates_sales_and_customers(self):
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.update_state_by_phone(4, "861@c.us")))
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("UPDATE sales", cur.executed[0][0])
        self.assertEqual(cur.executed[0][1], (4, "861@c.us"))
        self.assertIn("UPDATE customers", cur.executed[1][0])
        self.assertEqual(conn.commits, 1)

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=2)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.update_state_by_phone(3, "861@c.us", "sam"))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestInsertSalesRecord(unittest.TestCase):
    def test_insert(self):
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.insert_sales_record(
                "861", "Bob", "sam", 1)))
        sql, params = cur.executed[0]
        self.assertIn("INSERT INTO sales", sql)
        self.assertEqual(params[0], "861@c.us")
        self.assertEqual(params[1], "861@c.us+sam")
        self.assertEqual(params[3], "sam")
        self.assertEqual(params[4], "Bob")
        self.assertEqual(params[5], 1)
        self.assertEqual(conn.commits, 1)

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.insert_sales_record("861", "Bob", "sam", 1))
        self.assertTrue(conn.rolled_back)


class TestEndpoints(unittest.TestCase):
    PATHS = [
        ("/internal/crm/ensure_recipient_state",
         {"phone_number": "861@c.us", "recipient": "sam"}),
        ("/internal/crm/customer_ai_disable",
         {"phone_number": "861@c.us", "recipient": "sam"}),
        ("/internal/crm/customer_ai_force",
         {"phone_number": "861@c.us", "recipient": "sam"}),
        ("/internal/crm/highseas_insert",
         {"phone_number": "861@c.us", "recipient": "sam"}),
        ("/internal/crm/customer_create",
         {"phone_number": "861@c.us", "recipient": "sam"}),
        ("/internal/crm/customer_state_multi",
         {"phone_number": "861@c.us", "state": 3}),
        ("/internal/crm/sales_record_insert",
         {"phone_number": "861@c.us", "recipient": "sam"}),
        ("/internal/crm/legacy_state_sync",
         {"phone_number": "861@c.us"}),
    ]

    def setUp(self):
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def tearDown(self):
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def test_reject_bad_token(self):
        os.environ["CRM_INTERNAL_TOKEN"] = "secret"
        for path, payload in self.PATHS:
            with self.subTest(path=path):
                r = client.post(path, json=payload)
                self.assertEqual(r.status_code, 401, path)

    def test_require_identity(self):
        for path, payload in self.PATHS:
            with self.subTest(path=path):
                bad = dict(payload)
                bad["phone_number"] = "  "
                r = client.post(path, json=bad)
                self.assertFalse(r.json()["ok"], path)

    def test_legacy_state_sync_success(self):
        with patch.object(repo, "sync_legacy_state", AsyncMock(return_value=None)):
            r = client.post("/internal/crm/legacy_state_sync",
                            json={"phone_number": "861@c.us"})
        self.assertTrue(r.json()["ok"])

    def test_highseas_failure_not_silent(self):
        with patch.object(repo, "insert_highseas",
                          AsyncMock(side_effect=RuntimeError("db down"))):
            r = client.post("/internal/crm/highseas_insert",
                            json={"phone_number": "861@c.us",
                                  "recipient": "sam"})
        self.assertEqual(r.json(), {"ok": False, "reason": "write_failed"})


if __name__ == "__main__":
    unittest.main()
