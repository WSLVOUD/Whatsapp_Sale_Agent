"""Phase 24 · Agent Registry 基本契约。"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_team import agent_registry as reg  # noqa: E402
from agents_team.sale_team import manager, followup_agent, post_deal_agent  # noqa: E402


class TestAgentRegistry(unittest.TestCase):
    def test_mode_mapping_is_unchanged(self):
        self.assertIs(reg.agent_for_mode("followup"), followup_agent)
        self.assertIs(reg.agent_for_mode("post_deal"), post_deal_agent)

    def test_unknown_mode_uses_default(self):
        self.assertIs(reg.agent_for_mode("unknown"), manager)

    def test_names_contract(self):
        names = reg.agent_names()
        self.assertEqual(names["turing"], manager.name)
        self.assertEqual(names["followup"], followup_agent.name)
        self.assertEqual(names["post_deal"], post_deal_agent.name)


if __name__ == "__main__":
    unittest.main()
