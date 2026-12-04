"""Phase 25 · CP7q media record extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import media_record, sale_tool  # noqa: E402


class TestMediaRecordExtraction(unittest.TestCase):
    def test_reexports(self):
        for name in ("_body_id", "_fill_sent_doc_filename",
                     "_schedule_fill_filename", "_record_outbound_media"):
            self.assertIs(getattr(sale_tool, name), getattr(media_record, name))


if __name__ == "__main__":
    unittest.main()
