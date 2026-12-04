"""Phase 7 · Batch 1：6001 CRM 内部写接口契约测试。"""
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_S1 = os.path.dirname(_HERE)
if _S1 not in sys.path:
    sys.path.insert(0, _S1)

os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_PORT", "3306")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.crm_internal_write import crm_write_router  # noqa: E402
from repositories import crm_write_repository as repo  # noqa: E402
from repositories import customer_state_repository as state_repo  # noqa: E402
from services.customer_transfer_service import CustomerTransferService  # noqa: E402
from services.crm_write_service import CrmWriteService  # noqa: E402

app = FastAPI()
app.include_router(crm_write_router)
client = TestClient(app)


class TestWriteEndpoints(unittest.TestCase):
    def test_ai_state_ok(self):
        with patch.object(repo, "set_ai_state", AsyncMock(return_value=True)):
            r = client.post("/internal/crm/ai_state", json={
                "phone_number": "861@c.us", "recipient": "ethan", "enabled": 1})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])

    def test_ai_state_rejected(self):
        with patch.object(repo, "set_ai_state", AsyncMock(return_value=False)):
            r = client.post("/internal/crm/ai_state", json={
                "phone_number": "861@c.us", "recipient": "ethan", "enabled": 1})
        self.assertFalse(r.json()["ok"])
        self.assertEqual(r.json()["reason"], "rejected")

    def test_ai_state_no_identity(self):
        r = client.post("/internal/crm/ai_state", json={"phone_number": " "})
        self.assertFalse(r.json()["ok"])

    def test_agent_mode_invalid(self):
        r = client.post("/internal/crm/agent_mode", json={
            "phone_number": "861", "recipient": "ethan", "mode": "bogus"})
        self.assertFalse(r.json()["ok"])

    def test_agent_mode_ok(self):
        with patch.object(repo, "set_agent_mode", AsyncMock(return_value=True)):
            r = client.post("/internal/crm/agent_mode", json={
                "phone_number": "861", "recipient": "ethan", "mode": "followup"})
        self.assertTrue(r.json()["ok"])

    def test_followup_requires_profile(self):
        with patch.object(repo, "set_followup_state", AsyncMock(return_value=False)):
            r = client.post("/internal/crm/followup_state", json={
                "phone_number": "861", "recipient": "ethan", "enabled": 1})
        self.assertFalse(r.json()["ok"])

    def test_customer_info(self):
        with patch.object(repo, "update_client_info",
                          AsyncMock(return_value=(True, "success"))):
            r = client.post("/internal/crm/customer_info", json={
                "phone_number": "861", "user_info": "x", "tool_mode": True})
        self.assertTrue(r.json()["ok"])

    def test_customer_info_not_found(self):
        with patch.object(repo, "update_client_info",
                          AsyncMock(return_value=(False, "not_found"))):
            r = client.post("/internal/crm/customer_info", json={"phone_number": "861"})
        self.assertFalse(r.json()["ok"])
        self.assertEqual(r.json()["reason"], "not_found")

    def test_transfer(self):
        with patch.object(CustomerTransferService, "transfer_customer",
                          AsyncMock(return_value={"ok": True})):
            r = client.post("/internal/crm/transfer", json={
                "phone_number": "861", "recipient": "johnny", "state": 0})
        self.assertTrue(r.json()["ok"])

    def test_transfer_invalid(self):
        r = client.post("/internal/crm/transfer", json={
            "phone_number": "861", "recipient": ""})
        self.assertFalse(r.json()["ok"])

    def test_takeover_set_and_clear(self):
        with patch.object(state_repo, "set_takeover", AsyncMock(return_value=True)), \
                patch.object(state_repo, "clear_takeover", AsyncMock(return_value=True)):
            a = client.post("/internal/crm/takeover", json={
                "phone_number": "861", "recipient": "ethan", "action": "set"})
            b = client.post("/internal/crm/takeover", json={
                "phone_number": "861", "recipient": "ethan", "action": "clear"})
        self.assertTrue(a.json()["ok"])
        self.assertTrue(b.json()["ok"])

    def test_write_failure_not_silent(self):
        with patch.object(repo, "set_ai_state",
                          AsyncMock(side_effect=RuntimeError("db down"))):
            r = client.post("/internal/crm/ai_state", json={
                "phone_number": "861", "recipient": "ethan", "enabled": 1})
        self.assertFalse(r.json()["ok"])
        self.assertEqual(r.json()["reason"], "write_failed")

    def test_token_enforced(self):
        os.environ["CRM_INTERNAL_TOKEN"] = "secret"
        try:
            r = client.post("/internal/crm/card", json={"phone_number": "861"})
            self.assertEqual(r.status_code, 401)
        finally:
            os.environ.pop("CRM_INTERNAL_TOKEN", None)

    def test_post_deal_stage(self):
        with patch.object(repo, "set_post_deal_stage", AsyncMock(return_value=True)):
            r = client.post("/internal/crm/post_deal_stage", json={
                "phone_number": "861", "stage": 2})
        self.assertTrue(r.json()["ok"])

    def test_customer_profile_upsert(self):
        with patch.object(CrmWriteService, "set_customer_profile",
                          AsyncMock(return_value=True)) as up:
            r = client.post("/internal/crm/customer_profile", json={
                "phone_number": "861", "profile_type": "silent",
                "confidence": 0.9, "msg_count": 5})
        self.assertTrue(r.json()["ok"])
        up.assert_awaited_once()

    def test_customer_profile_touch_only(self):
        with patch.object(CrmWriteService, "set_customer_profile",
                          AsyncMock(return_value=True)) as up:
            r = client.post("/internal/crm/customer_profile", json={
                "phone_number": "861", "msg_count": 3})
        self.assertTrue(r.json()["ok"])
        self.assertEqual(up.call_args.args[1], "")

    def test_customer_profile_invalid(self):
        r = client.post("/internal/crm/customer_profile", json={
            "phone_number": "861"})
        self.assertFalse(r.json()["ok"])
        self.assertEqual(r.json()["reason"], "invalid_param")

    def test_customer_profile_failure(self):
        from services.crm_write_service import CrmWriteFailed
        with patch.object(CrmWriteService, "set_customer_profile",
                          AsyncMock(side_effect=CrmWriteFailed("write_failed"))):
            r = client.post("/internal/crm/customer_profile", json={
                "phone_number": "861", "profile_type": "silent"})
        self.assertFalse(r.json()["ok"])
        self.assertEqual(r.json()["reason"], "write_failed")


if __name__ == "__main__":
    unittest.main()
