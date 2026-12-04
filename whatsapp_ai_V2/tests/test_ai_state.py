"""阶段五：AI 状态统一保护测试（不连数据库）。

对应实施计划 §5.6 / §2.4：
  * 数据库读不到状态时不得放行 AI（fail-closed，两个服务一致）
  * 6001 设置 AI 状态后必须回写 new_client（n8n 读这张表）
  * 客户消息里的 🤝 不能关闭自己的 AI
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

os.environ.setdefault("WHATSAPP_MAIL_SENDER_EMAIL", "test@example.com")
os.environ.setdefault("WHATSAPP_MAIL_SENDER_PASSWORD", "test-only")

from common_func import client_data as cd          # noqa: E402
from common_func import message_origin as mo       # noqa: E402
import api.dbchat as dbchat                        # noqa: E402
import api.client as client                        # noqa: E402

# Windows 控制台默认 GBK，打印 🤝 会抛 UnicodeEncodeError；测试里统一用 UTF-8
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_WF_PATH = os.path.join(os.path.dirname(_SERVICE), "workflow_test2")
sys.path.insert(0, _WF_PATH)
from dbmysql import caozuo                          # noqa: E402
# 只借用 6003 的 dbmysql.caozuo；立刻移除路径，避免 6003 的 `services` 包
# 遮蔽 6001 的同名包（此前导致 get_ai_state 误报 ModuleNotFoundError）。
sys.path.remove(_WF_PATH)


class FakeCursor:
    def __init__(self, state):
        self.state = state
        self.rowcount = 0
        self._row = None

    async def execute(self, sql, args=None):
        s = " ".join(str(sql).split())
        self.state["sql"].append((s, args))
        handler = self.state.get("on_execute")
        if handler:
            handler(s, args, self)

    async def fetchone(self):
        return self._row

    async def fetchall(self):
        return []


class FakeCursorCtx:
    def __init__(self, cur):
        self.cur = cur

    async def __aenter__(self):
        return self.cur

    async def __aexit__(self, *a):
        return False


class FakeConn:
    def __init__(self, state):
        self.state = state

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def cursor(self, *a, **k):
        return FakeCursorCtx(FakeCursor(self.state))

    async def commit(self):
        self.state["committed"] = True


def factory(state):
    def _f(*a, **k):
        if state.get("raise"):
            raise RuntimeError("db down")
        return FakeConn(state)
    return _f


def new_state(on_execute=None, raise_=False):
    return {"sql": [], "on_execute": on_execute, "raise": raise_, "committed": False}


class TestClientDataFailClosed(unittest.TestCase):
    def test_exception_with_recipient_returns_zero(self):
        state = new_state(raise_=True)
        with patch("common_func.db_infra.get_db_connection", factory(state)):
            self.assertEqual(asyncio.run(cd.get_ai_state("861@c.us", "johnny")), 0)

    def test_exception_without_recipient_returns_zero(self):
        """以前无 recipient 时异常返回 1（放行），现在必须 0。"""
        state = new_state(raise_=True)
        with patch("common_func.db_infra.get_db_connection", factory(state)):
            self.assertEqual(asyncio.run(cd.get_ai_state("861@c.us")), 0)

    def test_missing_row_still_defaults_on(self):
        """无记录仍按「新客户默认接入」处理——这是既有数据模型行为，阶段五不改。"""
        state = new_state()
        with patch("common_func.db_infra.get_db_connection", factory(state)):
            self.assertEqual(asyncio.run(cd.get_ai_state("861@c.us", "johnny")), 1)

    def test_paused_row_returns_zero(self):
        state = new_state(on_execute=lambda s, a, c: setattr(c, "_row", {"ai_state": 0}))
        with patch("common_func.db_infra.get_db_connection", factory(state)):
            self.assertEqual(asyncio.run(cd.get_ai_state("861@c.us", "johnny")), 0)


class TestCaoZuoFailClosed(unittest.TestCase):
    def setUp(self):
        self._orig = caozuo._contact_state_schema_ready
        caozuo._contact_state_schema_ready = True

    def tearDown(self):
        caozuo._contact_state_schema_ready = self._orig

    def test_exception_with_recipient_returns_zero(self):
        state = new_state(raise_=True)
        with patch.object(caozuo, "get_db_connection", factory(state)):
            self.assertEqual(asyncio.run(caozuo.get_ai_state("861@c.us", "johnny")), 0)

    def test_exception_without_recipient_returns_zero(self):
        state = new_state(raise_=True)
        with patch.object(caozuo, "get_db_connection", factory(state)):
            self.assertEqual(asyncio.run(caozuo.get_ai_state("861@c.us")), 0)

    def test_paused_row_returns_zero(self):
        state = new_state(on_execute=lambda s, a, c: setattr(c, "_row", {"ai_state": 0}))
        with patch.object(caozuo, "get_db_connection", factory(state)):
            self.assertEqual(asyncio.run(caozuo.get_ai_state("861@c.us", "johnny")), 0)


class TestSyncLegacyAiState(unittest.TestCase):
    def _run(self, max_value, raise_=False):
        state = new_state(raise_=raise_)

        def handler(sql, args, cur):
            if sql.startswith("SELECT MAX(ai_state)"):
                cur._row = (max_value,)

        state["on_execute"] = handler
        with patch("common_func.db_infra.get_db_connection", factory(state)):
            ok = asyncio.run(cd.sync_legacy_ai_state("861@c.us"))
        return ok, state

    def test_syncs_zero_when_all_paused(self):
        ok, state = self._run(0)
        self.assertTrue(ok)
        upsert = [a for s, a in state["sql"] if s.startswith("INSERT INTO new_client")]
        self.assertEqual(upsert[0], ("861@c.us", 0, 0))

    def test_syncs_one_when_any_open(self):
        ok, state = self._run(1)
        self.assertTrue(ok)
        upsert = [a for s, a in state["sql"] if s.startswith("INSERT INTO new_client")]
        self.assertEqual(upsert[0], ("861@c.us", 1, 1))

    def test_failure_returns_false(self):
        ok, _ = self._run(0, raise_=True)
        self.assertFalse(ok)


class TestSetAiStateSyncsLegacy(unittest.TestCase):
    def test_recipient_branch_writes_new_client(self):
        state = new_state()

        def handler(sql, args, cur):
            if sql.startswith("SELECT 1 FROM customers"):
                cur._row = (1,)
            elif sql.startswith("SELECT MAX(ai_state)"):
                cur._row = (0,)

        state["on_execute"] = handler
        with patch("common_func.db_infra.get_db_connection", factory(state)):
            ok = asyncio.run(cd.set_ai_state("861@c.us", 0, "johnny"))
        self.assertTrue(ok)
        self.assertTrue(
            any(s.startswith("INSERT INTO new_client") for s, _ in state["sql"]),
            "设置 AI 状态后必须回写 new_client")


class TestHandshakeRoleGuard(unittest.TestCase):
    def _run(self, origin, chat="🤝"):
        calls = []

        async def fake_set(phone, enabled, recipient=None):
            calls.append((phone, enabled, recipient))
            return True

        state = new_state()
        with patch.object(dbchat, "get_db_connection", factory(state)):
            with patch.object(cd, "set_ai_state", fake_set):
                asyncio.run(dbchat._handle_handshake_state(
                    "861@c.us", "johnny", chat, origin))
        return calls

    def test_customer_cannot_pause_ai(self):
        self.assertEqual(self._run(mo.CUSTOMER), [])

    def test_customer_cannot_resume_ai(self):
        self.assertEqual(self._run(mo.CUSTOMER, "🤝🤝"), [])

    def test_human_can_pause_ai(self):
        calls = self._run(mo.HUMAN)
        self.assertEqual(calls, [("861@c.us", 0, "johnny")])

    def test_human_can_resume_ai(self):
        calls = self._run(mo.HUMAN, "🤝🤝")
        self.assertEqual(calls, [("861@c.us", 1, "johnny")])

    def test_ai_message_does_not_control_switch(self):
        """AI 回复里带 🤝 不能改开关。"""
        self.assertEqual(self._run(mo.AI), [])

    def test_non_emoji_ignored(self):
        self.assertEqual(self._run(mo.HUMAN, "hello 🤝 world"), [])

    def test_unresolved_outbound_still_works(self):
        """阶段七之前，业务员手机发的消息来源是 outbound_unresolved，🤝 必须仍然有效。"""
        calls = self._run(mo.OUTBOUND_UNRESOLVED)
        self.assertEqual(calls, [("861@c.us", 0, "johnny")])

    def test_system_event_ignored(self):
        self.assertEqual(self._run(mo.SYSTEM), [])


class TestExplicitResumeClearsTakeover(unittest.TestCase):
    """业务员明确开启 AI 时必须解除人工接管，否则界面显示已接入但 AI 不回复。"""

    def _run_resume(self, ok=True, recipient="johnny"):
        calls = []

        async def fake_set(phone, enabled, recipient=None):
            return ok

        async def fake_clear(phone, rec):
            calls.append((phone, rec))
            return True

        with patch.object(client, "set_ai_state", fake_set):
            with patch.object(client, "_clear_takeover", fake_clear):
                r = asyncio.run(client.resume_ai(ChatID="861@c.us", recipient=recipient))
        return r, calls

    def test_resume_clears_takeover(self):
        r, calls = self._run_resume()
        self.assertEqual(r["state"], "sucess")
        self.assertTrue(r["takeover_cleared"])
        self.assertEqual(calls, [("861@c.us", "johnny")])

    def test_resume_failure_does_not_clear(self):
        r, calls = self._run_resume(ok=False)
        self.assertEqual(r["state"], "failed")
        self.assertNotIn("takeover_cleared", r)
        self.assertEqual(calls, [])

    def test_resume_without_recipient_does_not_clear(self):
        r, calls = self._run_resume(recipient="")
        self.assertFalse(r["takeover_cleared"])
        self.assertEqual(calls, [])


class TestEmojiResumeClearsTakeover(unittest.TestCase):
    def _run(self, text, ok=True):
        cleared = []
        saved = []

        async def fake_set(phone, enabled, recipient=None):
            return ok

        async def fake_clear(phone, rec):
            cleared.append((phone, rec))
            return True

        async def fake_save(phone, text, recipient):
            saved.append(text)

        async def fake_notify(*a, **k):
            return None

        with patch.object(client, "set_ai_state", fake_set):
            with patch.object(client, "_clear_takeover", fake_clear):
                with patch.object(client, "_save_emoji_message", fake_save):
                    with patch.object(client, "_notify_6003_ai_state", fake_notify):
                        r = asyncio.run(client.emoji_switch(
                            ChatID="861@c.us", recipient="johnny", text=text))
        return r, cleared

    def test_double_emoji_resume_clears(self):
        r, cleared = self._run("🤝🤝")
        self.assertEqual(r["action"], "resume")
        self.assertEqual(cleared, [("861@c.us", "johnny")])

    def test_single_emoji_pause_does_not_clear(self):
        r, cleared = self._run("🤝")
        self.assertEqual(r["action"], "pause")
        self.assertEqual(cleared, [])


if __name__ == "__main__":
    unittest.main()
