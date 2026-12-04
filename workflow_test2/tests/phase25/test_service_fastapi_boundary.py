"""Phase 26 · 服务层不应扩散 FastAPI 请求对象。"""
import os
import re
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

_SERVICES = os.path.join(_SERVICE, "services")
# 上传适配层和 WebSocket 基础设施允许直接使用 FastAPI 类型；
# 其余 service 只接收普通参数，由 API 层做校验。
_ALLOWED = {"follow_upload.py", "websocket_manager.py"}
_PATTERN = re.compile(r"^\s*(from fastapi|import fastapi)", re.MULTILINE)


class TestServiceFastapiBoundary(unittest.TestCase):
    def test_no_fastapi_in_business_services(self):
        hits = []
        for name in os.listdir(_SERVICES):
            if not name.endswith(".py") or name in _ALLOWED:
                continue
            path = os.path.join(_SERVICES, name)
            text = open(path, encoding="utf-8").read()
            if _PATTERN.search(text):
                hits.append(name)
        self.assertEqual(hits, [], f"服务层仍依赖 FastAPI: {hits}")


if __name__ == "__main__":
    unittest.main()
