"""Phase 15 · 非 JSON 故障分型（Provider / CRM，纯离线）。

覆盖：
  * Provider 返回 HTML / 空 body 时 `wa_send` 的结果分类；
  * 非 JSON 结果经 `outbox_worker` 写回后的状态路由（unknown / failed / retryable）；
  * `CrmClient` 对 HTML / 空 body 抛 `CrmJsonError`，4xx/5xx 仍是 `CrmHttpError`；
  * CRM 返回非 JSON 时发送闸门 fail-closed，绝不把异常解释成“允许”。

所有外部 IO（HTTP、MySQL）都被替身接管，不连接真实服务。
"""
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

import httpx                                     # noqa: E402

from clients.crm_client import (                 # noqa: E402
    CrmClient, CrmClientError, CrmHttpError, CrmJsonError,
)
from dbmysql import outbox                        # noqa: E402
from dbmysql import outbox_worker as worker      # noqa: E402
from services import crm_state_service            # noqa: E402
from services import outbox_service               # noqa: E402
import wa_send                                    # noqa: E402
from wa_send import (                             # noqa: E402
    classify_http, send_whatsapp_text, send_whatsapp_text_detailed,
)

from . import fakes                               # noqa: E402

CHAT = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


class FakeResponse:
    """只实现 `wa_send` 会用到的两个属性。"""

    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text


def _provider_response(status_code, body):
    """返回一个记录调用次数的 requests.post 替身。"""
    calls = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return FakeResponse(status_code, body)

    return fake_post, calls


class TestWaSendNonJson(unittest.TestCase):
    def setUp(self):
        from services import send_guard
        self._guard = patch.object(
            send_guard, "check_real_send", lambda *a, **k: (True, "allowed"))
        self._guard.start()

    def tearDown(self):
        self._guard.stop()

    def _send(self, status_code, body):
        fake_post, calls = _provider_response(status_code, body)
        with patch.object(wa_send.requests, "post", fake_post):
            result = send_whatsapp_text_detailed(RECIPIENT, CHAT, "hello")
        return result, calls

    def test_html_200_is_unknown_non_json(self):
        result, calls = self._send(200, "<html>502 Bad Gateway</html>")
        self.assertEqual(len(calls), 1)
        self.assertFalse(result["ok"])
        self.assertEqual(result["outcome"], "unknown")
        self.assertEqual(result["provider_id"], "")
        self.assertTrue(result["error"].startswith("non_json:"))
        self.assertEqual(result["http_status"], 200)

    def test_html_200_wrapper_reports_no_provider_id(self):
        """Provider 回 200 但 body 不是 JSON：不能当 failed 重发，只能记 unknown。"""
        fake_post, _ = _provider_response(200, "<html>502</html>")
        with patch.object(wa_send.requests, "post", fake_post):
            ok, info = send_whatsapp_text(RECIPIENT, CHAT, "hello")
        self.assertTrue(ok)
        self.assertEqual(info, "ok:no_provider_id")

    def test_empty_200_body_is_unknown_without_provider_id(self):
        result, _ = self._send(200, "")
        self.assertEqual(result["outcome"], "unknown")
        self.assertEqual(result["provider_id"], "")
        self.assertEqual(result["error"], "no_provider_id")

    def test_html_502_is_retryable(self):
        result, _ = self._send(502, "<html>502 Bad Gateway</html>")
        self.assertEqual(result["outcome"], "retryable")
        self.assertEqual(result["http_status"], 502)
        self.assertIn("HTTP 502", result["error"])
        self.assertIn("<html>502 Bad Gateway</html>", result["error"])

    def test_empty_502_body_is_retryable(self):
        result, _ = self._send(502, "")
        self.assertEqual(result["outcome"], "retryable")
        self.assertIn("HTTP 502", result["error"])

    def test_html_404_is_failed_not_retryable(self):
        result, _ = self._send(404, "<html>404 Not Found</html>")
        self.assertEqual(result["outcome"], "failed")
        self.assertFalse(result["ok"])
        self.assertIn("HTTP 404", result["error"])


