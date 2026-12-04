"""阶段十一：迁移与代码的一致性检查（静态，不连数据库）。

防止"代码引用了列，但迁移里没有"这种部署事故。
"""
import os
import re
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_MIG = _ROOT / "workflow_test2" / "dbmysql" / "migrations"


def read(name: str) -> str:
    return (_MIG / name).read_text(encoding="utf-8")


class TestOriginMigration(unittest.TestCase):
    def test_forward_adds_origin_to_both_tables(self):
        sql = read("20261113_message_origin.sql")
        self.assertIn("chat_history_archive", sql)
        self.assertIn("conversations", sql)
        self.assertIn("ADD COLUMN origin", sql)
        self.assertEqual(sql.count("ADD COLUMN origin"), 2)

    def test_rollback_drops_origin(self):
        sql = read("20261113_message_origin_rollback.sql")
        self.assertEqual(sql.count("DROP COLUMN origin"), 2)

    def test_migration_is_idempotent(self):
        """必须用 information_schema 判断，不能裸 ALTER。"""
        for name in ("20261113_message_origin.sql", "20261113_takeover.sql"):
            sql = read(name)
            self.assertIn("information_schema.COLUMNS", sql, name)
            self.assertIn("PREPARE stmt", sql, name)

    def test_code_insert_matches_migration(self):
        """chat_history_archive / conversations 的 INSERT 必须显式列出 origin。

        Phase 17.5 起 archive 的列清单是动态构造（instance 按开关追加），
        因此先校验 `_cols` 列表，再校验 INSERT 使用的是该列表。
        """
        src = (_ROOT / "whatsapp_ai_V2" / "common_func" / "client_data.py").read_text(encoding="utf-8")
        src += (_ROOT / "whatsapp_ai_V2" / "common_func" / "message_ingest_helpers.py").read_text(encoding="utf-8")
        src += (_ROOT / "whatsapp_ai_V2" / "common_func" / "message_ingest.py").read_text(encoding="utf-8")
        flat = re.sub(r'"\s*"', "", src)
        self.assertIn("INSERT INTO chat_history_archive", flat)
        m = re.search(r"_cols = \[([^\]]*)\]", flat, re.S)
        self.assertIsNotNone(m, "找不到 chat_history_archive 的动态列清单 _cols")
        self.assertIn("origin", m.group(1))
        self.assertIn('", ".join(_cols)', flat)
        m2 = re.search(r"INSERT INTO conversations\s*\(([^)]*)\)", flat)
        self.assertIsNotNone(m2, "找不到 conversations 的 INSERT 列清单")
        self.assertIn("origin", m2.group(1))


class TestTakeoverMigration(unittest.TestCase):
    def test_forward_adds_three_columns_and_table(self):
        sql = read("20261113_takeover.sql")
        for col in ("takeover_by", "takeover_at", "takeover_reason"):
            self.assertIn(f"ADD COLUMN {col}", sql)
        self.assertIn("CREATE TABLE IF NOT EXISTS outbound_origin", sql)
        self.assertIn("PRIMARY KEY (provider_msg_id)", sql)

    def test_rollback_drops_columns_and_table(self):
        sql = read("20261113_takeover_rollback.sql")
        for col in ("takeover_by", "takeover_at", "takeover_reason"):
            self.assertIn(f"DROP COLUMN {col}", sql)
        self.assertIn("DROP TABLE IF EXISTS outbound_origin", sql)

    def test_code_references_match_migration(self):
        for rel in ("whatsapp_ai_V2/common_func/takeover.py",
                    "workflow_test2/dbmysql/repositories/customer_repository.py"):
            src = (_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("takeover_by", src, rel)
        for rel in ("whatsapp_ai_V2/common_func/outbound_origin.py",
                    "workflow_test2/dbmysql/outbound_origin.py"):
            src = (_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("outbound_origin", src, rel)


class TestDeployOrderDocumented(unittest.TestCase):
    def test_deploy_plan_requires_migration_first(self):
        plan = (_ROOT / "docs" / "refactor" / "phase21" /
                "15_migration_deploy_order.md").read_text(encoding="utf-8")
        self.assertIn("必须先迁移再上代码", plan)
        self.assertIn("20261113_message_origin.sql", plan)
        self.assertIn("20261113_takeover.sql", plan)

    def test_rollback_plan_exists(self):
        self.assertTrue((_ROOT / "docs" / "refactor" / "phase21" /
                         "14_rollback_plan.md").exists())


if __name__ == "__main__":
    unittest.main()
