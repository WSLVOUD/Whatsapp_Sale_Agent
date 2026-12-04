"""Agent Runtime 执行器（Phase 7：从 api/agent_runtime.py 迁出）。

包含 Agent 编排、Prompt 组装、LLM 调用与工具调度；不依赖 API 路由层。
"""
"""Agent 运行时（Phase 6 · Batch 3）。

从 api/myteam.py 抽出的实现与编排；myteam 只保留路由与参数。
"""
from llm_system.reply_guard import sanitize_reply, strip_analysis
from pydantic import BaseModel
import time
import re
import os
import asyncio
from typing import Optional
import json
from datetime import datetime, timedelta
from time_utils import business_now

# Phase 31：Port 实例由 Runtime Container 提供，本模块不再持有模块级单例。

# Phase 21 §10.3：纯文本/排期辅助函数迁到 agent_runtime/text_utils.py，
# 这里 re-export 以保持既有导入路径（api.agent_runtime、tests）。
from agent_runtime.text_utils import (  # noqa: F401
    AUTO_SPLIT_MIN_CHARS,
    AUTO_SPLIT_MIN_PART,
    _auto_split_long_text,
    _copied_from_playbook,
    _customer_last_lang,
    _detect_cn_ratio,
    _extract_step_blocks,
    _plan_time_visible,
    _skill_quality_check,
    _sync_steps_with_script,
)
from agent_runtime.routing import pick_agent_by_state  # noqa: F401
from agent_runtime.feedback import (  # noqa: F401
    USAGE_STATS_FILE,
    write_feedback_to_md,
    write_usage_to_json,
)
from agent_runtime.post_deal_helpers import (  # noqa: F401
    _brochures_sent_this_turn,
    _guess_brochure_args,
    _post_deal_stage_hint,
    _detect_bought_product,
)
from agent_runtime.post_deal_api import (  # noqa: F401
    impl_post_deal_pending,
    impl_post_deal_start,
)
from agent_runtime.misc_api import (  # noqa: F401
    impl_translate_text,
    impl_call_ds,
    impl_gate_stats,
    _TRANSLATE_LANGS,
)

# 内部通知号：不走客户 AI 闸门（接管/关 AI 不应阻断内部提醒）
from agent_runtime.context import INTERNAL_NOTIFY_NUMBERS  # noqa: F401,E402



# Phase 31：Executor 不再在导入时读取模型密钥/创建客户端。
# 保留同名占位符仅为兼容既有导入路径，值为 None。
BASE_URL = None
APIKEY = None
try:
    import pathlib as _pathlib
    import config as _config
    _local = _pathlib.Path(__file__).resolve().parents[1] / "config"
    if _local.is_dir() and str(_local) not in _config.__path__:
        _config.__path__.insert(0, str(_local))
    from config.settings import load_settings as _load_settings
except Exception:
    _load_settings = None

# 正在后台重算画像的客户（避免 CRM 轮询时重复触发）
from agent_runtime.refresh_state import _PROFILE_REFRESH_INFLIGHT  # noqa: F401,E402

# 单轮 Agent 最多允许多少次「模型↔工具」往返。
# 默认的 10 太紧：一次回复里查产品、发彩页、发视频、记信息、转人工…很容易超，
# 超了就会抛 MaxTurnsExceeded（以前这句话还会被当话术发给客户）。
AGENT_MAX_TURNS = 25
try:
    AGENT_MAX_TURNS = int(_load_settings().model.max_turns)
except Exception:
    pass


def _runtime_cfg():
    from config.settings import load_settings
    return load_settings().runtime



# 添加请求模型

from agent_runtime.models import RegenerateRequest  # noqa: F401
from agent_runtime.ports_bundle import RuntimePorts
from agent_runtime.gates import deny_reason as _ai_gate_deny_reason
from agent_runtime.profiles import (  # noqa: F401
    impl_project_info_cn, impl_get_customer_profile,
    impl_analyze_profile_now, impl_list_profile_types, impl_set_customer_profile,
)
from agent_runtime.alerts import (  # noqa: F401
    has_ai_response, impl_list_alerts, impl_mark_alert_resolved,
    impl_mark_all_alerts_resolved,
    impl_alert_hint, _strip_role_prefix, _load_dialog_lines,
    _llm_json, impl_alert_summary, impl_alert_analyze, _summarize_dialog,
)
from agent_runtime.prompt_port import get_prompt, post_deal_hint

POST_DEAL_HINT = post_deal_hint()
from agent_runtime.image_api import (  # noqa: F401
    impl_send_to_customer,
    impl_regenerate_page,
)

# ==================== AI 提醒（转人工通知）====================
# 每条提醒的一行「需要回答什么」缓存（进程内，重启清空）
_alert_hint_cache = {}
# ==================== 测试用：模拟成交（改状态 + 发感谢信 + 开启阶段1）====================
class SalesRequest(BaseModel):
    input: str
    ai_response: str
    recipient: Optional[str] = None
    # 仅测试页使用：强制走指定 agent，不影响线上（线上不传就是按 state_follow 自动选）
    #   "post_deal" -> 售后 Agent
    #   "pre_deal"  -> 售前 Agent
    force_agent: Optional[str] = None
    # 仅测试页使用：强制指定成交后流程阶段（1=品类拓展 2=转介绍 9=已完成）
    force_stage: Optional[int] = None
    # >>> TEMP-VISION 临时识图 开始 >>>（删除时：连同下面 if body.image_url 那段一起删）
    # 传 base64 data URL，例如 "data:image/png;base64,xxxx"
    image_url: Optional[str] = None
    # <<< TEMP-VISION 临时识图 结束 <<<

# ===== 统一发送出口（n8n / 定时器 都走这里）=====
from agent_runtime.outbox_api import impl_agent_outbox_send  # noqa: F401
from agent_runtime.followup_plan_api import impl_get_followup_plan  # noqa: F401
from agent_runtime.send_api import (  # noqa: F401
    impl_unified_send,
    impl_should_send,
)

