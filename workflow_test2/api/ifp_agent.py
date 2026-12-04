"""
IFP Agent 的 HTTP 接口（给新的 n8n 流程 /webhook/sam 调用）

    POST /ifp/sales
    body: { "input": "...", "ai_response": "human" }
    返回: { "state": "sucess", "message": "AI 回复" }

和主业务隔离：
    - 不注入 human_hint / POST_DEAL_HINT
    - 不发案例视频、不发名片

但「跟踪反馈 AI」要支持：
    - 业务员在画像里确认并点亮跟踪反馈后，这里改走 followup_agent
    - 成交客户（state_follow=3）仍走售后 Agent
    - 其余仍走原来的 ifp_agent
"""

import os
import re
from typing import Optional
import aiomysql
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from agents import Runner
from agents_team.ifp_team import ifp_agent
from services.agent_crm_service import AgentCrmService
from api.internal_auth import require_internal_token
from llm_system.reply_guard import sanitize_reply, strip_analysis
from config.settings import load_settings

# Phase 15.7：IFP 建客户使用进程级共享 CrmClient（测试仍可覆盖本模块变量）。
_IFP_CRM_CLIENT = None


def _get_crm_client():
    global _IFP_CRM_CLIENT
    if _IFP_CRM_CLIENT is None:
        from clients.crm_client import get_shared_crm_client
        _IFP_CRM_CLIENT = get_shared_crm_client()
    return _IFP_CRM_CLIENT

ifp_router = APIRouter(prefix="/ifp", tags=["ifp"])

# IFP 账号在 CRM 里显示的业务员名
IFP_RECIPIENT = "sam"

# 单轮最多允许多少次「模型↔工具」往返（默认 10 太紧，容易抛 MaxTurnsExceeded）
IFP_MAX_TURNS = load_settings().model.max_turns



class IFPRequest(BaseModel):
    input: str
    ai_response: str = "human"
    recipient: Optional[str] = None


async def _pick_ifp_agent(phone: str, recipient: str):
    """
    IFP 流程里的 Agent 选择 —— 和主链路共用同一套互斥规则（agents_team/agent_router.py）
      turing / followup / post_deal 三选一；auto 模式下默认是 IFP 专用 Agent
    """
    from agents_team.agent_router import resolve_agent
    return await resolve_agent(phone, chain="ifp", recipient=recipient)


