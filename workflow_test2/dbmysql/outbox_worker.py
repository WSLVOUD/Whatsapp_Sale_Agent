"""Outbox sender worker.

可靠性语义（对应计划 P0）：
  * 只有 pending / 到点的 retry_wait 能被领取；
  * 领取时 attempts+1、claim_version+1（fencing token）、写 lease；
  * 租约过期不再"直接重发"，而是由 reaper 转成 UNKNOWN 等人工核查；
  * 所有状态写回都校验 claim_version，过期 worker 写不进去；
  * Provider 结果分 accepted / unknown / retryable / failed 四类，
    unknown 永不自动重发。
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import uuid

import aiomysql

from dbmysql.caozuo import get_db_connection
from dbmysql.unit_of_work import UnitOfWork
from dbmysql import outbox

from config.settings import load_settings
_W = load_settings().worker
ENABLED = _W.enabled
POLL_SECONDS = _W.poll_seconds
# Phase 28：媒体发送 Provider 超时为 180s，租约需覆盖发送窗口，避免 reaper 误判。
LEASE_SECONDS = _W.lease_seconds
MAX_ATTEMPTS = _W.max_attempts
# 租约过期后先等一段宽限期，避免"worker 还活着但慢"被误判成 UNKNOWN
REAPER_GRACE_SECONDS = _W.reaper_grace_seconds
RETRY_BASE_SECONDS = _W.retry_base_seconds
RETRY_MAX_SECONDS = _W.retry_max_seconds
ALLOW_CHATS = {x.strip() for x in _W.allow_chats.split(",") if x.strip()}
ALLOW_RECIPIENTS = {x.strip() for x in _W.allow_recipients.split(",") if x.strip()}
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
_task = None


def backoff_seconds(attempts: int) -> int:
    """指数退避：30s, 60s, 120s, 240s, 480s… 上限 RETRY_MAX_SECONDS。"""
    try:
        n = max(0, int(attempts) - 1)
    except Exception:
        n = 0
    return min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * (2 ** min(n, 6)))


def _new_uow(begin: bool = False) -> UnitOfWork:
    """本次事务边界（Phase 34.9）。

    在调用时解析模块级 `get_db_connection`，保持既有
    `patch.object(outbox_worker, "get_db_connection", ...)` 注入点有效。
    """
    return UnitOfWork(get_db_connection, begin=begin)


async def reap_expired() -> int:
    """把租约过期的 sending/inline_sending 转成 UNKNOWN。

    这是 P0 的核心：宁可人工核查，也不盲目重发。
    """
    try:
        async with _new_uow() as uow:
            async with uow.cursor() as cur:
                await cur.execute(
                    """
                    UPDATE outbox_messages
                    SET status=%s,
                        unknown_since=COALESCE(unknown_since, NOW(3)),
                        resolution_reason='lease_expired',
                        lease_until=NULL,
                        last_error=LEFT(CONCAT(COALESCE(last_error,''), ' [reaper] lease expired'), 2000)
                    WHERE status IN ('sending','inline_sending')
                      AND lease_until IS NOT NULL
                      AND lease_until < DATE_SUB(NOW(3), INTERVAL %s SECOND)
                    """,
                    (outbox.STATUS_UNKNOWN, REAPER_GRACE_SECONDS),
                )
                n = cur.rowcount or 0
            await uow.commit()
        if n:
            print(f"[outbox-worker] reaper: {n} 条租约过期任务转入 UNKNOWN")
        return n
    except Exception as e:
        print(f"[outbox-worker] reaper failed: {type(e).__name__}: {e}")
        return 0


async def _claim():
    async with _new_uow(begin=True) as uow:
        async with uow.cursor(aiomysql.DictCursor) as cur:
            sql = """
                SELECT id, instance, recipient, chat_id, message_type, payload, attempts,
                       claim_version
                FROM outbox_messages
                WHERE (
                        status='pending'
                        OR (status='retry_wait'
                            AND (next_attempt_at IS NULL OR next_attempt_at <= NOW(3)))
                      )
                  AND attempts < %s
            """
            params: list = [MAX_ATTEMPTS]
            if ALLOW_CHATS:
                sql += " AND chat_id IN (" + ",".join(["%s"] * len(ALLOW_CHATS)) + ")"
                params.extend(sorted(ALLOW_CHATS))
            if ALLOW_RECIPIENTS:
                sql += " AND recipient IN (" + ",".join(["%s"] * len(ALLOW_RECIPIENTS)) + ")"
                params.extend(sorted(ALLOW_RECIPIENTS))
            sql += " ORDER BY id ASC LIMIT 1 FOR UPDATE SKIP LOCKED"
            await cur.execute(sql, params)
            row = await cur.fetchone()
            if not row:
                # 空扫描也提交：释放 FOR UPDATE 拿到的锁，只提交一次。
                await uow.commit()
                return None
            await cur.execute(
                "UPDATE outbox_messages SET status=%s, attempts=attempts+1, "
                "claim_version=claim_version+1, worker_id=%s, "
                "lease_until=DATE_ADD(NOW(3), INTERVAL %s SECOND) WHERE id=%s",
                (outbox.STATUS_SENDING, WORKER_ID, LEASE_SECONDS, row["id"]))
            await uow.commit()
        row["claim_version"] = int(row.get("claim_version") or 0) + 1
        return row


async def _finish(row: dict, outcome: str, provider_id: str = "", error: str = ""):
    """按分类写回状态。outcome: accepted/unknown/retryable/failed。"""
    oid = row["id"]
    token = int(row["claim_version"])
    attempts = int(row.get("attempts") or 0) + 1

    # 跟踪反馈额度：把发送结果回写到 followup_send_log
    try:
        _p = json.loads(row.get("payload") or "{}")
        if _p.get("source") == "followup_ai" and _p.get("task_id"):
            from api import followup_quota as _fq
            _st = ("success" if outcome == "accepted"
                   else "unknown" if outcome == "unknown" else "failed")
            await _fq.mark_result(str(_p["task_id"]),
                                  int(_p.get("part") or 1) - 1,
                                  _st, provider_id or "")
    except Exception as _qe:
        print(f"[outbox-worker] 回写跟进额度失败（忽略）: {_qe}")

    if outcome == "accepted":
        await outbox.mark(oid, outbox.STATUS_ACCEPTED, provider_id, "",
                          claim_version=token, provider_status="accepted",
                          count_attempt=False)
        return
    if outcome == "unknown":
        await outbox.mark(oid, outbox.STATUS_UNKNOWN, provider_id, error,
                          claim_version=token, resolution_reason="provider_ambiguous",
                          provider_status="unknown", count_attempt=False)
        print(f"[outbox-worker] id={oid} 结果不确定，转 UNKNOWN（不自动重发）: {error[:120]}")
        return
    if outcome == "retryable" and attempts < MAX_ATTEMPTS:
        delay = backoff_seconds(attempts)
        await outbox.mark_retry_wait(oid, delay, error, claim_version=token,
                                     reason="provider_retryable")
        print(f"[outbox-worker] id={oid} 可重试，{delay}s 后重试: {error[:120]}")
        return
    await outbox.mark(oid, outbox.STATUS_FAILED, provider_id, error,
                      claim_version=token, provider_status="failed",
                      count_attempt=False)


async def _with_lease(row: dict, awaitable):
    """执行发送并周期续租；续租失败时不再续，最终写回由 fencing 保护。"""
    token = int(row.get("claim_version") or 0)
    task = asyncio.create_task(awaitable)
    while True:
        done, _ = await asyncio.wait({task}, timeout=max(1, LEASE_SECONDS // 2))
        if task in done:
            return task.result()
        ok = await outbox.renew(row.get("id"), token, LEASE_SECONDS)
        if not ok:
            print(f"[outbox-worker] id={row.get('id')} 续租失败，等待 fencing 写回")
            return await task


async def _register_origin(chat_id: str, recipient: str, provider_id: str) -> None:
    """登记这条发送是 AI 发出的，供 6001 回显时判定来源。

    必须在 worker 里也做：worker 模式绕过 unified_send 的 inline 登记，
    否则 AI 回复会被 6001 当成"未登记 → 疑似人工"。
    失败不影响发送。
    """
    if not provider_id:
        return
    try:
        from dbmysql.outbound_origin import record
        await record(provider_id, chat_id, recipient, "ai")
    except Exception as e:
        print(f"[outbox-worker] 来源登记失败（忽略）: {e}")


# 人工主动发送的 source：不受 AI 闸门约束（业务员发的文件必须送达）
HUMAN_SOURCES = {"media_file", "media_file_url", "media_file_b64", "crm_manual"}

# Phase 4 · Task 4.13/4.19：AI/系统消息在实际发送前必须 fail-closed。
# 旧行为（归属缺失/数据库异常时放行）由 OUTBOX_GATE_STRICT=0 恢复。
GATE_STRICT = bool(load_settings().misc.outbox_gate_strict)


async def _gate_deny(chat_id: str, recipient: str, source: str) -> str:
    """发送前再判一次 AI 是否允许说话。

    队列里的消息可能在"入队"和"真正发出"之间被业务员接管（或手动关 AI），
    worker 必须重新判定，否则人工接手后 AI 仍会把排队的话发出去。

    Phase 4 起默认 fail-closed：
      * 归属/号码缺失 → `no_identity`（无法证明允许，不发送）
      * 状态读取异常   → `gate_error`（不能把异常当成允许）
    人工来源仍直接放行（不套 AI Gate）。
    """
    if (source or "").strip() in HUMAN_SOURCES:
        return ""
    if not chat_id or not recipient:
        if GATE_STRICT:
            print(f"[outbox-worker] 归属缺失（chat={chat_id!r} rec={recipient!r}），fail-closed")
            return "no_identity"
        print(f"[outbox-worker] 归属缺失（chat={chat_id!r} rec={recipient!r}），放行(legacy)")
        return ""
    try:
        from services.crm_state_service import CrmStateService
        _svc = CrmStateService()
        if int(await _svc.ai_state(chat_id, recipient) or 0) != 1:
            return "ai_state_off"
        if await _svc.is_taken_over(chat_id, recipient):
            return "takeover"
    except Exception as e:
        if GATE_STRICT:
            print(f"[outbox-worker] 闸门检查失败（fail-closed）: {type(e).__name__}: {e}")
            return "gate_error"
        print(f"[outbox-worker] 闸门检查失败（放行）: {type(e).__name__}: {e}")
    return ""


async def process_once() -> bool:
    row = await _claim()
    if not row:
        return False
    try:
        payload = json.loads(row.get("payload") or "{}")
        mtype = row.get("message_type")
        recipient = row.get("recipient")
        chat_id = row.get("chat_id")

        # 队列中的 AI 消息也要过闸门：入队后可能已被人工接管/关 AI
        _deny = await _gate_deny(chat_id, recipient,
                                 str(payload.get("source") or ""))
        if _deny:
            await _finish(row, "failed", error=f"ai_gate_denied:{_deny}")
            print(f"[outbox-worker] 跳过发送 {chat_id}/{recipient}: {_deny}")
            return True

        # 跟踪反馈：必须有有效额度预留才允许发送（最终复核）
        if str(payload.get("source") or "") == "followup_ai":
            _tid = str(payload.get("task_id") or "")
            _pi = int(payload.get("part") or 1) - 1
            if not _tid:
                await _finish(row, "failed", error="followup_task_missing")
                return True
            from api import followup_quota as _fq
            _st = await _fq.verify(_tid, _pi)
            if _st not in ("reserved", "sending"):
                await _finish(row, "failed",
                              error=f"followup_reservation_{_st}")
                print(f"[outbox-worker] 跟进额度复核未通过 {_tid}[{_pi}] -> {_st}")
                return True

        if mtype == "image":
            image_url = str(payload.get("image") or "")
            if not image_url:
                await _finish(row, "failed", error="empty_image")
                return True
            outcome, provider_id, err = await _with_lease(row, _send_media(
                recipient, chat_id, "image",
                {"image": image_url, "caption": payload.get("caption", "")},
                action_id=str(row.get("business_action_id") or "")))
            await _finish(row, outcome, provider_id, err)
            if outcome == "accepted":
                await _register_origin(chat_id, recipient, provider_id)
                await _record_media(
                chat_id, image_url,
                str(payload.get("filename") or image_url), recipient,
                client_id=f"outbox:{row.get('id')}")
            return True

        if mtype == "document":
            document_url = str(payload.get("document") or "")
            filename = str(payload.get("filename") or "")
            if not document_url:
                await _finish(row, "failed", error="empty_document")
                return True
            outcome, provider_id, err = await _with_lease(row, _send_media(
                recipient, chat_id, "document",
                {"document": document_url, "filename": filename or "document.pdf",
                 "caption": payload.get("caption", "")},
                action_id=str(row.get("business_action_id") or "")))
            await _finish(row, outcome, provider_id, err)
            if outcome == "accepted":
                await _register_origin(chat_id, recipient, provider_id)
                await _record_media(chat_id, document_url, filename, recipient,
                                    client_id=f"outbox:{row.get('id')}")
            return True

        if mtype == "video":
            video_url = str(payload.get("video") or "")
            if not video_url:
                await _finish(row, "failed", error="empty_video")
                return True
            outcome, provider_id, err = await _with_lease(row, _send_media(
                recipient, chat_id, "video",
                {"video": video_url, "caption": payload.get("caption", "")},
                action_id=str(row.get("business_action_id") or "")))
            await _finish(row, outcome, provider_id, err)
            if outcome == "accepted":
                await _register_origin(chat_id, recipient, provider_id)
                await _record_media(
                    chat_id, video_url,
                    str(payload.get("filename") or video_url), recipient,
                    client_id=f"outbox:{row.get('id')}")
                await _mark_case_video(payload, chat_id)
            return True

        text = str(payload.get("text") or "")
        if not text:
            await _finish(row, "failed", error="empty_text")
            return True
        # 与直发路径保持同一业务规则：AI 单条 >20 词先停 20 秒
        try:
            from services.send_pacing import wait_before_send
            from services.unified_send_service import _sender_type_for
            await wait_before_send(text, _sender_type_for(str(payload.get("source") or "")))
        except Exception as _pace_e:
            print(f"[outbox-worker] 发送节奏判断失败（照常发送）: {_pace_e}")
        from wa_send import send_whatsapp_text_detailed
        _action = str(row.get("business_action_id") or "")
        r = await _with_lease(row, asyncio.to_thread(
            send_whatsapp_text_detailed, recipient, chat_id, text,
            "", _action))
        outcome = r.get("outcome") or "unknown"
        await _finish(row, outcome, r.get("provider_id") or "", r.get("error") or "")
        if outcome == "accepted":
            await _register_origin(chat_id, recipient, r.get("provider_id") or "")
            await _save_sent_record(row["id"], chat_id, recipient, text)
        return True
    except Exception as e:
        # 进程内异常：不能确定是否已发出，按 unknown 处理
        await _finish(row, "unknown", error=f"{type(e).__name__}: {e}")
        return True


async def _send_media(recipient, chat_id, api_kind, data, action_id=""):
    """返回 (outcome, provider_id, error)。异常一律 unknown。

    Phase 5：HTTP 细节统一收敛到 `integrations.ultramsg_client`。
    """
    from wa_send import WHATSAPP_ACCOUNTS
    from integrations import ultramsg_client as ug
    account = WHATSAPP_ACCOUNTS.get(recipient) or {}
    if not account:
        return "failed", "", "no_account"
    if api_kind == "image":
        return await ug.send_image_async(
            account, chat_id, data.get("image"), data.get("caption", ""),
            action_id=action_id)
    if api_kind == "document":
        return await ug.send_document_async(
            account, chat_id, data.get("document"),
            data.get("filename") or "document.pdf", data.get("caption", ""),
            action_id=action_id)
    if api_kind == "video":
        return await ug.send_video_async(
            account, chat_id, data.get("video"), data.get("caption", ""),
            action_id=action_id)
    return "failed", "", f"unsupported_media:{api_kind}"


async def _record_media(chat_id, url, filename, recipient, client_id=""):
    try:
        from agents_tools.sale_tool import _record_outbound_media
        await _record_outbound_media(chat_id, url, str(filename)[:255], recipient,
                                     client_id=client_id)
    except Exception as _se:
        print(f"[outbox-worker] 写媒体记录失败（忽略）: {_se}")


async def _save_sent_record(oid, chat_id, recipient, text) -> bool:
    """与 inline 路径完全一致：`services.sent_record_service.save_sent`。

    Phase 16 · P0：worker 原先调用不存在的 `api.agent_kickoff._save_sent`，
    ImportError 被吞 → 发送成功但没有聊天记录。现在复用同一实现；
    两次失败后写 `resolution_reason='sent_record_failed'` 供对账补写，
    不把已 accepted 的消息降级为失败。
    """
    err = ""
    for attempt in range(2):
        try:
            from services.sent_record_service import save_sent
            await save_sent(chat_id, recipient, text, client_id=f"outbox:{oid}")
            return True
        except Exception as _se:
            err = f"{type(_se).__name__}: {_se}"
            print(f"[outbox-worker] 写聊天记录失败（第 {attempt + 1} 次）id={oid}: {err}")
    marked = await outbox.mark_sent_record_failed(oid, f"sent_record_failed: {err}")
    print(f"[outbox-worker] id={oid} 已发送但聊天记录缺失，标记可恢复 ok={marked}")
    return False


async def _mark_case_video(payload, chat_id):
    try:
        if payload.get("source") == "case_video" and payload.get("screen_type"):
            from agents_tools.sale_tool import mark_case_video_state
            await mark_case_video_state(chat_id, payload["screen_type"], "sent")
    except Exception as _se:
        print(f"[outbox-worker] 更新案例视频状态失败（忽略）: {_se}")


async def _loop():
    from services.task_lease import acquire, renew, release
    owner = await acquire("outbox_worker", ttl_seconds=300)
    if not owner:
        print("[outbox-worker] 跨主机租约未获取，跳过启动")
        try:
            from services import observability as _obs
            _obs.event("task.lease_denied", task="outbox_worker", level="warning")
        except Exception:
            pass
        return
    print(f"[outbox-worker] started {WORKER_ID} lease={owner}")
    try:
        while True:
            if not await renew("outbox_worker", owner, ttl_seconds=300):
                print("[outbox-worker] 租约失效，停止")
                return
            try:
                await reap_expired()
                worked = await process_once()
                try:
                    from services import observability as _obs
                    _obs.event("outbox.tick", worked=bool(worked),
                               worker=WORKER_ID)
                except Exception:
                    pass
                if not worked:
                    await asyncio.sleep(POLL_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print(f"[outbox-worker] loop error: {type(e).__name__}: {e}")
                await asyncio.sleep(2)
    finally:
        await release("outbox_worker", owner)


def start():
    global _task
    if not ENABLED or _task:
        return
    try:
        from services.task_lock import acquire
        if not acquire("outbox_worker"):
            print("[outbox-worker] 已有实例持有锁，跳过启动")
            return
    except Exception as e:
        print(f"[outbox-worker] 任务锁不可用，跳过启动: {e}")
        return
    _task = asyncio.create_task(_loop())
