"""Phase 13 · Batch 2：6003 customers / sales 展示字段写改走 6001 内部 API。

不连数据库、不连 6001：mock `CrmClient` 的写方法，验证：
- 每个 6003 函数都走 CrmClient（HTTP 分支），不再直写 6003 的 DB；
- 成功返回 True / 原返回结构；拒绝 / 非 dict / 超时 / 连接错误一律
  返回 False 或原失败结构，不向上抛；
- 传给 CrmClient 的参数顺序与语义正确；
- 新增 CrmClient 方法的 method / path / payload 正确。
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
from dbmysql.repositories import agent_repository          # noqa: E402
from dbmysql.repositories import customer_repository as repo  # noqa: E402
from api import email_project, ifp_agent                   # noqa: E402


def _forbid_db(*args, **kwargs):
    raise AssertionError("Phase 13 后不应再直接访问数据库")


class _Base(unittest.TestCase):
    def setUp(self):
        self._saved = (
            (repo, "_CRM_CLIENT", repo._CRM_CLIENT),
            (agent_repository, "_AGENT_CRM_CLIENT",
             agent_repository._AGENT_CRM_CLIENT),
            (ifp_agent, "_IFP_CRM_CLIENT", ifp_agent._IFP_CRM_CLIENT),
            (email_project, "_CRM_CLIENT", email_project._CRM_CLIENT),
        )
        repo._CRM_CLIENT = CrmClient(client=object())
        agent_repository._AGENT_CRM_CLIENT = CrmClient(client=object())
        ifp_agent._IFP_CRM_CLIENT = CrmClient(client=object())
        email_project._CRM_CLIENT = CrmClient(client=object())
        self._patches = [
            patch.object(repo, "db", _forbid_db),
            patch.object(agent_repository, "get_db_connection", _forbid_db),
            patch.object(email_project, "get_db_connection", _forbid_db),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        for module, attr, value in self._saved:
            setattr(module, attr, value)


def _fake(method_name, recorder, result=None, exc=None):
    async def fake(self, *args, **kwargs):
        recorder.append((args, kwargs))
        if exc is not None:
            raise exc
        return result
    return patch.object(CrmClient, method_name, fake)


class TestStarsWrite(_Base):
    def test_success_and_params(self):
        calls = []
        with _fake("update_customer_stars", calls, {"ok": True}):
            ok = asyncio.run(repo.update_stars_by_phone(
                "861@c.us", "hot", "5", "note", "sam"))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861@c.us", "hot", "5", "note", "sam"), {})])

    def test_rejected_non_dict_and_errors(self):
        with _fake("update_customer_stars", [], {"ok": False,
                                                 "reason": "write_failed"}):
            self.assertFalse(asyncio.run(repo.update_stars_by_phone(
                "861", follow_lable="hot")))
        with _fake("update_customer_stars", [], None):
            self.assertFalse(asyncio.run(repo.update_stars_by_phone(
                "861", follow_lable="hot")))
        for exc in (CrmHttpError("HTTP 500", status_code=500),
                    CrmTimeoutError("timeout"),
                    CrmConnectionError("refused")):
            with self.subTest(exc=type(exc).__name__):
                with _fake("update_customer_stars", [], exc=exc):
                    self.assertFalse(asyncio.run(repo.update_stars_by_phone(
                        "861", follow_lable="hot")))

    def test_all_none_fields_still_calls_api(self):
        calls = []
        with _fake("update_customer_stars", calls, {"ok": True}):
            self.assertTrue(asyncio.run(repo.update_stars_by_phone("861@c.us")))
        self.assertEqual(calls, [(("861@c.us", None, None, None, None), {})])


class TestPushnameWrite(_Base):
    def test_success_and_params(self):
        calls = []
        with _fake("update_customer_pushname", calls, {"ok": True}):
            self.assertTrue(asyncio.run(repo.update_pushname_by_phone(
                "861@c.us", "Bob")))
        self.assertEqual(calls, [(("861@c.us", "Bob"), {})])

    def test_failures(self):
        with _fake("update_customer_pushname", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.update_pushname_by_phone(
                "861", "Bob")))
        with _fake("update_customer_pushname", [],
                   exc=CrmTimeoutError("timeout")):
            self.assertFalse(asyncio.run(repo.update_pushname_by_phone(
                "861", "Bob")))
        with _fake("update_customer_pushname", [], None):
            self.assertFalse(asyncio.run(repo.update_pushname_by_phone(
                "861", "Bob")))


class TestCustomerInfoWrite(_Base):
    def test_success_and_params(self):
        calls = []
        with _fake("update_customer_info_batch2", calls, {"ok": True}):
            self.assertTrue(asyncio.run(repo.update_customer_info(
                "861@c.us", "a@b.com", "ACME", "Bob", '{"details":"x"}', "US")))
        self.assertEqual(calls, [(("861@c.us", "a@b.com", "ACME", "Bob",
                                   '{"details":"x"}', "US"), {})])

    def test_failures(self):
        with _fake("update_customer_info_batch2", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.update_customer_info("861")))
        with _fake("update_customer_info_batch2", [],
                   exc=CrmConnectionError("refused")):
            self.assertFalse(asyncio.run(repo.update_customer_info("861")))
        with _fake("update_customer_info_batch2", [], None):
            self.assertFalse(asyncio.run(repo.update_customer_info("861")))


class TestClientInfoWrite(_Base):
    def test_success_returns_tuple(self):
        calls = []
        with _fake("update_client_info_batch2", calls,
                   {"ok": True, "reason": "success"}):
            ok, msg = asyncio.run(repo.update_client_info(
                "861@c.us", "u", "p", "US", True))
        self.assertTrue(ok)
        self.assertEqual(msg, "Success")
        self.assertEqual(calls, [(("861@c.us", "u", "p", "US", True), {})])

    def test_no_change_message(self):
        with _fake("update_client_info_batch2", [],
                   {"ok": True, "reason": "no_change"}):
            ok, msg = asyncio.run(repo.update_client_info("861@c.us"))
        self.assertTrue(ok)
        self.assertEqual(msg, "No fields to update")

    def test_rejected_returns_false_with_db_error(self):
        with _fake("update_client_info_batch2", [],
                   {"ok": False, "reason": "write_failed"}):
            ok, msg = asyncio.run(repo.update_client_info("861@c.us"))
        self.assertFalse(ok)
        self.assertEqual(msg, "Database error: write_failed")

    def test_non_dict_and_errors_return_false(self):
        with _fake("update_client_info_batch2", [], None):
            ok, msg = asyncio.run(repo.update_client_info("861@c.us"))
        self.assertFalse(ok)
        self.assertIn("invalid crm response", msg)
        with _fake("update_client_info_batch2", [],
                   exc=CrmTimeoutError("timeout")):
            ok, msg = asyncio.run(repo.update_client_info("861@c.us"))
        self.assertFalse(ok)
        self.assertIn("timeout", msg)


class TestThanksSent(_Base):
    def test_success_and_params(self):
        calls = []
        with _fake("mark_customer_thanks_sent", calls, {"ok": True}):
            self.assertTrue(asyncio.run(repo.mark_thanks_sent("861")))
        # 6001 负责补 @c.us，6003 传原号码
        self.assertEqual(calls, [(("861",), {})])

    def test_failures(self):
        with _fake("mark_customer_thanks_sent", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.mark_thanks_sent("861")))
        with _fake("mark_customer_thanks_sent", [],
                   exc=CrmHttpError("HTTP 500")):
            self.assertFalse(asyncio.run(repo.mark_thanks_sent("861")))
        with _fake("mark_customer_thanks_sent", [], None):
            self.assertFalse(asyncio.run(repo.mark_thanks_sent("861")))


class TestPostDealStage(_Base):
    def test_success_and_params(self):
        calls = []
        with _fake("set_post_deal_stage", calls, {"ok": True}):
            self.assertTrue(asyncio.run(repo.set_post_deal_stage("861", 2)))
        self.assertEqual(calls, [(("861", 2), {})])

    def test_failures(self):
        with _fake("set_post_deal_stage", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.set_post_deal_stage("861", 2)))
        with _fake("set_post_deal_stage", [],
                   exc=CrmTimeoutError("timeout")):
            self.assertFalse(asyncio.run(repo.set_post_deal_stage("861", 2)))
        with _fake("set_post_deal_stage", [], None):
            self.assertFalse(asyncio.run(repo.set_post_deal_stage("861", 2)))


class TestEnsureDealCustomer(_Base):
    def test_success_and_params(self):
        calls = []
        with _fake("ensure_deal_customer", calls, {"ok": True}):
            result = asyncio.run(agent_repository.ensure_deal_customer(
                "861@c.us", "sam", "LED-P2"))
        self.assertIsNone(result)
        self.assertEqual(calls, [(("861@c.us", "sam", "LED-P2"), {})])

    def test_failures_return_none(self):
        with _fake("ensure_deal_customer", [], {"ok": False,
                                                "reason": "write_failed"}):
            self.assertIsNone(asyncio.run(
                agent_repository.ensure_deal_customer("861", "sam", "LED")))
        for exc in (CrmTimeoutError("timeout"),
                    CrmConnectionError("refused")):
            with self.subTest(exc=type(exc).__name__):
                with _fake("ensure_deal_customer", [], exc=exc):
                    self.assertIsNone(asyncio.run(
                        agent_repository.ensure_deal_customer(
                            "861", "sam", "LED")))
        with _fake("ensure_deal_customer", [], None):
            self.assertIsNone(asyncio.run(
                agent_repository.ensure_deal_customer("861", "sam", "LED")))


class TestIfpEnsureCustomer(_Base):
    def test_created(self):
        calls = []
        with _fake("ensure_ifp_customer", calls, {
                "ok": True, "state": "created", "phone": "861@c.us",
                "recipient": "ifp"}):
            result = asyncio.run(ifp_agent.ensure_customer(
                "861@c.us", "ifp", "Bob"))
        self.assertEqual(result, {"state": "created", "phone": "861@c.us",
                                  "recipient": "ifp"})
        self.assertEqual(calls, [(("861@c.us", "ifp", "Bob"), {})])

    def test_exists(self):
        with _fake("ensure_ifp_customer", [], {
                "ok": True, "state": "exists", "phone": "861@c.us",
                "recipient": "sam"}):
            result = asyncio.run(ifp_agent.ensure_customer("861@c.us"))
        self.assertEqual(result, {"state": "exists", "phone": "861@c.us",
                                  "recipient": "sam"})

    def test_failures_return_failed_state(self):
        with _fake("ensure_ifp_customer", [], {"ok": False,
                                               "reason": "write_failed"}):
            result = asyncio.run(ifp_agent.ensure_customer("861@c.us"))
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["message"], "write_failed")

        with _fake("ensure_ifp_customer", [],
                   exc=CrmTimeoutError("timeout")):
            result = asyncio.run(ifp_agent.ensure_customer("861@c.us"))
        self.assertEqual(result["state"], "failed")
        self.assertIn("timeout", result["message"])

        with _fake("ensure_ifp_customer", [], None):
            result = asyncio.run(ifp_agent.ensure_customer("861@c.us"))
        self.assertEqual(result, {"state": "failed",
                                  "message": "invalid crm response"})


class TestEmailSummary(_Base):
    DATA = {"details": "needs LED", "name": "Bob", "company": "ACME"}

    def _run(self, result=None, exc=None):
        calls = []
        with patch.object(email_project, "_extract",
                          return_value=dict(self.DATA)):
            with _fake("summarize_email_to_customer", calls, result, exc):
                out = asyncio.run(email_project.summarize_email_to_customer(
                    "861@c.us", "RFQ", "body", "from@x.com"))
        return out, calls

    def test_success(self):
        out, calls = self._run({"ok": True, "details": "merged"})
        self.assertEqual(out, {"state": "ok", "details": "merged",
                               "fields": self.DATA})
        phone, data, from_email, today = calls[0][0]
        self.assertEqual(phone, "861@c.us")
        self.assertEqual(data, self.DATA)
        self.assertEqual(from_email, "from@x.com")
        self.assertEqual(len(today), 10)  # YYYY-MM-DD
        self.assertEqual(calls[0][1], {})

    def test_skipped_when_no_details(self):
        with patch.object(email_project, "_extract",
                          return_value={"details": ""}):
            with patch.object(CrmClient, "summarize_email_to_customer",
                              side_effect=AssertionError("不应调用")):
                out = asyncio.run(email_project.summarize_email_to_customer(
                    "861@c.us", "RFQ", "body"))
        self.assertEqual(out["state"], "skipped")

    def test_rejected(self):
        out, _ = self._run({"ok": False, "reason": "write_failed"})
        self.assertEqual(out, {"state": "failed", "reason": "write_failed"})

    def test_timeout(self):
        out, _ = self._run(exc=CrmTimeoutError("timeout"))
        self.assertEqual(out["state"], "failed")
        self.assertIn("timeout", out["reason"])

    def test_non_dict(self):
        out, _ = self._run(None)
        self.assertEqual(out, {"state": "failed",
                               "reason": "invalid crm response"})


class TestCrmClientBatch2Methods(unittest.TestCase):
    """新增 8 个 CrmClient 方法：POST 到 batch2 路径，payload 不变形。"""

    CASES = [
        ("update_customer_stars", ("861@c.us", "hot", "5", "n", "sam"),
         "/internal/crm/customer_stars_batch2",
         {"phone_number": "861@c.us", "follow_lable": "hot",
          "star_rating": "5", "remarks": "n", "recipient": "sam"}),
        ("update_customer_pushname", ("861@c.us", "Bob"),
         "/internal/crm/customer_pushname_batch2",
         {"phone_number": "861@c.us", "pushname": "Bob"}),
        ("update_customer_info_batch2",
         ("861@c.us", "a@b.com", "ACME", "Bob", "p", "US"),
         "/internal/crm/customer_fields_batch2",
         {"phone_number": "861@c.us", "email": "a@b.com", "company": "ACME",
          "pushname": "Bob", "project_info": "p", "country": "US"}),
        ("update_client_info_batch2", ("861@c.us", "u", "p", "US", True),
         "/internal/crm/customer_info_batch2",
         {"phone_number": "861@c.us", "user_info": "u", "project_info": "p",
          "country": "US", "tool_mode": True}),
        ("mark_customer_thanks_sent", ("861@c.us",),
         "/internal/crm/customer_thanks_sent_batch2",
         {"phone_number": "861@c.us"}),
        ("ensure_deal_customer", ("861@c.us", "sam", "LED"),
         "/internal/crm/deal_customer_batch2",
         {"phone_number": "861@c.us", "recipient": "sam", "product": "LED"}),
        ("ensure_ifp_customer", ("861@c.us", "ifp", "Bob"),
         "/internal/crm/ifp_customer_batch2",
         {"phone_number": "861@c.us", "recipient": "ifp", "pushname": "Bob"}),
        ("summarize_email_to_customer",
         ("861@c.us", {"details": "x"}, "a@b.com", "2026-11-17"),
         "/internal/crm/email_summary_batch2",
         {"phone_number": "861@c.us", "data": {"details": "x"},
          "from_email": "a@b.com", "today": "2026-11-17"}),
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
