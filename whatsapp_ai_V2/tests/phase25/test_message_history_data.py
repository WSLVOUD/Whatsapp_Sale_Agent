"""Phase 25 · CP6j message history module contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, message_history_data  # noqa: E402


class TestMessageHistoryDataExtraction(unittest.TestCase):
    def test_legacy_reexport(self):
        self.assertIs(client_data.pull_chat_history,
                      message_history_data.pull_chat_history)


if __name__ == "__main__":
    unittest.main()
