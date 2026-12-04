"""接管释放（显式开启 AI）与 worker 发送登记的测试（不连数据库）。"""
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

from dbmysql import caozuo                    # noqa: E402
from dbmysql import outbound_origin as oo     # noqa: E402
from dbmysql import outbox_worker as worker    # noqa: E402
from dbmysql.repositories import customer_owner_repository as owner_repo  # noqa: E402
import api.follow_system as fs
from services import follow_system_service as fsr                # noqa: E402
from services import follow_ai_state as fai                     # noqa: E402


class FakeCursor:
    def __init__(self, state):
        self.state = state
        self.rowcount = 0

    async def execute(self, sql, args=None):
        self.state["sql"].append((" ".join(str(sql).split()), args))
        self.rowcount = self.state.get("rowcount", 0)


class Ctx:
    def __init__(self, c):
        self.c = c

    async def __aenter__(self):
        return self.c

    async def __aexit__(self, *a):
        return False


class Conn:
    def __init__(self, state):
        self.state = state

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def cursor(self, *a, **k):
        return Ctx(FakeCursor(self.state))

    async def commit(self):
        pass


class TestCaoZuoClearTakeover(unittest.TestCase):
    """Phase 13：caozuo.clear_takeover 已改为经 CrmClient 调 6001。"""

    def _run(self, ok=True, raise_=False):
        calls = []

        async def fake_clear(self, phone, recipient):
            calls.append((phone, recipient))
            if raise_:
                raise RuntimeError("crm down")
            return {"ok": ok}

        from clients.crm_client import CrmClient
        with patch.object(CrmClient, "clear_takeover", fake_clear):
            result = asyncio.run(caozuo.clear_takeover("861@c.us", "johnny"))
        return result, calls

    def test_delegates_to_crm_api(self):
        ok, calls = self._run()
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us", "johnny")])

    def test_rejected_returns_false(self):
        ok, _ = self._run(ok=False)
        self.assertFalse(ok)

    def test_crm_error_returns_false(self):
        ok, _ = self._run(raise_=True)
        self.assertFalse(ok)


class TestFollowSystemRelease(unittest.TestCase):
    def _run(self, enabled):
        calls = {"clear": [], "kickoff": []}

        async def fake_set(phone, enabled, recipient=None):
            return True

        async def fake_clear(phone, recipient):
            calls["clear"].append((phone, recipient))
            return True

        async def fake_mode(phone, recipient):
            return "turing"

        def fake_kickoff(*a, **k):
            calls["kickoff"].append(a)

        with patch.object(fai, "set_ai_state", fake_set):
            with patch.object(fai, "clear_takeover", fake_clear):
                with patch.object(fai, "get_agent_mode", fake_mode):
                    with patch.object(fai, "kickoff_async", fake_kickoff):
                        from services import followup_plan_service as fps

                        async def fake_clear_next(*a, **k):
                            return None

                        async def fake_pause(*a, **k):
                            return 0

                        with patch.object(fps, "clear_next", fake_clear_next), \
                                patch.object(fps, "pause_pending_steps", fake_pause):
                            r = asyncio.run(fs.write_ai_state(
                                phone="861@c.us", enabled=enabled,
                                recipient="johnny"))
        return r, calls

    def test_enable_clears_takeover(self):
        r, calls = self._run(1)
        self.assertEqual(r["state"], "success")
        self.assertEqual(calls["clear"], [("861@c.us", "johnny")])

    def test_disable_does_not_clear(self):
        r, calls = self._run(0)
        self.assertEqual(calls["clear"], [])


class TestForceAiOnClearsTakeover(unittest.TestCase):
    """切换 Agent 会强制开启 AI，也必须解除接管。"""

    def test_force_ai_on_clears(self):
        calls = []

        async def fake_clear(phone, recipient):
            calls.append((phone, recipient))
            return True

        async def fake_sync(phone):
            return None

        async def fake_force(self, phone, recipient):
            calls.append(("force", phone, recipient))
            return {"ok": True}

        from clients.crm_client import CrmClient
        with patch.object(CrmClient, "force_ai_state", fake_force):
            with patch.object(caozuo, "clear_takeover", fake_clear):
                with patch.object(caozuo, "_sync_legacy_state", fake_sync):
                    ok = asyncio.run(fs._force_ai_on("861@c.us", "johnny"))
        self.assertTrue(ok)
        self.assertIn(("force", "861@c.us", "johnny"), calls)
        self.assertEqual(calls[-1], ("861@c.us", "johnny"))


class TestWorkerOriginRegistration(unittest.TestCase):
    def test_registers_ai_origin(self):
        calls = []

        async def fake_record(msgid, phone, recipient, origin):
            calls.append((msgid, phone, recipient, origin))
            return True

        with patch.object(oo, "record", fake_record):
            asyncio.run(worker._register_origin("861@c.us", "johnny", "7627"))
        self.assertEqual(calls, [("7627", "861@c.us", "johnny", "ai")])

    def test_empty_provider_id_skips(self):
        calls = []

        async def fake_record(*a, **k):
            calls.append(a)
            return True

        with patch.object(oo, "record", fake_record):
            asyncio.run(worker._register_origin("861@c.us", "johnny", ""))
        self.assertEqual(calls, [])

    def test_failure_is_silent(self):
        async def boom(*a, **k):
            raise RuntimeError("db down")

        with patch.object(oo, "record", boom):
            asyncio.run(worker._register_origin("861@c.us", "johnny", "7627"))


if __name__ == "__main__":
    unittest.main()
