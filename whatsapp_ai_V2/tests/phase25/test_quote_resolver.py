"""Phase 25 · CP6h quote resolver contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, quote_resolver  # noqa: E402


class TestQuoteResolverExtraction(unittest.TestCase):
    def test_legacy_reexports(self):
        for name in ("_quote_url", "_quote_media_label", "_nearby_media_quote",
                     "resolve_quoted_text"):
            self.assertIs(getattr(client_data, name),
                          getattr(quote_resolver, name))


if __name__ == "__main__":
    unittest.main()
