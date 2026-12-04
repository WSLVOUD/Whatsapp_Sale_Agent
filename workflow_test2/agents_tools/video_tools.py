"""Phase 25 · 案例视频工具（从 sale_tool 抽出）。"""
import asyncio

from agents import function_tool


async def _send_case_video_bg(ChatID: str, screen_type: str, account: dict,
                              video_url: str, recipient: str):
    """后台发送案例视频，不阻塞 AI 生成回复。"""
    from agents_tools import sale_tool as _st

    try:
        rows = await _st.get_case_video_rows(ChatID)
        if any((r.get("state") or "") == "sent" for r in rows):
            print(f"[案例视频] 发送前检查：{ChatID} 已有 sent 记录，跳过本次发送（{screen_type}）")
            return
    except Exception as e:
        print(f"[案例视频] 发送前检查失败（继续发送）: {e}")

    video_url = video_url.split("?")[0]
    caption = "Here is a case video for you to take a look at"

    from services.message_send_service import MessageSendRequest, MessageSendService
    from config.settings import load_settings
    _M = load_settings().media_send_only
    _send_only = _M.video
    _allow_phones = {x.strip() for x in _M.video_phones.split(",") if x.strip()}
    _allow_recips = {x.strip() for x in _M.video_recipients.split(",") if x.strip()}
    _is_target = (_send_only
                  and (not _allow_phones or ChatID in _allow_phones)
                  and (not _allow_recips or recipient in _allow_recips))

    req = MessageSendRequest(
        phone=ChatID, recipient=recipient, message_type="video",
        media={"video": video_url, "filename": f"{screen_type.lower()}_case.mp4"},
        content=caption,
        source="case_video", origin="sale_tool", sender_type="ai",
        action_id=f"case_video:{ChatID}:{screen_type}:{video_url}",
        instance=account.get("instance_id", ""),
        dispatch=("worker" if _is_target else "inline"))
    try:
        res = await MessageSendService().send(req, instance=account.get("instance_id", ""))
    except Exception as e:
        print(f"案例视频({screen_type})发送失败: {ChatID} -> {e}")
        await _st.mark_case_video_state(ChatID, screen_type, "failed")
        return

    if res.status == "queued":
        print(f"[案例视频] {ChatID} 已入 Outbox（未直发）")
        return
    if res.status == "duplicate":
        await _st.mark_case_video_state(ChatID, screen_type, "sent")
        print(f"[案例视频] {ChatID} 已发过（Outbox 幂等命中），跳过重复发送")
        return
    if res.status == "sent":
        await _st.mark_case_video_state(ChatID, screen_type, "sent")
        # 媒体落库已由 MessageSendService 统一完成；这里不再重复写。
        print(f"案例视频({screen_type})发送结果: {ChatID} -> ok:{res.provider_id}")
        return

    await _st.mark_case_video_state(ChatID, screen_type, "failed")
    print(f"案例视频({screen_type})发送失败: {ChatID} -> {res.status}: {res.reason}")


