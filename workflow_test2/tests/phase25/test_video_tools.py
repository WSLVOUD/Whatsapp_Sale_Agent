"""Phase 25 · CP7e video tool extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import sale_tool, video_tools  # noqa: E402


class TestVideoTools(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(sale_tool.send_case_video, video_tools.send_case_video)
        self.assertIs(sale_tool._send_case_video_bg, video_tools._send_case_video_bg)
        for name in ("pop_match_type", "pop_local_videos",
                     "case_video_already_sent", "send_case_video_direct"):
            self.assertIs(getattr(sale_tool, name), getattr(video_tools, name))


if __name__ == "__main__":
    unittest.main()
