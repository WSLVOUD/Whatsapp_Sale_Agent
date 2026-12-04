"""Phase 36 v2 · 自动捞起设置表 SQL（静态检查，不连库）。"""
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
_REPO = os.path.join(_SERVICE, "dbmysql", "repositories",
                     "auto_claim_settings_repository.py")


class TestAutoClaimSettingsSql(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(_REPO, encoding="utf-8") as f:
            cls.text = f.read()

    def test_ddl(self):
        self.assertIn("CREATE TABLE IF NOT EXISTS auto_claim_settings", self.text)
        for col in ("recipient", "enabled", "count", "next_run_at", "last_run_at"):
            self.assertIn(col, self.text)

    def test_due_query_uses_db_clock(self):
        self.assertIn("enabled=1", self.text)
        self.assertIn("next_run_at IS NULL OR next_run_at <= NOW(3)", self.text)

    def test_next_run_computed_in_database(self):
        self.assertIn("DATE_ADD(NOW(3), INTERVAL %s SECOND)", self.text)

    def test_save_keeps_schedule_when_seconds_is_null(self):
        self.assertIn("IF(%s IS NULL, next_run_at, VALUES(next_run_at))", self.text)


if __name__ == "__main__":
    unittest.main()
