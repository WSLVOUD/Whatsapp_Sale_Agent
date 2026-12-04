"""Phase 14.9：6003 CrmClient HTTP 传输层集成测试。

使用 httpx.MockTransport 走真实 AsyncClient 请求/响应解析路径，
验证 200 / 500 / 401 / 非 JSON / 连接错误 / 超时 的异常分型。
不连真实 6001，也不连数据库。
"""
import asyncio
import os
import sys
import unittest

import httpx

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("AUTH_SECRET_KEY", "test-secret")

from clients.crm_client import (                          # noqa: E402
    CrmClient, CrmConnectionError, CrmHttpError, CrmJsonError, CrmTimeoutError,
)


def _client(handler, timeout=1.0):
    return CrmClient(
        base_url="http://testserver", timeout=timeout,
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url="http://testserver", timeout=timeout))


class TestTransport(unittest.TestCase):
    def test_success_json(self):
        def handler(request):
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.path,
                             "/internal/crm/legacy_state_sync")
            return httpx.Response(200, json={"ok": True})

        client = _client(handler)
        try:
            res = asyncio.run(client.sync_legacy_state("861@c.us"))
        finally:
            asyncio.run(client.close())
        self.assertEqual(res, {"ok": True})

    def test_http_500(self):
        def handler(request):
            return httpx.Response(500, json={"detail": "boom"})

        client = _client(handler)
        try:
            with self.assertRaises(CrmHttpError) as cm:
                asyncio.run(client.sync_legacy_state("861@c.us"))
        finally:
            asyncio.run(client.close())
        self.assertEqual(cm.exception.status_code, 500)

    def test_http_401(self):
        def handler(request):
            return httpx.Response(401, json={"detail": "invalid token"})

        client = _client(handler)
        try:
            with self.assertRaises(CrmHttpError) as cm:
                asyncio.run(client.sync_legacy_state("861@c.us"))
        finally:
            asyncio.run(client.close())
        self.assertEqual(cm.exception.status_code, 401)

    def test_http_403(self):
        """Phase 16.5：403 不得被当成成功（错误不能转换为成功响应）。"""
        def handler(request):
            return httpx.Response(403, json={"detail": "forbidden"})

        client = _client(handler)
        try:
            with self.assertRaises(CrmHttpError) as cm:
                asyncio.run(client.sync_legacy_state("861@c.us"))
        finally:
            asyncio.run(client.close())
        self.assertEqual(cm.exception.status_code, 403)

    def test_non_json(self):
        def handler(request):
            return httpx.Response(200, content=b"not json")

        client = _client(handler)
        try:
            with self.assertRaises(CrmJsonError):
                asyncio.run(client.sync_legacy_state("861@c.us"))
        finally:
            asyncio.run(client.close())

    def test_connection_error(self):
        def handler(request):
            raise httpx.ConnectError("refused")

        client = _client(handler)
        try:
            with self.assertRaises(CrmConnectionError):
                asyncio.run(client.sync_legacy_state("861@c.us"))
        finally:
            asyncio.run(client.close())

    def test_timeout(self):
        def handler(request):
            raise httpx.ReadTimeout("timeout")

        client = _client(handler)
        try:
            with self.assertRaises(CrmTimeoutError):
                asyncio.run(client.sync_legacy_state("861@c.us"))
        finally:
            asyncio.run(client.close())


if __name__ == "__main__":
    unittest.main()
