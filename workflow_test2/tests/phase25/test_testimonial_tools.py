"""Phase 25 · CP7s testimonial tool extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import sale_tool, testimonial_tools  # noqa: E402


class TestTestimonialTool(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(sale_tool.send_testimonial_video,
                      testimonial_tools.send_testimonial_video)
        self.assertIs(sale_tool.pop_local_testimonial,
                      testimonial_tools.pop_local_testimonial)


if __name__ == "__main__":
    unittest.main()
