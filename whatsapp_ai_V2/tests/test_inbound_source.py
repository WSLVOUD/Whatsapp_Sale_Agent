"""Phase 8 Batch 3：会话来源标识与消息状态映射测试。"""
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_S1 = os.path.dirname(_HERE)
if _S1 not in sys.path:
    sys.path.insert(0, _S1)

os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

# 6001 测试进程可能已被其它用例把 workflow_test2 插到 sys.path[0]，
# 这里显式按文件路径注册 6001 的实现，避免同名 services 包冲突。
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "services.inbound_source_service",
    os.path.join(_S1, "services", "inbound_source_service.py"))
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
sys.modules["services.inbound_source_service"] = _mod

from services.inbound_source_service import (  # noqa: E402
    CUSTOMER_INITIATED, SALES_INITIATED, SYSTEM_INITIATED, UNKNOWN,
    classify_source, map_status,
)
from api.crm_internal import crm_internal_router  # noqa: E402


class TestStatusMap(unittest.TestCase):
    def test_all_states(self):
        self.assertEqual(map_status("received"), "PERSISTED")
        self.assertEqual(map_status("received", persisted=False), "RECEIVED")
        self.assertEqual(map_status("processing"), "CLAIMED")
        self.assertEqual(map_status("processed"), "SUCCEEDED")
        self.assertEqual(map_status("retry_wait"), "RETRY_PENDING")
        self.assertEqual(map_status("failed"), "DEAD_LETTER")
        self.assertEqual(map_status("ignored"), "IGNORED")
        self.assertEqual(map_status("other"), "UNKNOWN")


class TestClassifySource(unittest.TestCase):
    def test_customer(self):
        self.assertEqual(classify_source(False), CUSTOMER_INITIATED)

    def test_sales_from_me_with_author(self):
        self.assertEqual(classify_source(True, author="device-lid"),
                         SALES_INITIATED)

    def test_system_from_me_without_author(self):
        self.assertEqual(classify_source(True, author=""), SYSTEM_INITIATED)

    def test_sales_initiated_conversation(self):
        self.assertEqual(classify_source(False, takeover_reason="human_initiated"),
                         SALES_INITIATED)

    def test_ack_is_system(self):
        self.assertEqual(classify_source(False, event_type="message_ack"),
                         SYSTEM_INITIATED)

    def test_unknown_is_not_inferred(self):
        self.assertNotEqual(UNKNOWN, CUSTOMER_INITIATED)


class TestConversationSourceEndpoint(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(crm_internal_router)
        self.client = TestClient(app)

    def test_ok(self):
        async def fake(*a, **k):
            return {"source": SALES_INITIATED, "reason": "human_initiated"}

        with patch("services.inbound_source_service.classify", fake):
            r = self.client.get("/internal/crm/conversation_source",
                                params={"phone_number": "861",
                                        "recipient": "ethan"})
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["source"], SALES_INITIATED)

    def test_missing_identity(self):
        r = self.client.get("/internal/crm/conversation_source",
                            params={"phone_number": ""})
        self.assertFalse(r.json()["ok"])
        self.assertEqual(r.json()["reason"], "no_identity")

    def test_lookup_failure(self):
        with patch("services.inbound_source_service.classify",
                   AsyncMock(side_effect=RuntimeError("db"))):
            r = self.client.get("/internal/crm/conversation_source",
                                params={"phone_number": "861"})
        self.assertFalse(r.json()["ok"])
        self.assertEqual(r.json()["reason"], "lookup_failed")


if __name__ == "__main__":
    unittest.main()
