"""Phase 27 · media proxy allowlist tests."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from fastapi import HTTPException  # noqa: E402
from api.media_proxy import _check  # noqa: E402


class TestMediaProxy(unittest.TestCase):
    def test_allows_ultramsg_s3(self):
        _check("https://s3.eu-central-1.amazonaws.com/ultramsgmedia/a/b")
        _check("https://api.ultramsg.com/instance1/media/x.pdf")

    def test_blocks_other_hosts(self):
        for url in ("http://s3.eu-central-1.amazonaws.com/x",
                    "https://evil.example.com/x",
                    "https://s3.eu-central-1.amazonaws.com.evil.com/x",
                    "https://user:pass@api.ultramsg.com/x"):
            with self.assertRaises(HTTPException):
                _check(url)


if __name__ == "__main__":
    unittest.main()
