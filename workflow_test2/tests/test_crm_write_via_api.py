"""Phase 13：ai_state / takeover 写入改走 6001 内部 API 的测试。

不连数据库、不连 6001：monkeypatch `CrmClient` 的写方法，验证：
- 6 个函数（caozuo ×3、customer_repository ×3）都走 CrmClient → HTTP 分支；
- 成功返回 True，业务拒绝/网络失败一律返回 False，不向上抛。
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
from dbmysql.repositories import customer_repository as repo  # noqa: E402


def _forbid_db(*args, **kwargs):
    raise AssertionError("Phase 13 后不应再直接访问数据库")


class _Base(unittest.TestCase):
    def setUp(self):
        # 这些函数不应再碰 6003 的 DB；若回归会立即报错
        self._db_patch = patch.object(repo, "db", _forbid_db)
        self._db_patch.start()

    def tearDown(self):
        self._db_patch.stop()


class TestRepositorySetAiState(_Base):
    def _run(self, fake, enabled=1, recipient="johnny"):
        calls = []

        async def fake_set(self, phone, rec, value):
            calls.append((phone, rec, value))
            return fake()

        with patch.object(CrmClient, "set_ai_state", fake_set):
            ok = asyncio.run(repo.set_ai_state("861@c.us", enabled, recipient))
        return ok, calls

    def test_success_returns_true_and_calls_api(self):
        ok, calls = self._run(lambda: {"ok": True})
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", 1)])

    def test_enabled_zero_passes_zero(self):
        ok, calls = self._run(lambda: {"ok": True}, enabled=0)
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", 0)])

    def test_missing_recipient_passed_as_empty(self):
        ok, calls = self._run(lambda: {"ok": True}, recipient=None)
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "", 1)])

    def test_rejected_returns_false(self):
        ok, _ = self._run(lambda: {"ok": False, "reason": "rejected"})
        self.assertFalse(ok)

    def test_http_error_returns_false(self):
        def boom():
            raise CrmHttpError("HTTP 500", status_code=500)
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

    def test_client_is_reused_not_created_per_call(self):
        async def fake_set(self, phone, rec, value):
            return {"ok": True}

        with patch.object(CrmClient, "set_ai_state", fake_set):
            asyncio.run(repo.set_ai_state("861@c.us", 1, "johnny"))
            first = repo._CRM_CLIENT
            asyncio.run(repo.set_ai_state("861@c.us", 0, "johnny"))
        self.assertIsNotNone(first)
        self.assertIs(repo._CRM_CLIENT, first)


class TestRepositoryTakeover(_Base):
    def test_set_takeover_success(self):
        calls = []

        async def fake_set(self, phone, recipient, by="", reason="manual"):
            calls.append((phone, recipient, by, reason))
            return {"ok": True}

        with patch.object(CrmClient, "set_takeover", fake_set):
            ok = asyncio.run(repo.set_takeover("861@c.us", "johnny",
                                               by="johnny", reason="human_message"))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", "johnny", "human_message")])

    def test_set_takeover_rejected_returns_false(self):
        async def fake_set(self, phone, recipient, by="", reason="manual"):
            return {"ok": False}

        with patch.object(CrmClient, "set_takeover", fake_set):
            self.assertFalse(asyncio.run(repo.set_takeover("861@c.us", "johnny")))

    def test_set_takeover_error_returns_false(self):
        async def fake_set(self, phone, recipient, by="", reason="manual"):
            raise CrmConnectionError("refused")

        with patch.object(CrmClient, "set_takeover", fake_set):
            self.assertFalse(asyncio.run(repo.set_takeover("861@c.us", "johnny")))

    def test_set_takeover_missing_identity_no_http(self):
        async def fake_set(*a, **k):
            raise AssertionError("缺少身份时不应调用 6001")

        with patch.object(CrmClient, "set_takeover", fake_set):
            self.assertFalse(asyncio.run(repo.set_takeover("", "johnny")))
            self.assertFalse(asyncio.run(repo.set_takeover("861@c.us", "")))

    def test_clear_takeover_success(self):
        calls = []

        async def fake_clear(self, phone, recipient):
            calls.append((phone, recipient))
            return {"ok": True}

        with patch.object(CrmClient, "clear_takeover", fake_clear):
            ok = asyncio.run(repo.clear_takeover("861@c.us", "johnny"))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny")])

    def test_clear_takeover_rejected_returns_false(self):
        async def fake_clear(self, phone, recipient):
            return {"ok": False}

        with patch.object(CrmClient, "clear_takeover", fake_clear):
            self.assertFalse(asyncio.run(repo.clear_takeover("861@c.us", "johnny")))

    def test_clear_takeover_error_returns_false(self):
        async def fake_clear(self, phone, recipient):
            raise CrmTimeoutError("timeout")

        with patch.object(CrmClient, "clear_takeover", fake_clear):
            self.assertFalse(asyncio.run(repo.clear_takeover("861@c.us", "johnny")))

    def test_clear_takeover_missing_identity_no_http(self):
        async def fake_clear(*a, **k):
            raise AssertionError("缺少身份时不应调用 6001")

        with patch.object(CrmClient, "clear_takeover", fake_clear):
            self.assertFalse(asyncio.run(repo.clear_takeover("", "johnny")))


class TestCaoZuoFacadeGoesThroughCrmApi(_Base):
    """caozuo 的 3 个门面函数也必须落到 CrmClient（HTTP），不得直写表。"""

    def test_set_ai_state(self):
        calls = []

        async def fake_set(self, phone, recipient, value):
            calls.append((phone, recipient, value))
            return {"ok": True}

        with patch.object(CrmClient, "set_ai_state", fake_set):
            ok = asyncio.run(caozuo.set_ai_state("861@c.us", 1, "johnny"))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", 1)])

    def test_set_ai_state_failure_returns_false(self):
        async def fake_set(self, phone, recipient, value):
            raise CrmHttpError("HTTP 502", status_code=502)

        with patch.object(CrmClient, "set_ai_state", fake_set):
            self.assertFalse(asyncio.run(caozuo.set_ai_state("861@c.us", 0, "johnny")))

    def test_set_takeover(self):
        calls = []

        async def fake_set(self, phone, recipient, by="", reason="manual"):
            calls.append((phone, recipient, by, reason))
            return {"ok": True}

        with patch.object(CrmClient, "set_takeover", fake_set):
            ok = asyncio.run(caozuo.set_takeover("861@c.us", "johnny",
                                                 by="johnny", reason="human_message"))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny", "johnny", "human_message")])

    def test_clear_takeover(self):
        async def fake_clear(self, phone, recipient):
            return {"ok": True}

        with patch.object(CrmClient, "clear_takeover", fake_clear):
            self.assertTrue(asyncio.run(caozuo.clear_takeover("861@c.us", "johnny")))

    def test_clear_takeover_failure_returns_false(self):
        async def fake_clear(self, phone, recipient):
            raise CrmConnectionError("refused")

        with patch.object(CrmClient, "clear_takeover", fake_clear):
            self.assertFalse(asyncio.run(caozuo.clear_takeover("861@c.us", "johnny")))


class TestCrmClientWriteMethodsExist(unittest.TestCase):
    """6 个函数依赖的 3 个 CrmClient 写方法必须存在且打的是写路由。"""

    def test_methods_and_paths(self):
        for name in ("set_ai_state", "set_takeover", "clear_takeover"):
            self.assertTrue(hasattr(CrmClient, name), name)

    def test_set_ai_state_payload(self):
        sent = {}

        async def fake_request(self, method, path, params=None, json=None, retries=0):
            sent.update(method=method, path=path, payload=json)
            return {"ok": True}

        with patch.object(CrmClient, "_request", fake_request):
            asyncio.run(repo._get_crm_client().set_ai_state("861@c.us", "johnny", 1))
        self.assertEqual(sent["method"], "POST")
        self.assertEqual(sent["path"], "/internal/crm/ai_state")
        self.assertEqual(sent["payload"],
                         {"phone_number": "861@c.us", "recipient": "johnny",
                          "enabled": 1})

    def test_takeover_actions(self):
        sent = []

        async def fake_request(self, method, path, params=None, json=None, retries=0):
            sent.append((method, path, json))
            return {"ok": True}

        with patch.object(CrmClient, "_request", fake_request):
            asyncio.run(repo._get_crm_client().set_takeover("861@c.us", "johnny",
                                                            by="johnny", reason="manual"))
            asyncio.run(repo._get_crm_client().clear_takeover("861@c.us", "johnny"))
        self.assertEqual(sent[0][0], "POST")
        self.assertEqual(sent[0][1], "/internal/crm/takeover")
        self.assertEqual(sent[0][2]["action"], "set")
        self.assertEqual(sent[1][2]["action"], "clear")


if __name__ == "__main__":
    unittest.main()
