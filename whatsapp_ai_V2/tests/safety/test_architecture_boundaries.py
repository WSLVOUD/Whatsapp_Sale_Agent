"""Phase 14.12：6001 架构边界与 Phase 14 端点/客户端契约静态检查。

只做静态扫描，不启动服务、不连数据库。
"""
import os
import re
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
_ROOT = os.path.dirname(_V2)

_REPO = os.path.join(_V2, "repositories")
_SERVICES = os.path.join(_V2, "services")
_API_WRITE = os.path.join(_V2, "api", "crm_internal_write.py")
_6003_CLIENT = os.path.join(_ROOT, "workflow_test2", "clients", "crm_client.py")


def _py_files(root):
    for base, _, names in os.walk(root):
        for n in names:
            if n.endswith(".py"):
                yield os.path.join(base, n)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class TestArchitectureBoundaries(unittest.TestCase):
    def test_repositories_do_not_import_services_or_api(self):
        bad = []
        for path in _py_files(_REPO):
            src = _read(path)
            if re.search(r"^\s*(from|import)\s+(services|api)\b", src, re.M):
                bad.append(os.path.relpath(path, _V2))
        self.assertEqual(bad, [])

    def test_services_do_not_import_api(self):
        bad = []
        for path in _py_files(_SERVICES):
            src = _read(path)
            if re.search(r"^\s*(from|import)\s+api\b", src, re.M):
                bad.append(os.path.relpath(path, _V2))
        self.assertEqual(bad, [])

    def test_phase14_endpoints_registered_in_source(self):
        src = _read(_API_WRITE)
        for path in (
                "/ensure_recipient_state",
                "/customer_ai_disable",
                "/customer_ai_force",
                "/highseas_insert",
                "/customer_create",
                "/customer_state_multi",
                "/sales_record_insert",
                "/legacy_state_sync"):
            self.assertIn(path, src)

    def test_6003_client_has_phase14_methods(self):
        src = _read(_6003_CLIENT)
        for method in (
                "ensure_recipient_state",
                "disable_ai_state",
                "force_ai_state",
                "insert_highseas",
                "insert_customer_record",
                "update_state_by_phone",
                "insert_sales_record",
                "sync_legacy_state"):
            self.assertIn(f"async def {method}(", src)


if __name__ == "__main__":
    unittest.main()
