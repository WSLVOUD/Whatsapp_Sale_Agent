"""Phase 35 · 媒体落库必须带发送方稳定身份（client_id）并随推送下发。

生产实证（14:06 文件重复 3 条）：库里只有 1 行、client_id 已写入，
但前端收到的是「本地乐观行 + 服务端广播 + cursor 补拉」三路，
本地行与服务端行没有共同身份 → 合并失败。这里锁住服务端那一半：
写入时带 client_id，广播时也带。
"""
import asyncio
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agents_tools import media_record  # noqa: E402


class _FakeCursor:
    def __init__(self, exists: bool):
        self.exists = exists
        self.calls = []
        self.rowcount = 0

    async def execute(self, sql, params=None):
        self.calls.append((sql, params))

    async def fetchone(self):
        return {"id": 1} if self.exists else None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _FakeUow:
    def __init__(self, exists: bool):
        self.cur = _FakeCursor(exists)
        self.committed = 0

    def cursor(self, *a, **k):
        return self.cur

    async def commit(self):
        self.committed += 1

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class TestMediaRecordCarriesClientId(unittest.TestCase):
    def _run(self, exists=False):
        uow = _FakeUow(exists)
        pushes = []

        class FakeManager:
            async def broadcast_to_recipient(self, recipient, payload):
                pushes.append(payload)

        async def run():
            with mock.patch("services.websocket_manager.manager", FakeManager()):
                await media_record._record_outbound_media(
                    "861@c.us", "http://x/a.pdf", "a.pdf", "sam",
                    uow_factory=lambda: uow, client_id="media:abc123")

        asyncio.run(run())
        return uow, pushes

    def test_insert_carries_client_id_and_broadcast(self):
        uow, pushes = self._run(exists=False)
        inserts = [p for s, p in uow.cur.calls if s.startswith("INSERT INTO chat_history_archive")]
        self.assertEqual(len(inserts), 1)
        self.assertIn("media:abc123", inserts[0], "INSERT 必须写 client_id")

        self.assertEqual(len(pushes), 1)
        self.assertEqual(pushes[0]["type"], "new_message")
        self.assertEqual(pushes[0]["client_id"], "media:abc123",
                         "广播必须带同一个 client_id，前端才能与本地气泡合并")

    def test_existing_row_fills_client_id_and_does_not_rebroadcast(self):
        uow, pushes = self._run(exists=True)
        updates = [s for s, p in uow.cur.calls if s.startswith("UPDATE chat_history_archive")]
        self.assertTrue(any("client_id" in s for s in updates),
                        "行已存在时要补 client_id")
        self.assertEqual(pushes, [], "行已存在时不应再广播一条新消息")


if __name__ == "__main__":
    unittest.main()