@ifp_router.post("/sales", dependencies=[Depends(require_internal_token)])
async def ifp_sales(body: IFPRequest):
    try:
        recipient = (body.recipient or IFP_RECIPIENT).strip()
        # ===== 暂停闸：握手后不允许 AI 再生成（n8n 的分支判断有延迟，这里兜底）=====
        _m = re.search(r"ChatID:\s*([^\s\n]+)", body.input)
        _phone = _m.group(1).strip() if _m else ""
        if _phone:
            try:
                from services.crm_state_service import CrmStateService
                _state = CrmStateService()
                if int(await _state.ai_state(_phone, recipient) or 0) != 1:
                    print(f"[IFP][暂停] {_phone} ai_state=0，跳过生成")
                    return {"state": "paused", "message": "", "videos": []}
                # 人工接管同样要拦：否则 IFP 直接调用 /ifp/sales 会绕过 n8n 的 can_ai
                if await _state.is_taken_over(_phone, recipient):
                    print(f"[IFP][暂停] {_phone} 已人工接管，跳过生成")
                    return {"state": "paused", "message": "", "videos": []}
            except Exception as _ge:
                print(f"[IFP][暂停] 读取 AI 状态失败（fail-closed）: {_ge}")
                return {"state": "paused", "message": "", "videos": []}

        # ===== 连发合并：客户一次发好几条时，只让最后一条触发回复 =====
        # 客户连发 4 条 → n8n 会调 4 次这里；先到的等 6 秒，
        # 期间又有新消息进来就自动放弃，由最后那条一次性把所有问题答完。
        if _phone:
            try:
                from services.reply_debounce import claim_slot
                _ok_slot, _burst = await claim_slot(_phone)
                if not _ok_slot:
                    print(f"[IFP][合并] {_phone} 还有更新的消息，这条不回")
                    return {"state": "paused", "message": "", "videos": []}
                if _burst >= 2:
                    # 把这一批客户消息原样列给模型，避免它只答最后一句
                    try:
                        from dbmysql.caozuo import get_db_connection as _gdc2
                        async with _gdc2() as _c2:
                            async with _c2.cursor(aiomysql.DictCursor) as _cur2:
                                await _cur2.execute(
                                    "SELECT chat FROM chat_history_archive "
                                    "WHERE phone_number=%s AND role='user' "
                                    "ORDER BY id DESC LIMIT %s", (_phone, int(_burst)))
                                _rows2 = await _cur2.fetchall()
                        _lines = [str(r["chat"]).strip() for r in reversed(_rows2)
                                  if str(r["chat"]).strip()]
                        if _lines:
                            _block = "\n".join(f"- {t}" for t in _lines)
                            body.input = (
                                f"{body.input}\n\n客户刚才连续发了 {len(_lines)} 条消息，"
                                f"请在这一次回复里全部回答完，不要漏掉任何一条，"
                                f"也不要分成多条消息：\n{_block}")
                            print(f"[IFP][合并] {_phone} 合并 {len(_lines)} 条消息一起回答")
                    except Exception as _be:
                        print(f"[IFP][合并] 拼合并提示失败（忽略）: {_be}")
            except Exception as _de:
                print(f"[IFP][合并] 判定失败（按正常回复）: {_de}")

        # 记下本轮开始时的「最后一条客户消息」，生成完再比对（见 services/burst_guard.py）
        _burst_mark = ""
        if _phone:
            try:
                from services.burst_guard import latest_user_text
                _burst_mark = await latest_user_text(_phone)
            except Exception as _me:
                print(f"[IFP][合并] 记录触发消息失败（忽略）: {_me}")

        _agent = await _pick_ifp_agent(_phone, recipient)

        # ===== 跟踪反馈：先更新画像 → 生成计划 → 用计划第一步回复 =====
        if getattr(_agent, "name", "") == "FollowUp" and _phone:
            try:
                from agents_tools.skill_customer import (analyze_customer, need_refresh,
                                                         get_profile)
                if await need_refresh(_phone):
                    try:
                        await analyze_customer(_phone, force=True)
                    except Exception as _ae:
                        print(f"[IFP][跟踪反馈] 画像重判失败（继续）: {_ae}")
                _prof = await get_profile(_phone) or {}

                from agent_runtime import _suggestions_impl as _sug
                from agent_runtime.composition import build_ports
                _plan_res = await _sug(ports=build_ports(), input=body.input, state=1,
                                       customer_type=(_prof.get("profile_type") or None),
                                       chat_id=_phone,
                                       recipient=recipient)
                _steps = _plan_res.get("plan") or []
                if _steps:
                    print(f"[IFP][跟踪反馈] 已排入 {len(_steps)} 个定时步骤，当前消息走实时回复")
            except Exception as _pe:
                print(f"[IFP][跟踪反馈] 计划生成失败，回退即时生成: {_pe}")

        _input = f"Current business account: {recipient}\n\n{body.input}"

        # ===== 成交后（IFP）：0 收货确认 → 2 转介绍铺垫 → 3 正式开口 =====
        # IFP 没有品类拓展，所以跳过阶段 1；话术由阶段目标现场生成。
        _ifp_stage = None
        if getattr(_agent, "name", "") == "AfterSales" and _phone:
            try:
                from agent_runtime import POST_DEAL_HINT, _post_deal_stage_hint
                from services.post_deal_service import get_stage as get_post_deal_stage
                _ifp_stage = int(await get_post_deal_stage(_phone) or 0)
                # 旧数据可能停在阶段 1（IFP 没有品类拓展）→ 直接进阶段 2
                if _ifp_stage == 1:
                    _ifp_stage = 2
                    await AgentCrmService().set_post_deal_stage(_phone, 2)
                _stage_hint = _post_deal_stage_hint(_ifp_stage, "ifp")
                _hint = POST_DEAL_HINT + "\n\n" + _stage_hint
                try:
                    _agent = _agent.clone(
                        instructions=(_agent.instructions or "")
                        + "\n\n**CURRENT STAGE — HIGHEST PRIORITY, FOLLOW EXACTLY**\n"
                        + _stage_hint)
                    print(f"[IFP][成交后] 阶段={_ifp_stage}，阶段目标+西哥方法已写入系统指令")
                except Exception as _pbe:
                    print(f"[IFP][成交后] 注入阶段指令失败（忽略）: {_pbe}")
                _input = _input + "\n\nHint:\n" + _hint
                print(f"[IFP][成交后] 注入成交后提示，阶段={_ifp_stage}")
            except Exception as _he:
                print(f"[IFP][成交后] 注入提示失败（继续）: {_he}")

        # 跟踪反馈 Agent：把「客户类型 + 该类客户的话术心法」注入进去，
        # 它的打法完全靠这份心法（和 /agents/sales 的处理方式一致）
        if getattr(_agent, "name", "") == "FollowUp" and _phone:
            # 把已经定好的跟进计划也带上，避免即时回复和计划自相矛盾
            try:
                from services.followup_plan_service import pending_plan_hint
                _plan = await pending_plan_hint(_phone, recipient)
                if _plan:
                    _input = _input + "\n\n" + _plan
                    print("[IFP][跟踪反馈] 注入待发计划")
            except Exception as _pe:
                print(f"[IFP][跟踪反馈] 注入计划失败（继续）: {_pe}")

        result = await Runner.run(starting_agent=_agent, input=_input,
                                  max_turns=IFP_MAX_TURNS)

        # 收尾话术出现时，通知业务员（只打日志，不停 AI）
        reply = result.final_output or ""
        flat = re.sub(r"\s+", " ", reply).strip()

        # ===== IFP 成交后：按阶段推进 0 → 2 → 3 → 9 =====
        if _ifp_stage is not None and _phone and flat:
            try:
                from services.agent_crm_service import AgentCrmService
                if _ifp_stage == 0:
                    await AgentCrmService().set_post_deal_stage(_phone, 2)
                    print(f"[IFP][成交后] 阶段 0 -> 2（收货确认已问）")
                elif _ifp_stage == 2:
                    await AgentCrmService().set_post_deal_stage(_phone, 3)
                    print(f"[IFP][成交后] 阶段 2 -> 3（转介绍铺垫已做）")
                elif _ifp_stage == 3:
                    _low = flat.lower()
                    _asked = any(k in _low for k in (
                        "anyone", "anybody", "someone else", "friend", "friends",
                        "referral", "refer", "introduce", "recommend", "other customer",
                        "contact", "number", "know someone"))
                    if _asked:
                        from agents_tools.sale_tool import send_testimonial_video
                        # 工具内部会按「客户+业务员」查重/查开关，重复调用不会重复发；
                        # 账号被关闭见证视频时工具会直接返回"不可用"，这里不拦。
                        _r = await send_testimonial_video(ChatID=_phone)
                        print(f"[IFP][见证视频] {_phone} -> {str(_r)[:60]}")
                        await AgentCrmService().set_post_deal_stage(_phone, 9)
                        print(f"[IFP][成交后] 阶段 3 -> 9（转介绍已问）")
                    else:
                        print(f"[IFP][成交后] 本轮没问到转介绍，阶段保持 3")
            except Exception as _ve:
                print(f"[IFP][成交后] 阶段推进/见证视频失败（不影响回复）: {_ve}")

        if re.search(r"(product solution and the price|detailed solution and the price)", flat, re.I):
            try:
                from agents_tools.sale_tool import notify_human
                m = re.search(r"ChatID:\s*([^\s\n]+)", body.input)
                phone = m.group(1).strip() if m else ""
                await notify_human(
                    phone=phone,
                    recipient=(body.recipient or "").strip(),
                    reason="ifp_closing_solution_pending",
                )
            except Exception as e:
                print(f"[IFP] 通知业务员失败（不影响回复）: {e}")

        # 本地模拟模式：把这一轮"发出去"的案例视频带回去，测试页面可以直接播放
        videos = []
        try:
            from agents_tools.sale_tool import pop_local_videos
            m = re.search(r"ChatID:\s*([^\s\n]+)", body.input)
            if m:
                videos = pop_local_videos(m.group(1).strip())
        except Exception as e:
            print(f"[IFP] 取本地视频队列失败: {e}")

        # 跟踪反馈 Agent 回完这一轮 → 让模型定"下次什么时候再跟"
        # 注意：sam 的客户走的是这条 IFP 链路，不是 /agents/sales，
        #       所以排期必须在这里也做一遍，否则永远不会写 followup_next。
        if _phone and getattr(_agent, "name", "") == "FollowUp":
            try:
                import asyncio as _aio
                from services.followup_plan_service import decide_and_save
                _aio.create_task(decide_and_save(_phone, recipient=recipient))
                print(f"[IFP][跟踪反馈] 已排下一次跟进 {_phone}")
            except Exception as _pe:
                print(f"[IFP][跟踪反馈] 排期失败（忽略）: {_pe}")

        final_msg = sanitize_reply(strip_analysis(reply), fallback="")
        try:
            from llm_system.reply_guard import enforce_sale_identity
            final_msg = enforce_sale_identity(final_msg, recipient)
        except Exception as _ie:
            print(f"[IFP][身份纠错] 跳过（忽略）: {_ie}")
        if not final_msg:
            print(f"[IFP] {_phone} 回复为空或含服务错误，跳过发送")
            return {"state": "failed", "message": "", "videos": []}

        # ===== 防复读：模型把历史里的视频说明原样又发一遍 =====
        try:
            from llm_system.reply_guard import is_echo_of
            from services.ifp_video_service import IFP_VIDEO_TEXT
            if final_msg and is_echo_of(final_msg, IFP_VIDEO_TEXT):
                print(f"[IFP] {_phone} 回复是视频说明的复读 → 不再发送")
                return {"state": "paused", "message": "", "videos": []}
        except Exception as _ee:
            print(f"[IFP] 复读检查失败（忽略）: {_ee}")

        # ===== 防重复调用（跨接口共享）：同一客户 12 秒内相同内容只发一次 =====
        from services.reply_dedupe import is_duplicate
        if await is_duplicate(_phone, final_msg):
            print(f"[IFP] {_phone} 12 秒内已发过相同内容 → 跳过重复（另一条链路已回）")
            return {"state": "paused", "message": "", "videos": []}

        # 生成期间客户又发了消息 → 这条回复已过期，交给最新那一轮回答
        if _phone and _burst_mark:
            try:
                from services.burst_guard import superseded
                if await superseded(_phone, _burst_mark):
                    print(f"[IFP][合并] {_phone} 生成期间客户又发了消息，丢弃这条旧回复")
                    return {"state": "paused", "message": "", "videos": []}
            except Exception as _se:
                print(f"[IFP][合并] 过期判断失败（照常发送）: {_se}")

        # ===== 新客户：客户一回消息，就把「案例视频 + 视频话术」补发出去 =====
        # 业务要求：
        #   · 自我介绍开场白结束后，客户回消息 → 立即发视频（不用等 2 分钟）
        #   · 客户一直不回 → greeting_autovideo 的定时器在 2 分钟后补发
        # 去重交给 send_ifp_video 内部（ifp_video_log + 开场白时间判断），重复调用不会重发。
        if _phone:
            _allow_video = True
            try:
                import asyncio as _aio
                # 只对「刚开场」的新客户生效：开场白超过窗口（默认 30 分钟）的老对话不再补发，
                # 避免聊到一半突然插一条案例视频进去。
                from services.ifp_video_service import (greeting_age_minutes,
                                           IFP_REPLY_VIDEO_MAX_MINUTES)
                _age = await greeting_age_minutes(_phone)
                if _age is None:
                    print(f"[IFP][案例视频] {_phone} 没有开场白记录，跳过")
                    _allow_video = False
                elif _age > IFP_REPLY_VIDEO_MAX_MINUTES:
                    print(f"[IFP][案例视频] {_phone} 开场白已过 {_age:.0f} 分钟"
                          f"（窗口 {IFP_REPLY_VIDEO_MAX_MINUTES:.0f} 分钟），跳过")
                    _allow_video = False
            except Exception as _ge:
                print(f"[IFP][案例视频] 判断开场时间失败（按可发处理）: {_ge}")

            if _allow_video:
                try:
                    import asyncio as _aio
                    # 实例/令牌优先用请求里带的，其次查业务员绑定的 UltraMsg 账号
                    _instance = getattr(body, "instance", "") or ""
                    _token = getattr(body, "token", "") or ""
                    if not _instance or not _token:
                        try:
                            from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS
                            _acc = (CASE_VIDEO_ACCOUNTS.get(recipient)
                                    or CASE_VIDEO_ACCOUNTS.get("sam") or {})
                            _instance = _instance or _acc.get("instance_id", "")
                            _token = _token or _acc.get("ultramsg_token", "")
                        except Exception as _ae:
                            print(f"[IFP][案例视频] 取账号失败（用默认）: {_ae}")
                    _instance = _instance or "instance195048"

                    async def _send_case_video_soon():
                        # 等 3 秒，让 n8n 先把这条 AI 回复发给客户，视频排在它后面
                        await _aio.sleep(3)
                        try:
                            from services.ifp_video_service import send_ifp_video
                            r = await send_ifp_video(
                                _phone, _instance, _token, recipient=recipient,
                                reason="客户回复后立即发")
                            print(f"[IFP][案例视频] {_phone} -> {str(r)[:80]}")
                        except Exception as _ve:
                            print(f"[IFP][案例视频] 发送失败（忽略）: {_ve}")

                    _aio.create_task(_send_case_video_soon())
                except Exception as _se:
                    print(f"[IFP][案例视频] 排任务失败（忽略）: {_se}")

        # ===== 兜底：客户问价格/报价，但模型没调 hand_off → 系统补一条 AI 提醒 =====
        if _phone:
            try:
                from agents_tools.sale_tool import ensure_price_alert
                if await ensure_price_alert(_phone, recipient):
                    print(f"[IFP] {_phone} 价格提醒已补发（模型漏了 hand_off）")
            except Exception as _pe:
                print(f"[IFP] 价格提醒兜底失败（忽略）: {_pe}")

        return {"state": "sucess", "message": final_msg, "videos": videos}
    except Exception as e:
        # 绝不把异常原文当话术发给客户
        print(f"[IFP] 调用失败: {type(e).__name__}: {e}")
        return {
            "state": "failed",
            "message": "Please give me a moment, I will check this and come back to you shortly.",
            "error": f"{type(e).__name__}: {e}"[:300],
        }


