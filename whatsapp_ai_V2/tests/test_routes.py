"""路由完整性回归（阶段八发现的生产事故）。

事故：在 `create_redis_chat` 前面插入新函数时，把
`@db_router.post("/redis_chat")` 装饰器留在了新函数头上，
导致生产 `/db/redis_chat` 变成要求 origin/phone/recipient 的接口，
n8n 存消息全部 422。

这个测试直接检查路由表，防止装饰器再次错位。
"""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("WHATSAPP_MAIL_SENDER_EMAIL", "test@example.com")
os.environ.setdefault("WHATSAPP_MAIL_SENDER_PASSWORD", "test-only")

import api.dbchat as dbchat  # noqa: E402


def _route(path: str):
    for r in dbchat.db_router.routes:
        if getattr(r, "path", "") == path and "POST" in getattr(r, "methods", set()):
            return r
    return None


class TestRedisChatRoute(unittest.TestCase):
    def test_route_points_to_create_redis_chat(self):
        route = _route("/db/redis_chat")
        self.assertIsNotNone(route, "路由 /db/redis_chat 不存在")
        self.assertEqual(route.endpoint.__name__, "create_redis_chat")

    def test_route_does_not_expose_takeover_params(self):
        route = _route("/db/redis_chat")
        names = {p.name for p in route.dependant.query_params}
        # 事故版本会多出 phone（来自被误装饰的 _maybe_mark_takeover）
        self.assertNotIn("phone", names)
        # 真实参数必须还在（origin 是 create_redis_chat 的可选参数，属于正常）
        self.assertIn("userID", names)
        self.assertIn("recipient", names)
        self.assertIn("origin", names)

    def test_takeover_helper_is_not_a_route(self):
        names = {getattr(r, "endpoint", None).__name__
                 for r in dbchat.db_router.routes
                 if getattr(r, "endpoint", None)}
        self.assertNotIn("_maybe_mark_takeover", names)


if __name__ == "__main__":
    unittest.main()
