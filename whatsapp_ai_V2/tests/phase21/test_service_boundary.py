"""Phase 21 第三批：6001 API / Service / Repository 边界测试（离线）。

覆盖计划 §6：

* 已迁移的业务写端点（AI 开关、模式、跟进、画像确认、接管、客户创建、
  状态多表、sales、公海、老表同步）不再直接 import Repository；
* 尚未迁移的端点必须与基线一致（允许减少、不允许新增直连）；
* Service 不依赖 API / FastAPI；
* Service 的拒绝原因与 API 原有 `ok=false + reason` 契约一致。
"""
import ast
import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

_API_FILE = os.path.join(_SERVICE, "api", "crm_internal_write.py")

# Phase 21 迁移到 Service 的端点
MIGRATED = {
    "write_ai_state", "write_agent_mode", "write_followup_state",
    "write_profile_confirm", "write_takeover", "write_customer_ai_disable",
    "write_customer_ai_force", "write_highseas_insert", "write_customer_create",
    "write_customer_state_multi", "write_sales_record_insert",
    "write_legacy_state_sync", "write_ensure_recipient_state", "write_transfer",
    "write_customer_profile",
}

# 仍未迁移的端点基线（单表写，无跨表业务规则；只允许减少）
REMAINING_DIRECT_REPO = {
    "write_pinned", "write_customer_info", "write_customer_fields", "write_card",
    "write_images", "write_state", "write_post_deal_stage", "write_thanks_sent",
    "write_contact", "write_client_email",
    "write_client_images", "write_client_sent_video", "write_client_visitor_video",
    "write_client_project_info", "write_email_image", "write_email_args",
    "write_email_record", "write_business_card", "write_customer_stars_batch2",
    "write_customer_pushname_batch2", "write_customer_fields_batch2",
    "write_customer_info_batch2", "write_customer_thanks_sent_batch2",
    "write_deal_customer_batch2", "write_ifp_customer_batch2",
    "write_email_summary_batch2",
}


