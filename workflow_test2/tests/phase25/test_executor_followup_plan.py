"""Phase 25 · CP7ar followup plan API extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import executor, followup_plan_api  # noqa: E402


class TestFollowupPlanApi(unittest.TestCase):
    def test_reexport(self):
        self.assertIs(executor.impl_get_followup_plan,
                      followup_plan_api.impl_get_followup_plan)


if __name__ == "__main__":
    unittest.main()
