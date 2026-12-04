"""Phase 25 · CP7b feedback extraction contract."""
import asyncio
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import executor, feedback  # noqa: E402


class TestFeedbackExtraction(unittest.TestCase):
    def test_executor_reexports(self):
        self.assertIs(executor.write_feedback_to_md, feedback.write_feedback_to_md)
        self.assertIs(executor.write_usage_to_json, feedback.write_usage_to_json)
        self.assertEqual(executor.USAGE_STATS_FILE, feedback.USAGE_STATS_FILE)

    def test_writes_feedback_and_usage(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                self.assertTrue(asyncio.run(feedback.write_feedback_to_md(
                    "generated", "advice", 1)))
                self.assertTrue(os.path.exists(os.path.join("docs", "feedback1.md")))
                self.assertTrue(asyncio.run(feedback.write_usage_to_json(
                    "elian.zhu", "2026-11-19 17:20:00", 1, "861@c.us")))
                self.assertTrue(os.path.exists(feedback.USAGE_STATS_FILE))
            finally:
                os.chdir(old)


if __name__ == "__main__":
    unittest.main()
