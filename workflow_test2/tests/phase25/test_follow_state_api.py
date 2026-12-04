"""Phase 25 · CP7am follow state API extraction."""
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

from services import follow_state_api, follow_system_service  # noqa: E402


def _req(phone="861@c.us", state=0, recipient="johnny"):
    return types.SimpleNamespace(phone=phone, state=state, recipient=recipient)


class TestFollowStateApi(unittest.TestCase):
    def test_reexport(self):
        self.assertIs(follow_system_service.impl_set_state,
                      follow_state_api.impl_set_state)


class TestClaimFromPublicSea(unittest.TestCase):
    """从公海捞起（customers.state_follow = 4 → 非 4）必须落「激活客户」(1)。"""

    def _run(self, *, customers_state, state, recipient="johnny",
             owner="elian.zhu"):
        calls = {}

        async def fake_get_state(phone, rec=None):
            # 不传 recipient = 客户级状态（customers.state_follow）；
            # 传了 = 该业务员自己的状态（这里两者相同，不影响断言）。
            return customers_state

        async def fake_update(**kw):
            calls["update_state"] = kw
            return True

        async def fake_transfer(phone, new_recipient, state=0):
            calls["transfer"] = (phone, new_recipient, state)
            return {"ok": True}

        async def fake_link(phone, recipient):
            calls["link_contact"] = (phone, recipient)
            return None

        async def fake_noop(*a, **k):
            return None

        async def fake_highseas(*a, **k):
            calls["highseas"] = (a, k)
            return True

        with mock.patch.object(follow_state_api, "get_customer_state",
                               fake_get_state), \
                mock.patch.object(follow_state_api, "update_state_by_phone",
                                  fake_update), \
                mock.patch.object(follow_state_api, "insert_highseas",
                                  fake_highseas), \
                mock.patch.object(follow_state_api, "set_agent_mode", fake_noop), \
                mock.patch.object(follow_state_api, "set_followup_state", fake_noop), \
                mock.patch.object(follow_state_api, "set_post_deal_stage", fake_noop), \
                mock.patch("services.followup_plan_service.clear_next", fake_noop), \
                mock.patch("services.followup_plan_service.cancel_pending_steps",
                           fake_noop), \
                mock.patch("services.customer_owner_service.CustomerOwnerService") as owner_svc:
            owner_svc.return_value.primary_recipient = mock.AsyncMock(
                return_value=owner)
            owner_svc.return_value.transfer = mock.AsyncMock(
                side_effect=fake_transfer)
            owner_svc.return_value.link_contact = mock.AsyncMock(
                side_effect=fake_link)
            result = asyncio.run(
                follow_state_api.impl_set_state(_req(state=state, recipient=recipient)))
        return calls, result

    def test_claim_with_zero_lands_on_activated(self):
        calls, result = self._run(customers_state=4, state=0)
        self.assertEqual(calls["transfer"], ("861@c.us", "johnny", 1),
                         "前端传 0 也要在服务端归一成激活")
        self.assertNotIn("update_state", calls)
        self.assertNotIn("link_contact", calls,
                         "交接分支已经由 transfer 补关系行，不要重复调用")
        self.assertEqual(result["state"], "success")

    def test_claim_with_any_other_state_also_lands_on_activated(self):
        calls, _result = self._run(customers_state=4, state=2)
        self.assertEqual(calls["transfer"][2], 1)

    def test_claim_by_former_owner_lands_on_activated(self):
        calls, _result = self._run(customers_state=4, state=0, owner="johnny")
        self.assertEqual(calls["update_state"]["state"], 1,
                         "原负责人自己捞起时走 update，也必须落 1")
        self.assertEqual(calls.get("link_contact"), ("861@c.us", "johnny"),
                         "不走交接时也要补主负责人关系行，否则 6001 列表看不到")

    def test_normal_transition_is_not_forced(self):
        calls, _result = self._run(customers_state=0, state=2, owner="johnny")
        self.assertEqual(calls["update_state"]["state"], 2)
        self.assertNotIn("link_contact", calls)

    def test_drop_to_public_sea_is_untouched(self):
        calls, _result = self._run(customers_state=0, state=4, owner="johnny")
        self.assertEqual(calls["highseas"][0], ())
        self.assertEqual(calls["highseas"][1]["phone_number"], "861@c.us")
        self.assertNotIn("transfer", calls)


if __name__ == "__main__":
    unittest.main()
