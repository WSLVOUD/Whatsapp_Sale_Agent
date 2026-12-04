"""Phase 23 · Agent Runtime 告警辅助函数回归（修复 re 漏导入）。"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime.alerts import has_ai_response  # noqa: E402


class TestAlertHelpers(unittest.TestCase):
    def test_ai_response_detected(self):
        self.assertTrue(has_ai_response("ai: hello"))
        self.assertTrue(has_ai_response("AI: hi"))

    def test_user_message_not_ai_response(self):
        self.assertFalse(has_ai_response("user: hello"))
        self.assertFalse(has_ai_response(""))


if __name__ == "__main__":
    unittest.main()
