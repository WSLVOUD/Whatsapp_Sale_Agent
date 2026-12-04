"""阶段三：消息来源分类测试（不连数据库、不发网络请求）。

对应《防止ai误接入情况.md》§5.1：
  * 四分类 customer / human / ai / system，外加两个"不猜"的占位
  * 无法判断时不得默认成客户或 AI
  * 只做加法，不改变现有 conversations.role 语义
"""
import asyncio
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import message_origin as mo            # noqa: E402
from common_func.client_data import _mirror_to_conversations  # noqa: E402


class FakeCursor:
    """只记录 SQL 与参数，不连库。"""

    def __init__(self):
        self.calls = []
        self.rowcount = 0
        self._row = None

    async def execute(self, sql, args=None):
        self.calls.append((" ".join(str(sql).split()), args))
        self._row = None
        self.rowcount = 0

    async def fetchone(self):
        return self._row

    async def fetchall(self):
        return []


class TestClassify(unittest.TestCase):
    def test_customer_role_is_customer(self):
        self.assertEqual(mo.classify("user"), mo.CUSTOMER)
        self.assertEqual(mo.classify("customer"), mo.CUSTOMER)

    def test_ai_role_is_ai(self):
        self.assertEqual(mo.classify("ai"), mo.AI)
        self.assertEqual(mo.classify("assistant"), mo.AI)

    def test_ack_is_system(self):
        self.assertEqual(mo.classify("Johnny", event_type="message_ack"), mo.SYSTEM)
        self.assertEqual(mo.classify("Johnny", event_type="ack"), mo.SYSTEM)
        self.assertEqual(mo.classify("user", event_type="message_reaction"), mo.SYSTEM)

    def test_from_me_is_unresolved_outbound(self):
        """己方发送但未声明来源 → 不猜人工/AI。"""
        self.assertEqual(mo.classify("Johnny", from_me=True), mo.OUTBOUND_UNRESOLVED)
        self.assertEqual(mo.classify("Johnny", event_type="message_create"),
                         mo.OUTBOUND_UNRESOLVED)

    def test_from_me_takes_priority_over_role(self):
        """己方消息的 role 会被改写成显示名，不能用来判断来源。"""
        self.assertEqual(mo.classify("user", from_me=True), mo.OUTBOUND_UNRESOLVED)

    def test_declared_origin_wins(self):
        self.assertEqual(
            mo.classify("Johnny", from_me=True, declared="ai"), mo.AI)
        self.assertEqual(
            mo.classify("Johnny", from_me=True, declared="human"), mo.HUMAN)

    def test_invalid_declared_is_ignored(self):
        # 非法声明必须退回推断，不能被当成有效来源
        self.assertEqual(mo.classify("user", declared="banana"), mo.CUSTOMER)

    def test_author_present_means_human_phone(self):
        """手机端发送的 message_create 带设备 author（@lid）。"""
        self.assertEqual(
            mo.classify("Johnny", from_me=True,
                        author="120989883044054:18@lid"), mo.HUMAN)
        self.assertEqual(
            mo.classify("Johnny", event_type="message_create",
                        author="224300976103631:45@lid"), mo.HUMAN)

    def test_empty_author_is_api_send(self):
        """API 发送（AI 或 CRM）author 为空，不能直接判人工。"""
        self.assertEqual(
            mo.classify("Johnny", from_me=True, author=""),
            mo.OUTBOUND_UNRESOLVED)
        self.assertEqual(
            mo.classify("Johnny", from_me=True, author="   "),
            mo.OUTBOUND_UNRESOLVED)

    def test_declared_still_wins_over_author(self):
        self.assertEqual(
            mo.classify("Johnny", from_me=True, author="x@lid", declared="ai"),
            mo.AI)

    def test_group_inbound_with_author_is_still_customer(self):
        """群消息 author 是群成员，不能因为 author 非空就判人工。"""
        self.assertEqual(
            mo.classify("user", from_me=False, event_type="message_received",
                        author="120989883044054:18@lid"), mo.CUSTOMER)

    def test_group_business_reply_without_author_is_unresolved(self):
        self.assertEqual(
            mo.classify("Ethan", from_me=True, event_type="message_create",
                        author=""), mo.OUTBOUND_UNRESOLVED)

    def test_group_human_send_with_author_is_human(self):
        self.assertEqual(
            mo.classify("Ethan", from_me=True, event_type="message_create",
                        author="120989883044054:18@lid"), mo.HUMAN)

    def test_unknown_role_is_not_guessed(self):
        self.assertEqual(mo.classify(""), mo.UNRESOLVED)
        self.assertEqual(mo.classify("Johnny"), mo.UNRESOLVED)

    def test_case_and_space_insensitive(self):
        self.assertEqual(mo.classify("  USER  "), mo.CUSTOMER)
        self.assertEqual(mo.classify("Ai"), mo.AI)


class TestHelpers(unittest.TestCase):
    def test_predicates_do_not_overclaim(self):
        # outbound_unresolved 既不是 human 也不是 ai
        self.assertFalse(mo.is_human(mo.OUTBOUND_UNRESOLVED))
        self.assertFalse(mo.is_ai(mo.OUTBOUND_UNRESOLVED))
        self.assertTrue(mo.is_outbound(mo.OUTBOUND_UNRESOLVED))
        self.assertTrue(mo.is_customer(mo.CUSTOMER))
        self.assertTrue(mo.is_human(mo.HUMAN))
        self.assertTrue(mo.is_ai(mo.AI))

    def test_conversation_role_is_backward_compatible(self):
        """阶段三不改变 conversations.role 的既有取值。"""
        self.assertEqual(mo.to_conversation_role(mo.CUSTOMER), "user")
        for o in (mo.AI, mo.HUMAN, mo.OUTBOUND_UNRESOLVED, mo.UNRESOLVED, mo.SYSTEM):
            self.assertEqual(mo.to_conversation_role(o), "ai")


class TestMirrorWritesOrigin(unittest.TestCase):
    """确认 conversations 的镜像写入带上 origin，且不改 role。"""

    def _message(self, **kw):
        base = {
            "phone_number": "8619926823167@c.us",
            "chat": "hello",
            "role": "Johnny",
            "time": "2026-11-13T16:00:00",
            "conversation_id": "8619926823167@c.us+johnny",
            "recipient": "johnny",
        }
        base.update(kw)
        return base

    def _run(self, message):
        cur = FakeCursor()
        asyncio.run(_mirror_to_conversations(cur, message))
        inserts = [c for c in cur.calls if c[0].startswith("INSERT INTO conversations")]
        self.assertEqual(len(inserts), 1, "应当只有一条 INSERT")
        return inserts[0]

    def test_customer_origin_and_role(self):
        sql, args = self._run(self._message(role="user", origin="customer"))
        self.assertIn("origin", sql)
        self.assertEqual(args[3], "user")      # role 不变
        self.assertEqual(args[-1], "customer")  # 来源正确

    def test_human_origin_recorded_while_role_stays_compatible(self):
        sql, args = self._run(self._message(role="Johnny", origin="human"))
        self.assertEqual(args[3], "ai", "阶段三为兼容保留 ai，阶段五再切换")
        self.assertEqual(args[-1], "human")

    def test_missing_origin_is_null(self):
        sql, args = self._run(self._message(role="user"))
        self.assertIsNone(args[-1])

    def test_chat_prefix_still_matches_role(self):
        sql, args = self._run(self._message(role="user", origin="customer"))
        self.assertTrue(str(args[1]).startswith("user: "))


if __name__ == "__main__":
    unittest.main()