# ===== IFP 账号专用：开场后只发 1 个视频（主链路是 2 个）=====
#开头发送1个固定案例视频
# 名片图：每个名字给一串候选地址，按顺序试，前一个发不出去就自动换下一个。
# 注意：ultramsg 是让它的服务器去下载这个 URL，所以地址必须是"公网可达"的。
CASE_CARDS = {
    "Elian": ["https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/8/165793/6fda79859ba9162d5a4cac5f76669dff"],
    "Ethan": ["https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/8/165793/6b09e528e479ae2b115325cbcd0537d8"],
    "Flori": ["https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/8/165793/bc2cc67fd9120c7240ff26ad7381a4d6"],
    "Johnny": ["https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/8/165793/9dc880eb3eb6751ed6d0f70f0c434dd0"],
    "Sam": [
        # 服务器上的原图：/opt/nginx/images/sam_business.jpg（nginx 8080 对外）
        _runtime_cfg().sam_business_image_url,
        # 备用：已上传到 UltraMsg 自己的媒体库，它一定能取到
        "https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/10/195048/a107cbe710edaf33d46c7ee4231f264c",
    ],
}

# 成交后（售后）专用的 hint
# 绝对不能注入售前的 human_hint —— 它要求"客户问订单/安装就直接转人工"，会把售后废掉

# 强提醒：成交后 agent 名字，用于判断是否走了售后
POST_DEAL_AGENT_NAME = "AfterSales"
# 跟踪反馈 agent 名字（报价后、成交前接管）
FOLLOWUP_AGENT_NAME = "FollowUp"


# ==================== 感谢信发出后客户未回复 → 自动开始品类拓展 ====================
# 本地测试：生成的回复放这里，测试页轮询取走
_pending_auto_start = {}   # { chat_id: [ {message, stage, ts} ] }

# 等待秒数（暂时 5 秒，可按需要调）
POST_DEAL_SILENT_WAIT = _runtime_cfg().post_deal_silent_wait

# 客户最后一次发消息的时间（内存，本地测试页不写库，靠这个判断）
_last_user_activity = {}   # { chat_id: datetime }

# 成交后阶段推进幂等：{ phone: "最后一条客户消息时间" }
# 同一条客户消息被 n8n 重复投递时，只推进一格，避免阶段连跳
_POST_DEAL_ADV = {}


from agent_runtime.auto_start import _post_deal_auto_start  # noqa: F401
from agent_runtime.lifecycle import (  # noqa: F401
    _record_first_contact,
    _infer_bought_from_chat,
)


