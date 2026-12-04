"""Phase 13：6003 `transfer_customer` 委托 6001 内部 API 的测试。

不连数据库、不连 6001：monkeypatch `CrmClient` 的写方法，验证：
- 6003 不再直写数据库（`db` 被替换为直接报错）；
- 成功时返回原 dict 结构（ok/phone/recipient/state/各计数键），
  6001 未返回计数时计数键为 0；
- 6001 返回 ok=False、网络错误、非 dict 响应时 ok=False 且不向上抛；
- 参数空值不发起 HTTP 调用；
- `CrmClient.transfer` 打的是 POST /internal/crm/transfer 且 payload 正确。
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("AUTH_SECRET_KEY", "test-secret")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from clients.crm_client import (                          # noqa: E402
    CrmClient, CrmConnectionError, CrmHttpError, CrmTimeoutError,
)
from dbmysql.repositories import customer_repository as repo  # noqa: E402

_COUNT_KEYS = ("customers", "sales_deleted", "sales", "contacts_deleted",
               "states_deleted", "states", "highseas_deleted")


def _forbid_db(*args, **kwargs):
    raise AssertionError("Phase 13 后 transfer_customer 不应再直接访问数据库")


class _Base(unittest.TestCase):
    def setUp(self):
        self._db_patch = patch.object(repo, "db", _forbid_db)
        self._db_patch.start()

    def tearDown(self):
        self._db_patch.stop()

    def _run(self, fake, phone="861@c.us", recipient="johnny", state=0):
        calls = []

        async def fake_transfer(self, p, r, s=0):
            calls.append((p, r, s))
            return fake()

        with patch.object(CrmClient, "transfer", fake_transfer):
            result = asyncio.run(repo.transfer_customer(phone, recipient, state))
        return result, calls


class TestTransferDelegatesToCrm(_Base):
    def test_success_delegates_with_args(self):
        result, calls = self._run(lambda: {"ok": True})
        self.assertEqual(calls, [("861@c.us", "johnny", 0)])
        self.assertTrue(result["ok"])

    def test_state_is_passed_through(self):
        _result, calls = self._run(lambda: {"ok": True}, state=3)
        self.assertEqual(calls, [("861@c.us", "johnny", 3)])

    def test_phone_and_recipient_are_stripped(self):
        result, calls = self._run(lambda: {"ok": True},
                                  phone=" 861@c.us ", recipient=" johnny ")
        self.assertEqual(calls, [("861@c.us", "johnny", 0)])
        self.assertEqual(result["phone"], "861@c.us")
        self.assertEqual(result["recipient"], "johnny")

    def test_success_keeps_original_result_shape(self):
        result, _ = self._run(lambda: {"ok": True})
        for key in ("ok", "phone", "recipient", "state") + _COUNT_KEYS:
            self.assertIn(key, result)
        self.assertEqual(result["phone"], "861@c.us")
        self.assertEqual(result["recipient"], "johnny")
        self.assertEqual(result["state"], 0)
        for key in _COUNT_KEYS:
            self.assertEqual(result[key], 0, key)

    def test_counts_pass_through_when_6001_returns_them(self):
        payload = {"ok": True, "customers": 1, "sales_deleted": 2, "sales": 1,
                   "contacts_deleted": 3, "states_deleted": 4, "states": 1,
                   "highseas_deleted": 5}
        result, _ = self._run(lambda: payload)
        self.assertTrue(result["ok"])
        for key in _COUNT_KEYS:
            self.assertEqual(result[key], payload[key], key)

    def test_bad_count_values_fall_back_to_zero(self):
        result, _ = self._run(lambda: {"ok": True, "customers": "x"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["customers"], 0)

    def test_rejected_returns_ok_false_with_reason(self):
        result, _ = self._run(lambda: {"ok": False, "reason": "rejected"})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "rejected")

    def test_rejected_with_error_keeps_error_text(self):
        result, _ = self._run(lambda: {"ok": False, "error": "db down"})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "db down")

    def test_non_dict_response_returns_ok_false(self):
        result, _ = self._run(lambda: None)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "invalid crm response")

    def test_http_error_returns_ok_false_not_raise(self):
        def boom():
            raise CrmHttpError("HTTP 500", status_code=500)

        result, _ = self._run(boom)
        self.assertFalse(result["ok"])
        self.assertIn("HTTP 500", result["error"])

    def test_timeout_returns_ok_false_not_raise(self):
        def boom():
            raise CrmTimeoutError("timeout")

        result, _ = self._run(boom)
        self.assertFalse(result["ok"])

    def test_connection_error_returns_ok_false_not_raise(self):
        def boom():
            raise CrmConnectionError("refused")

        result, _ = self._run(boom)
        self.assertFalse(result["ok"])

    def test_empty_phone_or_recipient_no_http(self):
        async def fake_transfer(*args, **kwargs):
            raise AssertionError("参数非法时不应调用 6001")

        with patch.object(CrmClient, "transfer", fake_transfer):
            a = asyncio.run(repo.transfer_customer("", "johnny", 0))
            b = asyncio.run(repo.transfer_customer("861@c.us", "  ", 0))
        self.assertFalse(a["ok"])
        self.assertFalse(b["ok"])
        self.assertIn("不能为空", a["error"])


class TestCrmClientTransferPayload(unittest.TestCase):
    def test_transfer_posts_expected_payload(self):
        sent = {}

        async def fake_request(self, method, path, params=None, json=None,
                               retries=0):
            sent.update(method=method, path=path, payload=json)
            return {"ok": True}

        with patch.object(CrmClient, "_request", fake_request):
            asyncio.run(repo._get_crm_client().transfer("861@c.us", "johnny", 2))

        self.assertEqual(sent["method"], "POST")
        self.assertEqual(sent["path"], "/internal/crm/transfer")
        self.assertEqual(sent["payload"],
                         {"phone_number": "861@c.us", "recipient": "johnny",
                          "state": 2})


if __name__ == "__main__":
    unittest.main()
