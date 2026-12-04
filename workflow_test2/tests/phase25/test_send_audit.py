"""Phase 25 · CP8 send audit contract."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
import sys
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import send_audit  # noqa: E402


class TestSendAudit(unittest.TestCase):
    def test_writes_masked_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "audit.jsonl")
            with patch.dict(os.environ, {"SEND_AUDIT_FILE": path}):
                send_audit.record(phone="8619926823167", recipient="elian.zhu",
                                  source="test", mode="DRY_RUN", ok=True,
                                  info="dry_run", text_len=12)
            with open(path, encoding="utf-8") as f:
                row = json.loads(f.readline())
        self.assertEqual(row["phone"], "***3167")
        self.assertEqual(row["mode"], "DRY_RUN")
        self.assertTrue(row["ok"])
        self.assertNotIn("text", row)


if __name__ == "__main__":
    unittest.main()
