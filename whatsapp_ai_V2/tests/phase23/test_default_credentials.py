"""Phase 23 · 默认凭证移除测试（不连接真实服务）。"""
import importlib
import logging
import os
import sys
import types
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

if "schedule" not in sys.modules:
    sys.modules["schedule"] = types.ModuleType("schedule")

_real_file_handler = logging.FileHandler
logging.FileHandler = lambda *a, **k: logging.NullHandler()
try:
    import public_sea  # noqa: E402
finally:
    logging.FileHandler = _real_file_handler


class TestNoDefaultCredentials(unittest.TestCase):
    def test_public_sea_requires_password(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("WHATSAPP_DB_PASSWORD", None)
            with self.assertRaises(RuntimeError):
                public_sea.MySQLDatabase()

    def test_public_sea_uses_env_password(self):
        with mock.patch.dict(os.environ,
                             {"WHATSAPP_DB_PASSWORD": "phase23-test"}):
            db = public_sea.MySQLDatabase()
        self.assertEqual(db.config["password"], "phase23-test")

    def test_no_hardcoded_credentials_in_source(self):
        # 不在源码里保存明文凭据字面量：断言串按片段拼接。
        forbidden_pw = "Turing@" + "2026Redis"
        for rel in ("public_sea.py", "common_func/redis_client.py"):
            src = open(os.path.join(_SERVICE, rel), encoding="utf-8").read()
            self.assertNotIn("infini_rag_flow", src, rel)
            self.assertNotIn(forbidden_pw, src, rel)

    def test_redis_unset_has_no_default_password(self):
        from common_func import redis_client as rc
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("REDIS_PASSWORD", None)
            os.environ.pop("REDIS_AUTH_DISABLED", None)
            reloaded = importlib.reload(rc)
            self.assertIsNone(reloaded.REDIS_CONFIG["password"])

    def test_redis_empty_password_is_none(self):
        from common_func import redis_client as rc
        with mock.patch.dict(os.environ, {"REDIS_PASSWORD": ""}):
            os.environ.pop("REDIS_AUTH_DISABLED", None)
            reloaded = importlib.reload(rc)
            self.assertIsNone(reloaded.REDIS_CONFIG["password"])

    def test_rag_token_required(self):
        from common_func import rag_data
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RAGFLOW_API_TOKEN", None)
            with self.assertRaises(RuntimeError):
                rag_data.query_rag("q", "d")

    def test_no_rag_token_literal(self):
        src = open(os.path.join(_SERVICE, "common_func", "rag_data.py"),
                   encoding="utf-8").read()
        self.assertNotIn("ragflow-IwYz", src)


if __name__ == "__main__":
    unittest.main()
