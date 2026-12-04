"""Phase 25 · 客户状态切换（从 follow_system_service 抽出）。"""
from dbmysql.pmodels import SetStateRequest
from services.follow_data_access import (
    get_agent_mode,
    get_customer_state,
    insert_highseas,
    set_agent_mode,
    set_ai_state,
    set_followup_state,
    set_post_deal_stage,
    update_state_by_phone,
)

# state_follow = 4：客户在公海（customers.state_follow 是公海列表的唯一依据）
PUBLIC_SEA_STATE = 4
# 从公海捞起后统一落到「激活客户」：业务员捞起即有主、待激活，不是普通待跟进。
CLAIM_TARGET_STATE = 1


def _auto_post_deal_on_close() -> bool:
    """成交时是否自动切到成交后 AI（POST_DEAL_AUTO_ON_CLOSE，默认开）。"""
    try:
        from config.settings import load_settings
        return bool(load_settings().misc.post_deal_auto_on_close)
    except Exception:
        return True


async def impl_set_state(data: SetStateRequest):
    phone = data.phone
    state = data.state
    recipient = data.recipient

    # 公海捞起：只要客户当前在公海（customers.state_follow = 4）、本次不是继续掉落公海、
    # 而且指定了接手业务员，就一律落到「激活客户」。
    # 挡在服务端而不是只信前端：6001 公海页以前传 0（跟进客户），客户会掉进「跟进」列表，
    # 业务员在「激活客户」里永远看不到自己刚捞起的客户。
    is_claim = False
    if recipient and state != PUBLIC_SEA_STATE:
        try:
            current_state = await get_customer_state(phone)
            if current_state is not None and int(current_state) == PUBLIC_SEA_STATE:
                is_claim = True
                if int(state) != CLAIM_TARGET_STATE:
                    print(f"[状态] {phone} 公海捞起 → 归一为激活客户("
                          f"{CLAIM_TARGET_STATE})，原请求状态 {state}")
                state = CLAIM_TARGET_STATE
        except Exception as _ce:
            print(f"[状态] 读取公海状态失败（按原状态处理）: {_ce}")

    old_state = await get_customer_state(phone, recipient)
    _owner = ""   # 当前主负责人（成交时用它决定切给谁）

    if state == 4 and recipient:
        _cur_owner = ""
        try:
            from services.customer_owner_service import CustomerOwnerService
            _cur_owner = await CustomerOwnerService().primary_recipient(phone)
        except Exception as _oe:
            print(f"[状态] 掉落公海前读主负责人失败（放行）: {_oe}")
            _cur_owner = ""

        if _cur_owner and _cur_owner.lower() != recipient.strip().lower():
            print(f"[状态] 拒绝掉落公海：{phone} 归 {_cur_owner}，操作人是 {recipient}（协同）")
            return {
                "state": "failed",
                "response": "你不是该客户主要负责人，无法掉入公海",
                "owner": _cur_owner,
            }

    if recipient and state != 4:
        try:
            from services.customer_owner_service import CustomerOwnerService
            _owner = await CustomerOwnerService().primary_recipient(phone)
        except Exception as _oe:
            print(f"[状态] 读原负责人失败（按普通更新处理）: {_oe}")

        if _owner and _owner.lower() != recipient.strip().lower():
            from services.customer_owner_service import CustomerOwnerService
            _tr = await CustomerOwnerService().transfer(
                phone=phone, new_recipient=recipient, state=state)
            print(f"[状态] {phone} 负责人 {_owner} → {recipient} 完整交接: {_tr}")
        else:
            await update_state_by_phone(phone=phone, state=state, recipient=recipient)
            if is_claim:
                # 原负责人自己把客户捞回来时不会走 transfer，也就不会动 customer_contacts；
                # 6001 客户列表对非管理员按 customer_contacts 过滤，这里补一次关系行，
                # 否则捞起人在 6001「客户管理」里看不到自己刚捞起的客户。
                try:
                    from services.customer_owner_service import CustomerOwnerService
                    await CustomerOwnerService().link_contact(phone, recipient)
                except Exception as _le:
                    print(f"[状态] 补主负责人关系失败（不影响状态更新）: {_le}")
    else:
        await update_state_by_phone(phone=phone, state=state)
        if state == 4:
            await insert_highseas(phone_number=phone, recipient=recipient)

    try:
        from services.followup_plan_service import clear_next, cancel_pending_steps
        if state == 3 and old_state != 3:
            await set_followup_state(phone=phone, enabled=0)
            await clear_next(phone, "已成交，进入成交后流程")
            await cancel_pending_steps(phone, "已成交，进入成交后流程")

            # 阶段先归零，再切售后：切售后会立刻发感谢信/首条消息，
            # 那条消息要读到「阶段 0（收货确认）」，不能读到上一个客户留下的旧阶段。
            try:
                await set_post_deal_stage(phone, 0)
            except Exception as _se:
                print(f"[成交后] 设置阶段失败（不影响状态更新）: {_se}")

            # 成交即进入成交后 AI。
            # 以前这里只把「跟踪反馈」退回售前、然后等业务员再点一下「成交后AI」，
            # 结果成交客户永远停在售前 Agent，成交后流程（含客户见证视频）从不触发。
            # 这里复用与手工点击完全相同的入口，保证感谢信 / 首条消息 / AI 开关一致。
            if _auto_post_deal_on_close():
                _rec = (recipient or _owner or "").strip()
                if _rec:
                    from services.follow_agent_mode import impl_write_agent_mode
                    _r = await impl_write_agent_mode(
                        phone=phone, mode="post_deal", recipient=_rec)
                    print(f"[状态] {phone} 成交 → 自动切成交后AI：{_r.get('response')}")
                else:
                    print(f"[状态] {phone} 成交，但找不到归属业务员，跳过自动切售后")
        elif old_state == 3 and state != 3:
            await set_agent_mode(phone=phone, mode="turing")
            print(f"[状态] {phone} 从成交转出 → 回到售前 Turing")

        if state in (4, 5):
            await set_agent_mode(phone=phone, mode="turing")
            await set_followup_state(phone=phone, enabled=0)
            await clear_next(phone, f"客户状态变为{state}，停止跟进")
            await cancel_pending_steps(phone, f"客户状态变为{state}，停止跟进")
            print(f"[状态] {phone} 变为 {state} → 停跟踪反馈、清排期")

        # 激活客户被切回「跟进客户」：停掉激活客户AI 并关闭 AI（不再自动跟进）。
        if old_state == 1 and state == 0 and recipient:
            try:
                if await get_agent_mode(phone, recipient) == "activation":
                    await set_agent_mode(phone=phone, mode="turing",
                                         recipient=recipient or None)
                    await set_ai_state(phone=phone, enabled=0,
                                       recipient=recipient or None)
                    await set_followup_state(phone=phone, enabled=0)
                    await clear_next(phone, "激活客户AI：客户转回跟进，已停止")
                    await cancel_pending_steps(
                        phone, "激活客户AI：客户转回跟进，已停止")
                    print(f"[状态] {phone} 激活→跟进：停用激活客户AI 并关闭 AI")
            except Exception as _ae2:
                print(f"[状态] 停用激活客户AI失败（忽略）: {_ae2}")
    except Exception as _ae:
        print(f"[状态] 切换 Agent 失败（不影响状态更新）: {_ae}")

    thanks = None

    return {"state": "success", "response": f"已更新客户{phone}状态为{state}",
            "thanks": thanks}
