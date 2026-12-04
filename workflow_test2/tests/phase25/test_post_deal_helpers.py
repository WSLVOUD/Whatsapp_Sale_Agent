"""Phase 25 · CP7c post-deal helper extraction contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import executor, post_deal_helpers  # noqa: E402


class TestPostDealHelpers(unittest.TestCase):
    def test_executor_reexports(self):
        for name in ("_brochures_sent_this_turn", "_guess_brochure_args",
                     "_post_deal_stage_hint", "_detect_bought_product"):
            self.assertIs(getattr(executor, name),
                          getattr(post_deal_helpers, name))

    def test_brochure_args_known_series(self):
        self.assertEqual(
            post_deal_helpers._guess_brochure_args(
                "TW31 series suits your project", "indoor fixed LED"),
            ("LED", "TW31", "indoor", "fixed"))

    def test_brochure_args_no_recommendation(self):
        self.assertEqual(post_deal_helpers._guess_brochure_args("hello", "hi"),
                         ("", "", "", ""))


if __name__ == "__main__":
    unittest.main()
