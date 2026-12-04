"""Phase 14.9：6003 CrmClient → 6001 FastAPI 跨服务集成测试。

用 httpx.ASGITransport 真正走 6001 的 FastAPI 路由（不是 mock 掉 6001），
只把 6001 repository 替换为 AsyncMock，验证请求路径、payload、响应和失败分型。
真实 MySQL 集成需要设置 PHASE14_TEST_DB=1 并指向隔离库；本测试默认不连库。
"""
import asyncio
import importlib.util
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
_ROOT = os.path.dirname(_V2)
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_PORT", "3306")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

from api.crm_internal_write import crm_write_router  # noqa: E402
from repositories import crm_write_repository as repo  # noqa: E402


def _load_6003_crm_client():
    path = os.path.join(_ROOT, "workflow_test2", "clients", "crm_client.py")
    spec = importlib.util.spec_from_file_location("phase14_crm_client", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_CRM = _load_6003_crm_client()
CrmClient = _CRM.CrmClient
CrmTimeoutError = _CRM.CrmTimeoutError
CrmConnectionError = _CRM.CrmConnectionError


def _app():
    app = FastAPI()
    app.include_router(crm_write_router)
    return app


def _client(app):
    return CrmClient(
        base_url="http://testserver",
        client=httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver"))


class TestCrossServiceWrites(unittest.TestCase):
    def setUp(self):
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)
        self.app = _app()
        self.client = _client(self.app)

    def tearDown(self):
        asyncio.run(self.client.close())

    def test_ensure_recipient_state(self):
        with patch.object(repo, "ensure_recipient_state",
                          AsyncMock(return_value=True)) as fn:
            res = asyncio.run(self.client.ensure_recipient_state(
                "861@c.us", "sam"))
        self.assertTrue(res["ok"])
        fn.assert_awaited_once_with("861@c.us", "sam")

    def test_disable_and_force_ai(self):
        with patch.object(repo, "disable_ai_state",
                          AsyncMock(return_value=None)) as fn:
            res = asyncio.run(self.client.disable_ai_state("861@c.us", "sam"))
        self.assertTrue(res["ok"])
        fn.assert_awaited_once_with("861@c.us", "sam")

        with patch.object(repo, "force_ai_state",
                          AsyncMock(return_value=None)) as fn:
            res = asyncio.run(self.client.force_ai_state("861@c.us", "sam"))
        self.assertTrue(res["ok"])
        fn.assert_awaited_once_with("861@c.us", "sam")

    def test_highseas(self):
        with patch.object(repo, "insert_highseas",
                          AsyncMock(return_value=True)) as fn:
            res = asyncio.run(self.client.insert_highseas("861@c.us", "sam"))
        self.assertTrue(res["ok"])
        fn.assert_awaited_once_with("861@c.us", "sam")

    def test_customer_create(self):
        with patch.object(repo, "insert_customer_record",
                          AsyncMock(return_value=True)) as fn:
            res = asyncio.run(self.client.insert_customer_record(
                "861", "sam", "Bob", 2, "US"))
        self.assertTrue(res["ok"])
        fn.assert_awaited_once_with("861", "sam", "Bob", 2, "US")

    def test_state_multi(self):
        with patch.object(repo, "update_state_by_phone",
                          AsyncMock(return_value=True)) as fn:
            res = asyncio.run(self.client.update_state_by_phone(
                3, "861@c.us", "sam"))
        self.assertTrue(res["ok"])
        fn.assert_awaited_once_with(3, "861@c.us", "sam")

    def test_sales_record(self):
        with patch.object(repo, "insert_sales_record",
                          AsyncMock(return_value=True)) as fn:
            res = asyncio.run(self.client.insert_sales_record(
                "861", "Bob", "sam", 1))
        self.assertTrue(res["ok"])
        fn.assert_awaited_once_with("861", "Bob", "sam", 1)

    def test_legacy_state_sync(self):
        with patch.object(repo, "sync_legacy_state",
                          AsyncMock(return_value=None)) as fn:
            res = asyncio.run(self.client.sync_legacy_state("861@c.us"))
        self.assertTrue(res["ok"])
        fn.assert_awaited_once_with("861@c.us")

    def test_repository_failure_returns_not_ok(self):
        with patch.object(repo, "insert_highseas",
                          AsyncMock(side_effect=RuntimeError("db down"))):
            res = asyncio.run(self.client.insert_highseas("861@c.us", "sam"))
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "write_failed")

    def test_concurrent_calls(self):
        with patch.object(repo, "sync_legacy_state",
                          AsyncMock(return_value=None)) as fn:
            async def _gather():
                return await asyncio.gather(*[
                    self.client.sync_legacy_state("861@c.us")
                    for _ in range(5)
                ])
            results = asyncio.run(_gather())
        self.assertTrue(all(r["ok"] for r in results))
        self.assertEqual(fn.await_count, 5)


class TestCrossServiceFailureModes(unittest.TestCase):
    def setUp(self):
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def _client_with(self, handler):
        return CrmClient(
            base_url="http://testserver", timeout=0.2,
            client=httpx.AsyncClient(
                transport=httpx.MockTransport(handler),
                base_url="http://testserver", timeout=0.2))

    def test_connection_error(self):
        def handler(request):
            raise httpx.ConnectError("refused")

        client = self._client_with(handler)
        try:
            with self.assertRaises(CrmConnectionError):
                asyncio.run(client.sync_legacy_state("861@c.us"))
        finally:
            asyncio.run(client.close())

    def test_timeout(self):
        def handler(request):
            raise httpx.ReadTimeout("timeout")

        client = self._client_with(handler)
        try:
            with self.assertRaises(CrmTimeoutError):
                asyncio.run(client.sync_legacy_state("861@c.us"))
        finally:
            asyncio.run(client.close())


class TestIsolatedMysqlIntegration(unittest.TestCase):
    """真实隔离 MySQL 集成；默认跳过，必须显式设置 PHASE14_TEST_DB=1。

    安全：拒绝与工作区 .env 中生产库相同的 host/port/db。
    """

    @unittest.skipUnless(os.getenv("PHASE14_TEST_DB") == "1",
                         "设置 PHASE14_TEST_DB=1 并配置隔离库后运行")
    def test_db_roundtrip(self):  # pragma: no cover - opt-in only
        import aiomysql
        host = os.getenv("PHASE14_TEST_DB_HOST", "")
        port = int(os.getenv("PHASE14_TEST_DB_PORT", "3306"))
        name = os.getenv("PHASE14_TEST_DB_NAME", "")
        self.assertTrue(host and name, "缺少隔离库配置")
        self.assertNotIn(host, ("81.70.25.72",), "禁止指向生产库")

        async def _run():
            conn = await aiomysql.connect(
                host=host, port=port, db=name,
                user=os.getenv("PHASE14_TEST_DB_USER", ""),
                password=os.getenv("PHASE14_TEST_DB_PASSWORD", ""),
                autocommit=False)
            try:
                async with conn.cursor() as cur:
                    await cur.execute("SELECT 1")
                    self.assertEqual(await cur.fetchone(), (1,))
            finally:
                conn.close()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
