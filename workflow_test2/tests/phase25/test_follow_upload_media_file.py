"""媒体文件上传发送（/follower/media-file）的回归测试。

真实故障：`follow_upload.py` 仍然从 `services.follow_system_service` 取
`WHATSAPP_ACCOUNTS`，但该模块在拆分后已不再 re-export 这个符号，
于是每次上传文件都在 dry-run 判断之前抛 AttributeError → 500，
前端显示「网络/请求失败」。
"""
from __future__ import annotations

import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_upload  # noqa: E402


class TestMediaFileUploadEntry(unittest.TestCase):
    def test_upload_reaches_dry_run_without_missing_account_symbol(self):
        """进入函数后必须先能走 dry-run，而不是在取账号符号时 500。"""
        with patch("services.send_mode.is_dry_run", return_value=True):
            resp = asyncio.run(follow_upload.impl_send_file(
                request=None, token="", to="8618040853527@c.us",
                instanceid="", sender_recipient="sam", file=None,
                caption="", auto_detect_type=True, file_type="",
                use_url_for_video=True, action_id="probe-action"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("dry_run", resp.body.decode("utf-8"))

    def test_stored_name_is_url_safe(self):
        name = follow_upload.safe_stored_media_name("docker启动?.txt")
        self.assertTrue(name.endswith(".txt"))
        self.assertTrue(name.isascii())
        self.assertNotIn("?", name)
        self.assertNotIn("#", name)
        self.assertNotIn("&", name)

    def test_public_base_prefers_public_brochure_origin(self):
        resolved = follow_upload.resolve_media_public_base(
            "http://127.0.0.1:8080/video", "http://81.70.25.72:8080/pdf")
        self.assertEqual(resolved, "http://81.70.25.72:8080/video")

    def test_public_base_falls_back_when_configured_is_empty(self):
        resolved = follow_upload.resolve_media_public_base(
            "", "http://81.70.25.72:8080/pdf")
        self.assertEqual(resolved, "http://81.70.25.72:8080/video")

    def test_public_base_is_not_rewritten_when_already_public(self):
        base = "http://81.70.25.72:8080/video"
        self.assertEqual(
            follow_upload.resolve_media_public_base(base, "http://x/pdf"), base)

    def test_follow_system_service_still_exposes_upload_dependencies(self):
        """上传链路依赖的符号必须仍可解析；账号表本身走 wa_send 单一真相源。"""
        from services import follow_system_service as fs
        from wa_send import WHATSAPP_ACCOUNTS
        self.assertTrue(WHATSAPP_ACCOUNTS)
        for name in ("NGINX_VIDEO_DIR", "BASE_URL", "get_file_type_by_extension",
                     "_sniff_file_type", "_send_media_via_service",
                     "_insert_sent_file_row", "_recipient_from_internal_token",
                     "mark_human_sent"):
            self.assertTrue(hasattr(fs, name), f"missing follow_system_service.{name}")


if __name__ == "__main__":
    unittest.main()
