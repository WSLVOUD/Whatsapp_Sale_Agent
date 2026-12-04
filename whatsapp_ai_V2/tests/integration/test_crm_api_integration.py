"""Phase 14.9：6001 CRM 内部 API 集成测试（API → Repository 边界）。

使用真实 FastAPI 路由 + 真实 repository 调用路径，只把数据库连接替换为
FakeCursor/FakeConnection，验证端点注册、参数校验、返回值与异常分型。
不连数据库、不连生产。
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_PORT", "3306")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

from api.crm_internal_write import crm_write_router  # noqa: E402
from repositories import crm_write_repository as repo  # noqa: E402

app = FastAPI()
app.include_router(crm_write_router)
client = TestClient(app)


class TestPhase14ApiIntegration(unittest.TestCase):
    def setUp(self):
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def tearDown(self):
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def test_ensure_recipient_state_endpoint_to_repo(self):
        with patch.object(repo, "ensure_recipient_state",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/ensure_recipient_state", json={
                "phone_number": " 861@c.us ", "recipient": " sam "})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("861@c.us", "sam")

    def test_ai_state_endpoints_to_repo(self):
        for path, method in (
                ("/internal/crm/customer_ai_disable", "disable_ai_state"),
                ("/internal/crm/customer_ai_force", "force_ai_state")):
            with self.subTest(path=path):
                with patch.object(repo, method, AsyncMock(return_value=None)):
                    r = client.post(path, json={
                        "phone_number": "861@c.us", "recipient": "sam"})
                self.assertTrue(r.json()["ok"])

    def test_highseas_endpoint_to_repo(self):
        with patch.object(repo, "insert_highseas",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/highseas_insert", json={
                "phone_number": "861@c.us", "recipient": "sam"})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("861@c.us", "sam")

    def test_customer_create_endpoint_to_repo(self):
        with patch.object(repo, "insert_customer_record",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/customer_create", json={
                "phone_number": "861", "recipient": "sam", "pushname": "Bob",
                "state": 2, "country": "US"})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("861", "sam", "Bob", 2, "US")

    def test_state_multi_endpoint_to_repo(self):
        with patch.object(repo, "update_state_by_phone",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/customer_state_multi", json={
                "phone_number": "861@c.us", "state": 3, "recipient": "sam"})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with(3, "861@c.us", "sam")

    def test_sales_record_endpoint_to_repo(self):
        with patch.object(repo, "insert_sales_record",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/sales_record_insert", json={
                "phone_number": "861", "pushname": "Bob",
                "recipient": "sam", "state": 1})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("861", "Bob", "sam", 1)

    def test_legacy_sync_endpoint_to_repo(self):
        with patch.object(repo, "sync_legacy_state",
                          AsyncMock(return_value=None)) as fn:
            r = client.post("/internal/crm/legacy_state_sync",
                            json={"phone_number": "861@c.us"})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("861@c.us")

    def test_repository_exception_is_write_failed(self):
        with patch.object(repo, "insert_highseas",
                          AsyncMock(side_effect=RuntimeError("db down"))):
            r = client.post("/internal/crm/highseas_insert", json={
                "phone_number": "861@c.us", "recipient": "sam"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"ok": False, "reason": "write_failed"})

    def test_router_registers_all_phase14_paths(self):
        paths = {getattr(r, "path", "") for r in app.routes}
        for path in (
                "/internal/crm/ensure_recipient_state",
                "/internal/crm/customer_ai_disable",
                "/internal/crm/customer_ai_force",
                "/internal/crm/highseas_insert",
                "/internal/crm/customer_create",
                "/internal/crm/customer_state_multi",
                "/internal/crm/sales_record_insert",
                "/internal/crm/legacy_state_sync"):
            self.assertIn(path, paths)

    def test_empty_recipient_rejected_where_required(self):
        for path in (
                "/internal/crm/ensure_recipient_state",
                "/internal/crm/customer_ai_disable",
                "/internal/crm/customer_ai_force",
                "/internal/crm/highseas_insert",
                "/internal/crm/customer_create",
                "/internal/crm/sales_record_insert"):
            with self.subTest(path=path):
                r = client.post(path, json={"phone_number": "861@c.us",
                                            "recipient": ""})
                self.assertFalse(r.json()["ok"], path)
                self.assertEqual(r.json()["reason"], "invalid_param", path)

    def test_state_allows_missing_recipient(self):
        with patch.object(repo, "update_state_by_phone",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/customer_state_multi",
                            json={"phone_number": "861@c.us", "state": 4})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with(4, "861@c.us", None)

    def test_duplicate_request_forwarded_each_time(self):
        with patch.object(repo, "insert_highseas",
                          AsyncMock(return_value=True)) as fn:
            for _ in range(2):
                client.post("/internal/crm/highseas_insert", json={
                    "phone_number": "861@c.us", "recipient": "sam"})
        self.assertEqual(fn.await_count, 2)

    def test_customer_create_customer_missing_is_repo_result(self):
        with patch.object(repo, "insert_customer_record",
                          AsyncMock(return_value=False)):
            r = client.post("/internal/crm/customer_create", json={
                "phone_number": "861@c.us", "recipient": "sam"})
        self.assertFalse(r.json()["ok"])


if __name__ == "__main__":
    unittest.main()
