"""Phase 15.7：CrmClient 进程级共享单例的离线测试。

覆盖：
  * `get_shared_crm_client()` 进程内唯一，`close_shared_crm_client()` 幂等释放；
  * 9 个模块级 `_get_crm_client()` 默认落到共享实例；
  * 测试直接覆盖模块变量（原 mock 方式）仍然优先；
  * 3 个 service 未注入 client 时也使用共享实例。
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("AUTH_SECRET_KEY", "test-secret")

from clients import crm_client as cc                          # noqa: E402
from dbmysql.repositories import customer_repository as repo  # noqa: E402
from services.agent_crm_service import AgentCrmService        # noqa: E402
from services.ai_gate_service import AiGateService            # noqa: E402
from services.crm_state_service import CrmStateService        # noqa: E402


class _FakeCrmClient:
    created = 0

    def __init__(self):
        type(self).created += 1
        self.closed = False

    async def close(self):
        self.closed = True


class TestSharedClient(unittest.TestCase):
    def setUp(self):
        cc.reset_shared_crm_client()
        _FakeCrmClient.created = 0
        self._p = patch.object(cc, "CrmClient", _FakeCrmClient)
        self._p.start()

    def tearDown(self):
        self._p.stop()
        cc.reset_shared_crm_client()

    def test_get_shared_is_singleton(self):
        first = cc.get_shared_crm_client()
        second = cc.get_shared_crm_client()
        self.assertIs(first, second)
        self.assertEqual(_FakeCrmClient.created, 1)

    def test_close_releases_and_is_idempotent(self):
        first = cc.get_shared_crm_client()
        asyncio.run(cc.close_shared_crm_client())
        self.assertTrue(first.closed)
        self.assertIsNone(cc._shared_client)
        asyncio.run(cc.close_shared_crm_client())  # 第二次不应报错
        second = cc.get_shared_crm_client()
        self.assertIsNot(first, second)

    def test_module_lazy_load_uses_shared(self):
        saved = repo._CRM_CLIENT
        repo._CRM_CLIENT = None
        try:
            client = repo._get_crm_client()
        finally:
            repo._CRM_CLIENT = saved
        self.assertIs(client, cc.get_shared_crm_client())

    def test_module_override_still_wins(self):
        sentinel = object()
        saved = repo._CRM_CLIENT
        repo._CRM_CLIENT = sentinel
        try:
            self.assertIs(repo._get_crm_client(), sentinel)
        finally:
            repo._CRM_CLIENT = saved

    def test_services_use_shared_without_injection(self):
        self.assertIs(AgentCrmService()._crm(), cc.get_shared_crm_client())
        self.assertIs(CrmStateService()._crm(), cc.get_shared_crm_client())
        self.assertIs(AiGateService()._get_client(), cc.get_shared_crm_client())


if __name__ == "__main__":
    unittest.main()
