"""
业务员手动切换 AI（接入 AI / 跟踪反馈 AI / 指定某个 Agent）之后，
立刻让这个 AI 基于当前聊天上下文，主动给客户发一条消息。

为什么需要：
    以前切完 AI 是"等客户再说话"它才回。业务员点完按钮，客户那边一点动静都没有，
    等于白点（而且业务员以为 AI 已经在跟了）。

做法：
    1. 读这个客户最近聊天记录 + 客户画像/话术心法
    2. 用 agent_router 选出当前该用哪个 Agent
    3. 让它在"客户没有新消息、你刚接手"的情况下生成一条开场跟进
    4. 清洗后真的发出去，并写进聊天记录（CRM 能看到）

安全阀：
    · ai_state == 0（暂停）→ 不发
    · 同一个客户 60 秒内只发一次（防止连点按钮刷屏）
    · 环境变量 KICKOFF_ON_SWITCH=0 可整体关闭
    · 任何异常只打日志，不影响接口返回
"""
import asyncio
import re
import time
from time_utils import business_now

import aiomysql  # noqa: F401  (仅旧调用点兼容；连接统一由 connection_helpers 提供)
from config.settings import load_settings
from dbmysql.repositories.connection_helpers import (
    DictCursor, open_autocommit_connection,
)

_K = load_settings().kickoff
KICKOFF_ENABLED = _K.enabled
COOLDOWN_SEC = _K.cooldown_seconds
HISTORY_LIMIT = _K.history_limit

# 防止连点：{phone_number|recipient: 上次发送的 unix 时间}
_last_kick = {}
# 持有后台任务引用，避免被 GC
_tasks = set()


async def _db():
    # Phase 31：连接构造统一收敛到 connection_helpers（行为不变）。
    return await open_autocommit_connection()


async def _load_customer(chat_id: str, recipient: str = ""):
    conn = await _db()
    try:
        async with conn.cursor(DictCursor) as cur:
            if recipient:
                await cur.execute(
                    "SELECT c.phone_number, c.pushname, %s AS recipient, "
                    "COALESCE(cs.state_follow, c.state_follow) AS state_follow "
                    "FROM customers c "
                    "LEFT JOIN customer_contact_states cs "
                    "  ON cs.phone_number=c.phone_number AND cs.recipient=%s "
                    "WHERE c.phone_number = %s AND "
                    "(BINARY c.recipient = BINARY %s OR EXISTS ("
                    "SELECT 1 FROM customer_contacts cc "
                    "WHERE BINARY cc.phone_number = BINARY c.phone_number "
                    "AND BINARY cc.recipient = BINARY %s)) "
                    "ORDER BY c.id DESC LIMIT 1",
                    (recipient, recipient, chat_id, recipient, recipient))
            else:
                await cur.execute(
                    "SELECT phone_number, pushname, recipient, state_follow FROM customers "
                    "WHERE phone_number = %s ORDER BY id DESC LIMIT 1", (chat_id,))
            row = await cur.fetchone()
        return row or {}
    finally:
        conn.close()


async def _load_ai_state(chat_id: str, recipient: str) -> int:
    from services.crm_state_service import CrmStateService
    return await CrmStateService().ai_state(chat_id, recipient or None)


async def _load_history(chat_id: str, limit: int, recipient: str):
    conn = await _db()
    try:
        async with conn.cursor(DictCursor) as cur:
            await cur.execute(
                "SELECT chat FROM conversations "
                "WHERE phone_number = %s AND recipient = %s "
                "ORDER BY time DESC LIMIT %s", (chat_id, recipient, limit))
            rows = await cur.fetchall()
        rows.reverse()
        return "\n".join(str(r["chat"]) for r in rows)
    finally:
        conn.close()




def _build_input(chat_id: str, history: str, hint: str, reason: str, recipient: str = "") -> str:
    now_str = business_now().strftime("%Y-%m-%d %H:%M:%S")
    situation = {
        "followup_on": "业务员刚刚把这个客户切到「跟踪反馈 AI」，由你接手跟进。客户此刻没有发新消息。",
        "ai_on": "业务员刚刚手动把你的 AI 自动回复重新打开。客户此刻没有发新消息。",
        "agent_switch": "业务员刚刚手动切换了接待这个客户的 AI。客户此刻没有发新消息。",
        "post_deal_on": "业务员刚刚把这个客户切到「成交后」流程。客户此刻没有发新消息。",
    }.get(reason, "业务员刚刚手动接管/切换了 AI。客户此刻没有发新消息。")

    # 成交后不限制句数/问题数，风格由西哥语料决定；其它 Agent 保留原要求。
    _style_req = "" if reason == "post_deal_on" else "- 一句话到两句话，最多问一个问题\n"
    return (
        f"ChatID: {chat_id}\n"
        f"Current business account: {recipient}\n"
        f"current_time: {now_str}\n"
        f"chat_history:\n{history or '（没有历史，这是第一次接触）'}\n\n"
        f"Hint:\n{hint or ''}\n"
        f"Situation:\n{situation}\n"
        "现在请你基于上面的聊天内容，主动给客户发一条跟进消息（就当是接着上次的话往下推进）。\n"
        "要求：\n"
        "- 只输出要发给客户的那句话，不要分析、不要解释你在做什么\n"
        "- 不要提「AI」「接管」「切换」「系统」这类词\n"
        f"{_style_req}"
        "- 承接上文，不要像第一次接触那样重新自我介绍，除非历史里什么都没聊过\n"
    )


