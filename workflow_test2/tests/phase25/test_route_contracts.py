"""Phase 25 · CP8c 6003 route contract snapshot."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

_REQUIRED = {
    ("POST", "/agents/sales"),
    ("POST", "/agents/send"),
    ("GET", "/agents/gate_stats"),
    ("POST", "/follower/customer"),
    ("POST", "/follower/manual_send"),
    ("GET", "/follower/ai_state"),
    ("POST", "/follower/ai_state"),
    ("POST", "/follower/media-file"),
    ("POST", "/follower/alert"),
    ("POST", "/ifp/sales"),
    ("GET", "/ifp/health"),
}


class TestRouteContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import app
        cls.routes = {
            (method, route.path)
            for route in app.routes
            for method in (getattr(route, "methods", None) or ("WEBSOCKET",))
        }

    def test_required_routes_exist(self):
        missing = sorted(_REQUIRED - self.routes)
        self.assertEqual(missing, [], f"缺少契约路由: {missing}")

    def test_no_duplicate_method_path(self):
        from app import app
        seen = set()
        for route in app.routes:
            if route.path in ("/docs", "/redoc", "/openapi.json"):
                continue
            for method in (getattr(route, "methods", None) or ("WEBSOCKET",)):
                key = (method, route.path)
                self.assertNotIn(key, seen, f"重复路由: {key}")
                seen.add(key)


if __name__ == "__main__":
    unittest.main()
