"""Phase 25 · CP5a dbchat stats route contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, dbchat_stats  # noqa: E402


class TestDbchatStatsExtraction(unittest.TestCase):
    def test_route_moved(self):
        paths = {r.path for r in dbchat_stats.db_stats_router.routes}
        self.assertIn("/db/customer_msg_count", paths)
        paths_old = {r.path for r in dbchat.db_router.routes}
        self.assertNotIn("/db/customer_msg_count", paths_old)

    def test_no_phone_returns_minus_one(self):
        import asyncio
        got = asyncio.run(dbchat_stats.customer_msg_count("", ""))
        self.assertEqual(got["count"], -1)
        self.assertEqual(got["error"], "no_phone")


if __name__ == "__main__":
    unittest.main()
