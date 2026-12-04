"""Outbox fencing / n8n 发送入口测试（离线，不连库、不发消息）。"""
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import outbox  # noqa: E402
from api import outbox_send  # noqa: E402


class _FakeCursor:
    def __init__(self, store):
        self.store = store
        self.rowcount = store.get("rowcount", 0)

    async def execute(self, sql, params=None):
        self.store["sql"] = " ".join(str(sql).split())
        self.store["params"] = list(params or [])
        self.rowcount = self.store.get("rowcount", 0)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _FakeConn:
    def __init__(self, store):
        self.store = store

    def cursor(self, *a, **k):
        return _FakeCursor(self.store)

    async def commit(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class TestOutboxFencing(unittest.IsolatedAsyncioTestCase):
    def _patch(self, store):
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def factory():
            yield _FakeConn(store)

        self._orig = outbox.get_db_connection
        outbox.get_db_connection = factory

    def tearDown(self):
        outbox.get_db_connection = self._orig

    async def test_mark_requires_fencing_token(self):
        store = {"rowcount": 1}
        self._patch(store)
        ok = await outbox.mark(7, outbox.STATUS_ACCEPTED, "pid", claim_version=5)
        self.assertTrue(ok)
        self.assertIn("claim_version=%s AND status=%s", store["sql"])
        self.assertEqual(store["params"][-2:], [5, outbox.STATUS_SENDING])

    async def test_stale_mark_returns_false(self):
        store = {"rowcount": 0}
        self._patch(store)
        ok = await outbox.mark(7, outbox.STATUS_ACCEPTED, "pid", claim_version=5)
        self.assertFalse(ok, "过期 worker 的写入必须被识别为失败")

    async def test_mark_persists_provider_msg_id(self):
        store = {"rowcount": 1}
        self._patch(store)
        await outbox.mark(7, outbox.STATUS_ACCEPTED, "2273", claim_version=1)
        self.assertIn("provider_msg_id=%s", store["sql"])
        self.assertIn("2273", store["params"])

    async def test_mark_without_token_keeps_legacy_behavior(self):
        store = {"rowcount": 1}
        self._patch(store)
        await outbox.mark(7, outbox.STATUS_ACCEPTED, "pid")
        self.assertNotIn("claim_version", store["sql"])

    async def test_retry_wait_uses_fencing_and_sets_next_attempt(self):
        store = {"rowcount": 1}
        self._patch(store)
        ok = await outbox.mark_retry_wait(7, 30, "429", claim_version=4)
        self.assertTrue(ok)
        self.assertIn("next_attempt_at", store["sql"])
        self.assertIn("claim_version=%s AND status=%s", store["sql"])
        self.assertEqual(store["params"][-2:], [4, outbox.STATUS_SENDING])

    async def test_retry_wait_stale_returns_false(self):
        store = {"rowcount": 0}
        self._patch(store)
        self.assertFalse(
            await outbox.mark_retry_wait(7, 30, "x", claim_version=4))


class TestOutboxSendLayer(unittest.IsolatedAsyncioTestCase):
    async def test_worker_mode_queues_and_does_not_send(self):
        calls = []

        async def fake_enqueue_ex2(**kw):
            calls.append(kw)
            return (11, True, None)

        with patch.object(outbox, "enqueue_ex2", fake_enqueue_ex2), \
             patch.object(outbox_send, "GLOBAL_MODE", "worker"):
            prep = await outbox_send.begin(
                "unified_text", "i", "r", "c", "text", {"text": "hi"})
        self.assertFalse(prep["proceed"])
        self.assertEqual(prep["reason"], "queued_for_worker")
        self.assertEqual(calls[0]["dispatch"], "worker")

    async def test_inline_mode_proceeds(self):
        async def fake_enqueue_ex2(**kw):
            return (12, True, None)

        with patch.object(outbox, "enqueue_ex2", fake_enqueue_ex2), \
             patch.object(outbox_send, "GLOBAL_MODE", "inline"):
            prep = await outbox_send.begin(
                "unified_text", "i", "r", "c", "text", {"text": "hi"})
        self.assertTrue(prep["proceed"])
        self.assertEqual(prep["oid"], 12)

    async def test_worker_mode_falls_back_inline_outside_whitelist(self):
        calls = []

        async def fake_enqueue_ex2(**kw):
            calls.append(kw)
            return (15, True, None)

        with patch.object(outbox, "enqueue_ex2", fake_enqueue_ex2), \
             patch.object(outbox_send, "GLOBAL_MODE", "worker"), \
             patch.dict(os.environ, {"OUTBOX_WORKER_ALLOW_CHATS": "999@c.us"}):
            prep = await outbox_send.begin(
                "unified_text", "i", "r", "8613@c.us", "text", {"text": "hi"})
        self.assertTrue(prep["proceed"], "白名单外的客户必须回退 inline，不能只入队")
        self.assertEqual(calls[0]["dispatch"], "inline")

    async def test_worker_mode_queues_inside_whitelist(self):
        calls = []

        async def fake_enqueue_ex2(**kw):
            calls.append(kw)
            return (16, True, None)

        with patch.object(outbox, "enqueue_ex2", fake_enqueue_ex2), \
             patch.object(outbox_send, "GLOBAL_MODE", "worker"), \
             patch.dict(os.environ, {"OUTBOX_WORKER_ALLOW_CHATS": "8613@c.us"}):
            prep = await outbox_send.begin(
                "unified_text", "i", "r", "8613@c.us", "text", {"text": "hi"})
        self.assertFalse(prep["proceed"])
        self.assertEqual(calls[0]["dispatch"], "worker")

    async def test_duplicate_suppression_when_enabled(self):
        async def fake_enqueue_ex2(**kw):
            return (13, False, None)  # 已存在

        async def fake_get(oid):
            return {"id": oid, "status": outbox.STATUS_ACCEPTED}

        with patch.object(outbox, "enqueue_ex2", fake_enqueue_ex2), \
             patch.object(outbox, "get", fake_get), \
             patch.object(outbox_send, "SUPPRESS_DUPLICATES", True), \
             patch.object(outbox_send, "GLOBAL_MODE", "inline"):
            prep = await outbox_send.begin(
                "unified_text", "i", "r", "c", "text", {"text": "hi"})
        self.assertFalse(prep["proceed"])
        self.assertIn("duplicate_", prep["reason"])

    async def test_no_suppression_by_default(self):
        async def fake_enqueue_ex2(**kw):
            return (14, False, None)

        with patch.object(outbox, "enqueue_ex2", fake_enqueue_ex2), \
             patch.object(outbox_send, "SUPPRESS_DUPLICATES", False), \
             patch.object(outbox_send, "GLOBAL_MODE", "inline"):
            prep = await outbox_send.begin(
                "unified_text", "i", "r", "c", "text", {"text": "hi"})
        self.assertTrue(prep["proceed"], "默认不能吞掉合法的重复正文消息")


class TestN8nOutboxEndpoint(unittest.IsolatedAsyncioTestCase):
    async def _call(self, **kw):
        from api import myteam
        import agent_runtime.outbox_api as obx

        async def _allow(phone, recipient):
            return ""

        # Phase 27: provider-path tests must explicitly leave DRY_RUN.
        with patch.object(obx, "_ai_gate_deny_reason", _allow), \
                patch("services.send_mode.is_dry_run", lambda: False):
            return await myteam.agent_outbox_send(**kw)

    async def test_missing_params(self):
        res = await self._call(instance="", to="", text="")
        self.assertFalse(res["ok"])
        self.assertEqual(res["info"], "missing_param")

    async def test_unknown_instance(self):
        res = await self._call(instance="instance-nope", to="8613@c.us", text="hi")
        self.assertFalse(res["ok"])
        self.assertEqual(res["info"], "unknown_instance")

    async def test_queued_for_worker(self):
        async def fake_begin(*a, **k):
            return {"oid": 1, "proceed": False,
                    "reason": "queued_for_worker", "mode": "worker"}

        with patch.object(outbox_send, "begin", fake_begin):
            res = await self._call(instance="instance195048",
                                   to="8613@c.us", text="hi")
        self.assertTrue(res["ok"])
        self.assertTrue(res["queued"])

    async def test_accepted_path_writes_back(self):
        ended = []

        async def fake_begin(*a, **k):
            return {"oid": 2, "proceed": True, "reason": "ok", "mode": "inline"}

        async def fake_end(oid, outcome, pid="", err=""):
            ended.append((oid, outcome, pid))

        def fake_send(recipient, phone, text, quoted="", action_id=""):
            return {"ok": True, "outcome": "accepted",
                    "provider_id": "2273", "error": "", "http_status": 200}

        import wa_send
        with patch.object(outbox_send, "begin", fake_begin), \
             patch.object(outbox_send, "end", fake_end), \
             patch.object(wa_send, "send_whatsapp_text_detailed", fake_send):
            res = await self._call(instance="instance195048",
                                   to="8613@c.us", text="hi")
        self.assertTrue(res["ok"])
        self.assertEqual(ended, [(2, "accepted", "2273")])

    async def test_ambiguous_result_is_not_ok(self):
        async def fake_begin(*a, **k):
            return {"oid": 3, "proceed": True, "reason": "ok", "mode": "inline"}

        async def fake_end(*a, **k):
            return True

        def fake_send(recipient, phone, text, quoted="", action_id=""):
            return {"ok": False, "outcome": "unknown",
                    "provider_id": "", "error": "timeout", "http_status": 0}

        import wa_send
        with patch.object(outbox_send, "begin", fake_begin), \
             patch.object(outbox_send, "end", fake_end), \
             patch.object(wa_send, "send_whatsapp_text_detailed", fake_send):
            res = await self._call(instance="instance195048",
                                   to="8613@c.us", text="hi")
        self.assertFalse(res["ok"])
        self.assertIn("timeout", res["info"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
