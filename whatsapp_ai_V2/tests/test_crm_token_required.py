"""Phase 8 Batch 2 §7.5：6001 内部 Token 强制模式。"""
import os
import sys
import unittest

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

from api.crm_internal_write import crm_write_router  # noqa: E402


class TestCrmTokenRequired(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(crm_write_router)
        self.client = TestClient(app)
        self.body = {"phone_number": "861", "recipient": "e", "enabled": 1}

    def test_required_but_not_configured(self):
        os.environ["CRM_INTERNAL_TOKEN_REQUIRED"] = "1"
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        try:
            r = self.client.post("/internal/crm/ai_state", json=self.body)
            self.assertEqual(r.status_code, 503)
        finally:
            os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def test_wrong_token(self):
        os.environ["CRM_INTERNAL_TOKEN"] = "secret"
        try:
            r = self.client.post("/internal/crm/ai_state", json=self.body,
                                 headers={"X-Internal-Token": "wrong"})
            self.assertEqual(r.status_code, 401)
        finally:
            os.environ.pop("CRM_INTERNAL_TOKEN", None)


if __name__ == "__main__":
    unittest.main()
