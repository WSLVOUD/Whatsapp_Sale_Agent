"""
跟踪反馈的「下一次跟进时间」管理（方案 C）

核心思想：
    · 多步计划和自动排期都按 (phone_number, recipient) 独立执行
    · 真正执行只用一行数据：followup_next(phone_number, recipient, next_at, reason)
    · 多步话术计划执行后保留发送记录；客户回复后仅在客户类型变化时替换计划
    · 定时器扫描到点的步骤 → 按原文发送 → 再同步下一步时间

这样永远不会出现"客户提前回复了，AI 还按旧时间发"的问题。
"""

from dbmysql.repositories.followup_plan_repository import (  # noqa: E402
    ensure_table,
    get_next,
    set_next,
    clear_next,
    claim_next,
    release_next_claim,
    last_user_time,
    last_outbound_time,
    ensure_steps_table,
    current_plan_type,
    set_current_plan_type_if_missing,
    supersede_plan,
    mark_step_sent,
    claim_step,
    unclaim_step,
    reschedule_step,
    restore_sent_step,
    fail_stale_steps,
    mark_step_cancelled,
    cancel_claimed_step,
    ensure_purge_log,
    mark_pending_step_sent,
    first_pending_step,
    next_pending_time,
    due_customers as _repo_due_customers,
    bootstrap_candidates,
    bootstrap_set_next,
    pending_steps,
    cancel_pending,
    pause_pending,
    sent_step_stats,
    due_steps as _repo_due_steps,
    steps_by_content,
    mark_step_sent_if_pending,
    latest_plan_id,
    paused_steps,
    contact_state,
    customer_state_with_recipient,
    has_customer_contact,
    restore_steps,
    min_pending_time_in_plan,
    find_step_by_exact_content,
    mark_step_sent_superseded,
    unsent_steps,
    outbound_messages_since,
    mark_step_sent_at,
    sending_step_retry,
    reschedule_step,
    reschedule_step_retry,
    fail_step,
    last_purge_run,
    days_since,
    delete_stale_steps,
    insert_purge_log,
    trim_purge_log,
    replace_plan_steps,
    recent_conversation_chats,
)

import json
import os

from openai import OpenAI
from time_utils import business_now

_CLIENT = None


def _client():
    """Phase 29：延迟创建模型客户端，避免模块导入副作用。"""
    global _CLIENT
    if _CLIENT is None:
        from config.settings import load_settings
        cfg = load_settings().research
        _CLIENT = OpenAI(api_key=cfg.openai_api_key,
                         base_url=cfg.openai_api_base)
    return _CLIENT
from config.settings import load_settings
_FCFG = load_settings().followup
MODEL = _FCFG.model

MIN_MINUTES = _FCFG.min_minutes
MAX_HOURS = _FCFG.max_hours
DEFAULT_HOURS = _FCFG.default_hours














BOOTSTRAP_HOURS = _FCFG.bootstrap_hours


async def bootstrap_missing(recipient: str, phone: str = "") -> int:
    """给已开跟踪反馈但没有排期的客户补一个时间点。"""
    import random
    from datetime import timedelta as _td

    if not recipient:
        raise ValueError("recipient is required for follow-up bootstrap")
    rows = await bootstrap_candidates(recipient, phone)
    n = 0
    for r in rows:
        when = (business_now()
                + _td(hours=BOOTSTRAP_HOURS)
                + _td(minutes=random.randint(0, 30)))
        await bootstrap_set_next(r["phone_number"], recipient, when)
        n += 1
    print(f"[跟进计划] {recipient} 补排 {n} 个客户"
          f"（{BOOTSTRAP_HOURS} 小时后 + 0~30 分钟抖动）")
    return n


async def pending_plan_hint(phone: str, recipient: str) -> str:
    """把当前还没发的下一步计划取出来，给跟踪反馈 Agent 做参照。"""
    if not recipient:
        return ""
    try:
        rows = await pending_steps(phone, recipient, 2)
    except Exception as e:
        print(f"[话术计划] 取待发步骤失败（忽略）: {e}")
        return ""
    if not rows:
        return ""
    lines = ["## 已经定好的跟进计划（客户提前回消息时，按这个方向回，不要偏离）"]
    for r in rows:
        when = r["send_at"].strftime("%m-%d %H:%M") if r["send_at"] else "待定"
        lines.append(f"- 第{r['step_no']}步（{when}）：{r['content'][:200]}")
    lines.append("如果客户现在回复了：就用你自己的话回应他的问题，"
                 "**方向必须和第1步一致**，不要跳到后面的步骤，也不要重复第1步的原话。")
    return "\n".join(lines)


def _norm_text(t: str) -> str:
    import re as _re
    return _re.sub(r"\s+", " ", str(t or "")).strip().lower()


