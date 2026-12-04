"""Phase 13：agent_mode / followup_state / profile_confirm / pinned 写走 6001。

不连数据库、不连 6001：mock `CrmClient` 的写方法，验证：
- agent_mode / followup_state / profile_confirm / pinned 在能确定唯一 recipient 时
  全部走 CrmClient → HTTP 分支，不再直写 6003 的 CRM 表；
- 成功返回 True，业务拒绝/网络失败一律返回 False，不向上抛；
- 6001 不支持的“无唯一 recipient 时全局更新”旧语义保留原直写兜底；
- CrmClient 的 4 个写方法打到正确的内部路由与参数。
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
from dbmysql import caozuo                                # noqa: E402
from dbmysql import state_helpers                         # noqa: E402
from dbmysql.repositories import customer_repository as crepo  # noqa: E402
from dbmysql.repositories import followup_repository as frepo  # noqa: E402


def _forbid_db(*args, **kwargs):
    raise AssertionError("Phase 13 后写路径不应再直接访问 6003 数据库")


class _Base(unittest.TestCase):
    def setUp(self):
        # 每个用例用干净的懒加载单例，避免跨测试串状态。
        # 用 object.__new__ 跳过 httpx.AsyncClient 构造（否则每个用例多花约 1s）。
        frepo._CRM_CLIENT = object.__new__(CrmClient)
        crepo._CRM_CLIENT = object.__new__(CrmClient)

    def tearDown(self):
        frepo._CRM_CLIENT = None
        crepo._CRM_CLIENT = None


class TestFollowupRepositoryProfileConfirm(_Base):
    def _run(self, fake, confirmed=1):
        calls = []

        async def fake_set(self, phone, value):
            calls.append((phone, value))
            return fake()

        with patch.object(CrmClient, "set_profile_confirmed", fake_set), \
                patch.object(frepo, "db", _forbid_db):
            ok = asyncio.run(frepo.set_profile_confirmed("861@c.us", confirmed))
        return ok, calls

    def test_success_returns_true_and_calls_api(self):
        ok, calls = self._run(lambda: {"ok": True})
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", 1)])

    def test_confirmed_zero_passes_zero(self):
        ok, calls = self._run(lambda: {"ok": True}, confirmed=0)
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", 0)])

    def test_rejected_returns_false(self):
        ok, _ = self._run(lambda: {"ok": False, "reason": "no_identity"})
        self.assertFalse(ok)

    def test_http_error_returns_false(self):
        def boom():
            raise CrmHttpError("HTTP 502", status_code=502)
        ok, _ = self._run(boom)
        self.assertFalse(ok)

    def test_timeout_returns_false(self):
        def boom():
            raise CrmTimeoutError("timeout")
        ok, _ = self._run(boom)
        self.assertFalse(ok)

    def test_connection_error_returns_false(self):
        def boom():
            raise CrmConnectionError("refused")
        ok, _ = self._run(boom)
        self.assertFalse(ok)

    def test_non_dict_response_returns_false(self):
        ok, _ = self._run(lambda: None)
        self.assertFalse(ok)


class TestFollowupRepositoryFollowupState(_Base):
    def test_success_with_recipient(self):
        calls = []

        async def fake_set(self, phone, recipient, enabled):
            calls.append((phone, recipient, enabled))
            return {"ok": True}

        with patch.object(CrmClient, "set_followup_state", fake_set), \
                patch.object(frepo, "db", _forbid_db):
            ok = asyncio.run(frepo.set_followup_state("861@c.us", 1, "johnny"))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", 1)])

    def test_disable_passes_zero(self):
        calls = []

        async def fake_set(self, phone, recipient, enabled):
            calls.append((phone, recipient, enabled))
            return {"ok": True}

        with patch.object(CrmClient, "set_followup_state", fake_set), \
                patch.object(frepo, "db", _forbid_db):
            ok = asyncio.run(frepo.set_followup_state("861@c.us", 0, "johnny"))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", 0)])

    def test_resolves_single_owner_then_uses_api(self):
        calls = []

        async def fake_resolve(phone):
            return "johnny"

        async def fake_set(self, phone, recipient, enabled):
            calls.append((phone, recipient, enabled))
            return {"ok": True}

        with patch.object(state_helpers, "_resolve_recipient", fake_resolve), \
                patch.object(CrmClient, "set_followup_state", fake_set), \
                patch.object(frepo, "db", _forbid_db):
            ok = asyncio.run(frepo.set_followup_state("861@c.us", 1, ""))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", 1)])

    def test_rejected_returns_false(self):
        async def fake_set(self, phone, recipient, enabled):
            return {"ok": False, "reason": "profile_not_confirmed_or_unlinked"}

        with patch.object(CrmClient, "set_followup_state", fake_set), \
                patch.object(frepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(
                frepo.set_followup_state("861@c.us", 1, "johnny")))

    def test_timeout_returns_false(self):
        async def fake_set(self, phone, recipient, enabled):
            raise CrmTimeoutError("timeout")

        with patch.object(CrmClient, "set_followup_state", fake_set), \
                patch.object(frepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(
                frepo.set_followup_state("861@c.us", 1, "johnny")))

    def test_http_error_returns_false(self):
        async def fake_set(self, phone, recipient, enabled):
            raise CrmHttpError("HTTP 500", status_code=500)

        with patch.object(CrmClient, "set_followup_state", fake_set), \
                patch.object(frepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(
                frepo.set_followup_state("861@c.us", 1, "johnny")))

    def test_non_dict_response_returns_false(self):
        async def fake_set(self, phone, recipient, enabled):
            return None

        with patch.object(CrmClient, "set_followup_state", fake_set), \
                patch.object(frepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(
                frepo.set_followup_state("861@c.us", 1, "johnny")))

    def test_profile_gate_blocks_without_owner_before_db(self):
        async def fake_resolve(phone):
            return ""

        async def fake_flags(phone, recipient=None):
            return {"profile_confirmed": 0, "followup_state": 0}

        async def fake_set(*a, **k):
            raise AssertionError("画像未确认时不应调用 6001")

        with patch.object(state_helpers, "_resolve_recipient", fake_resolve), \
                patch.object(frepo, "get_followup_flags", fake_flags), \
                patch.object(CrmClient, "set_followup_state", fake_set), \
                patch.object(frepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(
                frepo.set_followup_state("861@c.us", 1, "")))

    def test_no_unique_owner_keeps_legacy_write_path(self):
        """6001 不支持全局更新：解析不到唯一 recipient 时保留原直写（这里 DB 被禁 → False）。"""
        async def fake_resolve(phone):
            return ""

        async def fake_ensure():
            return None

        async def fake_set(*a, **k):
            raise AssertionError("无唯一 recipient 时不应调用 6001")

        with patch.object(state_helpers, "_resolve_recipient", fake_resolve), \
                patch.object(state_helpers, "_ensure_customer_contact_states", fake_ensure), \
                patch.object(CrmClient, "set_followup_state", fake_set), \
                patch.object(frepo, "db", _forbid_db):
            ok = asyncio.run(frepo.set_followup_state("861@c.us", 0, ""))
        self.assertFalse(ok)


class TestCustomerRepositoryAgentMode(_Base):
    def test_success_with_recipient(self):
        calls = []

        async def fake_set(self, phone, recipient, mode):
            calls.append((phone, recipient, mode))
            return {"ok": True}

        with patch.object(CrmClient, "set_agent_mode", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            ok = asyncio.run(crepo.set_agent_mode("861@c.us", "followup", "johnny"))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", "followup")])

    def test_resolves_single_owner_then_uses_api(self):
        calls = []

        async def fake_resolve(phone):
            return "johnny"

        async def fake_set(self, phone, recipient, mode):
            calls.append((phone, recipient, mode))
            return {"ok": True}

        with patch.object(state_helpers, "_resolve_recipient", fake_resolve), \
                patch.object(CrmClient, "set_agent_mode", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            ok = asyncio.run(crepo.set_agent_mode("861@c.us", "turing", None))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", "turing")])

    def test_invalid_mode_rejected_without_http(self):
        async def fake_set(*a, **k):
            raise AssertionError("非法 mode 不应调用 6001")

        with patch.object(CrmClient, "set_agent_mode", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(
                crepo.set_agent_mode("861@c.us", "bogus", "johnny")))

    def test_rejected_returns_false(self):
        async def fake_set(self, phone, recipient, mode):
            return {"ok": False, "reason": "rejected"}

        with patch.object(CrmClient, "set_agent_mode", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(
                crepo.set_agent_mode("861@c.us", "post_deal", "johnny")))

    def test_connection_error_returns_false(self):
        async def fake_set(self, phone, recipient, mode):
            raise CrmConnectionError("refused")

        with patch.object(CrmClient, "set_agent_mode", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(
                crepo.set_agent_mode("861@c.us", "followup", "johnny")))

    def test_non_dict_response_returns_false(self):
        async def fake_set(self, phone, recipient, mode):
            return None

        with patch.object(CrmClient, "set_agent_mode", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(
                crepo.set_agent_mode("861@c.us", "followup", "johnny")))

    def test_no_unique_owner_keeps_legacy_write_path(self):
        """6001 不支持全局更新：无唯一 recipient 时保留原直写（这里 DB 被禁 → False）。"""
        async def fake_resolve(phone):
            return ""

        async def fake_ensure():
            return None

        async def fake_set(*a, **k):
            raise AssertionError("无唯一 recipient 时不应调用 6001")

        with patch.object(state_helpers, "_resolve_recipient", fake_resolve), \
                patch.object(state_helpers, "_ensure_customer_contact_states", fake_ensure), \
                patch.object(CrmClient, "set_agent_mode", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            ok = asyncio.run(crepo.set_agent_mode("861@c.us", "followup", ""))
        self.assertFalse(ok)


class TestCustomerRepositoryPinned(_Base):
    def test_success_with_recipient(self):
        calls = []

        async def fake_set(self, phone, recipient, pinned):
            calls.append((phone, recipient, pinned))
            return {"ok": True}

        with patch.object(CrmClient, "set_pinned", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            ok = asyncio.run(crepo.set_pinned("861@c.us", 1, "johnny"))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", 1)])

    def test_success_without_recipient_passes_empty(self):
        calls = []

        async def fake_set(self, phone, recipient, pinned):
            calls.append((phone, recipient, pinned))
            return {"ok": True}

        with patch.object(CrmClient, "set_pinned", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            ok = asyncio.run(crepo.set_pinned("861@c.us", 0, None))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "", 0)])

    def test_rejected_returns_false(self):
        async def fake_set(self, phone, recipient, pinned):
            return {"ok": False}

        with patch.object(CrmClient, "set_pinned", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(crepo.set_pinned("861@c.us", 1, "johnny")))

    def test_http_error_returns_false(self):
        async def fake_set(self, phone, recipient, pinned):
            raise CrmHttpError("HTTP 500", status_code=500)

        with patch.object(CrmClient, "set_pinned", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(crepo.set_pinned("861@c.us", 1, "johnny")))

    def test_non_dict_response_returns_false(self):
        async def fake_set(self, phone, recipient, pinned):
            return "ok"

        with patch.object(CrmClient, "set_pinned", fake_set), \
                patch.object(crepo, "db", _forbid_db):
            self.assertFalse(asyncio.run(crepo.set_pinned("861@c.us", 1, "johnny")))


class TestCrmClientWritePayloads(unittest.TestCase):
    """4 个写方法必须打到 6001 的对应内部路由，参数名与端点一致。"""

    def _capture(self, method_name, *args, **kwargs):
        sent = {}

        async def fake_request(self, method, path, params=None, json=None,
                               retries=0):
            sent.update(method=method, path=path, payload=json)
            return {"ok": True}

        with patch.object(CrmClient, "_request", fake_request):
            asyncio.run(getattr(object.__new__(CrmClient), method_name)(*args, **kwargs))
        return sent

    def test_set_agent_mode_payload(self):
        sent = self._capture("set_agent_mode", "861@c.us", "johnny", "followup")
        self.assertEqual(sent["method"], "POST")
        self.assertEqual(sent["path"], "/internal/crm/agent_mode")
        self.assertEqual(sent["payload"],
                         {"phone_number": "861@c.us", "recipient": "johnny",
                          "mode": "followup"})

    def test_set_followup_state_payload(self):
        sent = self._capture("set_followup_state", "861@c.us", "johnny", 1)
        self.assertEqual(sent["method"], "POST")
        self.assertEqual(sent["path"], "/internal/crm/followup_state")
        self.assertEqual(sent["payload"],
                         {"phone_number": "861@c.us", "recipient": "johnny",
                          "enabled": 1})

    def test_set_profile_confirmed_payload(self):
        sent = self._capture("set_profile_confirmed", "861@c.us", 1)
        self.assertEqual(sent["method"], "POST")
        self.assertEqual(sent["path"], "/internal/crm/profile_confirm")
        self.assertEqual(sent["payload"],
                         {"phone_number": "861@c.us", "confirmed": 1})

    def test_set_pinned_payload(self):
        sent = self._capture("set_pinned", "861@c.us", "johnny", 0)
        self.assertEqual(sent["method"], "POST")
        self.assertEqual(sent["path"], "/internal/crm/pinned")
        self.assertEqual(sent["payload"],
                         {"phone_number": "861@c.us", "recipient": "johnny",
                          "pinned": 0})

    def test_methods_exist(self):
        for name in ("set_agent_mode", "set_followup_state",
                     "set_profile_confirmed", "set_pinned"):
            self.assertTrue(hasattr(CrmClient, name), name)


class TestClientSingletonReused(_Base):
    def test_followup_client_is_reused(self):
        frepo._CRM_CLIENT = None  # 真正验证懒加载

        async def fake_set(self, phone, value):
            return {"ok": True}

        with patch.object(CrmClient, "set_profile_confirmed", fake_set):
            asyncio.run(frepo.set_profile_confirmed("861@c.us", 1))
            first = frepo._CRM_CLIENT
            asyncio.run(frepo.set_profile_confirmed("862@c.us", 1))
        self.assertIsNotNone(first)
        self.assertIs(frepo._CRM_CLIENT, first)


if __name__ == "__main__":
    unittest.main()
