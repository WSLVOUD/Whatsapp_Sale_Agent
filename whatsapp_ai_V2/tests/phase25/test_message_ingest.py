"""Phase 25 · CP6k message ingest module contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, message_ingest  # noqa: E402


class TestMessageIngestExtraction(unittest.TestCase):
    def test_public_function_uses_module(self):
        self.assertIs(client_data.save_to_mysql_async,
                      message_ingest.save_to_mysql_async)


if __name__ == "__main__":
    unittest.main()
