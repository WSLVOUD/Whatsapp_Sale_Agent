"""Phase 13 · 13.1 CustomerRepository 单元测试（离线，不连数据库）。

覆盖：按手机号查询、ID 查询、存在性、创建、new_client 兼容写入、异常传播、
以及旧兼容入口 get_or_create_customer / insert_NewClient 的委托行为。
"""
import io
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
if _V2 not in sys.path:
    sys.path.insert(0, _V2)


class FakeCursor:
    def __init__(self, rows=None, lastrowid=0):
        self.executed = []
        self._rows = list(rows or [])
        self.lastrowid = lastrowid
        self.rowcount = 0

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))

    async def fetchone(self):
        return self._rows[0] if self._rows else None

    async def fetchall(self):
        return self._rows

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False

    def cursor(self, *args, **kwargs):
        return self._cursor

    async def commit(self):
        self.committed = True


class FakeCM:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


def _patch_db(cursor):
    conn = FakeConnection(cursor)
    return patch("repositories.customer.customer_repository.get_db_connection",
                 lambda: FakeCM(conn)), conn


class TestCustomerRepository(unittest.TestCase):
    def setUp(self):
        from repositories.customer.customer_repository import CustomerRepository
        self.repo = CustomerRepository()

    def test_get_id_by_phone_found(self):
        cur = FakeCursor(rows=[{"id": 7}])
        p, _ = _patch_db(cur)
        with p:
            import asyncio
            self.assertEqual(asyncio.run(self.repo.get_id_by_phone("861@c.us")), 7)
        self.assertIn("FROM customers", cur.executed[0][0])

    def test_get_id_by_phone_missing(self):
        cur = FakeCursor(rows=[])
        p, _ = _patch_db(cur)
        with p:
            import asyncio
            self.assertIsNone(asyncio.run(self.repo.get_id_by_phone("861@c.us")))

    def test_exists_by_phone(self):
        cur = FakeCursor(rows=[{"id": 3}])
        p, _ = _patch_db(cur)
        with p:
            import asyncio
            self.assertTrue(asyncio.run(self.repo.exists_by_phone("861@c.us")))

    def test_create_commits_and_returns_id(self):
        cur = FakeCursor(rows=[], lastrowid=42)
        p, conn = _patch_db(cur)
        with p:
            import asyncio
            cid = asyncio.run(self.repo.create("861@c.us", "sam", "N"))
        self.assertEqual(cid, 42)
        self.assertTrue(conn.committed)
        sql, params = cur.executed[0]
        self.assertIn("INSERT INTO customers", sql)
        self.assertEqual(params, ("861@c.us", "sam", "N"))

    def test_insert_legacy_new_client(self):
        cur = FakeCursor()
        p, conn = _patch_db(cur)
        with p:
            import asyncio
            asyncio.run(self.repo.insert_legacy_new_client("861@c.us"))
        self.assertTrue(conn.committed)
        self.assertIn("INSERT INTO new_client", cur.executed[0][0])

    def test_get_by_phone(self):
        cur = FakeCursor(rows=[{"id": 1, "pushname": "x"}])
        p, _ = _patch_db(cur)
        with p:
            import asyncio
            row = asyncio.run(self.repo.get_by_phone("861@c.us"))
        self.assertEqual(row["id"], 1)


class TestCompatEntrypoints(unittest.TestCase):
    def test_get_or_create_customer_existing(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        with patch.object(CustomerRepository, "get_id_by_phone", return_value=9):
            import asyncio
            self.assertEqual(
                asyncio.run(client_data.get_or_create_customer("861@c.us", "sam")), 9)

    def test_get_or_create_customer_creates(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        with patch.object(CustomerRepository, "get_id_by_phone", return_value=None), \
                patch.object(CustomerRepository, "create", return_value=11):
            import asyncio
            self.assertEqual(
                asyncio.run(client_data.get_or_create_customer("861@c.us", "sam", "N")), 11)

    def test_get_or_create_customer_error_returns_none(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        from pymysql import Error
        with patch.object(CustomerRepository, "get_id_by_phone",
                          side_effect=Error("db down")):
            import asyncio
            self.assertIsNone(asyncio.run(client_data.get_or_create_customer("861@c.us", "sam")))

    def test_insert_new_client_error_returns_false(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        with patch.object(CustomerRepository, "insert_legacy_new_client",
                          side_effect=RuntimeError("boom")):
            import asyncio
            self.assertFalse(asyncio.run(client_data.insert_NewClient("861@c.us")))

    def test_old_sql_removed_from_client_data(self):
        src = io.open(os.path.join(_V2, "common_func", "client_data.py"),
                      encoding="utf-8").read()
        self.assertNotIn("INSERT INTO customers (phone_number, recipient, pushname, time)", src)
        self.assertNotIn("INSERT INTO new_client (phone_number)", src)


if __name__ == "__main__":
    unittest.main()
