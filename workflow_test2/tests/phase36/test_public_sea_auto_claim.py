"""Phase 36 v2 · 自动捞起开关：设置读写、开关即执行、定时执行、调度器（离线）。"""
import asyncio
import contextlib
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import public_sea_auto_claim as svc  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


class _Env:
    def __init__(self, *, row=None, due_rows=None, public=100,
                 candidates=None, impl=None, claim=None, patch_claim=True):
        self.calls = {"save": [], "mark": [], "claim": [], "claim_auto": [],
                      "impl": [], "picked": []}
        self.row = row
        self.due_rows = due_rows or []
        self.public = public
        self.candidates = candidates or []
        self.impl = impl or (lambda req: {"state": "success"})
        self.claim = claim
        self.patch_claim = patch_claim

    async def _get(self, recipient):
        return self.row

    async def _save(self, recipient, enabled, count, auto_activation=False,
                    next_in_seconds=None):
        self.calls["save"].append({"recipient": recipient, "enabled": enabled,
                                   "count": count, "next": next_in_seconds,
                                   "auto_activation": auto_activation})

    async def _mark(self, recipient, next_in_seconds):
        self.calls["mark"].append({"recipient": recipient, "next": next_in_seconds})

    async def _due(self):
        return self.due_rows

    async def _count(self):
        return self.public

    async def _pick(self, limit):
        self.calls["picked"].append(limit)
        return self.candidates

    async def _set_state(self, req):
        self.calls["impl"].append(
            {"phone": req.phone, "state": req.state, "recipient": req.recipient})
        return self.impl(req)

    def __enter__(self):
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(svc.settings_repo, "get", self._get))
        stack.enter_context(mock.patch.object(svc.settings_repo, "save", self._save))
        stack.enter_context(mock.patch.object(svc.settings_repo, "mark_run", self._mark))
        stack.enter_context(mock.patch.object(svc.settings_repo, "list_due", self._due))
        stack.enter_context(mock.patch.object(svc.repo, "count_public_sea", self._count))
        stack.enter_context(mock.patch.object(svc.repo, "pick_candidates", self._pick))
        stack.enter_context(mock.patch(
            "services.follow_state_api.impl_set_state", self._set_state))
        if self.patch_claim:
            stack.enter_context(mock.patch.object(svc, "_do_claim", self._do_claim))
        stack.__enter__()
        self._stack = stack
        return self

    async def _do_claim(self, recipient, count, auto_activation=False):
        self.calls["claim"].append((recipient, count))
        self.calls["claim_auto"].append(auto_activation)
        if self.claim is not None:
            return self.claim(recipient, count)
        return {"state": "success", "response": "已自动捞起", "claimed": [{}],
                "failed": [], "count": 1}

    def __exit__(self, *exc):
        return self._stack.__exit__(*exc)


class TestReadSettings(unittest.TestCase):
    def test_blocked_account_is_not_allowed(self):
        # 受限账号（sam）不得使用自动捞起：不查库、不暴露数据
        env = _Env(row={"recipient": "sam", "enabled": 1, "count": 5,
                        "next_run_at": None, "last_run_at": None})
        with env:
            out = _run(svc.read_settings("sam"))
        self.assertFalse(out["allowed"])
        self.assertFalse(out["enabled"])
        self.assertEqual(out["remaining_public"], 0)

    def test_defaults_when_no_row(self):
        with _Env(row=None, public=1971):
            out = _run(svc.read_settings("ethan.dai"))
        self.assertFalse(out["enabled"])
        self.assertEqual(out["count"], 5)
        self.assertEqual(out["max_count"], 20)
        self.assertEqual(out["remaining_public"], 1971)
        self.assertEqual(out["next_at"], "")

    def test_reads_enabled_and_next_time(self):
        class DummyDate:
            def strftime(self, _fmt):
                return "2026-12-01 16:25"

        with _Env(row={"recipient": "ethan.dai", "enabled": 1, "count": 7,
                       "auto_activation": 1,
                       "next_run_at": DummyDate(), "last_run_at": None}):
            out = _run(svc.read_settings("ethan.dai"))
        self.assertTrue(out["enabled"])
        self.assertTrue(out["auto_activation"])
        self.assertEqual(out["count"], 7)
        self.assertEqual(out["next_at"], "2026-12-01 16:25")