#加时间
async def impl_call_sales(body: SalesRequest, ports: RuntimePorts):
    try:
        # ===== 先决定用哪个 Agent（售前 / 成交后），再据此拼装 input =====
        # 顺序很重要：如果先拼 input 再选 Agent，售前的 human_hint 会混进售后上下文
        _force = (getattr(body, "force_agent", None) or "").strip().lower()
        if _force == "post_deal":
            starting_agent = ports.agent_port.post_deal()
            print("[测试] 强制使用售后 Agent")
        elif _force == "pre_deal":
            starting_agent = ports.agent_port.manager()
            print("[测试] 强制使用售前 Agent")
        else:
            starting_agent = await ports.agent_port.by_state(
                body.input, recipient=(body.recipient or "").strip())
        is_post_deal = getattr(starting_agent, 'name', '') == POST_DEAL_AGENT_NAME
        is_followup = getattr(starting_agent, 'name', '') == FOLLOWUP_AGENT_NAME
        has_ai = has_ai_response(input_text=body.input)

        pattern = r"human"

        # 加上 re.IGNORECASE 忽略大小写
        result = re.search(pattern, body.ai_response, re.IGNORECASE) #bool

        human_hint = get_prompt("human_hint")

        # 成交后客户：把 n8n 主流程塞进来的售前 hint 行去掉（例如 PDF 分支的
        # "Just call tool 'business_card' and reply 'our technicians will prepare a solution'"）
        base_input = body.input
        if is_post_deal:
            base_input = re.sub(r"(?im)^\s*hint:.*$", "", base_input).strip()

        now = business_now()

        # 格式化为字符串（年-月-日 时:分:秒）
        time_str = now.strftime("%Y-%m-%d %H:%M:%S")

        # ⚠️ phone 必须在最前面取出来（后面视频兜底块里才定义会导致这里 NameError）
        _mp0 = re.search(r"ChatID:\s*([^\s\n]+)", base_input)
        phone = _mp0.group(1).strip() if _mp0 else ""
        _recipient = (body.recipient or "").strip()

        # 共享客户：客户同时联系了第二个业务员时，给该业务员补独立状态，
        # 否则 6003 会读到原主归属（比如 Elian）的 ai_state=0，直接把 AI 停掉。
        if phone and _recipient:
            try:
                await ports.state_port.ensure_recipient_state(phone, _recipient)
            except Exception as _ee:
                print(f"[共享客户] 补状态失败（忽略）: {_ee}")

        # 激活客户AI：客户回消息 → 提醒业务员「客户被激活请前往查看」（未处理前只提醒一次）
        if phone and _recipient:
            try:
                _st = await ports.state_port.get_customer_state(phone, _recipient)
                if str((_st or {}).get("agent_mode") or "") == "activation":
                    from services import activation_ai
                    await activation_ai.notify_activation_reply(phone, _recipient)
            except Exception as _aee:
                print(f"[激活AI] 客户回复提醒失败（忽略）: {_aee}")

        # ===== 暂停闸 + 接管闸（后端硬闸）=====
        # n8n 里的判断在流程开头，中间还有 12 秒 Wait 等步骤；
        # 业务员在这个窗口里关 AI / 接管时，那次执行读到的仍是旧值 → AI 照样回复。
        # 这里在「真正生成之前」再判一次，是最后一层保险。
        # 注意：force_agent 只影响选择哪个 Agent，**不再**能跳过闸门。
        _deny = await _ai_gate_deny_reason(phone, _recipient)
        if _deny:
            ports.metrics_port.record(_deny, phone, _recipient)
            return {"state": "paused", "message": "", "videos": [], "brochures": []}

        # 记录客户最后一次发消息的时间（自动开场判断用）
        if phone:
            _last_user_activity[phone] = datetime.now()

        # ===== 连发合并：客户一次发好几条时，只让最后一条触发回复 =====
        # 先到的请求等 6 秒；期间又有新消息进来就放弃，由最后那条一次性答完。
        if phone and not _force:
            try:
                _ok_slot, _burst = await ports.flow_port.claim_slot(phone)
                if not _ok_slot:
                    print(f"[合并] {phone} 还有更新的消息，这条不回")
                    ports.metrics_port.record("burst_superseded", phone, _recipient)
                    return {"state": "paused", "message": "", "videos": [], "brochures": []}
                if _burst >= 2:
                    try:
                        _lines3 = await ports.state_port.burst_user_chats(phone, int(_burst))
                        if _lines3:
                            _block3 = "\n".join(f"- {t}" for t in _lines3)
                            base_input = (
                                f"{base_input}\n\n客户刚才连续发了 {len(_lines3)} 条消息，"
                                f"请在这一次回复里全部回答完，不要漏掉任何一条，"
                                f"也不要分成多条消息：\n{_block3}")
                            print(f"[合并] {phone} 合并 {len(_lines3)} 条消息一起回答")
                    except Exception as _be:
                        print(f"[合并] 拼合并提示失败（忽略）: {_be}")
            except Exception as _de:
                print(f"[合并] 判定失败（按正常回复）: {_de}")

        # 记下本轮开始时的「最后一条客户消息」，生成完再比对：
        # 客户在生成期间又发了话 → 这条回复过期，丢弃（详见 services/burst_guard.py）
        _burst_mark = ""
        if phone and not _force:
            try:
                _burst_mark = await ports.flow_port.latest_user_text(phone)
            except Exception as _me:
                print(f"[合并] 记录触发消息失败（忽略）: {_me}")

        # 画像照常重判（只做分类，不再注入心法）
        if not is_post_deal and not is_followup and phone:
            try:
                import agent_runtime.tool_helpers_port as _h
                analyze_customer, need_refresh = _h.analyze_customer, _h.need_refresh
                if await need_refresh(phone, dialog_text=base_input):
                    asyncio.create_task(analyze_customer(phone, force=True, dialog_text=base_input))
            except Exception as _ae:
                print(f"[画像] 触发重判失败（忽略）: {_ae}")

        if is_post_deal:
            # 售后：只用 post_deal_hint()，绝不注入 human_hint
            _stage_hint = ""
            _st = -1
            _bought = ""
            try:
                _forced_stage = getattr(body, "force_stage", None)
                _st = int(_forced_stage) if _forced_stage is not None else await ports.post_deal_port.get_stage(phone)
                if _st >= 0:
                    _bought = ""
                    try:
                        _row = await ports.state_port.customer_product_project(phone)
                        if _row:
                            _bought = _detect_bought_product(
                                _st, str(_row.get("project_info") or ""), str(_row.get("product") or ""))
                    except Exception as _be:
                        print(f"[成交后] 判断品类失败（不影响回复）: {_be}")
                    # 库里没记录买的是什么 → 从聊天内容再猜一次
                    # （否则一个 IFP 客户会被当成「未知」，被推 LED + LCD）
                    if not _bought:
                        _bought = await _infer_bought_from_chat(phone)
                        if _bought:
                            print(f"[成交后] {phone} 库里没有品类，从聊天推断为 {_bought}")
                    _stage_hint = _post_deal_stage_hint(_st, _bought)
                    print(f"[成交后] {phone} 阶段={_st} 买的={_bought or chr(26410)+chr(30693)}")
            except Exception as _e:
                print(f"[成交后] 取阶段失败（不影响回复）: {_e}")
            # 阶段指令放最前面，并标明「最高优先级」：
            # 以前 post_deal_hint() 在前、阶段指令在后，模型经常只回一句客套话，
            # 把「收货确认 / 品类拓展 / 转介绍」这一步直接跳过。
            if _stage_hint:
                _hint = (
                    "**PRIORITY 1 — THIS REPLY MUST DO EXACTLY THIS**\n"
                    + _stage_hint
                    + "\n\n**Reference facts (use only if needed)**\n"
                    + post_deal_hint()
                )
            else:
                _hint = post_deal_hint()
            # 阶段目标不放在这里（放这里模型经常当参考，不照着做），
            # 改成下面的「系统指令」注入：CURRENT STAGE + PostDeal_personality + 风格样例
            input_with_time = f"UTC+8:{time_str}\n\n{base_input}\n\nHint:\n{_hint}"
        elif has_ai:
            if result:
                input_with_time = f"UTC+8:{time_str}\n\n{base_input}\n\nHint:\n{human_hint}"
            else:
                input_with_time = f"UTC+8:{time_str}\n\n{base_input}"
        elif not has_ai and result:
            input_with_time = base_input + f'\nHint:{human_hint}'
        else:
            input_with_time = base_input
        _shared_note = ""
        if phone and _recipient:
            try:
                _primary = await ports.state_port.primary_recipient(phone)
                if _primary and _primary != _recipient:
                    _shared_note = get_prompt("shared_customer_hint")
                    print(f"[共享客户] {phone} 主归属={_primary} 当前回复={_recipient}")
            except Exception as _se:
                print(f"[共享客户] 读取主归属失败（忽略）: {_se}")

        if body.recipient and body.recipient.strip():
            input_with_time = (
                f"Current business account: {body.recipient.strip()}\n"
                f"{_shared_note}\n"
                f"{input_with_time}"
            )

        # ===== 跟踪反馈：生成未来计划，当前消息仍由实时回复链路处理 =====
        if is_followup and phone:
            try:
                has_new_customer_message = bool(re.search(
                    r"New message from the customer:\s*\n\s*\S",
                    body.input or "", re.I))
                if has_new_customer_message:
                    import agent_runtime.tool_helpers_port as _h
                    analyze_customer, get_profile, need_refresh = (
                        _h.analyze_customer, _h.get_profile, _h.need_refresh)

                    # Preserve the type that the current plan was generated for
                    # before classifying this new customer message.
                    _old_profile = await get_profile(phone) or {}
                    _old_type = (_old_profile.get("profile_type") or "").strip()
                    if (int(_old_profile.get("manual") or 0) != 1
                            and await need_refresh(phone)):
                        await analyze_customer(phone, force=True)

                    _prof = await get_profile(phone) or {}
                    _ctype = (_prof.get("profile_type") or "").strip()
                    _recipient = (body.recipient or "").strip()
                    _plan_meta = await ports.flow_port.current_plan_type(phone, _recipient)
                    _should_regenerate = not _plan_meta
                    if _plan_meta:
                        _previous_type = (
                            (_plan_meta.get("customer_type") or "").strip()
                            or _old_type
                        )
                        if not _previous_type:
                            # Older plans have no type snapshot. Adopt the known
                            # profile without discarding the customer's schedule.
                            await ports.flow_port.set_current_plan_type_if_missing(
                                phone, _recipient, _ctype)
                        elif _ctype and _ctype != _previous_type:
                            _should_regenerate = True
                            print(
                                f"[跟踪反馈] 客户类型变化 "
                                f"{_previous_type} -> {_ctype}，重新生成计划")
                        else:
                            await ports.flow_port.set_current_plan_type_if_missing(
                                phone, _recipient, _ctype)
                            print(
                                f"[跟踪反馈] 客户类型未变化（{_ctype or '未知'}），"
                                "保留原计划")

                    if _should_regenerate:
                        _plan_res = await _sug(
                            input=body.input, state=1,
                            customer_type=_ctype or None,
                            chat_id=phone, recipient=_recipient,
                            preserve_plan_on_empty=bool(_plan_meta))
                        _steps = _plan_res.get("plan") or []
                        if _steps:
                            print(
                                f"[跟踪反馈] 已排入 {len(_steps)} 个定时步骤，"
                                "当前消息走实时回复")
            except Exception as _pe:
                print(f"[跟踪反馈] 计划生成失败，回退到即时生成: {_pe}")

        # 跟踪反馈：把已定好的跟进计划带进去，让即时回复不偏离计划
        if is_followup:
            try:
                _pm = re.search(r"ChatID:\s*([^\s\n]+)", body.input or "")
                _fphone = _pm.group(1).strip() if _pm else ""
                if _fphone:
                    _plan = await ports.flow_port.pending_plan_hint(
                        _fphone, (body.recipient or "").strip())
                    if _plan:
                        input_with_time = input_with_time + "\n\n" + _plan
                        print("[跟踪反馈] 已注入待发计划")
            except Exception as _pe:
                print(f"[跟踪反馈] 注入计划失败（忽略）: {_pe}")

        # ===== 成交后：把阶段目标写进「系统指令」，而不是塞在用户输入的 Hint 里 =====
        # 原因：模型对 instructions 的服从度远高于 input 里的 Hint，
        # 塞在 Hint 里它只当参考，说话还是模板腔。
        if is_post_deal:
            try:
                # 当前阶段目标放最前面；西哥风格语料已经在 post_deal_agent 的基础指令里。
                _pd_instructions = (
                    (ports.agent_port.post_deal().instructions or "")
                    + (("\n\n**CURRENT STAGE — HIGHEST PRIORITY, FOLLOW EXACTLY**\n"
                        + _stage_hint) if _stage_hint else "")
                )
                starting_agent = ports.agent_port.post_deal().clone(instructions=_pd_instructions)
                print(f"[成交后] 阶段指令+西哥风格已写入系统指令（阶段 {_st}），"
                      f"指令长度 {len(_pd_instructions)}")
            except Exception as _pce:
                print(f"[成交后] 克隆 Agent 失败（用默认口语指令）: {_pce}")

        # ===== 运维总开关：停 AI / 停指定业务员 / 仅允许测试目标 =====
        _rt = _runtime_cfg()
        _allow_ai_chats = {x.strip() for x in _rt.allowed_chats.split(",") if x.strip()}
        _allow_ai_recipients = {x.strip() for x in _rt.allowed_recipients.split(",") if x.strip()}
        if (_allow_ai_chats or _allow_ai_recipients) and (
                (not _allow_ai_chats or phone not in _allow_ai_chats)
                or (not _allow_ai_recipients or _recipient not in _allow_ai_recipients)):
            print(f"[运维] {phone}/{_recipient} 不在 AI 测试白名单，跳过生成")
            ports.metrics_port.record("not_allowlisted", phone, _recipient)
            return {"state": "paused", "message": "", "videos": [], "brochures": []}
        if _rt.global_disabled:
            print(f"[运维] AI_GLOBAL_DISABLED=1，{phone} 跳过生成")
            ports.metrics_port.record("global_disabled", phone, _recipient)
            return {"state": "paused", "message": "", "videos": [], "brochures": []}
        _disabled_recipients = {x.strip() for x in _rt.disabled_recipients.split(",") if x.strip()}
        if _recipient and _recipient in _disabled_recipients:
            print(f"[运维] {_recipient} 在 AI_DISABLED_RECIPIENTS 中，{phone} 跳过生成")
            ports.metrics_port.record("recipient_disabled", phone, _recipient)
            return {"state": "paused", "message": "", "videos": [], "brochures": []}

        # ===== AI 幂等闸：同一个入站 trigger 最多产生一次有效 AI run =====
        _ai_run_key, _ai_run_token = "", 0
        if phone:
            try:
                _ai_run_key, _ai_run_token = await ports.reliability_port.begin_run(
                    phone, _recipient, trigger_hint=(input_with_time or "")[:500])
                if _ai_run_key is None:
                    print(f"[AI幂等] {phone}/{_recipient} 同一 trigger 已处理/处理中，跳过重复生成")
                    ports.metrics_port.record("duplicate_trigger", phone, _recipient)
                    return {"state": "paused", "message": "", "videos": [], "brochures": []}
            except Exception as _re:
                print(f"[AI幂等] 闸门异常（放行）: {_re}")

        try:
            # >>> TEMP-VISION 临时识图 开始 >>>（删除时：把整个 if/else 换成下面那一行纯文本调用）
            if body.image_url:
                print(f"[识图] 本轮带图片，长度={len(body.image_url)}")
                _inputs = [{
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": input_with_time},
                        {"type": "input_image", "image_url": body.image_url},
                    ],
                }]
                result = await ports.model_port.run(starting_agent=starting_agent, input=_inputs,
                                          max_turns=AGENT_MAX_TURNS)
            else:
                result = await ports.model_port.run(starting_agent=starting_agent, input=input_with_time,
                                          max_turns=AGENT_MAX_TURNS)
            # <<< TEMP-VISION 临时识图 结束 <<<
        except Exception:
            try:
                await ports.reliability_port.finish_run(_ai_run_key, False, "runner_exception",
                                 token=_ai_run_token)
            except Exception:
                pass
            raise
        else:
            try:
                await ports.reliability_port.finish_run(_ai_run_key, True, token=_ai_run_token)
            except Exception as _fe:
                print(f"[AI幂等] 完成标记失败（忽略）: {_fe}")

        # ===== Skill 质量检查：语言 / 长度 / 照抄（最多重写一次）=====
        if not is_post_deal and phone:
            try:
                _qc = _skill_quality_check(result.final_output or "", input_with_time, "")
                if not _qc["ok"]:
                    print(f"[skill-qc] issues: {_qc['issues']}")
                    _retry_input = (
                        f"{input_with_time}\n\n"
                        f"### STRICT CORRECTION (your previous draft failed these checks)\n"
                        f"{_qc['retry_hint']}\n"
                        f"Now write the final reply, following every rule above."
                    )
                    _r2 = await ports.model_port.run(starting_agent=starting_agent, input=_retry_input,
                                           max_turns=AGENT_MAX_TURNS)
                    if _r2 and (_r2.final_output or "").strip():
                        result = _r2
                        _qc2 = _skill_quality_check(result.final_output or "", input_with_time, "")
                        print(f"[skill-qc] after retry: {'OK' if _qc2['ok'] else _qc2['issues']}")
            except Exception as _qe:
                print(f"[skill-qc] 检查失败（忽略）: {_qe}")

        # ===== 案例视频硬兜底 =====
        # 只要这一轮 AI「推荐了产品」或「转人工处理需求」，就必须有案例视频。
        # 如果 AI 没调 send_case_video，这里由系统补发一次。
        videos = []
        try:
            import agent_runtime.tool_helpers_port as _h
            pop_local_videos, send_case_video_direct = _h.pop_local_videos, _h.send_case_video_direct
            case_video_already_sent, pop_match_type = _h.case_video_already_sent, _h.pop_match_type

            m_vid = re.search(r"ChatID:\s*([^\s\n]+)", input_with_time)
            phone = m_vid.group(1).strip() if m_vid else ""
            reply_text = result.final_output or ""
            # 统一空白，避免换行导致关键词匹配失败
            reply_flat = re.sub(r"\s+", " ", reply_text).strip()

            # 最可靠的类型来源：这一轮 AI 查了哪个工具（get_LEDs → LED，get_LCDs → LCD）
            match_type = pop_match_type(phone) if phone else None

            if phone and not is_post_deal:
                # 只在「真的推荐了产品」或「匹配不到、转人工」时才兜底发视频。
                # 判据必须是推荐产品才会说的话，不能用 “is the right choice” 这类
                # 普通营销句 —— 例如 “Fixed installation is the right choice for a
                # permanent outdoor facade” 只是回答问题，不是推荐产品。
                is_recommend = bool(re.search(
                    r"(exact solution|"
                    r"detailed solution|"
                    r"detailed proposal|"
                    r"send you the solution|"
                    r"prepare (the|a) (solution|proposal|quotation)|"
                    r"customi[sz]e this for you|"
                    r"can customi[sz]e|"
                    r"tailored (solution|proposal|design)|"
                    r"(series|model)\s+(suits|fits)|"
                    r"suits your project|"
                    r"fits your project)",
                    reply_flat, re.IGNORECASE))
                is_handoff = bool(re.search(
                    r"(follow up with you|"
                    r"have the right person|"
                    r"right person will|"
                    r"right person follow|"
                    r"get back to you|"
                    r"will have our team|"
                    r"check with (the|our) team|"
                    r"pass (this|it) to|"
                    r"hand (this|it) over)",
                    reply_flat, re.IGNORECASE))

                if is_recommend or is_handoff:
                    screen_type = None
                    if match_type in ("LED", "LCD"):
                        # 优先用工具查询的类型，最准确
                        screen_type = match_type
                    elif re.search(r"\b(TW11|TW21|TW31)\b", reply_text, re.IGNORECASE):
                        screen_type = "LED"
                    elif re.search(r"(LCD|video wall|digital signage|IFP|professional display|"
                                   r"monitoring display|interactive flat panel)",
                                   reply_text, re.IGNORECASE):
                        screen_type = "LCD"
                    else:
                        screen_type = "LED"

                    if not case_video_already_sent(phone, screen_type):
                        state = await send_case_video_direct(phone, screen_type)
                        print(f"[案例视频] 硬兜底: phone={phone} type={screen_type} result={state}")

                # ===== 收尾 = 通知业务员跟进（⚠️ 不停 AI）=====
                # 只有业务员在 CRM 里手动点「暂停AI」，AI 才会停。
                closing_hit = re.search(
                    r"(product solution and the price|"
                    r"give me a moment, I will send|"
                    r"exact solution and the price|"
                    r"solution and price to you shortly)",
                    reply_flat, re.IGNORECASE)
                if closing_hit:
                    try:
                        import agent_runtime.tool_helpers_port as _h
                        notify_human = _h.notify_human
                        # 把客户这一条消息作为「客户的问题」带进提醒
                        # 注意：input 里可能出现多次 "New message from the customer:"，
                        # 只取最后一次，并截到 "Hint:" 之前。
                        _cq = ""
                        _all = re.findall(
                            r"New message from the customer:\s*\n(.*?)(?:\n\s*Hint:|\Z)",
                            input_with_time, re.S,
                        )
                        if _all:
                            _cq = _all[-1].strip()[:500]
                        await notify_human(
                            phone=phone,
                            recipient=(body.recipient or "").strip(),
                            reason="closing_solution_pending",
                            question=_cq,
                        )
                    except Exception as e:
                        print(f"[通知人工] 失败（不影响 AI）: {e}")

            videos = pop_local_videos(re.search(r"ChatID:\s*([^\s\n]+)", input_with_time).group(1).strip()) \
                if re.search(r"ChatID:\s*([^\s\n]+)", input_with_time) else []
        except Exception as e:
            print(f"[案例视频] 硬兜底异常（不影响回复）: {e}")

        # ===== 成交后：每轮自动推进阶段（1 品类拓展 -> 2 转介绍 -> 9 结束）=====
        if is_post_deal:
            try:
                _forced_stage = getattr(body, "force_stage", None)
                _cur = int(_forced_stage) if _forced_stage is not None else await ports.post_deal_port.get_stage(phone)

                # 阶段推进规则：
                #   0 收货确认 → 1 品类拓展 → 2 转介绍铺垫 → 3 转介绍正式 → 9 结束
                #   IFP 没有品类拓展：0 → 2 → 3 → 9
                # 0/1/2 只要生成了像样回复就推进；阶段 3 必须真的问出转介绍（有问号 + 关键词）才收尾，
                # 避免模型只答不问也把转介绍阶段跳过去。
                _reply_low = (result.final_output or "").lower()
                _asked = len(_reply_low.strip()) >= 8
                if _cur == 3 and _asked:
                    _asked = ("?" in _reply_low) and any(k in _reply_low for k in (
                        "friend", "anyone", "anybody", "someone", "refer", "introduc",
                        "contact", "number", "know someone"))

                # n8n 有时会把同一条客户消息并发调用两次（webhook 重推），
                # 那样一轮就能把阶段连推两格，流程看起来像「跳步」。
                # 这里按「这条客户消息是否已经推进过」做幂等：同一条消息只推进一次。
                if _asked:
                    try:
                        _last_user_t = await ports.state_port.last_user_message_time(phone)
                        _k = phone
                        if _last_user_t and _POST_DEAL_ADV.get(_k) == str(_last_user_t):
                            print(f"[成交后] {phone} 同一条客户消息已推进过，跳过重复推进")
                            _asked = False
                        else:
                            _POST_DEAL_ADV[_k] = str(_last_user_t)
                    except Exception as _adve:
                        print(f"[成交后] 幂等检查失败（照常推进）: {_adve}")

                # 转介绍正式开口（阶段 3）→ 保证见证视频发出去（AI 没调就系统补发）
                # 阶段 2 只是暖场，不发视频，避免一上来就给客户转介绍素材。
                if _cur == 3 and _asked:
                    try:
                        import agent_runtime.tool_helpers_port as _h
                        send_testimonial_video, pop_local_testimonial = (
                            _h.send_testimonial_video, _h.pop_local_testimonial)
                        # 工具内部按「客户 + 业务员」查重，重复调用不会重复发，
                        # 所以这里直接调，不再自己判断内存里的 key（key 格式变过）
                        print(f"[见证视频] 阶段3 兜底检查 -> {phone}")
                        await send_testimonial_video(ChatID=phone)
                        _extra = pop_local_testimonial(phone)
                        if _extra:
                            videos = list(videos or []) + _extra
                            print(f"[见证视频] 已进测试页: {[v['type'] for v in _extra]}")
                    except Exception as _te:
                        print(f"[见证视频] 兜底失败（不影响回复）: {_te}")

                if _cur in (0, 1, 2, 3):
                    if _asked:
                        # 0（收货确认）→ 1（品类拓展）→ 2（转介绍铺垫）→ 3（正式开口）→ 9（结束）
                        # IFP 没有品类拓展：0 → 1（铺垫）→ 3（正式）→ 9
                        if _bought == "ifp":
                            # IFP 没有品类拓展：0 收货确认 → 2 转介绍铺垫 → 3 正式开口 → 9
                            _next = {0: 2, 1: 2, 2: 3, 3: 9}.get(_cur, 9)
                        else:
                            _next = {0: 1, 1: 2, 2: 3, 3: 9}.get(_cur, 9)
                        await ports.post_deal_port.set_stage(phone, _next)
                        print(f"[成交后] 阶段推进 {_cur} -> {_next}（本轮已问）")
                    else:
                        # 模型这一轮没问 → 阶段不变，下一轮继续（不替模型补话术）
                        print(f"[成交后] 本轮没问到阶段 {_cur} 的问题，阶段保持不变")
            except Exception as _e:
                print(f"[成交后] 推进阶段失败（不影响回复）: {_e}")

        # 建联改为「AI 发出开场白」时记录（n8n 调用 /follower/first_contact），这里不再记

        # 成交后：返回推进后的阶段，测试页可以显示
        _stage_out = None
        if is_post_deal:
            try:
                _stage_out = await ports.post_deal_port.get_stage(phone)
            except Exception:
                _stage_out = None

        # 本地测试：把这一轮发出的彩页也返回给测试页
        _brochures = []
        if phone:
            try:
                import agent_runtime.tool_helpers_port as _h
                pop_local_brochures = _h.pop_local_brochures
                _brochures = pop_local_brochures(phone)
            except Exception:
                _brochures = []

        # 本地测试：把这一轮发出的见证视频也带上
        if phone:
            try:
                import agent_runtime.tool_helpers_port as _h
                pop_local_testimonial = _h.pop_local_testimonial
                _testi = pop_local_testimonial(phone)
                if _testi:
                    videos = list(videos or []) + _testi
            except Exception as _te:
                print(f"[见证视频] 取本地发件箱失败: {_te}")

        # 跟踪反馈开着的话：这一轮回完，让模型定"下次什么时候再跟"
        if phone and is_followup:
            try:
                asyncio.create_task(
                    ports.flow_port.decide_and_save(phone, recipient=(body.recipient or "").strip())
                )
            except Exception as _pe:
                print(f"[跟进计划] 排期失败（忽略）: {_pe}")

        # 防复读：模型把历史里的视频说明原样重复
        _final = sanitize_reply(strip_analysis(result.final_output))
        # 业务员身份纠错：同一个客户可能给两个业务员发过消息，历史里混着
        # "I am Ethan"，模型会跟着模仿 → 从 elian 的号发出「I am Ethan」。
        # 这里按本条消息实际由谁发出（recipient）把名字纠正回来。
        try:
            from llm_system.reply_guard import enforce_sale_identity
            _final = enforce_sale_identity(_final, (body.recipient or "").strip())
        except Exception as _ie:
            print(f"[身份纠错] 跳过（忽略）: {_ie}")
        try:
            from llm_system.reply_guard import is_echo_of
            if _final and is_echo_of(_final, ports.flow_port.ifp_video_text()):
                print(f"[agents/sales] {phone} 回复是视频说明的复读 → 不发送")
                ports.metrics_port.record("video_echo", phone, _recipient)
                return {"state": "paused", "message": "", "videos": []}
        except Exception as _ee:
            print(f"[agents/sales] 复读检查失败（忽略）: {_ee}")

        # 跨接口去重：如果另一条链路（/ifp/sales）刚发过一样的话，这里不再发
        try:
            if await ports.flow_port.is_duplicate(phone, _final):
                print(f"[agents/sales] {phone} 12 秒内已发过相同内容 → 跳过重复")
                ports.metrics_port.record("cross_path_duplicate", phone, _recipient)
                return {"state": "paused", "message": "", "videos": []}
        except Exception as _de:
            print(f"[agents/sales] 去重检查失败（忽略）: {_de}")

        # ===== 生成后、返回前的最后一次复查 =====
        # 模型调用可能耗时数十秒；这期间业务员可能关 AI 或接管。
        # 此时旧任务不能再交付出去（实施计划 §5.6、§7 第七组）。
        if phone and not _force:
            _deny2 = await _ai_gate_deny_reason(phone, _recipient)
            if _deny2:
                ports.metrics_port.record(_deny2, phone, _recipient, extra="post_generation")
                return {"state": "paused", "message": "", "videos": [], "brochures": []}

        # 生成期间客户又发了消息 → 这条回复已过期，交给最新那一轮回答
        if phone and not _force and _burst_mark:
            try:
                if await ports.flow_port.superseded(phone, _burst_mark):
                    print(f"[合并] {phone} 生成期间客户又发了消息，丢弃这条旧回复")
                    ports.metrics_port.record("superseded_by_newer", phone, _recipient)
                    return {"state": "paused", "message": "", "videos": [], "brochures": []}
            except Exception as _se:
                print(f"[合并] 过期判断失败（照常发送）: {_se}")

        return {
            "state": "sucess",
            # 只发「成品话术」：先剥掉分析过程（客户类型/依据/STEP/标题…），再抹 🤝 等
            "message": _final,
            "videos": videos,
            "brochures": _brochures,
            "post_deal_stage": _stage_out,
        }
    except Exception as e:
        # ⚠️ 绝不能把异常原文当话术发给客户（例如 "Max turns (10) exceeded"）
        print(f"[agents/sales] 生成失败: {type(e).__name__}: {e}")
        return {
            "state": "failed",
            "message": "Please give me a moment, I will check this and come back to you shortly.",
            "error": f"{type(e).__name__}: {e}"[:300],
        }


