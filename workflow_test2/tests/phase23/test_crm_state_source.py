"""Phase 23 · CRM/DB 状态读取与回退行为测试（不连真实服务）。"""
import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

import agents_team.agent_router as router  # noqa: E402


class TestStateSourceFallback(unittest.TestCase):
    def _run(self, source, crm_result=None, crm_raises=False, db_result="turing"):
        calls = []

        class FakeCrmStateService:
            def __init__(self, client=None, mode="db"):
                self.mode = mode
                calls.append(mode)

            async def agent_mode(self, phone, recipient):
                if self.mode == "crm":
                    if crm_raises:
                        raise RuntimeError("crm down")
                    return crm_result
                return db_result

        with patch.object(router, "mode_source", return_value=source), \
                patch("services.crm_state_service.CrmStateService",
                      FakeCrmStateService), \
                patch.object(router, "_crm_client", return_value=object()):
            result = asyncio.run(router._read_agent_mode("861@c.us", "elian.zhu"))
        return result, calls

    def test_db_source_only(self):
        result, calls = self._run("db", db_result="followup")
        self.assertEqual(result, "followup")
        self.assertEqual(calls, ["db"])

    def test_crm_source_uses_crm(self):
        result, calls = self._run("crm", crm_result="post_deal")
        self.assertEqual(result, "post_deal")
        self.assertEqual(calls, ["crm"])

    def test_crm_failure_falls_back_to_db(self):
        result, calls = self._run("crm", crm_raises=True, db_result="turing")
        self.assertEqual(result, "turing")
        self.assertEqual(calls, ["crm", "db"])

    def test_crm_unknown_mode_falls_back_to_db(self):
        result, calls = self._run("crm", crm_result="unknown", db_result="followup")
        self.assertEqual(result, "followup")
        self.assertEqual(calls, ["crm", "db"])


if __name__ == "__main__":
    unittest.main()
