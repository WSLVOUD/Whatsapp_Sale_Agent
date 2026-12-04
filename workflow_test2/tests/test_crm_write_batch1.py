"""Phase 13 · Batch 1：6003 单表低风险字段写改走 6001 内部 API 的测试。

不连数据库、不连 6001：mock `CrmClient` 的写方法，验证：
- 每个 6003 函数都走 CrmClient（HTTP 分支），不再直写 6003 的 DB；
- 成功返回 True；拒绝 / 非 dict / 超时 / 连接错误一律返回 False，不向上抛；
- 传给 CrmClient 的参数顺序与语义正确；
- CrmClient 新方法的 method / path / payload 正确。
"""
import asyncio
import json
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
from dbmysql.repositories import message_repository       # noqa: E402


def _forbid_db(*args, **kwargs):
    raise AssertionError("Phase 13 后不应再直接访问数据库")


class _Base(unittest.TestCase):
    def setUp(self):
        # 预置一个不带 httpx.AsyncClient 的实例（只被 mock 的方法使用），
        # 避免每个测试都新建 httpx 客户端（本地实测每次 ~1s）。
        self._saved = (
            (repo, "_CRM_CLIENT", repo._CRM_CLIENT),
            (message_repository, "_EMAIL_CRM_CLIENT",
             message_repository._EMAIL_CRM_CLIENT),
        )
        repo._CRM_CLIENT = CrmClient(client=object())
        message_repository._EMAIL_CRM_CLIENT = CrmClient(client=object())
        self._patches = [
            patch.object(repo, "db", _forbid_db),
            patch.object(message_repository, "db", _forbid_db),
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


class TestClientInfosSingleTableWrites(_Base):
    def test_email_success(self):
        calls = []
        with _fake("update_client_email", calls, {"ok": True, "affected": 1}):
            ok = asyncio.run(repo.update_client_email_by_phone("861@c.us"))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861@c.us",), {})])

    def test_email_rejected(self):
        calls = []
        with _fake("update_client_email", calls,
                   {"ok": False, "reason": "not_found", "affected": 0}):
            self.assertFalse(asyncio.run(repo.update_client_email_by_phone("861@c.us")))

    def test_email_non_dict(self):
        calls = []
        with _fake("update_client_email", calls, None):
            self.assertFalse(asyncio.run(repo.update_client_email_by_phone("861@c.us")))

    def test_email_errors_return_false(self):
        for exc in (CrmHttpError("HTTP 500", status_code=500),
                    CrmTimeoutError("timeout"),
                    CrmConnectionError("refused")):
            with self.subTest(exc=type(exc).__name__):
                with _fake("update_client_email", [], exc=exc):
                    self.assertFalse(
                        asyncio.run(repo.update_client_email_by_phone("861@c.us")))

    def test_images_success(self):
        calls = []
        with _fake("incr_client_images", calls, {"ok": True, "affected": 1}):
            ok = asyncio.run(repo.update_client_images_by_phone("861@c.us"))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861@c.us",), {})])

    def test_images_rejected_and_error(self):
        with _fake("incr_client_images", [], {"ok": False, "reason": "not_found"}):
            self.assertFalse(asyncio.run(repo.update_client_images_by_phone("861")))
        with _fake("incr_client_images", [],
                   exc=CrmConnectionError("refused")):
            self.assertFalse(asyncio.run(repo.update_client_images_by_phone("861")))
        with _fake("incr_client_images", [], None):
            self.assertFalse(asyncio.run(repo.update_client_images_by_phone("861")))

    def test_send_video_params(self):
        calls = []
        with _fake("set_client_sent_video", calls, {"ok": True, "affected": 1}):
            ok = asyncio.run(repo.update_client_send_video("861@c.us", 1))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861@c.us", 1), {})])

    def test_send_video_failures(self):
        with _fake("set_client_sent_video", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.update_client_send_video("861", 0)))
        with _fake("set_client_sent_video", [], exc=CrmTimeoutError("timeout")):
            self.assertFalse(asyncio.run(repo.update_client_send_video("861", 0)))

    def test_visitor_video_params(self):
        calls = []
        with _fake("set_visitor_video", calls, {"ok": True, "affected": 1}):
            ok = asyncio.run(repo.update_visitor_video("861@c.us", 1))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861@c.us", 1), {})])

    def test_visitor_video_failures(self):
        with _fake("set_visitor_video", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.update_visitor_video("861", 0)))
        with _fake("set_visitor_video", [], None):
            self.assertFalse(asyncio.run(repo.update_visitor_video("861", 0)))

    def test_business_card_success(self):
        calls = []
        with _fake("set_business_card_recipient", calls,
                   {"ok": True, "affected": 1}):
            ok = asyncio.run(repo.update_client_business_card("861@c.us"))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861@c.us",), {})])

    def test_business_card_failures(self):
        with _fake("set_business_card_recipient", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.update_client_business_card("861")))
        with _fake("set_business_card_recipient", [],
                   exc=CrmHttpError("HTTP 500", status_code=500)):
            self.assertFalse(asyncio.run(repo.update_client_business_card("861")))
        with _fake("set_business_card_recipient", [], None):
            self.assertFalse(asyncio.run(repo.update_client_business_card("861")))