class TestSaveSettings(unittest.TestCase):
    def test_blocked_account_cannot_save_or_claim(self):
        for name in ("sam", "SAM", " sam "):
            env = _Env(row=None)
            with env:
                out = _run(svc.save_settings(name, True, 5))
            self.assertEqual(out["state"], "failed", name)
            self.assertIn("不允许", out["response"])
            self.assertEqual(env.calls["save"], [])
            self.assertEqual(env.calls["claim"], [])

    def test_rejects_bad_count(self):
        for bad in (0, 21, "abc"):
            env = _Env()
            with env:
                out = _run(svc.save_settings("ethan.dai", True, bad))
            self.assertEqual(out["state"], "failed", bad)
            self.assertEqual(env.calls["save"], [])

    def test_disable_only_saves(self):
        env = _Env(row={"recipient": "ethan.dai", "enabled": 1, "count": 5,
                        "next_run_at": None, "last_run_at": None})
        with env:
            out = _run(svc.save_settings("ethan.dai", False, 5))
        self.assertEqual(out["state"], "success")
        self.assertIn("已关闭", out["response"])
        self.assertEqual(env.calls["save"][0]["enabled"], False)
        self.assertEqual(env.calls["claim"], [], "关闭时不能捞客户")

    def test_enable_runs_immediately_then_every_24h(self):
        env = _Env(row=None, claim=lambda r, n: {
            "state": "success", "response": "已捞起", "claimed": [{}, {}],
            "failed": [], "count": 2})
        with env:
            out = _run(svc.save_settings("ethan.dai", True, 2))

        self.assertEqual(out["state"], "success")
        self.assertIn("立即捞起 2 个", out["response"])
        self.assertEqual(env.calls["save"][0]["enabled"], True)
        self.assertEqual(env.calls["save"][0]["count"], 2)
        self.assertEqual(env.calls["save"][0]["next"], svc.RUN_INTERVAL_SECONDS,
                         "先占好 24h 排期，防止调度器重入")
        self.assertEqual(env.calls["claim"], [("ethan.dai", 2)])
        self.assertEqual(env.calls["mark"][0]["next"], svc.RUN_INTERVAL_SECONDS)

    def test_enable_with_auto_activation_passes_flag(self):
        env = _Env(row=None, claim=lambda r, n: {
            "state": "success", "response": "已捞起", "claimed": [{}, {}],
            "failed": [], "count": 2, "activated": 2})
        with env:
            out = _run(svc.save_settings("ethan.dai", True, 2,
                                         auto_activation=True))

        self.assertEqual(out["state"], "success")
        self.assertTrue(env.calls["save"][0]["auto_activation"])
        self.assertEqual(env.calls["claim_auto"], [True])
        self.assertIn("激活客户AI 2 个", out["response"])

    def test_disable_saves_auto_activation_choice(self):
        env = _Env(row={"recipient": "ethan.dai", "enabled": 1, "count": 5,
                        "next_run_at": None, "last_run_at": None})
        with env:
            _run(svc.save_settings("ethan.dai", False, 5, auto_activation=True))
        self.assertTrue(env.calls["save"][0]["auto_activation"],
                        "关闭自动捞起也要记住激活AI 的勾选")
        self.assertEqual(env.calls["claim"], [])

    def test_enable_with_no_candidates_retries_in_1h(self):
        env = _Env(row=None, claim=lambda r, n: {
            "state": "failed", "response": "公海里没有可捞起的客户",
            "claimed": [], "failed": [], "count": 0})
        with env:
            out = _run(svc.save_settings("ethan.dai", True, 3))
        self.assertIn("1 小时后再试", out["response"])
        self.assertEqual(env.calls["mark"][0]["next"], svc.RETRY_INTERVAL_SECONDS)

    def test_enable_when_already_enabled_only_updates_count(self):
        env = _Env(row={"recipient": "ethan.dai", "enabled": 1, "count": 2,
                        "next_run_at": None, "last_run_at": None,
                        "seconds_until_next": None})
        with env:
            out = _run(svc.save_settings("ethan.dai", True, 6))
        self.assertEqual(out["state"], "success")
        self.assertIn("已更新设置", out["response"])
        self.assertEqual(env.calls["save"][0]["count"], 6)
        self.assertIsNone(env.calls["save"][0]["next"], "改数量不能重置排期")
        self.assertEqual(env.calls["claim"], [], "已开启时改数量不能立刻再捞")

    def test_reenable_within_24h_does_not_claim_again(self):
        """关掉又打开（距上次执行不足 24h）不能重复捞。"""
        class DummyDate:
            def strftime(self, _fmt):
                return "2026-12-01 16:25"

        env = _Env(row={"recipient": "ethan.dai", "enabled": 0, "count": 2,
                        "next_run_at": DummyDate(), "last_run_at": DummyDate(),
                        "seconds_until_next": 3600})
        with env:
            out = _run(svc.save_settings("ethan.dai", True, 2))

        self.assertEqual(out["state"], "success")
        self.assertIn("不足 24 小时", out["response"])
        self.assertIn("本次不重复捞取", out["response"])
        self.assertEqual(env.calls["claim"], [], "窗口内重新打开不能捞")
        self.assertEqual(env.calls["save"][0]["enabled"], True)
        self.assertIsNone(env.calls["save"][0]["next"],
                          "必须沿用原排期，不能重置成 24h 后")
        self.assertEqual(env.calls["mark"], [], "没有执行就不更新 last_run_at")

    def test_reenable_after_24h_runs_immediately(self):
        class DummyDate:
            def strftime(self, _fmt):
                return "2026-11-29 10:00"

        env = _Env(row={"recipient": "ethan.dai", "enabled": 0, "count": 1,
                        "next_run_at": DummyDate(), "last_run_at": DummyDate(),
                        "seconds_until_next": -120},
                   claim=lambda r, n: {"state": "success", "response": "已捞起",
                                       "claimed": [{}], "failed": [], "count": 1})
        with env:
            out = _run(svc.save_settings("ethan.dai", True, 1))

        self.assertEqual(out["state"], "success")
        self.assertEqual(env.calls["claim"], [("ethan.dai", 1)],
                         "已过 24 小时窗口，重新打开应立即执行")
        self.assertEqual(env.calls["mark"][0]["next"], svc.RUN_INTERVAL_SECONDS)


