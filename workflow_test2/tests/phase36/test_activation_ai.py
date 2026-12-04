"""Phase 36 · 激活客户AI：切换门槛、首条消息、状态回退、客户回复提醒。"""
import asyncio
import os
import sys
import unittest
from unittest import mock
from unittest.mock import AsyncMock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import activation_ai, follow_agent_mode, follow_state_api  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


class TestActivationSwitch(unittest.TestCase):
    def _write(self, mode="activation", state=1, recipient="ethan.dai"):
        with mock.patch.object(follow_agent_mode, "_state_follow",
                               AsyncMock(return_value=state)), \
             mock.patch.object(follow_agent_mode, "set_agent_mode",
                               AsyncMock(return_value=True)) as set_mode, \
             mock.patch("services.follow_system_service._force_ai_on",
                        AsyncMock(return_value=True)), \
             mock.patch("services.follow_system_service._on_followup_enabled",
                        AsyncMock()) as on_followup, \
             mock.patch.object(follow_agent_mode, "kickoff_async") as kick, \
             mock.patch("services.activation_ai.schedule_intro") as sched:
            result = _run(follow_agent_mode.impl_write_agent_mode(
                "861@c.us", mode, recipient))
        return result, set_mode, on_followup, kick, sched

    def test_only_activation_state_allowed(self):
        result, set_mode, _onf, _kick, _sched = self._write(state=0)
        self.assertEqual(result["state"], "failed")
        self.assertIn("激活客户", result["response"])
        set_mode.assert_not_awaited()

    def test_activation_enables_followup_family_and_schedules_intro(self):
        result, set_mode, on_followup, kick, sched = self._write()
        self.assertEqual(result["state"], "success")
        set_mode.assert_awaited_once_with(
            phone="861@c.us", mode="activation", recipient="ethan.dai")
        on_followup.assert_awaited_once()
        self.assertEqual(on_followup.await_args.kwargs.get("customer_type"),
                         "毫无回应的客户")
        sched.assert_called_once_with("861@c.us", "ethan.dai")
        kick.assert_not_called()   # 首条消息由 activation_ai 发，不走通用 kickoff
        self.assertEqual(result["followup_state"], 1)

    def test_activation_does_not_require_profile_confirmation(self):
        with mock.patch.object(follow_agent_mode, "_state_follow",
                               AsyncMock(return_value=1)), \
             mock.patch.object(follow_agent_mode, "set_agent_mode",
                               AsyncMock(return_value=True)), \
             mock.patch.object(follow_agent_mode, "get_followup_flags",
                               side_effect=AssertionError("不应检查画像")) as flags, \
             mock.patch("services.follow_system_service._force_ai_on",
                        AsyncMock(return_value=True)), \
             mock.patch("services.follow_system_service._on_followup_enabled",
                        AsyncMock()), \
             mock.patch("services.activation_ai.schedule_intro"):
            result = _run(follow_agent_mode.impl_write_agent_mode(
                "861@c.us", "activation", "ethan.dai"))
        self.assertEqual(result["state"], "success")
        flags.assert_not_called()


class TestActivationToFollowup(unittest.TestCase):
    def _drop_to_followup(self, mode):
        """模拟 激活(1) → 跟进(0)。"""
        with mock.patch.object(follow_state_api, "get_customer_state",
                               AsyncMock(return_value=1)), \
             mock.patch.object(follow_state_api, "update_state_by_phone",
                               AsyncMock(return_value=True)), \
             mock.patch.object(follow_state_api, "get_agent_mode",
                               AsyncMock(return_value=mode)), \
             mock.patch.object(follow_state_api, "set_agent_mode",
                               AsyncMock(return_value=True)) as set_mode, \
             mock.patch.object(follow_state_api, "set_ai_state",
                               AsyncMock(return_value=True)) as set_ai, \
             mock.patch.object(follow_state_api, "set_followup_state",
                               AsyncMock(return_value=True)), \
             mock.patch("services.customer_owner_service.CustomerOwnerService") as owner, \
             mock.patch("services.followup_plan_service.clear_next", AsyncMock()), \
             mock.patch("services.followup_plan_service.cancel_pending_steps",
                        AsyncMock()):
            owner.return_value.primary_recipient = AsyncMock(return_value="ethan.dai")
            result = _run(follow_state_api.impl_set_state(
                _req(state=0, recipient="ethan.dai")))
        return result, set_mode, set_ai

    def test_activation_stops_and_turns_ai_off(self):
        result, set_mode, set_ai = self._drop_to_followup("activation")
        self.assertEqual(result["state"], "success")
        set_mode.assert_awaited_once_with(
            phone="861@c.us", mode="turing", recipient="ethan.dai")
        set_ai.assert_awaited_once_with(
            phone="861@c.us", enabled=0, recipient="ethan.dai")

    def test_other_modes_are_not_touched(self):
        _result, set_mode, set_ai = self._drop_to_followup("followup")
        set_mode.assert_not_awaited()
        set_ai.assert_not_awaited()


