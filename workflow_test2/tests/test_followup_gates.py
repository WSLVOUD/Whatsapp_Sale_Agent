"""跟进反馈链路的两个闸门：开启时解除接管、定时发送尊重接管。"""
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

import api.follow_system as fs
from services import follow_system_service as fsr             # noqa: E402
import api.followup_scheduler as sched     # noqa: E402
from api import followup_plan as fp        # noqa: E402
from dbmysql import caozuo                 # noqa: E402


class TestFollowupEnableClearsTakeover(unittest.TestCase):
    def test_enable_clears(self):
        cleared = []

        async def fake_flags(phone, recipient=None):
            return {"profile_confirmed": 1, "followup_state": 1,
                    "agent_mode": "followup", "followup_on": 1}

        async def fake_set_followup(phone, enabled, recipient=None):
            return True

        async def fake_set_ai(phone, enabled, recipient=None):
            return True

        async def fake_clear(phone, recipient):
            cleared.append((phone, recipient))
            return True

        async def fake_mode(*a, **k):
            return True

        async def fake_on_enabled(*a, **k):
            return None

        def fake_kickoff(*a, **k):
            return True

        from services import follow_followup_toggle as ft
        with patch.object(ft, "get_followup_flags", fake_flags), \
                patch.object(ft, "set_followup_state", fake_set_followup), \
                patch.object(ft, "set_ai_state", fake_set_ai), \
                patch.object(ft, "clear_takeover", fake_clear), \
                patch.object(ft, "set_agent_mode", fake_mode), \
                patch.object(ft, "_on_followup_enabled", fake_on_enabled), \
                patch.object(ft, "kickoff_async", fake_kickoff):
            r = asyncio.run(fs.write_followup_state(
                phone="861@c.us", enabled=1, recipient="johnny"))
        self.assertEqual(r["state"], "success")
        self.assertEqual(cleared, [("861@c.us", "johnny")])


class TestSchedulerSkipsTakenOver(unittest.TestCase):
    def test_taken_over_step_is_cancelled(self):
        cancelled = []
        sent = []

        async def fake_stale():
            return 0

        async def fake_due(limit=20):
            return [{"id": 5, "phone_number": "861@c.us", "recipient": "johnny",
                     "ai_state": 1, "agent_mode": "followup", "state_follow": 1,
                     "step_no": 1, "content": "hello"}]

        async def fake_cancel(step_id):
            cancelled.append(step_id)
            return True

        async def fake_taken(phone, recipient):
            return True

        async def fake_send(*a, **k):
            sent.append(a)
            return True, ""

        with patch.object(fp, "fail_stale_steps", fake_stale), \
                patch.object(fp, "due_steps", fake_due), \
                patch.object(fp, "mark_step_cancelled", fake_cancel), \
                patch.object(caozuo, "is_taken_over", fake_taken):
            import api.unified_send as us
            with patch.object(us, "send_via_unified", fake_send):
                asyncio.run(sched._fire_planned_steps())
        self.assertEqual(cancelled, [5])
        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
