"""出站媒体：业务动作幂等 + 发送服务统一落库。

覆盖两个真实故障的根因：
  1. 同一个 action_id 的重试/重复触发不能再次请求 Provider；
  2. 发送成功后必须在 chat_history_archive 留一条带 filename 的出站记录，
     否则 UltraMsg 的 S3 回显会成为 CRM 里唯一一条、没有文件名的记录。
"""
from __future__ import annotations

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import message_send_service as mss  # noqa: E402
from services.message_send_service import (  # noqa: E402
    MessageSendRequest, MessageSendService,
)


class _AllowPermission:
    async def check(self, req):
        return SimpleNamespace(allow=True, reason="ok")


class _Gateway:
    def __init__(self, *, created=True, status=""):
        self.created = created
        self.status = status
        self.ended = False

    async def begin(self, req, action_id, payload, dispatch):
        return {"oid": 7, "proceed": True, "reason": "ok", "mode": "inline",
                "created": self.created, "status": self.status}

    async def end(self, oid, outcome, provider_id="", error=""):
        self.ended = True


class _MediaSender:
    def __init__(self):
        self.calls = []

    async def __call__(self, req):
        self.calls.append(req)
        return "accepted", "provider-1", ""


def _settings():
    return SimpleNamespace(message=SimpleNamespace(
        send_dry_run=False, mode="TEST", send_mode="inline"))


class TestMediaSendIdempotency(unittest.IsolatedAsyncioTestCase):
    def _service(self, gateway, sender):
        return MessageSendService(
            permission=_AllowPermission(), gateway=gateway,
            media_sender=sender, mode="inline")

    async def test_existing_media_action_is_suppressed_before_provider(self):
        sender = _MediaSender()
        service = self._service(_Gateway(created=False, status="accepted"), sender)
        req = MessageSendRequest(
            phone="8618040853527@c.us", recipient="sam", message_type="image",
            media={"image": "https://example.test/card.jpg",
                   "filename": "sam_business.jpg"},
            source="case_card", origin="myteam", sender_type="ai",
            action_id="case_card:8618040853527@c.us:Sam:1", dispatch="inline")

        with patch.object(mss, "_message_mode_dry_run", return_value=False), \
                patch.object(mss, "load_settings", return_value=_settings()):
            res = await service.send(req)

        self.assertEqual(res.status, "duplicate")
        self.assertEqual(sender.calls, [], "重复业务动作不能再次请求 Provider")

    async def test_sent_media_is_recorded_with_filename(self):
        sender = _MediaSender()
        gateway = _Gateway(created=True)
        service = self._service(gateway, sender)
        req = MessageSendRequest(
            phone="8618040853527@c.us", recipient="sam", message_type="image",
            media={"image": "https://example.test/card.jpg",
                   "filename": "sam_business.jpg"},
            source="case_card", origin="myteam", sender_type="ai",
            action_id="case_card:8618040853527@c.us:Sam:1", dispatch="inline")
        recorded = []
        client_ids = []

        async def fake_record(phone, url, name, recipient, client_id=""):
            recorded.append((phone, url, name, recipient))
            client_ids.append(client_id)

        with patch.object(mss, "_message_mode_dry_run", return_value=False), \
                patch.object(mss, "load_settings", return_value=_settings()), \
                patch("agents_tools.media_record._record_outbound_media",
                      new=fake_record):
            res = await service.send(req)

        self.assertEqual(res.status, "sent")
        self.assertEqual(len(sender.calls), 1)
        self.assertEqual(recorded, [(
            "8618040853527@c.us", "https://example.test/card.jpg",
            "sam_business.jpg", "sam")])
        self.assertEqual(client_ids, ["case_card:8618040853527@c.us:Sam:1"],
                         "媒体落库必须带上发送方稳定身份")

    async def test_dry_run_does_not_write_fake_media_record(self):
        sender = _MediaSender()
        service = self._service(_Gateway(created=True), sender)
        req = MessageSendRequest(
            phone="8618040853527@c.us", recipient="sam", message_type="image",
            media={"image": "https://example.test/card.jpg",
                   "filename": "sam_business.jpg"},
            source="case_card", origin="myteam", sender_type="ai",
            action_id="case_card:8618040853527@c.us:Sam:1", dispatch="inline")

        async def must_not_record(*args, **kwargs):
            raise AssertionError("dry-run 不能写真实媒体记录")

        with patch.object(mss, "_message_mode_dry_run", return_value=True), \
                patch.object(mss, "load_settings", return_value=_settings()), \
                patch("agents_tools.media_record._record_outbound_media",
                      new=must_not_record):
            res = await service.send(req)

        self.assertEqual(res.status, "sent")


if __name__ == "__main__":
    unittest.main()