def _req(state=0, recipient="ethan.dai"):
    import types
    return types.SimpleNamespace(phone="861@c.us", state=state, recipient=recipient)


class TestActivationIntro(unittest.TestCase):
    def test_fixed_fallback_when_no_project_info(self):
        with mock.patch.object(activation_ai, "_load_context",
                               AsyncMock(return_value={"pushname": "A",
                                                       "country": "Brazil",
                                                       "project": "",
                                                       "dialog": ""})):
            text = _run(activation_ai._compose("861@c.us", "ethan.dai"))
        self.assertIn("Ethan", text)
        self.assertIn("iSEMC", text)
        self.assertIn("screen project", text)

    def test_only_sends_once(self):
        with mock.patch.object(activation_ai, "get_intro",
                               AsyncMock(return_value={"status": "sent"})), \
             mock.patch.object(activation_ai, "_send_once",
                               AsyncMock()) as send, \
             mock.patch.object(activation_ai, "_mark", AsyncMock()):
            _run(activation_ai._run("861@c.us", "ethan.dai"))
        send.assert_not_awaited()

    def test_retries_then_marks_failed(self):
        calls = []

        async def fake_send(phone, recipient):
            calls.append(1)
            return False

        with mock.patch.object(activation_ai, "get_intro",
                               AsyncMock(return_value={"status": "pending"})), \
             mock.patch.object(activation_ai, "_send_once", fake_send), \
             mock.patch.object(activation_ai, "_mark", AsyncMock()) as mark, \
             mock.patch.object(activation_ai, "RETRY_DELAYS", (0, 0)), \
             mock.patch.object(activation_ai.asyncio, "sleep", AsyncMock()):
            _run(activation_ai._run("861@c.us", "ethan.dai"))

        self.assertEqual(len(calls), activation_ai.MAX_ATTEMPTS)
        self.assertEqual(mark.await_args_list[-1].args, ("861@c.us", "ethan.dai", "failed", 3))

    def test_retry_succeeds_marks_sent(self):
        results = [False, True]

        async def fake_send(phone, recipient):
            return results.pop(0)

        with mock.patch.object(activation_ai, "get_intro",
                               AsyncMock(return_value={"status": "pending"})), \
             mock.patch.object(activation_ai, "_send_once", fake_send), \
             mock.patch.object(activation_ai, "_mark", AsyncMock()) as mark, \
             mock.patch.object(activation_ai, "RETRY_DELAYS", (0,)), \
             mock.patch.object(activation_ai.asyncio, "sleep", AsyncMock()):
            _run(activation_ai._run("861@c.us", "ethan.dai"))

        self.assertEqual(mark.await_args_list[-1].args, ("861@c.us", "ethan.dai", "sent", 2))

    def test_reply_notification_text(self):
        with mock.patch("agents_tools.notify_tools.notify_human",
                        AsyncMock()) as notify:
            _run(activation_ai.notify_activation_reply("861@c.us", "ethan.dai"))
        notify.assert_awaited_once()
        kwargs = notify.await_args.kwargs
        self.assertEqual(kwargs["reason"], "客户被激活")
        self.assertEqual(kwargs["question"], "客户被激活请前往查看")


if __name__ == "__main__":
    unittest.main()