@ifp_router.get("/health")
async def ifp_health():
    return {"status": "ok", "agent": ifp_agent.name}


@ifp_router.post("/ensure_customer")
async def ensure_customer(
    phone: str,
    recipient: str = IFP_RECIPIENT,
    pushname: str = "",
):
    """
    确保客户进入 CRM（customers 表），并且归属到 IFP 账号。

    规则（严格）：只做「查 + 建」，绝不合并、绝不迁移、绝不删除任何已有数据。
        已有这个号码 -> 直接返回 exists，一个字都不改
        没有这个号码 -> 新建一条，归属该业务员
    各业务员各自记录各自的客户，同一个号码在不同业务员名下互不影响。

    Phase 13 · Batch 2：经 6001 `POST /internal/crm/ifp_customer_batch2`
    （查 + 建在同一连接、一次 commit，语义不变）。
    """
    try:
        result = await _get_crm_client().ensure_ifp_customer(
            phone, recipient, pushname)
        if not isinstance(result, dict):
            print(f"[IFP] ensure_customer 响应非法: {phone}")
            return {"state": "failed", "message": "invalid crm response"}
        if not result.get("ok"):
            reason = str(result.get("reason") or "write_failed")
            print(f"[IFP] ensure_customer 被拒绝: {phone} reason={reason}")
            return {"state": "failed", "message": reason}
        if result.get("state") == "created":
            print(f"[IFP] 新客户已进入 CRM: {phone} -> {recipient}")
        return {"state": result.get("state"), "phone": result.get("phone", phone),
                "recipient": result.get("recipient")}
    except Exception as e:
        print(f"[IFP] ensure_customer 失败: {e}")
        return {"state": "failed", "message": str(e)}