def _text_similarity(a: str, b: str) -> float:
    """
    两条话术的相似度（0~1），用来判断「发出去的这句是不是计划里的那一步」。

    以前只看前 40 个字，结果两条只是开场白一样、后面完全不同的话也会被判成同一条
    （例：计划 603 字 vs 实发 347 字，前 44 字相同 → 14:30 那条被提前标成已发送）。
    现在要求整体相似度够高才算同一条。
    """
    a, b = _norm_text(a), _norm_text(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    # 长度差太大基本不可能是同一条，先快速排除
    la, lb = len(a), len(b)
    if min(la, lb) / max(la, lb) < 0.75:
        return 0.0
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio()


# 相似度阈值：>= 这个值才认为「计划里的这一步已经发出去了」
CONTENT_MATCH_RATIO = _FCFG.content_match_ratio


async def mark_sent_by_content(phone: str, recipient: str, text: str) -> int:
    """发出去的话如果就是计划里的某一步，就把那一步标记为已发。"""
    if not phone or not text:
        return 0
    needle = _norm_text(text)
    if len(needle) < 12:
        return 0
    rows = await steps_by_content(phone, recipient)
    hit = 0
    for r in rows:
        content = r.get("content") or ""
        if _text_similarity(content, needle) < CONTENT_MATCH_RATIO:
            continue
        if await mark_step_sent_if_pending(r["id"]):
            hit += 1
            print(f"[计划] {phone} 步骤 #{r['id']} 判定为已发出（相似度命中）")
    if hit:
        print(f"[计划] {phone} 按内容标记 {hit} 个步骤为已发送")
    return hit


async def take_due_step(phone: str, recipient: str):
    """取出到点的第一步并标记已发。"""
    if not recipient:
        return "", None, None
    row = await first_pending_step(phone, recipient, due_only=True)
    if not row:
        return "", None, None
    await mark_pending_step_sent(row["id"])
    nxt = await next_pending_time(phone, recipient)
    return (row["content"] or ""), nxt, row["id"]


async def consume_first_step(phone: str, recipient: str):
    """取出还没发的第一步并标记已发。"""
    if not recipient:
        return "", None
    row = await first_pending_step(phone, recipient)
    if not row:
        return "", None
    if await mark_pending_step_sent(row["id"]) != 1:
        return "", None
    nxt = await next_pending_time(phone, recipient)
    return (row["content"] or "").strip(), nxt


async def due_customers(limit: int = 20):
    """到点该跟进的客户（只取 next_at 已到期的）"""
    return await _repo_due_customers(limit)






# ==================== 话术计划：多步存库 + 到点原样发送 ====================





async def cancel_pending_steps(phone: str, reason: str = "", recipient: str = ""):
    """Cancel outstanding steps when the plan is no longer applicable."""
    n = await cancel_pending(phone, recipient)
    if n:
        print(f"[话术计划] {phone} 作废 {n} 个未发步骤（{reason}）")


async def pause_pending_steps(phone: str, recipient: str = "") -> int:
    """Pause outstanding steps without losing their scheduled plan."""
    return await pause_pending(phone, recipient)


async def resume_paused_steps(phone: str, recipient: str) -> int:
    """Resume paused plan steps for an active follow-up customer."""
    if not recipient:
        raise ValueError("recipient is required for follow-up plans")
    plan_id = await latest_plan_id(phone, recipient)
    if not plan_id:
        return 0
    steps = await paused_steps(phone, recipient, plan_id)
    if not steps:
        return 0
    cs = await contact_state(phone, recipient)
    cu = await customer_state_with_recipient(phone, recipient)
    ai_state = 1 if (not cs or cs.get("ai_state") is None) else int(cs["ai_state"])
    agent_mode = (cs or {}).get("agent_mode") or "turing"
    state_follow = int((cu or {}).get("state_follow") or 0)
    mine = bool(cu) and ((cu.get("recipient") or "") == recipient)
    if not mine:
        mine = await has_customer_contact(phone, recipient)
    if not (ai_state == 1 and agent_mode in ("followup", "activation")
            and state_follow != 3 and mine):
        return 0
    ids = [r["id"] for r in steps if str(r.get("content") or "").strip()]
    if not ids:
        return 0
    resumed = await restore_steps(ids)
    next_at = await min_pending_time_in_plan(phone, recipient, plan_id)
    if next_at:
        await set_next(phone, next_at, "恢复暂停的跟进计划", recipient=recipient)
    if resumed:
        print(f"[话术计划] {phone}/{recipient} 恢复 {resumed} 个暂停步骤")
    return resumed






async def align_after_sent(phone: str, recipient: str, steps: list) -> list:
    """新计划接着已发送步骤往后编号，时间按 AI 生成结果。"""
    if not steps or not recipient:
        return steps
    row = await sent_step_stats(phone, recipient)
    sent_n = int(row.get("n") or 0)
    if sent_n <= 0:
        return steps
    base_no = max(sent_n, int(row.get("mx") or 0))
    out = []
    for i, s in enumerate(steps):
        out.append(dict(s, no=base_no + i + 1))
    print(f"[话术计划] {phone}/{recipient} 已有 {sent_n} 步已发送 → "
          f"新计划编号从第 {base_no + 1} 步起，时间按 AI 生成的原值")
    return out


# 计划里两步之间至少隔多少分钟（保证时间严格递进）
STEP_MIN_GAP_MIN = _FCFG.step_min_gap_min


def normalize_steps(steps: list) -> list:
    """
    把计划步骤整理成「时间递增 + 编号连续」。

    为什么需要：模型偶尔会给错顺序（比如第 7 步 14:10、第 6 步 14:30），
    落库后计划表看起来就是乱的，定时器也会先发第 7 步再发第 6 步。

    规则：
      ① 按时间从早到晚排序
      ② 时间必须严格递增，前一步不早于后一步时，后一步顺延 STEP_MIN_GAP_MIN 分钟
      ③ 编号按「接续起点」连续重排（保留调用方给的最小号，比如已发送 5 步就从第 6 步起）
    """
    if not steps:
        return steps
    from datetime import timedelta as _td
    items = sorted((dict(s) for s in steps), key=lambda s: s["at"])

    base_no = min(int(s.get("no") or 1) for s in items)
    for i, s in enumerate(items):
        if i > 0:
            prev = items[i - 1]["at"]
            if s["at"] <= prev:
                s["at"] = prev + _td(minutes=STEP_MIN_GAP_MIN)
        s["no"] = base_no + i
    return items


async def save_steps(
    phone: str, steps, plan_id: str = "", recipient: str = "",
    customer_type: str = "",
):
    """steps: [{"no":1,"at": datetime, "text": "..."}]；新计划替换当前计划。"""
    if not recipient:
        raise ValueError("recipient is required for follow-up plans")
    import uuid
    plan_id = plan_id or uuid.uuid4().hex[:12]
    steps = normalize_steps(list(steps or []))
    await replace_plan_steps(phone, recipient, plan_id, steps, customer_type)
    print(f"[话术计划] {phone}/{recipient} 存了 {len(steps)} 步（plan {plan_id}）")
    return plan_id




async def mark_matching_step_sent(
    phone: str, recipient: str, content: str,
) -> bool:
    """Mark a matching planned line sent when another send path delivers it."""
    if not phone or not recipient or not content:
        return False
    row = await find_step_by_exact_content(phone, recipient, content)
    if not row:
        return False
    if not await mark_step_sent_superseded(row["id"]):
        return False
    next_at = await next_pending_time(phone, recipient)
    if next_at:
        await set_next(phone, next_at, "话术计划下一步", recipient=recipient)
    else:
        await clear_next(phone, "计划已发送", recipient=recipient)
    return True


async def reconcile_sent_steps(phone: str, recipient: str) -> int:
    """Recover sent-step status from archived outbound messages."""
    if not phone or not recipient:
        return 0
    steps = await unsent_steps(phone, recipient)
    if not steps:
        return 0
    oldest_created = min(step["created_at"] for step in steps)
    messages = await outbound_messages_since(phone, recipient, oldest_created)
    available = {}
    for message in messages:
        available.setdefault(message["chat"], []).append(message)
    recovered = 0
    for step in steps:
        matches = available.get(step["content"], [])
        match_index = next(
            (i for i, message in enumerate(matches)
             if message["message_time"] >= step["created_at"]),
            None)
        if match_index is None:
            continue
        message = matches.pop(match_index)
        recovered += await mark_step_sent_at(step["id"], message["message_time"])
    return recovered


async def due_steps(limit: int = 20):
    """到点该发的「计划步骤」"""
    return await _repo_due_steps(limit)












# 第 1 次失败等 10 分钟重试，第 2 次等 30 分钟，第 3 次才放弃
RETRY_DELAYS_MIN = (10, 30)


async def mark_step_failed(step_id: int):
    """发送失败：先重试，第三次才标记 failed。"""
    row = await sending_step_retry(step_id)
    if not row:
        return 0
    tries = int(row.get("retry_count") or 0) + 1
    if tries <= len(RETRY_DELAYS_MIN):
        delay = RETRY_DELAYS_MIN[tries - 1]
        await reschedule_step_retry(step_id, tries, delay)
        print(f"[计划重试] 步骤 {step_id} 第 {tries} 次发送失败 → {delay} 分钟后重试")
    else:
        await fail_step(step_id, tries)
        print(f"[计划重试] 步骤 {step_id} 连续失败 {tries} 次 → 标记 failed（不再重试）")
    return tries






# ---------------- 让模型决定下一次跟进时间 ----------------

PLAN_PROMPT = """你是销售跟进的节奏控制员。根据这段聊天，决定"下一次主动跟进"应该在多久之后。

规则：
- 客户明显还在积极沟通（刚问问题、刚表态要看方案）→ 5-8 分钟后再跟
- 客户说要考虑/内部审批/等上级 → 12~24 小时后再跟
- 客户冷淡、已读不回多次 → 24~48 小时后再跟
- 客户已经明确拒绝或已成交 → 返回 null（不要跟）
- 允许全天 24 小时安排，不要把夜间时间顺延到次日

只输出 JSON，不要任何多余文字：
{"next_after_minutes": 数字 或 null, "reason": "不超过 25 个字的中文理由"}
"""


async def decide_and_save(phone: str, dialog: str = "", recipient: str = "") -> dict:
    """
    调一次小模型，决定下一次跟进时间并写库。
    失败时退回默认值（FOLLOWUP_DEFAULT_HOURS 小时后）。
    """
    if not recipient:
        return {"state": "failed", "reason": "recipient_required"}
    try:
        if not dialog:
            rows = await recent_conversation_chats(phone, recipient, 20)
            rows.reverse()
            dialog = "\n".join(str(r["chat"]) for r in rows)

        now = business_now()
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")
        resp = _client().chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": PLAN_PROMPT},
                {"role": "user", "content": f"当前时间: {now_str}\n\n聊天记录:\n{dialog[:4000]}"},
            ],
            temperature=0.2,
            response_format={"type": "json_object"},
        )
        raw = resp.choices[0].message.content or "{}"
        data = json.loads(raw)
        minutes = data.get("next_after_minutes")
        reason = str(data.get("reason") or "")[:100]

        if minutes is None:
            await clear_next(phone, "模型判断不需要再跟", recipient=recipient)
            print(f"[跟进计划] {phone} → 不再跟进（{reason}）")
            return {"next_at": None, "reason": reason}

        minutes = max(MIN_MINUTES, min(int(minutes), MAX_HOURS * 60))
        from datetime import timedelta as _td
        when = business_now() + _td(minutes=minutes)
        await set_next(phone, when, reason, recipient=recipient)
        print(f"[跟进计划] {phone} → 下次 {when:%m-%d %H:%M}（{reason}）")
        return {"next_at": str(when), "reason": reason}
    except Exception as e:
        print(f"[跟进计划] 决定失败，用默认 {DEFAULT_HOURS}h: {type(e).__name__}: {e}")
        from datetime import timedelta as _td
        when = business_now() + _td(hours=DEFAULT_HOURS)
        try:
            await set_next(phone, when, "默认节奏", recipient=recipient)
        except Exception as save_error:
            print(f"[跟进计划] 默认排期写入失败: {type(save_error).__name__}: {save_error}")
        return {"next_at": str(when), "reason": "默认节奏"}


