"""Phase 15.5 · client_data 纯工具函数。

从 `common_func/client_data.py` 抽出，全部满足：无数据库、无网络、无全局副作用。
`client_data.py` 保留同名包装并委托到这里，历史调用方无需改动。

注意：这里只放纯函数；轮询推进、消息写入、客户画像写入等有 DB/事务语义的
逻辑仍留在 `client_data.py`，不要往本文件搬。
"""
from datetime import datetime, timedelta, timezone


# ==================== 业务员显示名 / 账号归一化 ====================

_SENDER_NAMES = {
    "elian": "Elian",
    "elian.zhu": "Elian",
    "ethan": "Ethan",
    "ethan.dai": "Ethan",
    "flori": "Flori",
    "flori.fan": "Flori",
    "johnny": "Johnny",
    "sam": "Sam",
}


_RECIPIENT_ALIASES = {
    "elian": "elian.zhu",
    "elian zhu": "elian.zhu",
    "ethan": "ethan.dai",
    "ethan dai": "ethan.dai",
    "flori": "flori.fan",
    "flori fan": "flori.fan",
    "sam": "sam",
    "johnny": "johnny",
}


def canonical_recipient(recipient: str) -> str:
    value = (recipient or "").strip()
    return _RECIPIENT_ALIASES.get(value.lower(), value.lower())


def outbound_sender_name(recipient: str) -> str:
    """Resolve the visible outbound sender from the account owner."""
    owner = (recipient or "").strip()
    if not owner:
        return ""
    return _SENDER_NAMES.get(owner.lower(), owner.split(".", 1)[0].title())


# ==================== 时间戳格式化 ====================

def timestamp_to_datetime(timestamp, target_timezone=8):
    """把 Unix 秒级时间戳转成指定时区的 `YYYY-MM-DD HH:MM:SS` 字符串。

    保留原实现的容错行为：失败返回 `转换失败：<原因>`，不抛异常。
    """
    try:
        utc_dt = datetime.fromtimestamp(timestamp, tz=timezone.utc)
        target_tz = timezone(timedelta(hours=target_timezone))
        local_dt = utc_dt.astimezone(target_tz)
        return local_dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception as e:
        return f"转换失败：{str(e)}"


# ==================== 轮询名单归一化 ====================

def poll_base(recipient: str) -> str:
    """把 CRM 里的业务员名归一化成 POLL_ORDER 里的写法。

    'ethan.dai' -> 'ethan'   'elian.zhu' -> 'elian'
    'flori.fan' -> 'flori'   'johnny'    -> 'johnny'   'Sam' -> 'sam'
    'Ethan Dai' -> 'ethan'   'elian zhu' -> 'elian'
    """
    r = (recipient or "").strip().lower()
    r = r.replace(".", " ").split("@")[0]
    return r.split()[0] if r.split() else ""


def is_poll_sales(recipient: str, poll_sales: set) -> bool:
    """业务员是否在轮询名单里（前缀匹配，兼容姓名写法）。"""
    rec = poll_base(recipient)
    if not rec:
        return True     # 查不到归属时不拦截，交给前面的文案判断
    return any(rec == p or rec.startswith(p) for p in poll_sales)


# ==================== 引用消息展示 ====================

_QUOTE_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic")
_QUOTE_VIDEO_EXTS = (".mp4", ".mov", ".webm", ".3gp", ".mkv", ".avi")
_QUOTE_AUDIO_EXTS = (".ogg", ".mp3", ".m4a", ".wav", ".opus", ".aac")


def quote_url(chat):
    """取消息正文里的链接（第一行），去掉 'ai: ' / 'user: ' 前缀。"""
    text = str(chat or "").strip()
    if not text:
        return ""
    first = text.split("\n", 1)[0].strip()
    low = first.lower()
    for prefix in ("ai:", "user:", "assistant:"):
        if low.startswith(prefix):
            first = first[len(prefix):].strip()
            break
    return first


def quote_media_label(chat, filename):
    """只给图片/视频/语音打标签；文档返回空串，交给文件名分支处理。"""
    url = quote_url(chat)
    hay = (url + " " + str(filename or "")).lower().split("?")[0].split("#")[0]
    hay = hay.rstrip(" .,);")
    if hay.endswith(_QUOTE_IMAGE_EXTS):
        return "图片"
    if hay.endswith(_QUOTE_VIDEO_EXTS):
        return "视频"
    if hay.endswith(_QUOTE_AUDIO_EXTS):
        return "语音"
    return ""
