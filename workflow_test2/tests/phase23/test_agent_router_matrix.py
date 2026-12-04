"""Phase 23 · Agent Router 选择矩阵测试（不连 DB/CRM）。"""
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
from agents_team.sale_team import (  # noqa: E402
    manager, followup_agent, post_deal_agent)
from agents_team.ifp_team import ifp_agent  # noqa: E402


class TestAgentRouterMatrix(unittest.TestCase):
    def _resolve(self, mode=None, chain="main", phone="861@c.us",
                 recipient="elian.zhu", raises=False):
        async def fake_mode(_phone, _recipient):
            if raises:
                raise RuntimeError("crm down")
            return mode

        with patch.object(router, "_read_agent_mode", AsyncMock(side_effect=fake_mode)):
            return asyncio.run(router.resolve_agent(phone, chain, recipient))

    def test_turing_main(self):
        self.assertIs(self._resolve("turing"), manager)

    def test_followup(self):
        self.assertIs(self._resolve("followup"), followup_agent)

    def test_post_deal(self):
        self.assertIs(self._resolve("post_deal"), post_deal_agent)

    def test_unknown_mode_falls_back_to_default(self):
        self.assertIs(self._resolve("something_new"), manager)

    def test_no_phone_returns_default(self):
        self.assertIs(self._resolve(None, phone=""), manager)

    def test_ifp_chain_default_is_ifp_agent(self):
        self.assertIs(self._resolve("turing", chain="ifp"), ifp_agent)

    def test_ifp_chain_followup_still_followup(self):
        self.assertIs(self._resolve("followup", chain="ifp"), followup_agent)

    def test_read_failure_returns_default(self):
        self.assertIs(self._resolve(raises=True), manager)

    def test_recipient_is_passed_to_state_reader(self):
        called = {}

        async def fake_mode(phone, recipient):
            called["phone"] = phone
            called["recipient"] = recipient
            return "turing"

        with patch.object(router, "_read_agent_mode", AsyncMock(side_effect=fake_mode)):
            asyncio.run(router.resolve_agent("861@c.us", "main", "johnny"))
        self.assertEqual(called, {"phone": "861@c.us", "recipient": "johnny"})


if __name__ == "__main__":
    unittest.main()
