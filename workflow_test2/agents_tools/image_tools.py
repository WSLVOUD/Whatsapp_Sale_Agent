"""Phase 25 · 图片发送辅助（从 sale_tool 抽出）。"""
from services.async_utils import run_coro_sync as _run_coro_sync


def _account_by_instance(instance_id: str):
    from agents_tools import sale_tool as _st
    for r, a in _st.CASE_VIDEO_ACCOUNTS.items():
        if isinstance(a, dict) and a.get("instance_id") == instance_id:
            return r, a
    return "", {}


def send_image_to_customer(ChatID: str, img_link: str, instance_id: str, token: str):
    import time as _time
    from services.message_send_service import MessageSendRequest, MessageSendService

    recipient, _acc = _account_by_instance(instance_id)
    if not recipient:
        return {"ok": False, "detail": "no_account"}

    from config.settings import load_settings
    _M = load_settings().media_send_only
    _send_only = _M.image
    _allow_phones = {x.strip() for x in _M.image_phones.split(",") if x.strip()}
    _allow_recips = {x.strip() for x in _M.image_recipients.split(",") if x.strip()}
    _is_target = (_send_only
                  and (not _allow_phones or ChatID in _allow_phones)
                  and (not _allow_recips or recipient in _allow_recips))

    action_id = f"image:{ChatID}:{img_link}"

    async def _attempt():
        req = MessageSendRequest(
            phone=ChatID, recipient=recipient, message_type="image",
            media={"image": img_link,
                   "filename": (img_link.split("?")[0].rsplit("/", 1)[-1]
                                or "image.jpg")},
            source="sale_tool_image",
            origin="sale_tool", sender_type="ai", action_id=action_id,
            instance=instance_id,
            dispatch=("worker" if _is_target else "inline"))
        return await MessageSendService().send(req, instance=instance_id)

    last_err = ""
    for attempt in range(1, 4):
        try:
            res = _run_coro_sync(_attempt())
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            res = None
        if res is not None and res.status == "queued":
            print(f"[发图] {ChatID} 已入 Outbox（未直发）")
            return {"ok": True, "detail": "queued"}
        if res is not None and res.status == "sent":
            print(f"[发图] 成功 {ChatID}（第 {attempt} 次）")
            return {"ok": True, "detail": f"ok:{res.provider_id}"}
        if res is not None and res.status == "duplicate":
            print(f"[发图] 已发过（Outbox 幂等命中），跳过重复发送 {ChatID}")
            return {"ok": True, "detail": "duplicate"}
        if res is not None and res.status == "rejected":
            print(f"[发图] 权限/参数拒绝 {ChatID}: {res.reason}")
            return {"ok": False, "detail": res.reason}
        if res is not None and res.status == "unknown":
            print(f"[发图] 结果未知 {ChatID}（第 {attempt} 次）: {res.reason}")
            return {"ok": True, "detail": f"unknown:{res.reason}"}
        if res is not None:
            last_err = res.reason or res.status
        print(f"[发图] 失败 {ChatID} 第 {attempt} 次 -> {last_err[:160]}")
        if attempt < 3:
            _time.sleep(1.5 * attempt)

    return {"ok": False, "detail": last_err}
