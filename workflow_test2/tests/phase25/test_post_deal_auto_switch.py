"""Phase 35 · 「转为成交客户」自动进入成交后 AI。

背景：以前把客户标成成交，只会把跟踪反馈退回售前，然后**等业务员再点一下**
「成交后AI」；没人点，成交客户就永远停在售前 Agent，成交后流程
（收货确认 → 转介绍 → 客户见证视频）从不触发。ethan.dai 名下 0 个 post_deal 就是这么来的。
"""
import asyncio
import os
import sys
import types
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_state_api  # noqa: E402


def _req(phone="861@c.us", state=3, recipient="ethan.dai"):
    return types.SimpleNamespace(phone=phone, state=state, recipient=recipient)


class TestPostDealAutoSwitch(unittest.TestCase):
    def _run(self, *, old_state, state, auto=True, recipient="ethan.dai"):
        calls = {}

        async def fake_get_state(phone, rec=None):
            return old_state

        async def fake_update(**kw):
            calls["update_state"] = kw

        async def fake_set_mode(phone="", mode="", recipient=None):
            calls["set_mode"] = (phone, mode)

        async def fake_write_agent_mode(phone="", mode="", recipient=""):
            calls["write_agent_mode"] = (phone, mode, recipient)
            return {"state": "success", "response": "已切换到成交后售后 AI"}

        async def fake_stage(phone, stage):
            calls["stage"] = stage

        async def fake_noop(*a, **k):
            return None

        with mock.patch.object(follow_state_api, "get_customer_state", fake_get_state), \
                mock.patch.object(follow_state_api, "update_state_by_phone", fake_update), \
                mock.patch.object(follow_state_api, "set_agent_mode", fake_set_mode), \
                mock.patch.object(follow_state_api, "set_followup_state", fake_noop), \
                mock.patch.object(follow_state_api, "set_post_deal_stage", fake_stage), \
                mock.patch.object(follow_state_api, "_auto_post_deal_on_close", lambda: auto), \
                mock.patch("services.followup_plan_service.clear_next", fake_noop), \
                mock.patch("services.followup_plan_service.cancel_pending_steps", fake_noop), \
                mock.patch("services.customer_owner_service.CustomerOwnerService") as owner, \
                mock.patch("services.follow_agent_mode.impl_write_agent_mode",
                           fake_write_agent_mode):
            owner.return_value.primary_recipient = mock.AsyncMock(return_value=recipient)
            asyncio.run(follow_state_api.impl_set_state(_req(state=state, recipient=recipient)))
        return calls

    def test_mark_closed_switches_to_post_deal(self):
        calls = self._run(old_state=0, state=3)
        self.assertEqual(calls.get("write_agent_mode"), ("861@c.us", "post_deal", "ethan.dai"),
                         "标成成交必须自动切到成交后 AI")

    def test_stage_reset_before_switch(self):
        calls = self._run(old_state=0, state=3)
        self.assertEqual(calls.get("stage"), 0, "切售后前阶段要归零（感谢信/首条消息按阶段 0 写）")

    def test_already_closed_does_not_re_trigger(self):
        calls = self._run(old_state=3, state=3)
        self.assertNotIn("write_agent_mode", calls, "已经是成交客户，不要重复触发售后流程")

    def test_flag_off_keeps_manual_choice(self):
        calls = self._run(old_state=0, state=3, auto=False)
        self.assertNotIn("write_agent_mode", calls,
                         "POST_DEAL_AUTO_ON_CLOSE=0 时应退回「业务员手动选择」")

    def test_leave_closed_goes_back_to_turing(self):
        calls = self._run(old_state=3, state=0)
        self.assertEqual(calls.get("set_mode"), ("861@c.us", "turing"))
        self.assertNotIn("write_agent_mode", calls)


if __name__ == "__main__":
    unittest.main()
