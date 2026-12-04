"""Phase 25 · chat history data contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import chat_history_data, client_data  # noqa: E402


class TestChatHistoryDataExtraction(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(client_data.dbchat_history, chat_history_data.dbchat_history)
        self.assertIs(client_data.timestamp_to_datetime,
                      chat_history_data.timestamp_to_datetime)


if __name__ == "__main__":
    unittest.main()
