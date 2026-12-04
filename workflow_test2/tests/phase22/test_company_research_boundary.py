"""Phase 22 · Company Research 模块边界与兼容入口测试（离线）。

不发起 Tavily / LLM / 数据库 / WebSocket 真实调用。
"""
import asyncio
import os
import sys
import unittest
from unittest import mock
from unittest.mock import AsyncMock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)


class TestDependencyDirection(unittest.TestCase):
    def test_service_has_no_api_imports(self):
        path = os.path.join(_SERVICE, "services", "company_research_service.py")
        src = open(path, encoding="utf-8").read()
        self.assertNotIn("from api.", src)
        self.assertNotIn("import api", src)

    def test_follow_system_uses_service(self):
        path = os.path.join(_SERVICE, "services", "follow_customer_api.py")
        src = open(path, encoding="utf-8").read()
        self.assertNotIn("from api.company_research", src)
        self.assertIn("services.company_research_service", src)

    def test_sale_tool_uses_service(self):
        path = os.path.join(_SERVICE, "agents_tools", "research_tools.py")
        src = open(path, encoding="utf-8").read()
        self.assertNotIn("from api.company_research", src)
        self.assertIn("services.company_research_service", src)

    def test_websocket_uses_service_manager(self):
        path = os.path.join(_SERVICE, "services", "company_research_service.py")
        src = open(path, encoding="utf-8").read()
        self.assertIn("from services.websocket_manager import manager", src)


class TestFacadeCompatibility(unittest.TestCase):
    def test_facade_exports_same_objects(self):
        from api import company_research as facade
        from services import company_research_service as impl
        self.assertIs(facade.research_company, impl.research_company)
        self.assertIs(facade.research_company_background,
                      impl.research_company_background)
        self.assertEqual(facade.RESEARCH_ASYNC, impl.RESEARCH_ASYNC)

    def test_table_fields_shape(self):
        from services import company_research_service as impl
        self.assertGreaterEqual(len(impl.TABLE_FIELDS), 8)


class TestInflightGuard(unittest.TestCase):
    def test_same_phone_returns_running_without_second_call(self):
        from services import company_research_service as impl

        async def boom(*a, **k):
            raise AssertionError("should not be called while in-flight")

        key = "861@c.us|acme"
        impl._inflight.add(key)
        try:
            with mock.patch.object(impl, "_research_company_inner", boom):
                result = asyncio.run(impl.research_company("861@c.us", "ACME"))
        finally:
            impl._inflight.discard(key)
        self.assertTrue(result.get("running"))
        self.assertTrue(result.get("cached"))

    def test_inflight_is_released_after_call(self):
        from services import company_research_service as impl

        async def fake_inner(*a, **k):
            return {"ok": True, "data": {"company": "ACME"}}

        with mock.patch.object(impl, "_research_company_inner", fake_inner):
            result = asyncio.run(impl.research_company("861@c.us", "ACME"))
        self.assertTrue(result["ok"])
        self.assertNotIn("861@c.us|acme", impl._inflight)


class TestBackground(unittest.TestCase):
    def test_background_returns_task(self):
        from services import company_research_service as impl

        async def fake_research(*a, **k):
            return {"ok": True, "data": {"company": "ACME"}}

        async def scenario():
            with mock.patch.object(impl, "research_company", fake_research):
                task = await impl.research_company_background(
                    "861@c.us", "ACME")
                return await task

        result = asyncio.run(scenario())
        self.assertTrue(result["ok"])


class TestResearchResultContract(unittest.TestCase):
    """research_company 的结果结构、缓存、DB/WS Mock 与失败路径。"""

    def _patches(self, run_queries_result, existing):
        from services import company_research_service as impl
        return [
            mock.patch.object(impl, "TAVILY_API_KEY", "test-key"),
            mock.patch.object(impl, "get_company_research",
                              AsyncMock(return_value=existing)),
            mock.patch.object(impl, "_customer_country",
                              AsyncMock(return_value=("", ""))),
            mock.patch.object(impl, "_run_queries",
                              AsyncMock(return_value=run_queries_result)),
            mock.patch.object(impl, "_resolve_entity",
                              AsyncMock(return_value={
                                  "official_name": "ACME",
                                  "aliases": [], "candidates": [],
                                  "domain": "acme.com"})),
            mock.patch.object(impl, "_domain_plausible", return_value=True),
            mock.patch.object(impl, "_collect_sources", return_value=[]),
            mock.patch.object(impl, "_build_raw_report", return_value="raw"),
            mock.patch.object(impl, "_structure_table",
                              AsyncMock(return_value=("summary",
                                                      [{"公司名称": "ACME"}]))),
            mock.patch.object(impl, "_compute_confidence",
                              return_value=(80, "高", [])),
            mock.patch.object(impl, "save_company_research", AsyncMock()),
            mock.patch.object(impl, "_push_to_owner", AsyncMock()),
        ]

    def test_result_structure_and_db_ws_mocks(self):
        from services import company_research_service as impl
        existing = {"status": "done", "company": "ACME"}
        patches = self._patches([{"url": "https://acme.com"}], existing)
        for p in patches:
            p.start()
        try:
            result = asyncio.run(impl._research_company_inner(
                "861@c.us", "ACME", "https://acme.com", force=True))
            self.assertTrue(result["ok"])
            self.assertFalse(result["cached"])
            self.assertEqual(result["data"]["company"], "ACME")
            impl.save_company_research.assert_awaited()
            kwargs = impl.save_company_research.await_args.kwargs
            self.assertEqual(kwargs["status"], "done")
            self.assertEqual(kwargs["company"], "ACME")
            impl._push_to_owner.assert_awaited()
        finally:
            for p in reversed(patches):
                p.stop()

    def test_cache_hit_skips_search(self):
        from services import company_research_service as impl
        existing = {"status": "done", "company": "ACME"}
        patches = self._patches([], existing)
        for p in patches:
            p.start()
        try:
            result = asyncio.run(impl._research_company_inner(
                "861@c.us", "ACME", "", force=False))
            self.assertTrue(result["cached"])
            impl._run_queries.assert_not_awaited()
            impl.save_company_research.assert_not_awaited()
        finally:
            for p in reversed(patches):
                p.stop()

    def test_search_failure_persists_failed(self):
        from services import company_research_service as impl
        existing = None
        patches = self._patches([], existing)
        for p in patches:
            p.start()
        try:
            result = asyncio.run(impl._research_company_inner(
                "861@c.us", "ACME", "", force=True))
            self.assertFalse(result["ok"])
            self.assertIn("all searches failed", result["error"])
            kwargs = impl.save_company_research.await_args.kwargs
            self.assertEqual(kwargs["status"], "failed")
        finally:
            for p in reversed(patches):
                p.stop()

    def test_missing_tavily_key_is_clear_error(self):
        from services import company_research_service as impl
        with mock.patch.object(impl, "TAVILY_API_KEY", ""), \
                mock.patch.object(impl, "get_company_research",
                                  AsyncMock(return_value=None)):
            result = asyncio.run(impl._research_company_inner(
                "861@c.us", "ACME", "", force=True))
        self.assertFalse(result["ok"])
        self.assertIn("TAVILY_API_KEY", result["error"])


if __name__ == "__main__":
    unittest.main()