@ifp_router.get("/video_debug")
async def video_debug(phone: str, recipient: str = IFP_RECIPIENT):
    """排查「为什么没发案例视频」：把每一道判断的结果都列出来（不发消息）。

    用法：浏览器打开
        由 FOLLOWER_BASE_URL 配置的 /ifp/video_debug?phone=8619926823167@c.us
    """
    from services.ifp_video_service import (already_sent, greeting_age_minutes, is_new_customer,
                               IFP_REPLY_VIDEO_MAX_MINUTES, IFP_VIDEO_URL)
    out = {"phone": phone, "video_url": IFP_VIDEO_URL,
           "window_minutes": IFP_REPLY_VIDEO_MAX_MINUTES}

    try:
        age = await greeting_age_minutes(phone)
        out["开场白距今分钟"] = round(age, 1) if age is not None else None
        if age is None:
            out["判断1_时间窗"] = "❌ 没有开场白记录 → 会跳过"
        elif age > IFP_REPLY_VIDEO_MAX_MINUTES:
            out["判断1_时间窗"] = f"❌ 超过 {IFP_REPLY_VIDEO_MAX_MINUTES} 分钟 → 会跳过"
        else:
            out["判断1_时间窗"] = "✅ 在窗口内"
    except Exception as e:
        out["判断1_时间窗"] = f"异常 {type(e).__name__}: {e}"

    try:
        out["判断2_这轮发过吗"] = "❌ 已发过 → 会跳过" if await already_sent(phone) else "✅ 没发过"
    except Exception as e:
        out["判断2_这轮发过吗"] = f"异常 {type(e).__name__}: {e}"

    try:
        ok_new, why = await is_new_customer(phone)
        out["判断3_是否新客户"] = ("✅ " if ok_new else "❌ ") + str(why)
    except Exception as e:
        out["判断3_是否新客户"] = f"异常 {type(e).__name__}: {e}"

    try:
        from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS
        acc = CASE_VIDEO_ACCOUNTS.get((recipient or "").strip()) or {}
        out["判断4_发送账号"] = ("✅ " + str(acc.get("instance_id"))) if acc else "❌ 找不到账号"
    except Exception as e:
        out["判断4_发送账号"] = f"异常 {type(e).__name__}: {e}"

    return out
