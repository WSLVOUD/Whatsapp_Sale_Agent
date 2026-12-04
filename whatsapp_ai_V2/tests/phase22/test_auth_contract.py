"""Phase 22 · 6001 JWT 签发/验证契约测试（离线）。"""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import jwt

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import auth  # noqa: E402


class TestAuthContract(unittest.TestCase):
    def setUp(self):
        self.secret = "phase22-6001-test-secret"

    def test_create_and_decode(self):
        with mock.patch.object(auth, "SECRET_KEY", self.secret):
            token = auth.create_access_token(
                {"sub": "johnny", "name": "Johnny", "role": "user"})
            payload = auth.decode_token(token)
        self.assertEqual(payload["sub"], "johnny")
        self.assertEqual(payload["name"], "Johnny")

    def test_wrong_secret_rejected(self):
        with mock.patch.object(auth, "SECRET_KEY", self.secret):
            token = auth.create_access_token({"sub": "x", "name": "x"})
        with mock.patch.object(auth, "SECRET_KEY", "another-secret"):
            self.assertIsNone(auth.decode_token(token))

    def test_expired_rejected(self):
        token = jwt.encode(
            {"sub": "x", "name": "x",
             "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
            self.secret, algorithm="HS256")
        with mock.patch.object(auth, "SECRET_KEY", self.secret):
            self.assertIsNone(auth.decode_token(token))

    def test_malformed_rejected(self):
        with mock.patch.object(auth, "SECRET_KEY", self.secret):
            self.assertIsNone(auth.decode_token("not-a-jwt"))

    def test_wrong_algorithm_rejected(self):
        token = jwt.encode({"sub": "x", "name": "x", "exp": 9999999999},
                           self.secret, algorithm="HS512")
        with mock.patch.object(auth, "SECRET_KEY", self.secret):
            self.assertIsNone(auth.decode_token(token))

    def test_source_has_no_hardcoded_secret(self):
        path = os.path.join(_SERVICE, "api", "auth.py")
        src = open(path, encoding="utf-8").read()
        self.assertIn("secrets.token_urlsafe", src)
        self.assertNotIn("isemc-info-manage-2026-secret-key", src)


if __name__ == "__main__":
    unittest.main()
