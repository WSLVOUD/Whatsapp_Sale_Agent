"""Phase 27 · CP27-1 测试环境默认地址隔离。"""
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

import api.client as client  # noqa: E402


class TestTestEnvDefaults(unittest.TestCase):
    def test_test_env_uses_5679_and_6103(self):
        with patch.dict(os.environ, {"APP_ENV": "test"}, clear=False):
            os.environ.pop("N8N_AI_BASE_URL", None)
            os.environ.pop("FOLLOWER_BASE_URL", None)
            self.assertEqual(client._default_n8n_ai_base(), "http://127.0.0.1:5679")
            self.assertEqual(client._default_crm_base(), "http://127.0.0.1:6103")
            self.assertTrue(client.ai_webhook_url("instance163251").startswith(
                "http://127.0.0.1:5679/"))

    def test_production_default_unchanged(self):
        with patch.dict(os.environ, {"APP_ENV": "production"}, clear=False):
            os.environ.pop("N8N_AI_BASE_URL", None)
            os.environ.pop("FOLLOWER_BASE_URL", None)
            self.assertEqual(client._default_n8n_ai_base(), "http://81.70.25.72:5678")
            self.assertEqual(client._default_crm_base(), "http://127.0.0.1:6003")


if __name__ == "__main__":
    unittest.main()
