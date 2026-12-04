"""Phase 21 第二批：Repository 独立性、连接注入与异常语义测试（离线）。

覆盖计划 §5.1：

* Repository 不依赖 FastAPI / API / Service / client_data；
* 显式注入的连接工厂被所有方法使用（不再回落全局连接）；
* 数据访问异常向上传递，且 Repository 不再抛 HTTPException；
* 模块级 Repository 可通过 db_infra 全局工厂注入。
"""
import ast
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

_REPO_DIR = os.path.join(_SERVICE, "repositories")


def _repo_files():
    for base, dirs, names in os.walk(_REPO_DIR):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in names:
            if name.endswith(".py"):
                yield os.path.join(base, name)


class FakeCursor:
    def __init__(self, rows=None, affected=1):
        self.executed = []
        self._rows = list(rows or [])
        self.lastrowid = 1
        self.rowcount = affected

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))
        return self.rowcount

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


class TestRepositoryIndependence(unittest.TestCase):
    def test_no_forbidden_imports(self):
        forbidden = {"fastapi", "starlette", "api", "services", "agent_runtime"}
        offenders = []
        for path in _repo_files():
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                for name in names:
                    if name.split(".")[0] in forbidden:
                        offenders.append(f"{os.path.relpath(path, _SERVICE)}:{node.lineno}:{name}")
        self.assertEqual(offenders, [], f"Repository 出现越层依赖: {offenders}")

    def test_no_client_data_dependency(self):
        offenders = []
        for path in _repo_files():
            with open(path, encoding="utf-8") as f:
                for i, line in enumerate(f, 1):
                    if "common_func.client_data" in line and line.lstrip().startswith(("import", "from")):
                        offenders.append(f"{os.path.relpath(path, _SERVICE)}:{i}")
        self.assertEqual(offenders, [], f"Repository 仍依赖 client_data: {offenders}")

    def test_only_db_infra_provides_connection(self):
        for path in _repo_files():
            with open(path, encoding="utf-8") as f:
                src = f.read()
            if "get_db_connection" in src:
                self.assertTrue(
                    "common_func.db_infra" in src or "from common_func import db_infra" in src,
                    f"{os.path.relpath(path, _SERVICE)} 的连接来源不是 db_infra")


class TestConnectionInjection(unittest.TestCase):
    def setUp(self):
        from repositories.customer.customer_repository import CustomerRepository
        self.CustomerRepository = CustomerRepository
        self.cursor = FakeCursor(rows=[{"id": 7, "phone_number": "861@c.us"}])
        self.conn = FakeConnection(self.cursor)
        self.calls = []

        def factory():
            self.calls.append(1)
            return FakeCM(self.conn)

        self.repo = CustomerRepository(connection_factory=factory)

    def test_injected_factory_is_used(self):
        self.assertEqual(asyncio.run(self.repo.get_id_by_phone("861@c.us")), 7)
        self.assertTrue(self.calls, "方法未使用注入的连接工厂")

    def test_no_global_fallback_when_injected(self):
        with patch("repositories.customer.customer_repository.get_db_connection",
                   side_effect=AssertionError("回落到全局连接")):
            asyncio.run(self.repo.get_id_by_phone("861@c.us"))
            asyncio.run(self.repo.exists_by_phone("861@c.us"))
        self.assertTrue(self.calls)

    def test_new_instance_without_factory_uses_module_default(self):
        repo = self.CustomerRepository()
        with patch("repositories.customer.customer_repository.get_db_connection",
                   return_value=FakeCM(self.conn)) as default:
            asyncio.run(repo.get_id_by_phone("861@c.us"))
        self.assertTrue(default.called)

    def test_transaction_commit_preserved(self):
        asyncio.run(self.repo.create("861@c.us", "johnny", "N"))
        self.assertTrue(self.conn.committed)

    def test_entity_not_found_is_domain_exception(self):
        from repositories.exceptions import EntityNotFoundError
        from fastapi import HTTPException
        empty = FakeCursor(rows=[])
        repo = self.CustomerRepository(connection_factory=lambda: FakeCM(FakeConnection(empty)))
        with self.assertRaises(EntityNotFoundError):
            asyncio.run(repo.update_with_sales(9, {"pushname": "N"}, {}))
        self.assertFalse(issubclass(EntityNotFoundError, HTTPException))


class TestModuleLevelRepositoryInjection(unittest.TestCase):
    def test_db_infra_global_factory(self):
        from common_func import db_infra

        cursor = FakeCursor(rows=[{"total": 0}])
        conn = FakeConnection(cursor)
        db_infra.set_connection_factory(lambda: FakeCM(conn))
        try:
            from repositories.business_repository import BusinessRepository
            total, rows = asyncio.run(BusinessRepository().query_page(1, 10))
            self.assertEqual(total, 0)
            self.assertIsInstance(rows, list)
        finally:
            db_infra.set_connection_factory(None)


if __name__ == "__main__":
    unittest.main()
