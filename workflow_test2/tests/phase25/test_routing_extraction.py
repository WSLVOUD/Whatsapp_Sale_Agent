"""Phase 25 · CP7a routing extraction contract."""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import executor, routing  # noqa: E402


class TestRoutingExtraction(unittest.TestCase):
    def test_executor_reexports_same_function(self):
        self.assertIs(executor.pick_agent_by_state, routing.pick_agent_by_state)

    def test_no_chatid_returns_default(self):
        from agents_team.sale_team import manager
        self.assertIs(asyncio.run(routing.pick_agent_by_state("")), manager)

    def test_chatid_delegates_to_registry(self):
        marker = object()

        async def fake_resolve(phone, chain="main", recipient=""):
            self.assertEqual(phone, "861@c.us")
            self.assertEqual(chain, "main")
            self.assertEqual(recipient, "johnny")
            return marker

        with patch("agent_runtime.registry.resolve_agent", fake_resolve):
            got = asyncio.run(routing.pick_agent_by_state(
                "ChatID: 861@c.us", "johnny"))
        self.assertIs(got, marker)


if __name__ == "__main__":
    unittest.main()
