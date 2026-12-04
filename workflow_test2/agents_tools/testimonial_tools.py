"""Phase 25 · 客户见证视频工具（从 sale_tool 抽出）。"""
import os

from agents import function_tool
from config.settings import load_settings

_T = load_settings().testimonial
TESTIMONIAL_VIDEO_URL = _T.video_url

_testimonial_sent = set()
LOCAL_TESTIMONIAL_OUTBOX = {}


def testimonial_disabled_recipients() -> set:
    """不允许发见证视频的业务员（来自 TESTIMONIAL_DISABLED_RECIPIENTS）。"""
    raw = (getattr(_T, "disabled_recipients", "") or "")
    return {x.strip().lower() for x in raw.split(",") if x.strip()}


def testimonial_enabled(recipient: str) -> bool:
    """这个业务员名下的成交后 AI 是否允许发客户见证视频。

    默认允许；配置里列出的账号一律拒绝。
    """
    rec = (recipient or "").strip().lower()
    if not rec:
        return True
    return rec not in testimonial_disabled_recipients()


async def send_testimonial_video_impl(ChatID: str):
    """真正的发送实现（不经过 SDK 包装，可在测试/内部流程里直接 await）。"""
    from agents_tools import sale_tool as _st
    from agents_tools.customer_tools import query_customers
    from dbmysql.caozuo import get_db_connection

    if not (ChatID.endswith("@c.us") or ChatID.endswith("@lid")):
        return 'ChatID must endswith "@c.us" or "@lid", try again'

    result = await query_customers(phone_number=ChatID) or {}
    name = result.get("recipient") or ""
    key = f"{ChatID}|{name}|TESTIMONIAL"

    # 能力开关：所有发送路径（AI 主动调用、阶段 3 兜底、IFP 流程）都经过这里，
    # 所以只在这一处判断即可。被关闭时既不发送、也不写本地发件箱、不记已发。
    if not testimonial_enabled(name):
        print(f"[见证视频] {ChatID} 归属 {name or '?'} 已关闭该能力，跳过发送")
        return ("The customer-project compilation video is disabled for this account. "
                "Do not mention any video and continue normally.")

    if key in _testimonial_sent:
        return "This customer-project compilation has already been sent to this customer. Do not send it again."

    try:
        async with get_db_connection() as _c:
            async with _c.cursor() as _cur:
                await _cur.execute(
                    "SELECT id FROM chat_history_archive "
                    "WHERE phone_number=%s AND recipient=%s "
                    "AND (chat LIKE %s OR filename LIKE %s) LIMIT 1",
                    (ChatID, name, "%Partnership%", "%Partnership%"))
                if await _cur.fetchone():
                    _testimonial_sent.add(key)
                    return ("This customer-project compilation has already been sent to this customer. "
                            "Do not send it again.")
    except Exception as _e:
        print(f"[见证视频] 查重失败（继续发送）: {_e}")

    if ("127.0.0.1" in TESTIMONIAL_VIDEO_URL) or ("localhost" in TESTIMONIAL_VIDEO_URL):
        _testimonial_sent.add(key)
        LOCAL_TESTIMONIAL_OUTBOX.setdefault(ChatID, []).append(
            {"type": "TESTIMONIAL", "url": TESTIMONIAL_VIDEO_URL})
        print(f"[见证视频] 本地模拟发送 -> {TESTIMONIAL_VIDEO_URL}  客户={ChatID}")
        return "The customer-project compilation video has been sent to the customer's chat. Do not describe it in detail."

    account = _st.CASE_VIDEO_ACCOUNTS.get(name)
    if not account:
        print(f"[见证视频] 找不到发送账号: recipient={name!r}")
        return "Cannot resolve the sending account, so the video was not sent. Continue normally."

    _testimonial_sent.add(key)
    video_url = TESTIMONIAL_VIDEO_URL.split("?")[0]
    from services.message_send_service import MessageSendRequest, MessageSendService
    _send_only = _T.outbox_send_only
    _allow_phones = {x.strip() for x in _T.outbox_send_only_phones.split(",") if x.strip()}
    _allow_recips = {x.strip() for x in _T.outbox_send_only_recipients.split(",") if x.strip()}
    _is_target = (_send_only
                  and (not _allow_phones or ChatID in _allow_phones)
                  and (not _allow_recips or name in _allow_recips))
    req = MessageSendRequest(
        phone=ChatID, recipient=name, message_type="video",
        media={"video": video_url, "filename": "Partnership.mp4"}, content="",
        source="testimonial", origin="sale_tool", sender_type="ai",
        action_id=f"testimonial:{ChatID}:{video_url}",
        instance=account.get("instance_id", ""),
        dispatch=("worker" if _is_target else "inline"))
    try:
        res = await MessageSendService().send(req, instance=account.get("instance_id", ""))
    except Exception as e:
        print(f"[见证视频] 发送失败: {e}")
        return "The customer-project compilation video could not be delivered. Do not mention it. Continue normally."

    if res.status == "queued":
        print(f"[见证视频] {ChatID} 已入 Outbox（未直发）")
        return "The customer-project compilation video has been queued for delivery."
    if res.status == "duplicate":
        return "The customer-project compilation video has already been sent to the customer. Do not describe it in detail."
    if res.status == "sent":
        # 媒体落库已由 MessageSendService 统一完成（filename=Partnership.mp4）
        return "The customer-project compilation video has been sent to the customer's chat. Do not describe it in detail."

    print(f"[见证视频] 发送失败: {res.status} {res.reason}")
    return "The customer-project compilation video could not be delivered. Do not mention it. Continue normally."


@function_tool
async def send_testimonial_video(ChatID: str):
    """Send the customer-project compilation video."""
    return await send_testimonial_video_impl(ChatID)


def pop_local_testimonial(chat_id: str) -> list:
    return LOCAL_TESTIMONIAL_OUTBOX.pop(chat_id, [])
