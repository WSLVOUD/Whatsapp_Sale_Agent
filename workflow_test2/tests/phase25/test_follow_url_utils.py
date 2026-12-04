"""Phase 25 · CP7aa follow URL utils extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_system_service, follow_url_utils  # noqa: E402


class TestFollowUrlUtils(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(follow_system_service._is_public_http_url,
                      follow_url_utils._is_public_http_url)
        self.assertIs(follow_system_service._sniff_file_type,
                      follow_url_utils._sniff_file_type)

    def test_blocks_private_and_localhost(self):
        self.assertFalse(follow_url_utils._is_public_http_url("http://127.0.0.1/a"))
        self.assertFalse(follow_url_utils._is_public_http_url("http://localhost/a"))
        self.assertTrue(follow_url_utils._is_public_http_url("https://example.com/a"))


if __name__ == "__main__":
    unittest.main()
