"""Phase 8 Batch 2 §7.5：6003 内部 Token 可选强制。"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_WF = os.path.dirname(_HERE)
if _WF not in sys.path:
    sys.path.insert(0, _WF)

os.environ.setdefault("AUTH_SECRET_KEY", "p8")

from fastapi import Depends, FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.internal_auth import require_internal_token  # noqa: E402


class TestAgentInternalToken(unittest.TestCase):
    def setUp(self):
        app = FastAPI()

        @app.get("/protected", dependencies=[Depends(require_internal_token)])
        async def protected():
            return {"ok": True}

        self.client = TestClient(app)

    def test_disabled_by_default(self):
        os.environ.pop("AGENT_INTERNAL_TOKEN", None)
        self.assertEqual(self.client.get("/protected").status_code, 200)

    def test_enabled_requires_token(self):
        os.environ["AGENT_INTERNAL_TOKEN"] = "s3cret"
        try:
            self.assertEqual(self.client.get("/protected").status_code, 401)
            ok = self.client.get("/protected",
                                 headers={"X-Internal-Token": "s3cret"})
            self.assertEqual(ok.status_code, 200)
        finally:
            os.environ.pop("AGENT_INTERNAL_TOKEN", None)


if __name__ == "__main__":
    unittest.main()