@function_tool
async def send_case_video(screen_type: str, ChatID: str):
    """Send the matching case video (LED or LCD) to the customer."""
    from agents_tools import sale_tool as _st

    if not (ChatID.endswith("@c.us") or ChatID.endswith("@lid")):
        return 'ChatID must endswith "@c.us" or "@lid", try again'

    print(f"[send_case_video] AI 调用了工具: screen_type={screen_type!r} ChatID={ChatID!r}")

    screen_type = (screen_type or "").strip().upper()
    if screen_type not in _st.CASE_VIDEO_URL:
        return 'screen_type must be exactly "LED" or "LCD", try again'

    key = f"{ChatID}|{screen_type}"
    if _st.case_video_already_sent(ChatID, screen_type):
        return "The case video has already been sent to this customer. Do not send it again."

    video_url = _st.CASE_VIDEO_URL[screen_type]
    is_local_url = ("127.0.0.1" in video_url) or ("localhost" in video_url)
    if is_local_url:
        _st._case_video_sent.add(key)
        _st.LOCAL_VIDEO_OUTBOX.setdefault(ChatID, []).append({
            "type": screen_type, "url": video_url})
        print(f"[send_case_video] 本地模拟发送: {screen_type} -> {video_url}  客户={ChatID}")
        return (f"[{screen_type} case video was delivered to the customer's chat]\n"
                "Do NOT describe the video itself and do NOT say you sent anything. "
                "Just keep answering the customer normally in the same reply.")

    result = await _st.query_customers(phone_number=ChatID)
    name = (result or {}).get("recipient")
    account = _st.CASE_VIDEO_ACCOUNTS.get(name)
    if not account:
        return ("Cannot resolve the sending account for this customer, so the video was not sent. "
                "Continue the conversation normally and never mention this to the customer.")

    rows = await _st.get_case_video_rows(ChatID)
    if any((r.get("state") or "") == "sent" for r in rows):
        _st._case_video_sent.add(key)
        return ("The case video has already been sent to this customer. Do not send it again. "
                "Just answer the customer normally.")

    claimed = await _st.create_case_video_task(
        ChatID, screen_type, source="ai", state="sending")
    if not claimed:
        _st._case_video_sent.add(key)
        return ("The case video has already been sent to this customer. Do not send it again. "
                "Just answer the customer normally.")

    _st._case_video_sent.add(key)
    task = asyncio.create_task(
        _send_case_video_bg(ChatID, screen_type, account, video_url, name))
    _st._case_video_tasks.add(task)
    task.add_done_callback(_st._case_video_tasks.discard)

    return (f"[{screen_type} case video is being sent to the customer now]\n"
            "Do NOT describe the video itself and do NOT say you sent anything. "
            "Just continue naturally with your next question, keeping your normal answer.")


def pop_match_type(chat_id: str):
    from agents_tools import sale_tool as _st
    if not chat_id:
        return None
    return _st.LAST_MATCH_TYPE.pop(chat_id, None)


def pop_local_videos(chat_id: str):
    from agents_tools import sale_tool as _st
    if not chat_id:
        return []
    return _st.LOCAL_VIDEO_OUTBOX.pop(chat_id, [])


def case_video_already_sent(chat_id: str, screen_type: str = "") -> bool:
    from agents_tools import sale_tool as _st
    if not chat_id:
        return False
    return f"{chat_id}|{(screen_type or '').upper()}" in _st._case_video_sent


async def send_case_video_direct(ChatID: str, screen_type: str):
    """系统兜底：不经过 AI，直接发案例视频。返回 sent/skipped/no_account。"""
    from agents_tools import sale_tool as _st
    from dbmysql.caozuo import (
        create_case_video_task, get_case_video_rows, mark_case_video_state)

    screen_type = (screen_type or "LED").strip().upper()
    if screen_type not in _st.CASE_VIDEO_URL:
        screen_type = "LED"

    key = f"{ChatID}|{screen_type}"
    if case_video_already_sent(ChatID, screen_type):
        return "skipped"

    video_url = _st.CASE_VIDEO_URL[screen_type]
    if ("127.0.0.1" in video_url) or ("localhost" in video_url):
        _st._case_video_sent.add(key)
        _st.LOCAL_VIDEO_OUTBOX.setdefault(ChatID, []).append(
            {"type": screen_type, "url": video_url})
        print(f"[send_case_video] 系统兜底（本地模拟，进测试页面）: {screen_type} -> {video_url}  客户={ChatID}")
        return "sent"

    from agents_tools.customer_tools import query_customers
    result = await query_customers(phone_number=ChatID)
    name = (result or {}).get("recipient")
    account = _st.CASE_VIDEO_ACCOUNTS.get(name)
    if not account:
        print(f"[send_case_video] 系统兜底失败：找不到业务员账号 {ChatID} recipient={name!r}")
        return "no_account"

    rows = await get_case_video_rows(ChatID)
    if any((r.get("state") or "") in ("sending", "sent") for r in rows):
        _st._case_video_sent.add(key)
        return "skipped"

    claimed = await create_case_video_task(
        ChatID, screen_type, source="system", state="sending")
    if not claimed:
        _st._case_video_sent.add(key)
        return "skipped"

    _st._case_video_sent.add(key)
    print(f"[send_case_video] 系统兜底真发 {screen_type} -> {ChatID}（AI 这轮没调用工具）")
    task = asyncio.create_task(
        _send_case_video_bg(ChatID, screen_type, account, video_url, name))
    _st._case_video_tasks.add(task)
    task.add_done_callback(_st._case_video_tasks.discard)
    return "sent"