async def _do_kickoff(chat_id: str, reason: str, requested_recipient: str = ""):
    """真正的执行体（异步任务）"""
    try:
        cust = await _load_customer(chat_id, requested_recipient)
        if not cust:
            print(f"[切换即发] {chat_id} 不在 customers 表，跳过")
            return

        recipient = (requested_recipient or cust.get("recipient") or "").strip()
        if not recipient:
            print(f"[切换即发] {chat_id} 没有明确业务账号，跳过")
            return
        if not await _load_ai_state(chat_id, recipient):
            print(f"[切换即发] {chat_id} ai_state=0（暂停中），跳过")
            return
        history = await _load_history(chat_id, HISTORY_LIMIT, recipient)

        # 心法（跟踪反馈/售前都带上，成交后为空也无所谓）
        hint = ""

        # 选 Agent
        from agents_team.agent_router import resolve_agent
        agent = await resolve_agent(
            chat_id, chain="main", recipient=recipient)
        # 跟踪反馈：只发「已经到点」的计划步骤原文。
        # 不到点就什么都不发 —— 否则模型会把未来步骤提前发掉，
        # 而计划还留着 pending，到点又被定时器发一遍（客户收两遍）。
        if getattr(agent, "name", "") == "FollowUp":
            try:
                from services.followup_plan_service import take_due_step
                text, _nxt, _sid = await take_due_step(chat_id, recipient)
                if not text:
                    print(f"[切换即发] {chat_id} 没有到点的计划步骤，跳过主动发送")
                    return
                from services.unified_send_service import send_via_unified
                ok, info = await send_via_unified(
                    chat_id, text, source="followup_ai", recipient=recipient,
                    action_id=(f"followup:{_sid}" if _sid else None))
                print(f"[切换即发] {chat_id} 按计划发送到点步骤 发送={ok} {info}")
                if not ok and "quota" in str(info or ""):
                    # 额度不足：把步骤放回计划，等额度恢复
                    try:
                        from services.followup_plan_service import restore_sent_step
                        if _sid:
                            await restore_sent_step(_sid)
                    except Exception as _re:
                        print(f"[切换即发] 恢复计划步骤失败（忽略）: {_re}")
                    return
                if ok:
                    _last_kick[f"{chat_id}|{recipient}"] = time.time()
                    try:
                        from services.followup_plan_service import decide_and_save
                        await decide_and_save(chat_id, recipient=recipient)
                    except Exception as _pe:
                        print(f"[切换即发] 排下一次失败（忽略）: {_pe}")
                return
            except Exception as _pe:
                print(f"[切换即发] 处理到点计划失败（回退模型）: {_pe}")

        # 成交后：kickoff 也必须带上阶段提示；西哥风格语料在基础 instructions 里
        if getattr(agent, "name", "") == "AfterSales":
            try:
                from services.post_deal_service import get_stage as get_post_deal_stage
                from agent_runtime import _post_deal_stage_hint, _infer_bought_from_chat

                _st = int(await get_post_deal_stage(chat_id) or 0)
                _bought = await _infer_bought_from_chat(chat_id)
                hint = _post_deal_stage_hint(_st, _bought)
                agent = agent.clone(
                    instructions=(agent.instructions or "") + "\n\n" + hint
                )
                print(f"[切换即发] 成交后阶段={_st}，已注入阶段提示+西哥风格")
            except Exception as _pde:
                print(f"[切换即发] 成交后提示注入失败（忽略）: {_pde}")

        from agent_runtime import AGENT_MAX_TURNS
        from llm_system.reply_guard import strip_analysis, sanitize_reply

        test_input = _build_input(chat_id, history, hint, reason, recipient)
        result = await Runner.run(starting_agent=agent, input=test_input,
                                  max_turns=AGENT_MAX_TURNS)
        raw = (result.final_output or "").strip()
        msg = sanitize_reply(strip_analysis(raw))
        if not strip_analysis(raw):
            print(f"[切换即发] {chat_id} 清洗后为空，跳过发送")
            return

        # 真发（统一出口）
        from services.unified_send_service import send_via_unified
        ok, info = await send_via_unified(
            chat_id, msg, source="kickoff", recipient=recipient)
        print(f"[切换即发] {chat_id} agent={agent.name} 发送={ok} {info}")
        if not ok:
            return

        _last_kick[f"{chat_id}|{recipient}"] = time.time()

        # 只有「跟踪反馈 Agent」才排下一次跟进（售前 Turing / 售后 都不排）
        if getattr(agent, "name", "") == "FollowUp":
            try:
                from services.followup_plan_service import decide_and_save
                await decide_and_save(chat_id, recipient=recipient)
            except Exception as _pe:
                print(f"[切换即发] 排下一次失败（忽略）: {_pe}")
    except Exception as e:
        print(f"[切换即发] 失败（忽略）: {type(e).__name__}: {e}")


def kickoff_async(chat_id: str, reason: str = "agent_switch",
                  recipient: str = "") -> bool:
    """
    供接口调用：开一个后台任务，立刻让 AI 主动发一条。
    接口本身不等结果（否则按钮要转圈十几秒）。
    """
    if not KICKOFF_ENABLED:
        print("[切换即发] 已关闭（KICKOFF_ON_SWITCH=0）")
        return False
    if not chat_id:
        return False

    key = f"{chat_id}|{recipient}"
    last = _last_kick.get(key, 0)
    if time.time() - last < COOLDOWN_SEC:
        print(f"[切换即发] {chat_id}/{recipient} {COOLDOWN_SEC} 秒内已发过，跳过")
        return True

    # 先占位，避免并发连点
    _last_kick[key] = time.time()

    task = asyncio.create_task(_do_kickoff(chat_id, reason, recipient))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True
