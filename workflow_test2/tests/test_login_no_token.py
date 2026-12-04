"""Phase 10 Batch 1：登录响应不得包含 UltraMsg Token。"""
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_WF = os.path.dirname(_HERE)
if _WF not in sys.path:
    sys.path.insert(0, _WF)

os.environ.setdefault("AUTH_SECRET_KEY", "p10")

from fastapi.testclient import TestClient  # noqa: E402

import app as app_module  # noqa: E402

USER = {
    "username": "u1", "password": "p1", "name": "Ethan",
    "role": "user", "page": "index.html",
    "email_user": "e@example.com", "instance_id": "instance163251",
    "ultramsg_token": "SECRET_TOKEN_VALUE",
}
ADMIN = {
    "username": "admin", "password": "p2", "name": "Admin",
    "role": "admin", "page": "index.html",
}


class TestLoginNoToken(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app_module.app)

    def test_user_login_has_no_ultramsg_token(self):
        with patch.object(app_module, "load_users", return_value=[USER]), \
                patch.object(app_module, "generate_token", return_value="jwt"):
            r = self.client.post("/login", data={"username": "u1", "password": "p1"})
        data = r.json()
        self.assertTrue(data["success"])
        self.assertNotIn("ultramsg_token", data)
        self.assertEqual(data["instance_id"], "instance163251")

    def test_admin_accounts_have_no_ultramsg_token(self):
        with patch.object(app_module, "load_users", return_value=[ADMIN, USER]), \
                patch.object(app_module, "generate_token", return_value="jwt"):
            r = self.client.post("/login",
                                 data={"username": "admin", "password": "p2"})
        data = r.json()
        self.assertTrue(data["is_admin"])
        for acc in data["accounts"]:
            self.assertNotIn("ultramsg_token", acc)
            self.assertIn("instance_id", acc)


if __name__ == "__main__":
    unittest.main()
