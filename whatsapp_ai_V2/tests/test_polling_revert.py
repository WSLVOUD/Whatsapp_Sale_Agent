"""轮询回归守卫（2026-11-30：恢复 11-17 版本）。

恢复目标 = 重构前（2026-11-17，ec53a91）的轮询：
  · next.php 加权 10 步顺序，只读 round_pos（点击不消耗）；
  · 6001 在官网线索消息落库时推进 round_pos；
  · POLL_ORDER 与 next.php 的顺序一致。

`docs/next.php` 若不在本仓库（历史上会被部署产物删除），用
`NEXT_PHP_PATH` 指向实际文件，否则 next.php 断言跳过。
"""
import os
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
NEXT_PHP = pathlib.Path(os.environ.get("NEXT_PHP_PATH") or (ROOT / "docs" / "next.php"))
INGEST = ROOT / "whatsapp_ai_V2" / "common_func" / "message_ingest.py"

WEIGHTED_ORDER = ["elian", "ethan", "johnny", "flori", "elian", "ethan",
                  "johnny", "elian", "ethan", "elian"]


@unittest.skipUnless(NEXT_PHP.is_file(), "next.php 不在本仓库（用 NEXT_PHP_PATH 指定）")
class NextPhpPollingGuard(unittest.TestCase):
    def test_weighted_ten_step_order(self):
        src = NEXT_PHP.read_text(encoding="utf-8", errors="ignore")
        body = src.split("$sales_order = [", 1)[1].split("];", 1)[0]
        order = [w for w in body.replace("'", "").replace("\n", " ").replace(",", " ").split()
                 if w.isalpha()]
        self.assertEqual(order, WEIGHTED_ORDER)

    def test_reads_round_pos_but_does_not_write_it(self):
        src = NEXT_PHP.read_text(encoding="utf-8", errors="ignore")
        self.assertIn("SELECT last_sales_name, round_pos, last_customer_id", src)
        self.assertNotIn("UPDATE sales_round", src, "next.php 不得写 round_pos")


class PollingIngestGuard(unittest.TestCase):
    def test_message_ingest_advances_round_for_website_lead(self):
        src = INGEST.read_text(encoding="utf-8", errors="ignore")
        self.assertIn("advance_round_if_website_lead(cursor, message_data)", src)


if __name__ == "__main__":
    unittest.main()
