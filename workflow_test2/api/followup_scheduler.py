"""
跟踪反馈 AI 的「主动跟进」定时器

为什么需要：
    跟踪反馈 AI 原来只会"客户说话它才回"。业务员看到话术面板里排着
    "今天 17:30 前发 STEP 1""今晚 21:00 发 STEP 3"，以为 AI 会自己按时发，
    实际上没有任何定时任务 —— 客户不说话，它就永远不动。

现在这个循环每 N 分钟扫一次：
    ① 找出 followup_next 里 next_at 已到点的客户（每次 AI 回复完由模型定这个时间）
    ② 计划话术按时间发送；普通兜底跟进另检查 AI 状态和客户最近活动
    ③ 通过 → 让 AI 生成一条并发出去 → 发完由 agent_kickoff 再定下一个点
    ④ 全天 24 小时按计划发送

可调（.env）：
    FOLLOWUP_SCHED_ENABLED=1        总开关；默认开启，设置为 0 可关闭
    FOLLOWUP_SCHED_INTERVAL=30      扫描间隔（秒），默认 30 秒
    FOLLOWUP_IDLE_HOURS=4           客户沉默多久后主动跟
    FOLLOWUP_COOLDOWN_HOURS=20      同一客户两次主动跟进的最短间隔
    计划话术按北京时间全天 24 小时执行
"""
import asyncio
import os
from datetime import datetime, timedelta

import aiomysql
from time_utils import business_now
from config.settings import load_settings

_F = load_settings().followup_schedule
ENABLED = _F.enabled
INTERVAL = _F.interval
SPLIT_MARK = "|||"   # 话术里的分条标记（与 unified_send_service 保持一致）
# 额度用尽后按客户延后重试（内存态；重启最多多试一次，无副作用）
_quota_blocked: dict[str, datetime] = {}
IDLE_HOURS = _F.idle_hours
COOLDOWN_HOURS = _F.cooldown_hours  # 同一客户两次主动跟进至少隔这么久
MAX_LATE_MINUTES = _F.max_late_minutes  # 计划步骤迟到超过这么久就取消、不补发
_task = None
_boot_task = None


async def _db():
    from dbmysql.repositories.connection_helpers import open_autocommit_connection
    return await open_autocommit_connection()


async def _sync_next_planned_step(phone: str, recipient: str) -> None:
    # 直接依赖服务层（真正的所有者）。以前走 api.followup_plan 这层兼容门面，
    # 门面只转出一部分函数，set_next/claim_step 之类在门面里根本不存在，
    # 定时器每次都在 AttributeError 上被 “忽略”，计划永远发不出去。
    from services import followup_plan_service as fp

    conn = await _db()
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT MIN(send_at) AS t FROM followup_plan_steps "
                "WHERE phone_number=%s AND recipient=%s AND status='pending'",
                (phone, recipient))
            next_at = ((await cur.fetchone()) or {}).get("t")
    finally:
        conn.close()
    if next_at:
        await fp.set_next(
            phone, next_at, "话术计划下一步", recipient=recipient)
    else:
        await fp.clear_next(phone, "计划无待发步骤", recipient=recipient)


