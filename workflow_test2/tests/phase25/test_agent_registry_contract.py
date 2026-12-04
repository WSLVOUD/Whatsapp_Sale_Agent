"""Phase 26 · CP26-6 agent registry contract tests."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_team import agent_registry as reg  # noqa: E402


class _Fake:
    name = "FakeAgent"


class TestAgentRegistryContract(unittest.TestCase):
    def tearDown(self):
        reg.reset_registry()

    def test_default_modes_resolve_existing_agents(self):
        self.assertEqual(reg.agent_for_mode("turing").name, "Turing")
        self.assertEqual(reg.agent_for_mode("followup").name, "FollowUp")
        self.assertEqual(reg.agent_for_mode("post_deal").name, "AfterSales")

    def test_register_custom_provider(self):
        reg.register_agent(reg.MODE_FOLLOWUP, lambda: _Fake())
        self.assertEqual(reg.agent_for_mode("followup").name, "FakeAgent")
        self.assertEqual(reg.agent_for_mode("turing").name, "Turing")

    def test_unknown_mode_rejected(self):
        with self.assertRaises(ValueError):
            reg.register_agent("bogus", lambda: _Fake())

    def test_unknown_mode_resolution_falls_back(self):
        self.assertEqual(reg.agent_for_mode("bogus").name, "Turing")


if __name__ == "__main__":
    unittest.main()