THANKS = get_prompt("thanks_template")


class MaliceRequest(BaseModel):
    input: str
    state: int
    customer_type: Optional[str] = None
    advice: Optional[str] = None
    generated_text: Optional[str] = None
    sale_name: Optional[str] = None
    ChatID: Optional[str] = None      # 客户号码，用来把话术计划时间写成真正的排期
    recipient: Optional[str] = None


async def impl_suggestions_post(body: MaliceRequest, ports: RuntimePorts):
    """根据客户背景信息和状态，ai生成不同类型的建议话术（POST版本，支持大量聊天内容）"""
    return await _suggestions_impl(
        ports=ports,
        input=body.input,
        state=body.state,
        customer_type=body.customer_type,
        advice=body.advice,
        generated_text=body.generated_text,
        chat_id=body.ChatID,
        recipient=body.recipient,
    )


async def _suggestions_impl(
    input: str,
    ports: RuntimePorts,
    state: Optional[int] = None,
    customer_type: Optional[str] = None,
    advice: Optional[str] = None,
    generated_text: Optional[str] = None,
    chat_id: Optional[str] = None,
    recipient: Optional[str] = None,
    preserve_plan_on_empty: bool = False,
):
    """根据客户背景信息和状态，ai生成不同类型的建议话术"""
    try:
        if customer_type == '是否有同行给客户报价':
            if chat_id and recipient:
                await ports.flow_port.supersede_plan(chat_id.strip(), recipient.strip())
                await ports.flow_port.clear_next(
                    chat_id.strip(), "AI 重新分析后切换为固定话术",
                    recipient=recipient.strip())
            query = get_prompt("quote_hint")
            return {"state": "sucess", "message": query}
        elif customer_type == '感谢信':
            if chat_id and recipient:
                await ports.flow_port.supersede_plan(chat_id.strip(), recipient.strip())
                await ports.flow_port.clear_next(
                    chat_id.strip(), "AI 重新分析后切换为感谢信",
                    recipient=recipient.strip())
            return {"state": "sucess", "message": THANKS}

        now = business_now()

        # 格式化为字符串（年-月-日 时:分:秒）
        time_str = now.strftime("%Y-%m-%d %H:%M:%S")
        real_chat = f'''
chat_history:
{input}
current_time: {time_str}

'''


        import time as _time
        _t0 = _time.time()
        if not advice:

            input_state = real_chat + '\n' + f'业务员建议你参考话术:"{customer_type}"'
            result = await ports.model_port.run(starting_agent=ports.agent_port.malice(), input=input_state,
                                  max_turns=AGENT_MAX_TURNS)
            print(f"[话术] 生成耗时 {_time.time() - _t0:.1f}s")
        else:
            # 有人工反馈建议时，写入md文件
            #await write_feedback_to_md(generated_text, advice, state)
            input_state = f'这是上次生成的模板内容{generated_text}\n业务员反馈的建议：{advice}\n二次生成就不用调用工具参考话术了，根据反馈改进就好'
            result = await ports.model_port.run(starting_agent=ports.agent_port.malice(), input=input_state,
                                  max_turns=AGENT_MAX_TURNS)
        # ===== 解析话术里的计划块 → 存库 → 到点原样发送 =====
        _msg = result.final_output or ""
        _steps = []
        _when = None

        # ① PLAN 块：1|2026-11-03 10:15|要原样发给客户的话
        _pm = re.search(r"===PLAN===(.*?)===END===", _msg, re.S)
        if _pm:
            from datetime import datetime as _dt
            for line in _pm.group(1).strip().splitlines():
                # 4 段：序号|时间|英文原话|中文翻译
                parts = [x.strip() for x in line.split("|", 3)]
                if len(parts) < 3:
                    continue
                try:
                    _t = _dt.strptime(parts[1][:16], "%Y-%m-%d %H:%M")
                except Exception:
                    continue
                if len(parts[2]) < 4:
                    continue
                _steps.append({"no": int(parts[0]) if parts[0].isdigit() else len(_steps) + 1,
                               "at": _t, "text": parts[2],
                               "text_zh": parts[3] if len(parts) > 3 else ""})
            _msg = re.sub(r"\s*===PLAN===.*?===END===\s*", "", _msg, flags=re.S).rstrip()
            print(f"[话术] 解析到 {len(_steps)} 步计划")

        # ② 兼容旧格式 NEXT_FOLLOWUP: ...
        if not _steps:
            _nm = re.search(r"NEXT_FOLLOWUP\s*[:：]\s*(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2})", _msg)
            if _nm:
                from datetime import datetime as _dt
                try:
                    _when = _dt.strptime(f"{_nm.group(1)} {_nm.group(2)}", "%Y-%m-%d %H:%M")
                except Exception:
                    pass

        # 旧格式的时间标记行一律删掉（新格式走 PLAN 块）
        _msg = re.sub(r"\n?\s*NEXT_FOLLOWUP\s*[:：][^\n]*", "", _msg).rstrip()

        # ===== 正文保留模型最原始的输出 =====
        # 客户分析 + 总体话术内容（STEP 结构、中英对照）原样放进「AI 生成话术」框；
        # 机器格式的 PLAN 块上面已经删掉，下方计划表照旧按 followup_plan_steps 渲染，
        # 这里不再截断、也不再往正文里追加计划表内容。
        _msg = re.sub(r"\n{3,}", "\n\n", _msg).strip()

        # ③ 真正落库：步骤 + 下次跟进时间（两者取同一个值，保证面板和计划一致）
        _phone = (chat_id or "").strip()
        if not _phone:
            _m2 = re.search(r"ChatID:\s*([^\s\n]+)", input or "")
            if _m2:
                _phone = _m2.group(1).strip()
        if _phone and recipient:
            try:
                if _steps:
                    # 让「右边计划卡片」= 「左边话术框里的 STEP 内容」
                    try:
                        _steps = _sync_steps_with_script(_steps, _msg)
                    except Exception as _ye:
                        print(f"[话术] 计划与正文同步失败（按原计划存）: {_ye}")
                    now = business_now()
                    expired = [step["at"] for step in _steps
                               if step["at"] <= now]
                    if expired:
                        shift = now + timedelta(minutes=30) - min(expired)
                        _steps = [
                            dict(step, at=step["at"] + shift)
                            for step in _steps
                        ]
                    # 已经发出去的步骤不删、不重排：新计划接在它们后面继续
                    try:
                        _steps = await align_after_sent(_phone, recipient, _steps)
                    except Exception as _ae:
                        print(f"[话术] 接续已发送步骤失败（按原计划存）: {_ae}")
                    # 兜底分段：模型忘了标 ||| 的长文本，这里在句号处切一刀
                    try:
                        _steps = [dict(s, text=_auto_split_long_text(s.get("text") or ""))
                                  for s in _steps]
                    except Exception as _ase:
                        print(f"[话术] 自动分段失败（忽略）: {_ase}")
                    await ports.flow_port.save_steps(
                        _phone, _steps, recipient=recipient,
                        customer_type=customer_type or "")
                    _when = _steps[0]["at"]
                else:
                    if not preserve_plan_on_empty:
                        await ports.flow_port.supersede_plan(_phone, recipient)
                        if not _when:
                            await ports.flow_port.clear_next(
                                _phone, "AI 重新分析后没有后续计划",
                                recipient=recipient)
                    else:
                        _when = None
                if _when:
                    await ports.flow_port.set_next(
                        _phone, _when, "按话术计划第一步", recipient=recipient)
                    print(f"[话术] 下次跟进已设为 {_when}（{_phone}/{recipient}）")
            except Exception as _se:
                print(f"[话术] 写入计划失败（忽略）: {_se}")

        # 把结构化计划一并返回：前端「AI 生成话术」框直接渲染这张表，
        # 保证「框里写的时间和内容」== 「到点真正发出去的时间和内容」
        _plan_out = []
        for _st in _steps:
            _plan_out.append({
                "no": _st["no"],
                "at": _st["at"].strftime("%Y-%m-%d %H:%M"),
                "text": _st["text"],
                "text_zh": _st.get("text_zh") or "",
                "status": "pending",
            })

        # ===== 兜底：客户问价格/报价，但模型没调 hand_off → 系统补一条 AI 提醒 =====
        if phone:
            try:
                import agent_runtime.tool_helpers_port as _h
                ensure_price_alert = _h.ensure_price_alert
                if await ensure_price_alert(phone, body.recipient or ""):
                    print(f"[成交前] {phone} 价格提醒已补发（模型漏了 hand_off）")
            except Exception as _pe:
                print(f"[成交前] 价格提醒兜底失败（忽略）: {_pe}")

        return {"state": "sucess", "message": _msg,
                "plan": _plan_out,
                "next_followup_at": str(_when) if _when else ""}

    except Exception as e:
        return {"state": "failed", "message": str(e)}
