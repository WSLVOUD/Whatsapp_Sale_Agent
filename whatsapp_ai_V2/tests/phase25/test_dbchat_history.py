"""Phase 25 · CP5d history routes contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, dbchat_history  # noqa: E402


class TestDbchatHistoryExtraction(unittest.TestCase):
    def test_routes_moved(self):
        new = {r.path for r in dbchat_history.db_history_router.routes}
        old = {r.path for r in dbchat.db_router.routes}
        for p in ("/db/chat_meta", "/db/all_chat", "/db/search_chat"):
            self.assertIn(p, new)
            self.assertNotIn(p, old)


if __name__ == "__main__":
    unittest.main()