class TestEmailManageSingleTableWrites(_Base):
    def test_email_image_params(self):
        calls = []
        with _fake("update_email_image", calls, {"ok": True, "affected": 1}):
            ok = asyncio.run(repo.update_email_images_by_phone(
                "http://x/a.png", "861@c.us"))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861@c.us", "http://x/a.png"), {})])

    def test_email_image_failures(self):
        with _fake("update_email_image", [], {"ok": False, "reason": "not_found"}):
            self.assertFalse(asyncio.run(repo.update_email_images_by_phone("u", "861")))
        with _fake("update_email_image", [], exc=CrmTimeoutError("timeout")):
            self.assertFalse(asyncio.run(repo.update_email_images_by_phone("u", "861")))
        with _fake("update_email_image", [], None):
            self.assertFalse(asyncio.run(repo.update_email_images_by_phone("u", "861")))

    def test_email_args_params(self):
        calls = []
        with _fake("update_email_args", calls, {"ok": True, "affected": 1}):
            ok = asyncio.run(repo.update_email_args_by_phone("A", "861@c.us"))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861@c.us", "A"), {})])

    def test_email_args_failures(self):
        with _fake("update_email_args", [], {"ok": False}):
            self.assertFalse(asyncio.run(repo.update_email_args_by_phone("A", "861")))
        with _fake("update_email_args", [], exc=CrmConnectionError("refused")):
            self.assertFalse(asyncio.run(repo.update_email_args_by_phone("A", "861")))

    def test_insert_email_record_success(self):
        calls = []
        with _fake("insert_email_record", calls, {"ok": True}):
            ok = asyncio.run(message_repository.insert_email_record(
                "861@c.us", "johnny"))
        self.assertTrue(ok)
        self.assertEqual(calls, [(("861@c.us", "johnny"), {})])

    def test_insert_email_record_duplicate_ok(self):
        """1062 由 6001 视为成功，6003 只按 ok 判断。"""
        with _fake("insert_email_record", [], {"ok": True}):
            self.assertTrue(asyncio.run(message_repository.insert_email_record(
                "861@c.us", "johnny")))

    def test_insert_email_record_none_recipient(self):
        calls = []
        with _fake("insert_email_record", calls, {"ok": True}):
            asyncio.run(message_repository.insert_email_record("861@c.us"))
        self.assertEqual(calls, [(("861@c.us", None), {})])

    def test_insert_email_record_failures(self):
        with _fake("insert_email_record", [], {"ok": False, "reason": "write_failed"}):
            self.assertFalse(asyncio.run(
                message_repository.insert_email_record("861@c.us", "johnny")))
        with _fake("insert_email_record", [], exc=CrmHttpError("HTTP 500")):
            self.assertFalse(asyncio.run(
                message_repository.insert_email_record("861@c.us", "johnny")))
        with _fake("insert_email_record", [], None):
            self.assertFalse(asyncio.run(
                message_repository.insert_email_record("861@c.us", "johnny")))


class TestProjectBackfillWrite(_Base):
    def _run(self, result=None, exc=None):
        from api import project_backfill as pf
        calls = []

        async def fake(self, phone, payload):
            calls.append((phone, payload))
            if exc is not None:
                raise exc
            return result

        with patch.object(CrmClient, "write_project_info", fake), \
                patch.object(pf, "get_db_connection", _forbid_db):
            ok = asyncio.run(pf._write("861@c.us", "needs LED"))
        return ok, calls

    def test_success_payload(self):
        ok, calls = self._run({"ok": True})
        self.assertTrue(ok)
        phone, payload = calls[0]
        self.assertEqual(phone, "861@c.us")
        data = json.loads(payload)
        self.assertEqual(data["details"], "needs LED")
        self.assertEqual(len(data["follow_time"]), 10)  # YYYY-MM-DD

    def test_rejected_returns_false(self):
        ok, _ = self._run({"ok": False, "reason": "write_failed"})
        self.assertFalse(ok)

    def test_error_returns_false(self):
        ok, _ = self._run(exc=CrmTimeoutError("timeout"))
        self.assertFalse(ok)

    def test_non_dict_returns_false(self):
        ok, _ = self._run(None)
        self.assertFalse(ok)


class TestCrmClientBatch1Methods(unittest.TestCase):
    """新增 9 个 CrmClient 方法：POST 到 /internal/crm/...，payload 不变形。"""

    CASES = [
        ("update_client_email", ("861@c.us",),
         "/internal/crm/client_infos_email", {"phone_number": "861@c.us"}),
        ("incr_client_images", ("861@c.us",),
         "/internal/crm/client_infos_images_incr", {"phone_number": "861@c.us"}),
        ("set_client_sent_video", ("861@c.us", 1),
         "/internal/crm/client_infos_sent_video",
         {"phone_number": "861@c.us", "value": 1}),
        ("set_visitor_video", ("861@c.us", 0),
         "/internal/crm/client_infos_visitor_video",
         {"phone_number": "861@c.us", "value": 0}),
        ("write_project_info", ("861@c.us", '{"details":"x"}'),
         "/internal/crm/client_infos_project_info",
         {"phone_number": "861@c.us", "project_info": '{"details":"x"}'}),
        ("update_email_image", ("861@c.us", "http://x/a.png"),
         "/internal/crm/email_manage_image_url",
         {"phone_number": "861@c.us", "image_path": "http://x/a.png"}),
        ("update_email_args", ("861@c.us", "A"),
         "/internal/crm/email_manage_order_args",
         {"phone_number": "861@c.us", "order_args": "A"}),
        ("insert_email_record", ("861@c.us", "johnny"),
         "/internal/crm/email_manage_record",
         {"phone_number": "861@c.us", "recipient": "johnny"}),
        ("set_business_card_recipient", ("861@c.us",),
         "/internal/crm/new_client_business_card", {"phone_number": "861@c.us"}),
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

                client = CrmClient(base_url="http://127.0.0.1:6001", client=object())
                with patch.object(CrmClient, "_request", fake_request):
                    asyncio.run(getattr(client, name)(*args))
                self.assertEqual(sent["method"], "POST")
                self.assertEqual(sent["path"], path)
                self.assertEqual(sent["payload"], payload)
                self.assertEqual(sent["retries"], 0)


if __name__ == "__main__":
    unittest.main()
