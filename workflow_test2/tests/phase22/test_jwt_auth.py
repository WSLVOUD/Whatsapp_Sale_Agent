"""Phase 22 · 6003 验证 6001 JWT 的安全测试（离线，不发网络请求）。"""
import base64
import hashlib
import hmac
import json
import os
import sys
import time
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

import app as app_module  # noqa: E402

SECRET = "phase22-test-shared-secret"


def _b64(data: dict) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def make_token(secret: str, exp: int = None, sub: str = "johnny",
               alg: str = "HS256") -> str:
    header = {"alg": alg, "typ": "JWT"}
    payload = {"sub": sub, "name": "Johnny", "exp": exp or int(time.time()) + 300}
    signing = f"{_b64(header)}.{_b64(payload)}"
    sig = hmac.new(secret.encode("utf-8"), signing.encode("ascii"),
                   hashlib.sha256).digest()
    return f"{signing}.{base64.urlsafe_b64encode(sig).rstrip(b'=').decode('ascii')}"


class TestVerify6001Jwt(unittest.TestCase):
    def test_valid_token_accepted(self):
        token = make_token(SECRET)
        with mock.patch.object(app_module, "JWT_SECRET_6001", SECRET):
            self.assertEqual(app_module.verify_6001_jwt(token), "johnny")

    def test_wrong_signature_rejected(self):
        token = make_token("other-secret")
        with mock.patch.object(app_module, "JWT_SECRET_6001", SECRET):
            self.assertIsNone(app_module.verify_6001_jwt(token))

    def test_expired_token_rejected(self):
        token = make_token(SECRET, exp=int(time.time()) - 10)
        with mock.patch.object(app_module, "JWT_SECRET_6001", SECRET):
            self.assertIsNone(app_module.verify_6001_jwt(token))

    def test_missing_secret_fails_closed(self):
        token = make_token(SECRET)
        with mock.patch.object(app_module, "JWT_SECRET_6001", ""):
            self.assertIsNone(app_module.verify_6001_jwt(token))

    def test_malformed_token_rejected(self):
        with mock.patch.object(app_module, "JWT_SECRET_6001", SECRET):
            self.assertIsNone(app_module.verify_6001_jwt("not-a-jwt"))
            self.assertIsNone(app_module.verify_6001_jwt(""))

    def test_wrong_algorithm_rejected(self):
        token = make_token(SECRET, alg="HS512")
        with mock.patch.object(app_module, "JWT_SECRET_6001", SECRET):
            self.assertIsNone(app_module.verify_6001_jwt(token))

    def test_blank_secret_fails_closed(self):
        token = make_token(SECRET)
        with mock.patch.object(app_module, "JWT_SECRET_6001", "   "):
            self.assertIsNone(app_module.verify_6001_jwt(token))

    def test_missing_identity_claim_rejected(self):
        header = {"alg": "HS256", "typ": "JWT"}
        payload = {"exp": int(time.time()) + 300}
        signing = f"{_b64(header)}.{_b64(payload)}"
        sig = hmac.new(SECRET.encode(), signing.encode(), hashlib.sha256).digest()
        token = f"{signing}.{base64.urlsafe_b64encode(sig).rstrip(b'=').decode()}"
        with mock.patch.object(app_module, "JWT_SECRET_6001", SECRET):
            self.assertIsNone(app_module.verify_6001_jwt(token))

    def test_no_hardcoded_default_in_source(self):
        path = os.path.join(_SERVICE, "app.py")
        src = open(path, encoding="utf-8").read()
        self.assertNotIn("isemc-info-manage-2026-secret-key", src)


if __name__ == "__main__":
    unittest.main()
