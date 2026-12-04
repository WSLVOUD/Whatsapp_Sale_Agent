"""统一出站登记层（Phase 5）。

目标：让每一条 Python 出站消息都先落 outbox_messages 再发送，并带上
稳定的业务动作 ID，从而：
  * 同一业务动作重试时不会重复入队；
  * 可以在灰度期开启"已 accepted/unknown 就抑制重发"；
  * provider 结果统一分类为 accepted / unknown / retryable / failed。

设计原则（对应文档第 0 章约束）：
  * 默认 **只登记、不改发送行为**（OUTBOX_TRACK_SENDS=1）；
  * 重复抑制默认关闭（OUTBOX_SUPPRESS_DUPLICATES=0），灰度验证后再打开；
  * 登记失败绝不阻断真实发送（宁可不记，不可不发）；
  * 每条路径可用 OUTBOX_DISPATCH_MODE_<PATH> 单独切换 inline / worker。
"""
from __future__ import annotations

import hashlib
from typing import Optional

from dbmysql import outbox
from config.settings import load_settings

_S = load_settings()
TRACK_ENABLED = _S.outbox.track_sends
SUPPRESS_DUPLICATES = _S.outbox.suppress_duplicates
GLOBAL_MODE = _S.outbox.dispatch_mode

# 生产发送入口登记表（代码内可读，文档 docs/RELIABILITY_SEND_PATHS.md 同步）
SEND_PATHS = {
    "ai_reply_n8n": "n8n 直接调 UltraMsg 的 AI 回复节点（生产配置，需在 n8n 后台迁移）",
    "unified_text": "api/unified_send.send_via_unified（定时/切换即发/agents/send）",
    "thanks_letter": "api/follow_system.send_deal_thanks -> wa_send.send_whatsapp_text",
    "greeting_text": "api/greeting_autovideo 自动问候文本",
    "greeting_video": "api/greeting_autovideo 自动问候视频",
    "ifp_video": "api/ifp_video.send_ifp_video 视频/说明文本",
    "sale_tool_image": "agents_tools/sale_tool 图片（send_image_to_customer / 文生图）",
    "sale_tool_case_video": "agents_tools/sale_tool 案例视频",
    "sale_tool_document": "agents_tools/sale_tool IFP PDF / 彩页",
    "sale_tool_testimonial": "agents_tools/sale_tool 客户见证视频",
    "follow_file": "api/follow_system.send_file（URL / Base64 文件）",
    "myteam_video": "api/myteam.send_case_video / send_ifp_case_video",
    "myteam_image": "api/myteam.send_case_card / send_image",
    "crm_manual": "CRM 前端人工发送（经 unified_text）",
    "outbox_worker": "dbmysql/outbox_worker（已经是 Outbox 本身）",
}


def mode_for(path: str) -> str:
    # Phase 31：按路径的灰度开关统一由 Settings 解析，不再直接读环境变量。
    overrides = load_settings().outbox.dispatch_mode_overrides
    override = overrides.get(path.lower(), "")
    return (override or GLOBAL_MODE).strip().lower()


def _worker_scope_allows(chat_id: str, recipient: str) -> bool:
    """worker 模式下只允许白名单目标入队。

    否则真实客户的消息会变成 pending 却没人发送（worker 只领取白名单）。
    不在白名单的目标自动回退 inline 直发，保证业务不受灰度影响。
    """
    from config.settings import load_settings
    _w = load_settings().worker
    chats = {x.strip() for x in _w.allow_chats.split(",") if x.strip()}
    recips = {x.strip() for x in _w.allow_recipients.split(",") if x.strip()}
    if chats and chat_id not in chats:
        return False
    if recips and recipient not in recips:
        return False
    return True


def action_id(path: str, *parts) -> str:
    """把路径与业务要素拼成稳定动作 ID（调用方可直接传更精确的 ID）。"""
    raw = "|".join([path, *[str(p or "") for p in parts]])
    return f"{path}:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]}"