class TestDoClaim(unittest.TestCase):
    def test_claims_candidates_as_activated(self):
        env = _Env(candidates=[{"phone_number": "861@c.us", "pushname": "A"},
                               {"phone_number": "862@c.us", "pushname": "B"}],
                   patch_claim=False)
        with env:
            out = _run(svc._do_claim("ethan.dai", 2))
        self.assertEqual(out["state"], "success")
        self.assertEqual(out["count"], 2)
        self.assertEqual([c["state"] for c in env.calls["impl"]], [1, 1])
        self.assertEqual(env.calls["picked"], [2])

    def test_auto_activation_switches_each_claimed_customer(self):
        env = _Env(candidates=[{"phone_number": "861@c.us"},
                               {"phone_number": "862@c.us"}],
                   patch_claim=False)
        with env, mock.patch(
                "services.follow_agent_mode.impl_write_agent_mode",
                mock.AsyncMock(return_value={"state": "success"})) as switch:
            out = _run(svc._do_claim("ethan.dai", 2, auto_activation=True))

        self.assertEqual(out["state"], "success")
        self.assertEqual(out["activated"], 2)
        self.assertEqual(
            [c.args for c in switch.await_args_list],
            [("861@c.us", "activation", "ethan.dai"),
             ("862@c.us", "activation", "ethan.dai")])
        self.assertIn("激活客户AI 2 个", out["response"])

    def test_auto_activation_failure_does_not_fail_claim(self):
        env = _Env(candidates=[{"phone_number": "861@c.us"}], patch_claim=False)
        with env, mock.patch(
                "services.follow_agent_mode.impl_write_agent_mode",
                mock.AsyncMock(side_effect=RuntimeError("crm down"))):
            out = _run(svc._do_claim("ethan.dai", 1, auto_activation=True))

        self.assertEqual(out["state"], "success", "接AI失败不能让捞起失败")
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["activated"], 0)

    def test_auto_activation_off_does_not_switch(self):
        env = _Env(candidates=[{"phone_number": "861@c.us"}], patch_claim=False)
        with env, mock.patch(
                "services.follow_agent_mode.impl_write_agent_mode",
                mock.AsyncMock()) as switch:
            _run(svc._do_claim("ethan.dai", 1))
        switch.assert_not_awaited()

    def test_all_failed(self):
        env = _Env(candidates=[{"phone_number": "861@c.us"}],
                   impl=lambda req: {"state": "failed", "response": "交接失败"},
                   patch_claim=False)
        with env:
            out = _run(svc._do_claim("ethan.dai", 1))
        self.assertEqual(out["state"], "failed")
        self.assertEqual(out["count"], 0)
        self.assertEqual(out["failed"][0]["reason"], "交接失败")

    def test_empty_public_sea(self):
        env = _Env(candidates=[], patch_claim=False)
        with env:
            out = _run(svc._do_claim("ethan.dai", 3))
        self.assertEqual(out["state"], "failed")
        self.assertIn("没有可捞起", out["response"])
        self.assertEqual(env.calls["impl"], [])


