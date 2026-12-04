"""媒体文件名归一化（Phase 35）。

背景：`chat_history_archive.filename` 大量为空（UltraMsg 回调通常不带文件名），
但文件名往往就写在消息正文的第二行 —— 我们发文件时把文件名当说明文字带过去，
客户发文件时 n8n 也把 filename 拼在地址后面：

    https://s3.../b9c72ba5...
    Smart WhiteBoard Omni-T3&T3C_55 to 98_V3.5.pdf

前端读取时已经会从说明文字还原名字；这里在**入库时**做同样的归一化，
让数据库本身也是对的（`/follower/file_name`、AI 工具、导出、n8n 都能直接用）。

边界：
* 只认「长得像文件名」的说明文字（已知扩展名、单行、长度受限、不是 URL）；
* 说明文字是普通句子/中文备注时不写，避免把「这是我们的报价单」当文件名；
* 图片/视频/语音通常没有文件名，这里不会凭空造名字。
"""
from __future__ import annotations

import re

# 与前端 utils.js 的 MEDIA_NAME_EXT 保持同一份扩展名白名单
_MEDIA_EXTS = (
    "pdf", "xls", "xlsx", "doc", "docx", "ppt", "pptx", "zip", "rar", "7z",
    "txt", "csv", "json", "dwg", "dxf", "step", "stp", "igs", "iges", "skp",
    "jpg", "jpeg", "png", "gif", "webp", "bmp", "heic",
    "mp4", "mov", "avi", "mkv", "webm", "m4v", "3gp",
    "ogg", "opus", "oga", "mp3", "m4a", "wav", "aac", "amr",
)
_NAME_EXT_RE = re.compile(
    r"\.(?:" + "|".join(_MEDIA_EXTS) + r")$", re.IGNORECASE)
# n8n 会给文档类补一个 "[document] " 前缀，它不是文件名的一部分
_NAME_PREFIX_RE = re.compile(
    r"^\s*\[(document|file|image|video|audio|voice|ptt|sticker|文档|文件|图片|视频|语音)\]\s*",
    re.IGNORECASE)
_MAX_NAME_LEN = 120


def looks_like_filename(text: str) -> bool:
    """这段文字是不是一个文件名（而不是一句话 / URL）。"""
    raw = _NAME_PREFIX_RE.sub("", str(text or "")).strip()
    if not raw or len(raw) > _MAX_NAME_LEN:
        return False
    if "\n" in raw or "\r" in raw:
        return False
    if raw.lower().startswith(("http://", "https://")):
        return False
    return bool(_NAME_EXT_RE.search(raw))


def filename_from_chat(chat: str) -> str:
    """从消息正文第二行取文件名；取不到返回空串。"""
    text = str(chat or "")
    if "\n" not in text:
        return ""
    caption = text.split("\n", 1)[1].strip()
    if not looks_like_filename(caption):
        return ""
    return _NAME_PREFIX_RE.sub("", caption).strip()[:255]