async def _fire_planned_steps():
    """
    发「话术计划里已经写好的那几句话」——原样发，不再让模型自由发挥。

    这是用户要的效果：右边分析出 STEP 1 10:15 说 X，那 10:15 就发 X，
    一个字不多、不带分析、不提自己是 AI。
    """
    from services import followup_plan_service as fp
    from api.unified_send import send_via_unified

    now = business_now()

    try:
        stale = await fp.fail_stale_steps()
        if stale:
            print(f"[计划发送] {stale} 个超时步骤已标记失败（不会自动重发）")
        rows = await fp.due_steps(limit=20)
    except Exception as e:
        print(f"[计划发送] 读取失败（忽略）: {e}")
        return

    for r in rows:
        phone = r["phone_number"]
        recipient = (r.get("recipient") or "").strip()
        claimed = False
        try:
            if not recipient:
                await fp.mark_step_cancelled(r["id"])
                print(f"[计划发送] {phone} 步骤缺少业务账号，已取消")
                continue
            # 额度用尽后按客户延后，避免每 30 秒重复尝试
            _until = _quota_blocked.get(f"{phone}|{recipient}")
            if _until is not None:
                try:
                    if business_now() < _until:
                        continue
                    _quota_blocked.pop(f"{phone}|{recipient}", None)
                except Exception:
                    _quota_blocked.pop(f"{phone}|{recipient}", None)
            # 闸：暂停 / 跟踪反馈关了 / 已成交
            if int(r.get("ai_state") or 0) == 0:
                continue
            # 人工接管中不能发（业务员正在谈，AI 别插话）
            try:
                from dbmysql.caozuo import is_taken_over as _tio
                if await _tio(phone, recipient):
                    await fp.mark_step_cancelled(r["id"])
                    print(f"[计划发送] {phone}/{recipient} 人工接管中，取消该步骤")
                    continue
            except Exception as _te:
                print(f"[计划发送] 接管检查失败（跳过该步骤）: {_te}")
                continue
            if str(r.get("agent_mode") or "turing") not in ("followup", "activation"):
                await fp.mark_step_cancelled(r["id"])
                continue
            if int(r.get("state_follow") or 0) == 3:
                await fp.mark_step_cancelled(r["id"])
                continue

            text = (r.get("content") or "").strip()
            if not text:
                await fp.mark_step_cancelled(r["id"])
                continue
            if "\U0001F91D" in text:
                # 计划里不该出现握手暗号；出现就记一条日志，但仍按原话发
                print(f"[计划发送] {phone} 第{r['step_no']}步 含握手表情，请检查话术")

            # 迟到太久的不再补发：定时器停摆（或步骤被闸门卡住）之后，
            # 把几天前写的“早上好”原样发出去只会让客户莫名其妙，
            # 重启一次还可能同时轰炸多个客户。超过阈值直接取消并顺延下一步。
            send_at = r.get("send_at")
            if send_at and (now - send_at) > timedelta(minutes=MAX_LATE_MINUTES):
                await fp.mark_step_cancelled(r["id"])
                await _sync_next_planned_step(phone, recipient)
                print(f"[计划发送] {phone} 第{r['step_no']}步 已迟到 "
                      f"{now - send_at}（阈值 {MAX_LATE_MINUTES} 分钟），取消不补发")
                continue

            if not await fp.claim_step(r["id"]):
                continue
            claimed = True

            ok, info = await send_via_unified(
                phone, text, source="followup_ai", recipient=recipient,
                action_id=f"followup:{r['id']}")
            # 额度只够 1 条时，把「分条」话术合并成一条发出去。
            # 不合并的话：一条 `|||` 分 2 条 = 占 2 个额度，
            # 只要 48 小时内已经发过任何一条，这条计划就永远发不出去，
            # 等额度恢复时它已经迟到 > 2 小时、只能被取消（2026-11-28 就是这么丢的）。
            if not ok and "quota" in str(info or "") and SPLIT_MARK in text:
                _merged = text.replace(SPLIT_MARK, "\n\n")
                ok, info = await send_via_unified(
                    phone, _merged, source="followup_ai", recipient=recipient,
                    action_id=f"followup:{r['id']}")
                print(f"[计划发送] {phone} 第{r['step_no']}步 额度不足，合并为一条发送={ok} {info}")
            print(f"[计划发送] {phone} 第{r['step_no']}步 发送={ok} {info} | {text[:60]}")
            if ok:
                await fp.mark_step_sent(r["id"])
                # 已发送步骤保留在计划表中；这里只同步下一次触发时间。
                try:
                    await _sync_next_planned_step(phone, recipient)
                except Exception as _ne:
                    print(f"[计划发送] 对齐下次跟进失败（忽略）: {_ne}")
            elif "quota" in str(info or ""):
                # 额度不足：不是“发失败”，也不是“已发送”。
                # 把这一步的发送时间改成「下次有额度」的时刻（最早一条滚出窗口），
                # 保持 pending；否则它会一直等到迟到阈值后被取消、消息丢失。
                await fp.unclaim_step(r["id"])
                _exp = None
                try:
                    from api import followup_quota as _fq
                    _exp = await _fq.earliest_expiry(phone, recipient)
                except Exception as _qe:
                    print(f"[计划发送] 查询额度释放时间失败（1 小时后再试）: {_qe}")
                if not _exp or _exp <= business_now():
                    # 查不到/算出来的时间已经过去：1 小时后再试，
                    # 绝不能把 send_at 改到过去（会立刻重试到迟到取消）。
                    _exp = business_now() + timedelta(hours=1)
                    print(f"[计划发送] {phone}/{recipient} 额度释放时间不可用，1 小时后再试")
                _quota_blocked[f"{phone}|{recipient}"] = _exp
                try:
                    moved = await fp.reschedule_step(r["id"], _exp)
                    await _sync_next_planned_step(phone, recipient)
                    if moved:
                        print(f"[计划发送] {phone} 第{r['step_no']}步 额度已满，"
                              f"已改到 {_exp} 再发（保持待发送，不算已发送）")
                    else:
                        print(f"[计划发送] {phone} 第{r['step_no']}步 额度已满，"
                              f"但状态已不是 pending，未改时间")
                except Exception as _re:
                    print(f"[计划发送] 顺延失败（保持原时间待重试）: {_re}")
                continue
            else:
                await fp.mark_step_failed(r["id"])
                await _sync_next_planned_step(phone, recipient)
        except Exception as e:
            if claimed:
                try:
                    await fp.mark_step_failed(r["id"])
                    await _sync_next_planned_step(phone, recipient)
                except Exception as mark_error:
                    print(f"[计划发送] 标记失败状态也失败: {mark_error}")
            print(f"[计划发送] {phone} 失败（忽略）: {type(e).__name__}: {e}")