def _endpoint_repo_imports():
    with open(_API_FILE, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    out = {}
    for node in tree.body:
        if isinstance(node, ast.AsyncFunctionDef) and node.name.startswith("write_"):
            mods = {n.module for n in ast.walk(node)
                    if isinstance(n, ast.ImportFrom) and n.module
                    and n.module.startswith("repositories")}
            if mods:
                out[node.name] = sorted(mods)
    return out


class TestApiServiceBoundary(unittest.TestCase):
    def test_migrated_endpoints_do_not_touch_repository(self):
        found = _endpoint_repo_imports()
        leaked = sorted(set(found) & MIGRATED)
        self.assertEqual(leaked, [], f"已迁移端点仍在直接调用 Repository: {leaked}")

    def test_no_new_direct_repository_endpoint(self):
        found = set(_endpoint_repo_imports())
        added = sorted(found - REMAINING_DIRECT_REPO)
        self.assertEqual(added, [], f"新增了未登记的 Direct Repository 端点: {added}")

    def test_remaining_baseline_is_not_stale(self):
        found = set(_endpoint_repo_imports())
        stale = sorted(REMAINING_DIRECT_REPO - found)
        self.assertEqual(stale, [], f"基线中的端点已不再直连，请移除: {stale}")

    def test_services_do_not_depend_on_api_or_fastapi(self):
        services_dir = os.path.join(_SERVICE, "services")
        offenders = []
        for base, dirs, names in os.walk(services_dir):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in names:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(base, name)
                with open(path, encoding="utf-8") as f:
                    tree = ast.parse(f.read())
                for node in ast.walk(tree):
                    mods = []
                    if isinstance(node, ast.Import):
                        mods = [a.name for a in node.names]
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        mods = [node.module]
                    for mod in mods:
                        if mod.split(".")[0] in ("api", "fastapi", "starlette"):
                            offenders.append(f"{name}:{node.lineno}:{mod}")
        self.assertEqual(offenders, [], f"Service 反向依赖 API: {offenders}")


class TestCrmWriteService(unittest.TestCase):
    def setUp(self):
        from services.crm_write_service import (
            CrmWriteFailed, CrmWriteRejected, CrmWriteService,
        )
        self.repo = AsyncMock()
        self.state_repo = AsyncMock()
        self.service = CrmWriteService(repository=self.repo,
                                       state_repository=self.state_repo)
        self.Failed = CrmWriteFailed
        self.Rejected = CrmWriteRejected

    def test_ai_state_rejected_maps_to_rejected(self):
        self.repo.set_ai_state = AsyncMock(return_value=False)
        with self.assertRaises(self.Rejected) as ctx:
            asyncio.run(self.service.set_ai_state("861@c.us", "johnny", 1))
        self.assertEqual(ctx.exception.reason, "rejected")

    def test_ai_state_missing_identity(self):
        with self.assertRaises(self.Rejected) as ctx:
            asyncio.run(self.service.set_ai_state("  ", "johnny", 1))
        self.assertEqual(ctx.exception.reason, "no_identity")
        self.repo.set_ai_state.assert_not_called()

    def test_agent_mode_invalid_param(self):
        with self.assertRaises(self.Rejected) as ctx:
            asyncio.run(self.service.set_agent_mode("861", "johnny", "bogus"))
        self.assertEqual(ctx.exception.reason, "invalid_param")
        self.repo.set_agent_mode.assert_not_called()

    def test_followup_rejection_reason_preserved(self):
        self.repo.set_followup_state = AsyncMock(return_value=False)
        with self.assertRaises(self.Rejected) as ctx:
            asyncio.run(self.service.set_followup_state("861", "johnny", 1))
        self.assertEqual(ctx.exception.reason, "profile_not_confirmed_or_unlinked")

    def test_database_failure_maps_to_write_failed(self):
        self.repo.insert_highseas = AsyncMock(side_effect=RuntimeError("db down"))
        with self.assertRaises(self.Failed) as ctx:
            asyncio.run(self.service.move_to_highseas("861", "johnny"))
        self.assertEqual(ctx.exception.reason, "write_failed")

    def test_takeover_clear_uses_state_repository(self):
        self.state_repo.clear_takeover = AsyncMock(return_value=True)
        ok = asyncio.run(self.service.set_takeover("861", "johnny", "clear"))
        self.assertTrue(ok)
        self.state_repo.clear_takeover.assert_awaited_once_with("861", "johnny")
        self.state_repo.set_takeover.assert_not_called()


class TestApiContract(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from api.crm_internal_write import crm_write_router
        app = FastAPI()
        app.include_router(crm_write_router)
        self.client = TestClient(app)

    def test_transfer_invalid_keeps_contract(self):
        r = self.client.post("/internal/crm/transfer",
                             json={"phone_number": "861", "recipient": ""})
        self.assertEqual(r.json(), {"ok": False, "reason": "invalid_param"})

    def test_ai_state_missing_identity_keeps_contract(self):
        r = self.client.post("/internal/crm/ai_state",
                             json={"phone_number": " ", "recipient": "johnny"})
        self.assertEqual(r.json(), {"ok": False, "reason": "no_identity"})

    def test_agent_mode_invalid_keeps_contract(self):
        r = self.client.post("/internal/crm/agent_mode",
                             json={"phone_number": "861", "mode": "bogus"})
        self.assertEqual(r.json(), {"ok": False, "reason": "invalid_param"})


class _ProfileCursor:
    def __init__(self):
        self.executed = []

    async def execute(self, sql, params=None):
        self.executed.append((" ".join(sql.split()), params))
        return 1

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _ProfileConn:
    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False

    def cursor(self, *args, **kwargs):
        return self._cursor

    async def commit(self):
        self.committed = True


class _ProfileCM:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


class TestCustomerProfileService(unittest.TestCase):
    def _service(self):
        from services.crm_write_service import CrmWriteService
        self.cursor = _ProfileCursor()
        self.conn = _ProfileConn(self.cursor)
        return CrmWriteService(repository=AsyncMock(), state_repository=AsyncMock(),
                               connection_factory=lambda: _ProfileCM(self.conn))

    def test_rejects_missing_profile_and_count(self):
        from services.crm_write_service import CrmWriteRejected
        service = self._service()
        with self.assertRaises(CrmWriteRejected) as ctx:
            asyncio.run(service.set_customer_profile("861@c.us"))
        self.assertEqual(ctx.exception.reason, "invalid_param")
        self.assertEqual(self.cursor.executed, [])

    def test_touch_only_updates_msg_count(self):
        service = self._service()
        ok = asyncio.run(service.set_customer_profile("861@c.us", msg_count=3))
        self.assertTrue(ok)
        self.assertEqual(len(self.cursor.executed), 1)
        sql, params = self.cursor.executed[0]
        self.assertIn("UPDATE customer_profile SET msg_count", sql)
        self.assertEqual(params, (3, "861@c.us"))
        self.assertTrue(self.conn.committed)

    def test_upsert_truncates_fields(self):
        service = self._service()
        ok = asyncio.run(service.set_customer_profile(
            "861@c.us", profile_type="silent", stage="s" * 40,
            concern="c" * 200, risk="r" * 200, next_action="n" * 300,
            reason="x" * 600))
        self.assertTrue(ok)
        sql, params = self.cursor.executed[0]
        self.assertIn("INSERT INTO customer_profile", sql)
        self.assertEqual(len(params[3]), 32)
        self.assertEqual(len(params[4]), 128)
        self.assertEqual(len(params[5]), 128)
        self.assertEqual(len(params[6]), 255)
        self.assertEqual(len(params[7]), 500)


if __name__ == "__main__":
    unittest.main()
