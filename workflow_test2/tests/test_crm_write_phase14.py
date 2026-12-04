"""Phase 14：6003 剩余 CRM 写边界改走 6001 的测试。

不连数据库、不连 6001：mock `CrmClient`，验证 contacts/state/highseas/
customers/sales/new_client 同步的调用参数、返回值与失败语义。
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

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
from dbmysql.repositories import customer_owner_repository as owner_repo  # noqa: E402
from dbmysql.repositories import customer_repository as repo  # noqa: E402


def _forbid_db(*args, **kwargs):
    raise AssertionError("Phase 14 后不应再直接访问数据库")


def _fake(method_name, recorder, result=None, exc=None):
    async def fake(self, *args, **kwargs):
        recorder.append((args, kwargs))
        if exc is not None:
            raise exc
        return result
    return patch.object(CrmClient, method_name, fake)


class _Base(unittest.TestCase):
    def setUp(self):
        self._saved = (
            (repo, "_CRM_CLIENT", repo._CRM_CLIENT),
            (owner_repo, "_CRM_CLIENT", owner_repo._CRM_CLIENT),
        )
        repo._CRM_CLIENT = CrmClient(client=object())
        owner_repo._CRM_CLIENT = CrmClient(client=object())
        self._patches = [
            patch.object(repo, "db", _forbid_db),
            patch.object(owner_repo, "get_db_connection", _forbid_db),
            patch.object(state_helpers, "_ensure_customer_contact_states",
                         AsyncMock(return_value=None)),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        for module, attr, value in self._saved:
            setattr(module, attr, value)


class TestOwnerWrites(_Base):
    def test_link_contact_success_and_params(self):
        calls = []
        with _fake("link_contact", calls, {"ok": True}):
            result = asyncio.run(owner_repo.link_contact("861@c.us", "sam"))
        self.assertIsNone(result)
        self.assertEqual(calls, [(("861@c.us", "sam"), {})])

    def test_link_contact_rejected_raises(self):
        with _fake("link_contact", [], {"ok": False, "reason": "write_failed"}):
            with self.assertRaises(RuntimeError):
                asyncio.run(owner_repo.link_contact("861@c.us", "sam"))

    def test_disable_ai(self):
        calls = []
        with _fake("disable_ai_state", calls, {"ok": True}):
            asyncio.run(owner_repo.disable_ai_state("861@c.us", "sam"))
        self.assertEqual(calls, [(("861@c.us", "sam"), {})])

    def test_force_ai(self):
        calls = []
        with _fake("force_ai_state", calls, {"ok": True}):
            asyncio.run(owner_repo.force_ai_state("861@c.us", "sam"))
        self.assertEqual(calls, [(("861@c.us", "sam"), {})])

    def test_disable_ai_error_raises(self):
        for exc in (CrmHttpError("HTTP 500", status_code=500),
                    CrmTimeoutError("timeout")):
            with self.subTest(exc=type(exc).__name__):
                with _fake("disable_ai_state", [], exc=exc):
                    with self.assertRaises(type(exc)):
                        asyncio.run(owner_repo.disable_ai_state(
                            "861@c.us", "sam"))


class TestEnsureRecipientState(_Base):
    def test_success(self):
        calls = []
        with _fake("ensure_recipient_state", calls, {"ok": True}):
            ok = asyncio.run(repo.ensure_recipient_state("861@c.us", "sam"))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861@c.us", "sam"), {})])

    def test_missing_args_returns_false_without_call(self):
        with patch.object(CrmClient, "ensure_recipient_state",
                          side_effect=AssertionError("不应调用")):
            self.assertFalse(asyncio.run(repo.ensure_recipient_state("", "sam")))
            self.assertFalse(asyncio.run(repo.ensure_recipient_state(
                "861@c.us", "")))

    def test_rejected_returns_false(self):
        with _fake("ensure_recipient_state", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.ensure_recipient_state(
                "861@c.us", "sam")))

    def test_errors_return_false(self):
        for exc in (CrmHttpError("HTTP 500"), CrmTimeoutError("timeout"),
                    CrmConnectionError("refused")):
            with self.subTest(exc=type(exc).__name__):
                with _fake("ensure_recipient_state", [], exc=exc):
                    self.assertFalse(asyncio.run(repo.ensure_recipient_state(
                        "861@c.us", "sam")))


class TestHighseas(_Base):
    def test_success(self):
        calls = []
        with _fake("insert_highseas", calls, {"ok": True}):
            result = asyncio.run(repo.insert_highseas("861@c.us", "sam"))
        self.assertIsNone(result)
        self.assertEqual(calls, [(("861@c.us", "sam"), {})])

    def test_rejected_raises(self):
        with _fake("insert_highseas", [], {"ok": False, "reason": "write_failed"}):
            with self.assertRaises(RuntimeError):
                asyncio.run(repo.insert_highseas("861@c.us", "sam"))

    def test_timeout_raises(self):
        with _fake("insert_highseas", [], exc=CrmTimeoutError("timeout")):
            with self.assertRaises(CrmTimeoutError):
                asyncio.run(repo.insert_highseas("861@c.us", "sam"))


class TestCustomerCreate(_Base):
    def test_success_and_params(self):
        calls = []
        with _fake("insert_customer_record", calls, {"ok": True}):
            ok = asyncio.run(repo.insert_customer_record(
                "861", "sam", "Bob", 2, "US"))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861", "sam", "Bob", 2, "US"), {})])

    def test_failures_return_false(self):
        with _fake("insert_customer_record", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.insert_customer_record(
                "861", "sam")))
        with _fake("insert_customer_record", [], exc=CrmTimeoutError("timeout")):
            self.assertFalse(asyncio.run(repo.insert_customer_record(
                "861", "sam")))
        with _fake("insert_customer_record", [], None):
            self.assertFalse(asyncio.run(repo.insert_customer_record(
                "861", "sam")))


class TestStateUpdate(_Base):
    def test_success_and_params(self):
        calls = []
        with _fake("update_state_by_phone", calls, {"ok": True}):
            ok = asyncio.run(repo.update_state_by_phone(3, "861@c.us", "sam"))
        self.assertTrue(ok)
        self.assertEqual(calls, [((3, "861@c.us", "sam"), {})])

    def test_without_recipient(self):
        calls = []
        with _fake("update_state_by_phone", calls, {"ok": True}):
            self.assertTrue(asyncio.run(repo.update_state_by_phone(
                4, "861@c.us")))
        self.assertEqual(calls, [((4, "861@c.us", None), {})])

    def test_failures_return_false(self):
        with _fake("update_state_by_phone", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.update_state_by_phone(
                3, "861@c.us", "sam")))
        with _fake("update_state_by_phone", [], exc=CrmConnectionError("refused")):
            self.assertFalse(asyncio.run(repo.update_state_by_phone(
                3, "861@c.us", "sam")))
        with _fake("update_state_by_phone", [], None):
            self.assertFalse(asyncio.run(repo.update_state_by_phone(
                3, "861@c.us", "sam")))


class TestSalesInsert(_Base):
    def test_success_and_params(self):
        calls = []
        with _fake("insert_sales_record", calls, {"ok": True}):
            ok = asyncio.run(repo.insert_sales_record("861", "Bob", "sam", 1))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861", "Bob", "sam", 1), {})])

    def test_failures_return_false(self):
        with _fake("insert_sales_record", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.insert_sales_record(
                "861", "Bob", "sam", 1)))
        with _fake("insert_sales_record", [], exc=CrmTimeoutError("timeout")):
            self.assertFalse(asyncio.run(repo.insert_sales_record(
                "861", "Bob", "sam", 1)))


class TestLegacyStateSync(_Base):
    def test_success_calls_client(self):
        calls = []
        with _fake("sync_legacy_state", calls, {"ok": True}):
            asyncio.run(caozuo._sync_legacy_state("861@c.us"))
        self.assertEqual(calls, [(("861@c.us",), {})])

    def test_failure_is_ignored(self):
        with _fake("sync_legacy_state", [], exc=CrmTimeoutError("timeout")):
            asyncio.run(caozuo._sync_legacy_state("861@c.us"))

    def test_rejected_is_ignored(self):
        with _fake("sync_legacy_state", [], {"ok": False}):
            asyncio.run(caozuo._sync_legacy_state("861@c.us"))


class TestConcurrencyAndDuplicates(_Base):
    def test_concurrent_ensure_recipient_state(self):
        calls = []

        async def fake(self, phone, recipient):
            calls.append((phone, recipient))
            await asyncio.sleep(0)
            return {"ok": True}

        with patch.object(CrmClient, "ensure_recipient_state", fake):
            async def _gather():
                return await asyncio.gather(*[
                    repo.ensure_recipient_state("861@c.us", f"r{i}")
                    for i in range(10)
                ])
            results = asyncio.run(_gather())
        self.assertTrue(all(results))
        self.assertEqual(len(calls), 10)

    def test_duplicate_highseas_forwarded_each_time(self):
        calls = []
        with _fake("insert_highseas", calls, {"ok": True}):
            for _ in range(2):
                asyncio.run(repo.insert_highseas("861@c.us", "sam"))
        self.assertEqual(len(calls), 2)

    def test_duplicate_ensure_recipient_state_is_idempotent_at_api(self):
        calls = []
        with _fake("ensure_recipient_state", calls, {"ok": True}):
            for _ in range(2):
                self.assertTrue(asyncio.run(repo.ensure_recipient_state(
                    "861@c.us", "sam")))
        self.assertEqual(len(calls), 2)


class TestCrmClientPhase14Methods(unittest.TestCase):
    CASES = [
        ("ensure_recipient_state", ("861@c.us", "sam"),
         "/internal/crm/ensure_recipient_state",
         {"phone_number": "861@c.us", "recipient": "sam"}),
        ("disable_ai_state", ("861@c.us", "sam"),
         "/internal/crm/customer_ai_disable",
         {"phone_number": "861@c.us", "recipient": "sam"}),
        ("force_ai_state", ("861@c.us", "sam"),
         "/internal/crm/customer_ai_force",
         {"phone_number": "861@c.us", "recipient": "sam"}),
        ("insert_highseas", ("861@c.us", "sam"),
         "/internal/crm/highseas_insert",
         {"phone_number": "861@c.us", "recipient": "sam"}),
        ("insert_customer_record", ("861@c.us", "sam", "Bob", 2, "US"),
         "/internal/crm/customer_create",
         {"phone_number": "861@c.us", "recipient": "sam", "pushname": "Bob",
          "state": 2, "country": "US"}),
        ("update_state_by_phone", (3, "861@c.us", "sam"),
         "/internal/crm/customer_state_multi",
         {"phone_number": "861@c.us", "state": 3, "recipient": "sam"}),
        ("insert_sales_record", ("861@c.us", "Bob", "sam", 1),
         "/internal/crm/sales_record_insert",
         {"phone_number": "861@c.us", "pushname": "Bob", "recipient": "sam",
          "state": 1}),
        ("sync_legacy_state", ("861@c.us",),
         "/internal/crm/legacy_state_sync", {"phone_number": "861@c.us"}),
    ]

    def test_methods_post_to_expected_paths(self):
        for name, args, path, payload in self.CASES:
            with self.subTest(method=name):
                sent = {}

                async def fake_request(self, method, p, params=None, json=None,
                                       retries=0):
                    sent.update(method=method, path=p, payload=json,
                                retries=retries)
                    return {"ok": True}

                client = CrmClient(base_url="http://127.0.0.1:6001",
                                   client=object())
                with patch.object(CrmClient, "_request", fake_request):
                    asyncio.run(getattr(client, name)(*args))
                self.assertEqual(sent["method"], "POST")
                self.assertEqual(sent["path"], path)
                self.assertEqual(sent["payload"], payload)
                self.assertEqual(sent["retries"], 0)


if __name__ == "__main__":
    unittest.main()
