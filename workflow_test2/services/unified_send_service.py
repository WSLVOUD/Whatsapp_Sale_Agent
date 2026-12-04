"""
统一发送出口（全系统唯一真正调 UltraMsg 发文本的地方）

后端内部直接调用 send_via_unified()，不走 HTTP：
  · 定时器（计划到点）
  · 切换即发（kickoff）
  · n8n 通过 /agents/send 接口

这样「谁发了什么」只有一个实现，不会出现两条路径各发一次。
"""
import asyncio
from typing import Optional

from dbmysql.repositories.connection_helpers import get_db_connection
import aiomysql
from config.settings import load_settings

# 一条计划话术里用 ||| 分段（AI 生成时按语义标好断点）
# 发送时按段依次发出，中间停顿 SPLIT_GAP_SEC 秒，像真人在连着打字。
SPLIT_MARK = "|||"
SPLIT_GAP_SEC = load_settings().message.split_gap_sec
SPLIT_MAX_PARTS = 3

# 系统任务来源：不套用 AI Gate，但仍有 Outbox / 幂等约束
SYSTEM_SOURCES = {
    "greeting_text", "greeting_video", "case_video", "thanks_letter",
    "system", "notification", "internal",
}
HUMAN_SOURCES = {"crm_manual", "manual_send", "human", "media_file",
                 "media_file_url", "media_file_b64"}

# 同一客户 + 同一段文本，在这个窗口内只发一次（防 n8n 并行分支重复推送）
DUP_TEXT_WINDOW_SEC = 120


async def _recent_identical_outbound(phone: str, text: str, window_sec: int) -> bool:
    """最近 window_sec 秒内是否已经给这个客户发过一模一样的文本。"""
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT 1 AS hit FROM chat_history_archive "
                    "WHERE phone_number=%s AND role<>'user' AND chat=%s "
                    "AND message_time >= NOW() - INTERVAL %s SECOND LIMIT 1",
                    (phone, text, int(window_sec)))
                return bool(await cur.fetchone())
    except Exception as e:
        # 查不到就放行：宁可多一条，也不能因为一次查询失败把消息卡住
        print(f"[统一发送] 重复检查失败（放行）: {type(e).__name__}: {e}")
        return False


def _sender_type_for(source: str) -> str:
    s = (source or "").strip().lower()
    if s in HUMAN_SOURCES:
        return "human"
    if s in SYSTEM_SOURCES:
        return "system"
    return "ai"


def split_outgoing(text: str):
    """把带 ||| 的话术拆成多条；没有标记就原样返回一条"""
    raw = text or ""
    if SPLIT_MARK not in raw:
        return [raw]
    parts = [p.strip() for p in raw.split(SPLIT_MARK) if p.strip()]
    if not parts:
        return [raw]
    if len(parts) > SPLIT_MAX_PARTS:
        # 超过上限：把多余的并回最后一条，避免刷屏
        parts = parts[:SPLIT_MAX_PARTS - 1] + [" ".join(parts[SPLIT_MAX_PARTS - 1:])]
    return parts


async def _resolve_lid_phone(cur, chat_id: str) -> str:
    """
    UltraMsg 对部分客户返回的 ChatID 是 @lid（隐私 ID），不是真实手机号。
    直接用 @lid 查 customers 会查不到，导致「平台显示已发、客户没收到」。
    这里用历史消息里的 msgid（含 @lid）反查真实 @c.us 号码。
    """
    raw = (chat_id or "").strip()
    if not raw.lower().endswith("@lid"):
        return raw
    lid = raw.split("@", 1)[0]
    try:
        await cur.execute(
            "SELECT phone_number FROM chat_history_archive "
            "WHERE msgid LIKE %s AND phone_number LIKE '%%@c.us' "
            "ORDER BY message_time DESC LIMIT 1",
            (f"%{lid}@lid%",))
        row = await cur.fetchone()
        real = (row or {}).get("phone_number") or ""
        if real:
            print(f"[统一发送] LID 解析 {raw} -> {real}")
            return real
    except Exception as e:
        print(f"[统一发送] LID 解析失败（忽略）: {e}")
    # Phase 34 兜底：UltraMsg 确认 @lid 的数字部分可直接作为 @c.us 会话发送
    digits = "".join(ch for ch in lid if ch.isdigit())
    if digits:
        cand = digits + "@c.us"
        print(f"[统一发送] LID 兜底解析 {raw} -> {cand}")
        return cand
    return raw


