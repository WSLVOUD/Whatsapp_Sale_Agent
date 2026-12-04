"""Phase 25 · CP7d post-deal API extraction."""
import asyncio
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import executor, post_deal_api  # noqa: E402


class TestPostDealApiExtraction(unittest.TestCase):
    def test_executor_reexports(self):
        self.assertIs(executor.impl_post_deal_pending,
                      post_deal_api.impl_post_deal_pending)
        self.assertIs(executor.impl_post_deal_start,
                      post_deal_api.impl_post_deal_start)

    def test_pending_drains_queue(self):
        executor._pending_auto_start["861@c.us"] = [{"msg": "hi"}]
        got = asyncio.run(post_deal_api.impl_post_deal_pending("861@c.us"))
        self.assertEqual(got["count"], 1)
        self.assertNotIn("861@c.us", executor._pending_auto_start)


if __name__ == "__main__":
    unittest.main()