async def scan_once():
    """
    每 30 秒检查计划步骤和 followup_next 的到期项。

    普通兜底跟进发送前会检查：
      ① AI 必须没被暂停（ai_state=1）
      ② 跟踪反馈必须还开着（agent_mode=followup）
      ③ 不能是成交客户（state_follow=3）
    已生成的计划步骤不因客户发来新消息而取消，只在 AI 重新分析替换计划。
    """
    now = business_now()
    from services import followup_plan_service as fp
    from api.agent_kickoff import kickoff_async

    # ===== 第一优先：话术计划里写好的步骤，到点原样发出去 =====
    await _fire_planned_steps()

    rows = await fp.due_customers(limit=20)
    if not rows:
        return

    fired = 0
    for r in rows:
        phone = r["phone_number"]
        recipient = (r.get("recipient") or "").strip()
        try:
            if not recipient:
                await fp.clear_next(
                    phone, "缺少业务账号，停止发送", recipient=recipient)
                continue
            # ① 暂停
            if int(r.get("ai_state") or 0) == 0:
                await fp.clear_next(phone, "AI 已暂停", recipient=recipient)
                continue
            # ② 跟踪反馈没开
            if str(r.get("agent_mode") or "turing") not in ("followup", "activation"):
                await fp.clear_next(
                    phone, "跟踪反馈已关闭", recipient=recipient)
                continue
            # ③ 已成交
            if int(r.get("state_follow") or 0) == 3:
                await fp.clear_next(phone, "已成交，转售后", recipient=recipient)
                continue
            # ④ 定计划之后客户又说话了
            lu = await fp.last_user_time(phone, recipient)
            planned_at = r.get("planned_at")
            if lu and planned_at and lu > planned_at:
                await fp.clear_next(
                    phone, "客户已回复，作废这个点", recipient=recipient)
                print(f"[主动跟进] {phone}/{recipient} 客户已回复，作废旧计划点")
                continue
            if lu and now - lu < timedelta(hours=IDLE_HOURS):
                continue
            last_outbound = await fp.last_outbound_time(phone, recipient)
            if (last_outbound and
                    now - last_outbound < timedelta(hours=COOLDOWN_HOURS)):
                continue

            if not await fp.claim_next(
                    phone, recipient, r.get("next_at"), planned_at):
                continue
            # 再核对一次，避免领取期间客户已回复或账号刚发过消息。
            lu = await fp.last_user_time(phone, recipient)
            last_outbound = await fp.last_outbound_time(phone, recipient)
            if lu and planned_at and lu > planned_at:
                await fp.clear_next(
                    phone, "客户已回复，作废这个点", recipient=recipient)
                continue
            if (lu and now - lu < timedelta(hours=IDLE_HOURS)) or (
                    last_outbound and
                    now - last_outbound < timedelta(hours=COOLDOWN_HOURS)):
                await fp.release_next_claim(phone, recipient)
                continue
            print(f"[主动跟进] {phone}/{recipient} 到点（计划 {r.get('next_at')}，理由 {r.get('reason')}）")
            if not kickoff_async(phone, reason="followup_on", recipient=recipient):
                await fp.release_next_claim(phone, recipient)
                continue
            fired += 1
            if fired >= 10:
                break
        except Exception as e:
            print(f"[主动跟进] {phone} 处理失败（忽略）: {type(e).__name__}: {e}")

    if fired:
        print(f"[主动跟进] 本轮触发 {fired} 个客户")