class TestCrmNonJson(unittest.IsolatedAsyncioTestCase):
    def _client(self, handler):
        return CrmClient(base_url="http://crm.test",
                         transport=httpx.MockTransport(handler))

    async def test_html_200_raises_crm_json_error(self):
        client = self._client(lambda r: httpx.Response(200, text="<html>502</html>"))
        try:
            with self.assertRaises(CrmJsonError) as ctx:
                await client.state(CHAT, RECIPIENT)
            self.assertIsNone(ctx.exception.status_code)
            self.assertIsInstance(ctx.exception, CrmClientError)
        finally:
            await client.close()

    async def test_empty_200_body_raises_crm_json_error(self):
        client = self._client(lambda r: httpx.Response(200, text=""))
        try:
            with self.assertRaises(CrmJsonError):
                await client.state(CHAT, RECIPIENT)
        finally:
            await client.close()

    async def test_html_502_is_http_error_not_json_error(self):
        client = self._client(lambda r: httpx.Response(502, text="<html>502</html>"))
        try:
            with self.assertRaises(CrmHttpError) as ctx:
                await client.state(CHAT, RECIPIENT)
            self.assertEqual(ctx.exception.status_code, 502)
            self.assertNotIsInstance(ctx.exception, CrmJsonError)
        finally:
            await client.close()

    async def test_non_json_ai_allowed_is_false(self):
        """`ai_allowed` 不能把拿不到 JSON 当成允许。"""
        client = self._client(lambda r: httpx.Response(200, text="<html>oops</html>"))
        try:
            self.assertFalse(await client.ai_allowed(CHAT, RECIPIENT))
        finally:
            await client.close()

    async def test_non_json_denies_ai_state(self):
        client = self._client(lambda r: httpx.Response(200, text="<html>oops</html>"))
        try:
            svc = crm_state_service.CrmStateService(client=client, mode="crm")
            reason = await svc.deny_reason(CHAT, RECIPIENT)
            self.assertEqual(reason, "ai_state_off")
        finally:
            await client.close()


class NonJsonOutboxBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_outbox(self.db)   # provider=None → 使用真实 wa_send
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    async def _enqueue(self, action):
        return await outbox_service.begin(
            "unified_text", INSTANCE, RECIPIENT, CHAT, "text",
            {"text": "hello", "source": "crm_manual"},
            business_action_id=action, dispatch="worker")

    async def _process_with_provider(self, status_code, body, action):
        prep = await self._enqueue(action)
        fake_post, calls = _provider_response(status_code, body)
        with patch.object(wa_send.requests, "post", fake_post):
            await worker.process_once()
        return prep, calls


class TestNonJsonOutboxRouting(NonJsonOutboxBase):
    async def test_html_200_routes_unknown_and_never_auto_retries(self):
        prep, calls = await self._process_with_provider(
            200, "<html>502 Bad Gateway</html>", "nonjson-unknown")
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_UNKNOWN)
        self.assertEqual(row["resolution_reason"], "provider_ambiguous")
        self.assertIn("non_json", row["last_error"])
        self.assertEqual(len(calls), 1)

        # UNKNOWN 必须人工核查：即使退避时间已到也不能再发
        from datetime import datetime, timedelta
        row["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
        self.assertFalse(await worker.process_once())
        self.assertEqual(len(self.db.outbox), 1)
        self.assertEqual(len(calls), 1)

    async def test_empty_200_routes_unknown(self):
        prep, _ = await self._process_with_provider(200, "", "nonjson-empty")
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_UNKNOWN)
        self.assertEqual(row["last_error"], "no_provider_id")

    async def test_html_502_routes_retry_wait(self):
        prep, _ = await self._process_with_provider(
            502, "<html>502 Bad Gateway</html>", "nonjson-502")
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_RETRY_WAIT)
        self.assertIsNotNone(row["next_attempt_at"])
        self.assertEqual(row["resolution_reason"], "provider_retryable")
        self.assertIn("HTTP 502", row["last_error"])

    async def test_html_404_routes_failed(self):
        prep, _ = await self._process_with_provider(
            404, "<html>404 Not Found</html>", "nonjson-404")
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_FAILED)
        self.assertEqual(row["provider_status"], "failed")
        self.assertIn("HTTP 404", row["last_error"])

    async def test_crm_json_error_fails_gate_closed(self):
        prep = await outbox_service.begin(
            "unified_text", INSTANCE, RECIPIENT, CHAT, "text",
            {"text": "hello", "source": "ai_reply"},
            business_action_id="nonjson-crm-gate", dispatch="worker")
        fake_post, calls = _provider_response(200, '{"sent":"true","id":"p1"}')
        with patch.object(crm_state_service.CrmStateService, "ai_state",
                          side_effect=CrmJsonError("invalid json response")), \
             patch.object(wa_send.requests, "post", fake_post):
            await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_FAILED)
        self.assertIn("ai_gate_denied:gate_error", row["last_error"])
        self.assertEqual(calls, [], "CRM 返回非 JSON 时必须拒绝发送")


if __name__ == "__main__":
    unittest.main(verbosity=2)
