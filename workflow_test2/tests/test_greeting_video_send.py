"""开场视频：视频必须先发、且“已发过”只能看视频记录。

锁定的事故（2026-11-30 06:08，ethan 的 2348113312232）：
  · `_send_videos` 里 `from agents_tools.sale_tool import _run_coro_sync` 已经不存在
    （搬到了 services.async_utils）→ ImportError 被 “失败（忽略）” 吞掉；
  · 但那句 “Here are the videos…” 已经先发出去并写进 conversations，
    于是下一轮扫描判定“视频已发过”，这个客户永远不会再收到视频。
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

from api import greeting_autovideo as gv  # noqa: E402


class TestGreetingVideoSendPath(unittest.TestCase):
    def test_run_coro_sync_imported_from_async_utils(self):
        src = inspect.getsource(gv._send_videos) + inspect.getsource(gv._send_text)
        self.assertNotIn(
            "from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS, _run_coro_sync", src,
            "sale_tool 里已经没有 _run_coro_sync，会直接 ImportError")
        self.assertIn("from services.async_utils import run_coro_sync", src)

    def test_videos_are_sent_before_the_caption(self):
        src = inspect.getsource(gv._handle)
        i_video = src.find("_send_videos")
        i_caption = src.find("send_via_unified(phone, VIDEO_TEXT")
        self.assertGreater(i_video, -1)
        self.assertGreater(i_caption, -1)
        self.assertLess(i_video, i_caption, "必须先发视频，成功后才发说明文字")

    def test_skip_check_uses_video_rows_not_caption_text(self):
        src = inspect.getsource(gv._handle)
        # 允许注释里出现这句话，但查询条件里不能再靠它判断
        query_part = src[src.find("③"):src.find("④")] if "④" in src else src
        self.assertIn("filename LIKE", query_part, "要靠真实的视频记录判断")
        self.assertNotIn("conversations", query_part, "不能再看 conversations 里的说明文字")

    def test_ifp_only_one_video(self):
        src = inspect.getsource(gv._handle)
        self.assertIn("send_ifp_video", src, "IFP 账号只发 1 个视频")


if __name__ == "__main__":
    unittest.main()