class TestRunDue(unittest.TestCase):
    def test_skips_blocked_recipient_and_disables_it(self):
        env = _Env(due_rows=[{"recipient": "sam", "count": 5},
                             {"recipient": "ethan.dai", "count": 1}],
                   claim=lambda r, n: {"state": "success", "count": 1,
                                       "claimed": [{}], "failed": [],
                                       "response": "ok"})
        with env:
            results = _run(svc.run_due())

        self.assertEqual([r["recipient"] for r in results], ["ethan.dai"])
        self.assertEqual(env.calls["claim"], [("ethan.dai", 1)],
                         "禁止名单里的账号不能被调度器捞")
        self.assertEqual(env.calls["save"][0]["recipient"], "sam")
        self.assertFalse(env.calls["save"][0]["enabled"])

    def test_runs_due_settings_and_schedules_next(self):
        env = _Env(due_rows=[{"recipient": "ethan.dai", "count": 2},
                             {"recipient": "johnny", "count": 1}],
                   claim=lambda r, n: ({"state": "success", "count": n,
                                        "claimed": [{}] * n, "failed": [],
                                        "response": "ok"} if r == "ethan.dai"
                                       else {"state": "failed", "count": 0,
                                             "claimed": [], "failed": [],
                                             "response": "没有客户"}))
        with env:
            results = _run(svc.run_due())

        self.assertEqual([r["recipient"] for r in results], ["ethan.dai", "johnny"])
        self.assertEqual(env.calls["claim"], [("ethan.dai", 2), ("johnny", 1)])
        self.assertEqual(env.calls["mark"][0]["next"], svc.RUN_INTERVAL_SECONDS)
        self.assertEqual(env.calls["mark"][1]["next"], svc.RETRY_INTERVAL_SECONDS)

    def test_run_due_passes_auto_activation(self):
        env = _Env(due_rows=[
            {"recipient": "ethan.dai", "count": 1, "auto_activation": 1},
            {"recipient": "johnny", "count": 1, "auto_activation": 0}],
            claim=lambda r, n: {"state": "success", "count": 1,
                                "claimed": [{}], "failed": [],
                                "response": "ok"})
        with env:
            _run(svc.run_due())
        self.assertEqual(env.calls["claim_auto"], [True, False])

    def test_clamps_bad_stored_count(self):
        env = _Env(due_rows=[{"recipient": "ethan.dai", "count": 999}])
        with env:
            _run(svc.run_due())
        self.assertEqual(env.calls["claim"][0][1], svc.MAX_COUNT)


class TestScheduler(unittest.TestCase):
    def test_tick_requires_lease(self):
        from services import auto_claim_scheduler as sched
        calls = []
        with mock.patch("services.task_lease.acquire",
                        mock.AsyncMock(return_value="")), \
             mock.patch("services.public_sea_auto_claim.run_due",
                        mock.AsyncMock(side_effect=lambda: calls.append(1))):
            _run(sched.tick())
        self.assertEqual(calls, [], "抢不到租约不能执行")

    def test_tick_runs_when_lease_acquired(self):
        from services import auto_claim_scheduler as sched
        with mock.patch("services.task_lease.acquire",
                        mock.AsyncMock(return_value="owner")), \
             mock.patch("services.public_sea_auto_claim.run_due",
                        mock.AsyncMock(return_value=[])) as run_due:
            _run(sched.tick())
        run_due.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