async def send_via_unified(
    phone: str, text: str, source: str = "backend",
    recipient: Optional[str] = None,
    action_id: Optional[str] = None,
):
    """返回 (ok, info)

    action_id: 调用方持久化的业务动作 ID（例如跟进计划步骤 ID）。
               不传则按 source/phone/正文派生；重复抑制默认关闭，
               所以相同正文的二次发送不会被误吞。
    """
    from llm_system.reply_guard import sanitize_reply, enforce_sale_identity

    original_text = (text or "").strip()
    text = sanitize_reply(text or "", fallback="")
    if not phone or not text:
        return False, "empty_after_sanitization"

    try:
        async with get_db_connection() as c:
            async with c.cursor(aiomysql.DictCursor) as cur:
                _raw_phone = (phone or "").strip()
                phone = await _resolve_lid_phone(cur, _raw_phone)
                if recipient:
                    _found = None
                    for _lookup_phone in (_raw_phone, phone):
                        if not _lookup_phone:
                            continue
                        await cur.execute(
                            "SELECT c.recipient FROM customers c "
                            "WHERE c.phone_number=%s AND "
                            "(BINARY c.recipient=BINARY %s OR EXISTS ("
                            "SELECT 1 FROM customer_contacts cc "
                            "WHERE BINARY cc.phone_number=BINARY c.phone_number "
                            "AND BINARY cc.recipient=BINARY %s)) LIMIT 1",
                            (_lookup_phone, recipient, recipient))
                        _found = await cur.fetchone()
                        if _found:
                            break
                    if not _found:
                        print(f"[统一发送] {phone}/{recipient} 未关联，拒绝发送")
                        return False, "recipient_not_associated"
                else:
                    from dbmysql.state_helpers import resolve_recipient
                    recipient = await resolve_recipient(_raw_phone) or await resolve_recipient(phone)
        if not recipient:
            print(f"[统一发送] {phone} 找不到归属业务员，跳过")
            return False, "no_recipient"

        # 跟踪反馈 AI 的即时回复：n8n 默认 source=n8n，按当前 agent_mode 归因
        if source == "n8n":
            try:
                from dbmysql.repositories import customer_repository as _cust_repo
                if await _cust_repo.get_agent_mode(phone, recipient) in (
                        "followup", "activation"):
                    source = "followup_ai"
            except Exception as _me:
                print(f"[统一发送] 判定 followup 失败（按原来源）: {_me}")

        # Phase 5 · Task 5.17：inline 发送前统一权限复核。
        # AI 消息必须在真正调用 Provider 前再判一次（入队/生成后可能已被接管）。
        # 人工/系统来源不受 AI Gate 约束。
        from services.send_permission_service import SendPermissionService
        from services.message_send_service import MessageSendRequest
        _sender_type = _sender_type_for(source)
        _perm = await SendPermissionService().check(MessageSendRequest(
            phone=phone, recipient=recipient, sender_type=_sender_type,
            source=source))
        if not _perm.allow:
            print(f"[统一发送] {phone}/{recipient} 权限拒绝（{_perm.reason}），阻止发送")
            return False, f"permission:{_perm.reason}"

        # 运维总开关：停全部发送 / 停指定业务员发送
        from config.settings import load_settings
        _msg = load_settings().message
        _outbox_only = _msg.outbox_send_only
        _allow_chats = {x.strip() for x in _msg.outbox_send_only_chats.split(",") if x.strip()}
        _allow_recipients = {x.strip() for x in _msg.outbox_send_only_recipients.split(",") if x.strip()}
        _is_outbox_target = (
            _outbox_only
            and (not _allow_chats or phone in _allow_chats)
            and (not _allow_recipients or recipient in _allow_recipients)
        )
        if _msg.outbound_send_disabled and not _is_outbox_target:
            print(f"[统一发送] OUTBOUND_SEND_DISABLED=1，{phone} 拒绝发送")
            return False, "outbound_disabled"
        _disabled = {x.strip() for x in _msg.outbound_disabled_recipients.split(",") if x.strip()}
        if recipient in _disabled and not _is_outbox_target:
            print(f"[统一发送] {recipient} 在 OUTBOUND_DISABLED_RECIPIENTS 中，{phone} 拒绝发送")
            return False, "recipient_disabled"

        # Phase 25 · CP8：显式 DRY_RUN 时短路真实 Provider；默认 LIVE 不变。
        from services.send_mode import is_dry_run
        if is_dry_run():
            print(f"[统一发送][DRY_RUN] {phone}/{recipient} source={source} "
                  f"text_len={len(text)} 未调用 Provider")
            from services.send_audit import record as _audit
            _audit(phone=phone, recipient=recipient, source=source,
                   mode="DRY_RUN", ok=True, info="dry_run", text_len=len(text))
            return True, "dry_run"

        # 身份纠错：确保文案里的自我介绍和实际发送的业务员一致
        # （同一个客户给两个业务员发过消息时，历史里会混着别人的名字）
        try:
            text = enforce_sale_identity(text, recipient)
        except Exception as _ie:
            print(f"[统一发送] 身份纠错跳过（忽略）: {_ie}")

        # 同一客户短时间内被重复推同一段文本 → 只发一次。
        # n8n 一条客户消息会并行跑多条分支，案例视频那条最典型：
        # /agents/video 有幂等键不会重复发视频，但 "Here are the videos…" 这句说明
        # 没有键，2026-11-29 01:26 同一个客户 20 秒内收到了 3 条一模一样的说明。
        # 人工发送不在此列（业务员可能真想重复说一句）。
        if _sender_type != "human":
            if await _recent_identical_outbound(phone, text, DUP_TEXT_WINDOW_SEC):
                print(f"[统一发送] {phone} 同样内容 {DUP_TEXT_WINDOW_SEC}s 内已发过，"
                      f"抑制重复: {text[:40]!r}")
                return True, "duplicate_suppressed"

        from wa_send import WHATSAPP_ACCOUNTS
        from services.message_port import send_text_detailed as _port_send_detailed
        from dbmysql.repositories import outbox_repository as _outbox_repo
        from services import outbox_service as outbox_send
        _acc = WHATSAPP_ACCOUNTS.get(recipient) or {}
        _instance = _acc.get("instance_id", "") if isinstance(_acc, dict) else ""
        _base_action = action_id or outbox_send.action_id(
            "unified_text", source, phone, recipient, text)
        # 先拆分，再按实际条数为跟踪反馈 AI 预留额度（一次 2 段 = 占 2 条）
        _parts = split_outgoing(text)
        _task_id = action_id or _base_action
        if source == "followup_ai":
            from services import followup_quota_service as _fq
            _q_ok, _q_why = await _fq.reserve(
                phone, recipient, _task_id, len(_parts), source)
            if not _q_ok:
                print(f"[统一发送] {phone} 跟踪反馈额度不足（{_q_why}），阻止发送")
                return False, _q_why

        # Phase 4 灰度开关：只对白名单测试目标入 Outbox，由 outbox_worker 发送。
        # 默认关闭，避免和现有直发路径重复。
        if _outbox_only:
            if not _is_outbox_target:
                print(f"[统一发送] {phone} 不在 Outbox 测试白名单，拒绝发送")
                return False, "outbox_target_not_allowed"
            for _i, _part in enumerate(_parts):
                await _outbox_repo.enqueue(
                    instance=_instance, recipient=recipient, chat_id=phone,
                    message_type="text",
                    payload={"text": _part, "source": source,
                             "task_id": _task_id,
                             "part": _i + 1, "total": len(_parts)})
            print(f"[统一发送] {phone} source={source} 已入 Outbox（未直发）")
            return True, "queued"

        # 按 ||| 分段：一段一条消息，中间停 5 秒（模拟真人连着发）
        parts = _parts
        results = []
        from services.send_pacing import wait_before_send
        for i, part in enumerate(parts):
            if i > 0:
                await asyncio.sleep(SPLIT_GAP_SEC)
            # 业务规则：AI 单条超过 20 个单词 → 先停 20 秒再发
            await wait_before_send(part, _sender_type)
            _prep = await outbox_send.begin(
                "unified_text", _instance, recipient, phone, "text",
                {"text": part, "source": source, "task_id": _task_id,
                 "part": i + 1, "total": len(parts)},
                business_action_id=_base_action, part_index=i)
            if not _prep["proceed"]:
                # worker 模式：已入队，由 worker 发送；重复抑制：已发过
                print(f"[统一发送] {phone} 跳过直发: {_prep['reason']}")
                results.append((True, _prep["reason"]))
                continue
            try:
                _r = await asyncio.to_thread(
                    _port_send_detailed, recipient, phone, part,
                    "", _task_id)
            except Exception as _se:
                _r = {"ok": False, "outcome": "unknown", "provider_id": "",
                      "error": f"{type(_se).__name__}: {_se}", "http_status": 0}
            ok = _r.get("outcome") == "accepted"
            info = (_r.get("error") or "") if not ok else f"ok:{_r.get('provider_id')}"
            await outbox_send.end(_prep["oid"], _r.get("outcome") or "unknown",
                                  _r.get("provider_id") or "", _r.get("error") or "")
            if source == "followup_ai":
                _st = ("success" if ok
                       else "unknown" if _r.get("outcome") == "unknown" else "failed")
                await _fq.mark_result(_task_id, i, _st,
                                      _r.get("provider_id") or "", _prep["oid"])
            tag = f"{i + 1}/{len(parts)}" if len(parts) > 1 else ""
            print(f"[统一发送] {phone} source={source} {tag} ok={ok} {info}")
            results.append((ok, info))

            if ok:
                try:
                    from dbmysql.repositories.outbound_origin_repository import record as _record_origin
                    await _record_origin(
                        _r.get("provider_id") or "", phone, recipient, "ai")
                except Exception as _oe:
                    print(f"[统一发送] 来源登记失败（忽略）: {_oe}")
                try:
                    from services.sent_record_service import save_sent as _save_sent
                    # client_id 必须带：同一条消息会被「即时推送 / UltraMsg 回显 / 历史拉取」
                    # 各画一次，只有稳定身份才能让前端精确合并。
                    await _save_sent(phone, recipient, part,
                                     client_id=f"{_base_action}#{i + 1}")
                except Exception as _se:
                    print(f"[统一发送] 写记录失败（不影响发送）: {_se}")
                    # Phase 16 · P0：和 worker 一样留下可恢复标记，避免静默丢失
                    try:
                        await _outbox_repo.mark_sent_record_failed(
                            _prep["oid"], f"sent_record_failed: {_se}")
                    except Exception:
                        pass
            else:
                break      # 前一段失败就不再发后面的，避免客户收到半截

        ok = all(r[0] for r in results) and len(results) == len(parts)
        info = results[-1][1] if results else ""

        # Phase 25 · CP8e：真实发送路径也落审计（脱敏、不记录正文）。
        try:
            from services.send_audit import record as _audit
            _audit(phone=phone, recipient=recipient, source=source,
                   mode="LIVE", ok=bool(ok), info=info, text_len=len(text))
        except Exception as _ae:
            print(f"[统一发送] 审计写入失败（忽略）: {_ae}")

        if ok:
            # 发出的内容如果就是计划里的某一步，立刻标记已发，避免到点重复发送。
            # 注意这里用**拼回去的原文**（含 |||）比对，否则分段发送后对不上计划。
            plan_text = original_text or text
            if source != "scheduler":
                try:
                    from services.followup_plan_service import mark_sent_by_content
                    await mark_sent_by_content(phone, recipient, plan_text)
                except Exception as _pe:
                    print(f"[统一发送] 计划步骤标记失败（忽略）: {_pe}")
            try:
                from services.followup_plan_service import mark_matching_step_sent
                if await mark_matching_step_sent(phone, recipient, plan_text):
                    print(f"[统一发送] 已同步计划步骤状态：{phone}/{recipient}")
            except Exception as _pe:
                print(f"[统一发送] 同步计划步骤状态失败（不影响发送）: {_pe}")

        return bool(ok), str(info)[:150]
    except Exception as e:
        print(f"[统一发送] 异常 {phone}: {type(e).__name__}: {e}")
        return False, f"{type(e).__name__}: {e}"