# ==================== 废弃计划清理（每周一次） ====================
# 重新生成话术时，旧的待发送步骤会被置成 superseded（不删除，便于回滚）。
# 时间久了这些行会越积越多，这里按「保留 N 天」定期清掉。
#
# 用一张小表记录上次清理时间，保证：
#   · 每周最多清一次（服务重启也不会重复清）
#   · 默认只删 7 天前的 superseded / cancelled，最近一周的还留着可回滚

PURGE_KEEP_DAYS = _FCFG.purge_keep_days
PURGE_EVERY_DAYS = _FCFG.purge_every_days





async def purge_stale_plan_steps(force: bool = False) -> dict:
    """清理废弃的计划步骤（只删 superseded / cancelled）。"""
    await ensure_purge_log()
    try:
        if not force:
            row = await last_purge_run()
            if row and row.get("ran_at"):
                if await days_since(row["ran_at"]) < PURGE_EVERY_DAYS:
                    return {"ran": False, "deleted": 0, "reason": "还没到清理周期"}
        deleted = await delete_stale_steps(PURGE_KEEP_DAYS)
        await insert_purge_log(deleted, PURGE_KEEP_DAYS)
        await trim_purge_log()
        print(f"[计划清理] 删除 {deleted} 条废弃步骤（保留最近 {PURGE_KEEP_DAYS} 天）")
        return {"ran": True, "deleted": deleted, "reason": "ok"}
    except Exception as e:
        print(f"[计划清理] 失败（忽略，不影响发送）: {type(e).__name__}: {e}")
        return {"ran": False, "deleted": 0, "reason": str(e)}
