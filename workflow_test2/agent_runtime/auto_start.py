"""Phase 25 · 成交后自动开场（从 executor 抽出）。"""
import asyncio
import os
from config.settings import load_settings
from datetime import datetime


async def _post_deal_auto_start(chat_id: str, recipient: str, product: str, started_at):
    """等 N 秒，客户仍没回消息 → 让 AI 说第一句（品类拓展）"""
    from agent_runtime import executor as _ex
    POST_DEAL_SILENT_WAIT = _ex.POST_DEAL_SILENT_WAIT
    _last_user_activity = _ex._last_user_activity
    _AgentData = _ex._AgentData
    _post_deal = _ex._post_deal
    _post_deal_stage_hint = _ex._post_deal_stage_hint
    _detect_bought_product = _ex._detect_bought_product
    AGENT_MAX_TURNS = _ex.AGENT_MAX_TURNS
    _pending_auto_start = _ex._pending_auto_start
    from services.message_send_service import MessageSendService

    try:
        # 每秒检查一次，客户只要回过一次就立刻取消（不等满 N 秒）
        waited = 0.0
        while waited < POST_DEAL_SILENT_WAIT:
            await asyncio.sleep(1.0)
            waited += 1.0
            _last = _last_user_activity.get(chat_id)
            if _last and _last >= started_at:
                print(f"[AUTO-START] cancelled: customer replied at {_last}")
                return

        # 到点了再查一次数据库（生产环境真实消息）
        replied = False
        try:
            replied = await _AgentData().replied_since(chat_id, started_at)
        except Exception as _e:
            print(f"[AUTO-START] db check failed: {_e}")

        if replied:
            print(f"[AUTO-START] cancelled: customer replied (db)")
            return

        print(f"[自动开场] {chat_id} 客户 {POST_DEAL_SILENT_WAIT:.0f} 秒未回复，开始成交后流程")

        # 让 AI 生成第一句（按数据库里的当前阶段给 hint）
        # ⚠️ 以前这里写死阶段 1（品类拓展），所以成交后第一句永远跳过「收货确认」，
        #    客户收到感谢信后一句话都没回，AI 就开始推销另一条产品线，业务觉得流程乱。
        from agents_team.sale_team import post_deal_agent
        from agents import Runner

        _cur_stage = 0
        try:
            _cur_stage = int(await _post_deal.get_stage(chat_id) or 0)
        except Exception as _se:
            print(f"[自动开场] 读阶段失败（按 0 处理）: {_se}")

        _stage_hint = _post_deal_stage_hint(_cur_stage, _detect_bought_product(3, product))
        # 阶段目标 + 西哥学习方法；完整语料在基础 instructions 里
        _auto_instr = (
            (post_deal_agent.instructions or "")
            + "\n\n" + _stage_hint
        )
        _auto_agent = post_deal_agent.clone(instructions=_auto_instr)
        _input = (
            f"ChatID: {chat_id}\n"
            f"Current business account: {recipient}\n"
            f"Recorded customer info: \n"
            f"Recorded project info: {product}\n"
            f"chat_history: \n"
            f"New message from the customer:\n"
            f"(the customer has not replied to the thank you letter yet, and it has been a while)\n\n"
            f"Hint:\n{_stage_hint}"
        )
        result = await Runner.run(starting_agent=_auto_agent, input=_input,
                                  max_turns=AGENT_MAX_TURNS)
        msg = (result.final_output or "").strip()
        if not msg:
            print("[自动开场] AI 没生成内容")
            return
        try:
            from llm_system.reply_guard import enforce_sale_identity
            msg = enforce_sale_identity(msg, recipient)
        except Exception as _ie:
            print(f"[自动开场][身份纠错] 跳过（忽略）: {_ie}")

        _pending_auto_start.setdefault(chat_id, []).append(
            {"message": msg, "stage": _cur_stage, "ts": datetime.now().isoformat()}
        )
        print(f"[自动开场] 已生成待推送消息(stage={_cur_stage}): {msg[:80]}")

        # 生产环境：直接发 UltraMsg（本地测试时 URL 是 127.0.0.1 就不发）
        from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS
        acc = CASE_VIDEO_ACCOUNTS.get(recipient)
        if acc and load_settings().misc.auto_start_really_send:
            from services.message_send_service import MessageSendRequest, MessageSendService
            req = MessageSendRequest(
                phone=chat_id, recipient=recipient, message_type="text",
                content=msg, source="auto_start", origin="myteam",
                sender_type="system",
                action_id=f"auto_start:{chat_id}:{_cur_stage}",
                instance=acc["instance_id"], dispatch="inline")
            try:
                res = await MessageSendService().send(req, instance=acc["instance_id"])
                print(f"[自动开场] 真发结果 {res.status}: {res.reason[:100]}")
            except Exception as _e:
                print(f"[自动开场] 真发失败: {_e}")
        else:
            print("[自动开场] 本地模式，只放待推送队列（测试页轮询取）")

        # 阶段按新流程推进：0 → 1 → 2 → 3 → 9
        try:
            _nxt = {0: 1, 1: 2, 2: 3, 3: 9}.get(_cur_stage, 9)
            if _detect_bought_product(3, product) == "ifp":
                _nxt = {0: 1, 1: 3, 2: 3, 3: 9}.get(_cur_stage, 9)
            await _post_deal.set_stage(chat_id, _nxt)
            print(f"[自动开场] 阶段推进 {_cur_stage} -> {_nxt}")
        except Exception:
            pass
    except Exception as e:
        print(f"[自动开场] 失败（不影响主流程）: {e}")






from agent_runtime.lifecycle import (  # noqa: F401
    _record_first_contact,
    _infer_bought_from_chat,
)