async def _ensure_lease(acquire_fn, sleep_fn=None, retry_seconds: float = 10.0) -> str:
    """抢跨主机租约：抢不到就等，绝不因为一次失败就永久退出。

    `acquire` 失败时返回的是**空字符串**（不是 None），所以这里必须用
    `if not owner` 判断——用 `is None` 会让循环直接退出，接着拿空 owner 去续租，
    第一轮就打印“租约失效，停止”，重启后的调度器等于又停摆一次。
    """
    sleep_fn = sleep_fn or asyncio.sleep
    while True:
        owner = await acquire_fn()
        if owner:
            return owner
        print(f"[主动跟进] 等待其它实例释放租约，{retry_seconds:.0f} 秒后重试")
        await sleep_fn(retry_seconds)


async def _loop():
    await asyncio.sleep(45)   # 启动后等一下，别和初始化抢资源
    from services.task_lease import acquire, renew, release
    # 重启时上一个进程的租约通常还没过期（TTL 300s）。取不到就等它过期再接管。
    owner = await _ensure_lease(
        lambda: acquire("followup_scheduler", ttl_seconds=300))
    _last_purge_check = 0.0
    try:
        while True:
            if not await renew("followup_scheduler", owner, ttl_seconds=300):
                print("[主动跟进] 租约失效，停止")
                return
            try:
                await scan_once()
            except Exception as e:
                print(f"[主动跟进] 本轮异常（忽略）: {type(e).__name__}: {e}")
            try:
                import time as _time
                if _time.time() - _last_purge_check > 3600:
                    _last_purge_check = _time.time()
                    from services.followup_plan_service import purge_stale_plan_steps
                    await purge_stale_plan_steps()
            except Exception as e:
                print(f"[计划清理] 跳过本轮（忽略）: {type(e).__name__}: {e}")
            await asyncio.sleep(max(10, INTERVAL))
    finally:
        await release("followup_scheduler", owner)


def start():
    """app.py lifespan 调用"""
    global _task, _boot_task
    if _task and not _task.done():
        return
    if _boot_task and not _boot_task.done():
        return
    # 只初始化结构；启动时不自动给存量客户补排，避免意外主动外发。
    async def _boot():
        try:
            from services.followup_plan_service import ensure_table, ensure_steps_table
            from dbmysql.caozuo import _ensure_customer_contact_states
            await ensure_table()
            await ensure_steps_table()
            await _ensure_customer_contact_states()
        except Exception as e:
            print(f"[主动跟进] 初始化失败: {type(e).__name__}: {e}")

    try:
        _boot_task = asyncio.create_task(_boot())
    except Exception as e:
        print(f"[主动跟进] 启动初始化失败: {type(e).__name__}: {e}")
    if not ENABLED:
        print("[主动跟进] 已关闭（设置 FOLLOWUP_SCHED_ENABLED=1 可启用）")
        return
    try:
        from services.task_lock import acquire
        if not acquire("followup_scheduler"):
            print("[主动跟进] 已有实例持有锁，跳过启动")
            return
    except Exception as e:
        print(f"[主动跟进] 任务锁不可用，跳过启动: {e}")
        return
    _task = asyncio.create_task(_loop())
    print(f"[主动跟进] 已启动：全天运行，每 {INTERVAL}s 扫描 followup_next")
