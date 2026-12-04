"""Phase 14.12：6003 CRM 写入边界静态检查。

- 已迁移函数不得再出现 cursor.execute / INSERT / UPDATE / DELETE；
- 整个 6003 非测试代码中，CRM 权威表写入只允许出现在白名单文件；
- 白名单原因记录在 docs/refactor/phase14/07_data_ownership.md。
"""
import inspect
import os
import re
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("AUTH_SECRET_KEY", "test-secret")

from dbmysql import caozuo  # noqa: E402
from dbmysql.repositories import agent_repository  # noqa: E402
from dbmysql.repositories import customer_owner_repository  # noqa: E402
from dbmysql.repositories import customer_repository  # noqa: E402
from dbmysql.repositories import customer_state_aux_repository  # noqa: E402
from dbmysql.repositories import followup_repository  # noqa: E402

_CRM_TABLES = (
    "customers", "new_client", "customer_contacts", "customer_contact_states",
    "sales", "highseas", "email_manage", "client_infos",
)
_WRITE_RE = re.compile(
    r"INSERT\s+(?:IGNORE\s+)?INTO\s+(" + "|".join(_CRM_TABLES) + r")\b|"
    r"UPDATE\s+(" + "|".join(_CRM_TABLES) + r")\b|"
    r"DELETE\s+FROM\s+(" + "|".join(_CRM_TABLES) + r")\b",
    re.I,
)
_ALLOWED_FILES = {
    # 6003 自身运行/兼容/冻结路径，原因见 07_data_ownership.md
    "dbmysql/caozuo.py",                                  # 建表/补列/历史补数据守卫
    "dbmysql/repositories/customer_repository.py",        # set_agent_mode 无唯一 recipient 兜底
    "dbmysql/repositories/customer_owner_repository.py",  # 已迁空，保留文件
    "dbmysql/repositories/followup_repository.py",        # 无唯一 recipient 兜底
    "dbmysql/repositories/agent_repository.py",           # customer_profile/first_contact/消息
    "services/sent_record_service.py",                    # 消息发送路径
    "dbmysql/repositories/sent_record_repository.py",     # 发送记录持久化（Phase 21 从 sent_record_service 迁出）
}


def _src(fn):
    return inspect.getsource(fn)


class TestMigratedFunctionsNoDirectSql(unittest.TestCase):
    CASES = [
        (customer_repository.update_client_info, "crm"),
        (customer_repository.update_stars_by_phone, "crm"),
        (customer_repository.update_pushname_by_phone, "crm"),
        (customer_repository.update_customer_info, "crm"),
        (customer_repository.mark_thanks_sent, "crm"),
        (customer_repository.set_post_deal_stage, "crm"),
        (customer_repository.insert_customer_record, "crm"),
        (customer_repository.update_state_by_phone, "crm"),
        (customer_repository.insert_sales_record, "crm"),
        (customer_repository.insert_highseas, "crm"),
        (customer_repository.ensure_recipient_state, "crm"),
        (customer_owner_repository.disable_ai_state, "crm"),
        (customer_owner_repository.force_ai_state, "crm"),
        (customer_owner_repository.link_contact, "crm"),
        (agent_repository.ensure_deal_customer, "crm"),
        (caozuo._sync_legacy_state, "crm"),
    ]

    def test_no_cursor_execute(self):
        for fn, _ in self.CASES:
            with self.subTest(fn=fn.__name__):
                src = _src(fn)
                self.assertNotIn("cursor.execute", src)
                self.assertIsNone(_WRITE_RE.search(src), src)


class TestRemainingDirectWritesAreWhitelisted(unittest.TestCase):
    def test_static_scan(self):
        offenders = []
        for base, dirs, names in os.walk(_SERVICE):
            dirs[:] = [d for d in dirs
                       if d not in ("__pycache__", "tests", "web", ".git")]
            for n in names:
                if not n.endswith(".py"):
                    continue
                path = os.path.join(base, n)
                rel = os.path.relpath(path, _SERVICE).replace("\\", "/")
                try:
                    with open(path, encoding="utf-8") as f:
                        src = f.read()
                except UnicodeDecodeError:
                    continue
                if _WRITE_RE.search(src) and rel not in _ALLOWED_FILES:
                    offenders.append(rel)
        self.assertEqual(sorted(set(offenders)), [])

    def test_whitelisted_special_branches_still_present(self):
        # 明确记录：这些分支没有迁移，不是遗漏
        self.assertNotIn("INSERT INTO new_client",
                      _src(customer_repository.set_agent_mode))
        self.assertNotIn("INSERT INTO new_client",
                      _src(followup_repository.set_followup_state))
        self.assertFalse(hasattr(customer_state_aux_repository,
                                 "upsert_legacy_state"))


if __name__ == "__main__":
    unittest.main()