async def begin(
    path: str,
    instance: str,
    recipient: str,
    chat_id: str,
    message_type: str,
    payload: dict,
    *,
    business_action_id: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    part_index: int = 0,
    dispatch: Optional[str] = None,
) -> dict:
    """登记一次发送动作。

    dispatch: 可选 `inline` / `worker`，用于统一发送服务按请求指定分发方式；
              不传时沿用路径级 / 全局环境变量配置（旧行为完全不变）。

    返回 {'oid': int|None, 'proceed': bool, 'reason': str, 'mode': str}
    proceed=False 只在两种情况下出现：
      * worker 模式：已入队，由 worker 发送；
      * 开启重复抑制且该业务动作已 accepted/unknown。
    """
    if not TRACK_ENABLED:
        return {"oid": None, "proceed": True, "reason": "tracking_disabled", "mode": "off"}
    bid = business_action_id or action_id(path, instance, recipient, chat_id,
                                          message_type, part_index,
                                          hashlib.sha256(
                                              str(payload or {}).encode("utf-8")).hexdigest()[:16])
    mode = (dispatch or mode_for(path) or "inline").strip().lower()
    if mode == "worker" and not _worker_scope_allows(chat_id, recipient):
        print(f"[outbox-send] {chat_id} 不在 worker 白名单，回退 inline 直发")
        mode = "inline"
    # Phase 16 · P0：先算稳定 key，入队结果不确定时用它回查真实状态。
    key = outbox.derive_key(
        instance=instance, recipient=recipient, chat_id=chat_id,
        message_type=message_type, idempotency_key=idempotency_key,
        business_action_id=None if idempotency_key else bid,
        part_index=part_index)
    try:
        oid, created, enqueue_error = await outbox.enqueue_ex2(
            instance=instance, recipient=recipient, chat_id=chat_id,
            message_type=message_type, payload={"path": path, **(payload or {})},
            idempotency_key=key,
            business_action_id=None if idempotency_key else bid,
            part_index=part_index,
            dispatch="worker" if mode == "worker" else "inline")
    except Exception as e:  # enqueue_ex2 自身不抛；防御未来改动
        print(f"[outbox-send] 登记失败，继续真实发送: {type(e).__name__}: {e}")
        return {"oid": None, "proceed": False, "reason": "track_failed", "mode": mode}

    if oid is None:
        # 入队结果不确定（commit 失败 / commit-ack-lost）。
        # 必须回查后才能决定是否直发，否则 worker 可能已经持有同一任务。
        try:
            existing = await outbox.find_by_key(key)
        except Exception as _fe:
            print(f"[outbox-send] 入队结果未知且回查失败，禁止直发: {type(_fe).__name__}: {_fe}")
            if mode == "worker":
                return {"oid": None, "proceed": False,
                        "reason": "enqueue_uncertain", "mode": mode}
            # Phase 27：inline 也不再直发；无法登记就不发送。
            return {"oid": None, "proceed": False,
                    "reason": "track_unknown_inline", "mode": mode}
        if existing is None:
            # Phase 27：无法确认写入成功，不直发。
            print(f"[outbox-send] 入队确认失败 key={key[:16]}…，禁止直发")
            return {"oid": None, "proceed": False,
                    "reason": "enqueue_failed_not_persisted", "mode": mode}
        oid = existing.get("id")
        created = False
        print(f"[outbox-send] 入队结果不确定但回查命中记录 {oid} key={key[:16]}…")

    if mode == "worker":
        reason = "queued_unknown_verified" if enqueue_error is not None else "queued_for_worker"
        if enqueue_error is not None:
            print(f"[outbox-send] 入队异常但已确认记录存在，交给 worker: {enqueue_error!r}")
        return {"oid": oid, "proceed": False, "reason": reason, "mode": mode,
                "created": created, "status": "pending"}

    existing_status = ""
    if not created:
        try:
            existing = await outbox.get(oid)
            existing_status = str((existing or {}).get("status") or "")
        except Exception as _ge:
            # 查不到状态不影响发送；重复抑制只会在拿不到状态时退化。
            print(f"[outbox-send] 读取已有记录状态失败（忽略）: "
                  f"{type(_ge).__name__}: {_ge}")

    if not created and SUPPRESS_DUPLICATES:
        if existing_status in (outbox.STATUS_ACCEPTED, outbox.STATUS_DELIVERED,
                               outbox.STATUS_READ, outbox.STATUS_UNKNOWN):
            print(f"[outbox-send] 抑制重复发送 path={path} oid={oid} status={existing_status}")
            return {"oid": oid, "proceed": False, "reason": f"duplicate_{existing_status}",
                    "mode": mode, "created": created, "status": existing_status}

    return {"oid": oid, "proceed": True, "reason": "ok", "mode": mode,
            "created": created, "status": existing_status}


async def end(oid: Optional[int], outcome: str, provider_id: str = "", error: str = ""):
    """按分类写回状态；绝不抛异常影响发送结果。"""
    if not oid:
        return
    try:
        if outcome == "accepted":
            await outbox.mark(oid, outbox.STATUS_ACCEPTED, provider_id, "",
                              provider_status="accepted", count_attempt=False)
        elif outcome == "unknown":
            await outbox.mark(oid, outbox.STATUS_UNKNOWN, provider_id, error,
                              resolution_reason="provider_ambiguous",
                              provider_status="unknown", count_attempt=False)
        elif outcome in ("retryable",):
            await outbox.mark_retry_wait(oid, 30, error, reason="provider_retryable")
        else:
            await outbox.mark(oid, outbox.STATUS_FAILED, provider_id, error,
                              provider_status="failed", count_attempt=False)
    except Exception as e:
        print(f"[outbox-send] 状态写回失败（忽略）: {type(e).__name__}: {e}")
