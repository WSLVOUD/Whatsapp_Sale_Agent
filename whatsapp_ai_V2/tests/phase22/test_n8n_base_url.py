"""Phase 22 · 6001 n8n AI 地址可配置测试（不发起网络请求）。"""
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import client  # noqa: E402


class TestAiWebhookUrl(unittest.TestCase):
    def test_default_is_production(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("N8N_AI_BASE_URL", None)
            self.assertEqual(client.ai_webhook_url("instance165793"),
                             "http://81.70.25.72:5678/webhook/ai")

    def test_env_override_used(self):
        with mock.patch.dict(os.environ,
                             {"N8N_AI_BASE_URL": "http://127.0.0.1:5679/"}):
            self.assertEqual(client.ai_webhook_url("instance165793"),
                             "http://127.0.0.1:5679/webhook/ai")

    def test_sam_uses_sam_ai_path(self):
        with mock.patch.dict(os.environ,
                             {"N8N_AI_BASE_URL": "http://127.0.0.1:5679"}):
            self.assertEqual(client.ai_webhook_url("instance195048"),
                             "http://127.0.0.1:5679/webhook/sam_ai")

    def test_no_hardcoded_url_at_dispatch(self):
        path = os.path.join(_SERVICE, "api", "client.py")
        src = open(path, encoding="utf-8").read()
        self.assertNotIn("INSTANCE_TO_AI_WEBHOOK.get(", src)
        self.assertIn("ai_webhook_url(request.instance)", src)


if __name__ == "__main__":
    unittest.main()
