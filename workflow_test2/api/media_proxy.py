"""Phase 27 · 媒体反向代理（只允许 UltraMsg / S3 白名单）。

用途：CRM 在国内，UltraMsg 的 S3 链接常被墙或禁止 iframe 预览；
由 6003 服务端拉取后同源返回，PDF 可内嵌预览，DWG 等直接下载。
"""
from __future__ import annotations

import os
from config.settings import load_settings
import re
from urllib.parse import quote, urlparse

import requests
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse

media_router = APIRouter(
    prefix="/media",
    tags=["media"],
    responses={404: {"description": "Not found"}},
)

_ALLOWED_SUFFIX = (
    ".amazonaws.com", ".ultramsg.com", "ultramsgmedia",
)
_MAX_BYTES = load_settings().misc.media_proxy_max_bytes or (80 * 1024 * 1024)
_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")

# Content-Type → 扩展名。下载时用它补全「没有扩展名」的文件名，
# 否则操作系统无法判断类型，双击就是乱码/用错程序打开。
_MIME_EXT = {
    "application/pdf": "pdf",
    "application/msword": "doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.ms-excel": "xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.ms-powerpoint": "ppt",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/zip": "zip",
    "application/x-rar-compressed": "rar",
    "application/x-7z-compressed": "7z",
    "text/plain": "txt",
    "text/csv": "csv",
    "application/json": "json",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
    "image/bmp": "bmp",
    "image/heic": "heic",
    "image/heif": "heif",
    "video/mp4": "mp4",
    "video/quicktime": "mov",
    "video/webm": "webm",
    "video/x-msvideo": "avi",
    "video/x-matroska": "mkv",
    "video/3gpp": "3gp",
    "audio/ogg": "ogg",
    "audio/opus": "opus",
    "audio/mpeg": "mp3",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/aac": "aac",
    "audio/amr": "amr",
}
_BARE_EXT_RE = re.compile(r"\.[A-Za-z0-9]{1,5}$")


def _with_extension(name: str, ctype: str) -> str:
    """按 Content-Type 给文件名补扩展名；上游已带扩展名时不动。"""
    if _BARE_EXT_RE.search(name or ""):
        return name
    mime = (ctype or "").split(";")[0].strip().lower()
    ext = _MIME_EXT.get(mime)
    if not ext:
        return name
    return f"{name}.{ext}" if name else f"file.{ext}"


def _kind_from_mime(ctype: str) -> str:
    """Content-Type → 前端使用的大类：image / video / audio / pdf / file。

    前端原来只能靠「6 秒内能不能拿到图片/视频元数据」猜类型，
    慢速大文件（比如 5MB 的 mp4）永远猜不出来，就退化成了「文件」卡片。
    """
    mime = (ctype or "").split(";")[0].strip().lower()
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    if mime == "application/pdf":
        return "pdf"
    return "file"


def _check(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="url required")
    p = urlparse(raw)
    if p.scheme != "https":
        raise HTTPException(status_code=400, detail="https only")
    host = (p.hostname or "").lower()
    if p.username or p.password or p.port:
        raise HTTPException(status_code=400, detail="invalid authority")
    if not any(host == s.lstrip(".") or host.endswith(s) for s in _ALLOWED_SUFFIX):
        raise HTTPException(status_code=400, detail="host not allowed")
    if p.path.lower().endswith((".php", ".exe", ".sh", ".js")):
        raise HTTPException(status_code=400, detail="file type not allowed")
    return raw


@media_router.get("/proxy")
async def proxy_media(request: Request, url: str = Query(...), download: int = 0):
    target = _check(url)

    # 支持 Range：浏览器的 PDF 阅读器（以及播放器、断点续传）会先发
    # `Range: bytes=0-` 拿第一块，拿到 206 才能边下边渲染。以前一律返回 200
    # 整包，1.5MB 的 PDF 在国内要下 30 秒，用户看到的就是「点开没反应/只能下载」。
    range_header = request.headers.get("range")
    upstream_headers = {"User-Agent": "phase27-media-proxy"}
    if range_header:
        upstream_headers["Range"] = range_header

    try:
        upstream = requests.get(
            target, stream=True, timeout=(8, 60),
            headers=upstream_headers)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"upstream error: {type(e).__name__}")
    if upstream.status_code in (404, 410):
        upstream.close()
        raise HTTPException(status_code=404, detail="upstream not found")
    if upstream.status_code >= 400 and upstream.status_code != 416:
        upstream.close()
        raise HTTPException(status_code=502, detail=f"upstream {upstream.status_code}")
    length = upstream.headers.get("Content-Length")
    if length and int(length) > _MAX_BYTES:
        upstream.close()
        raise HTTPException(status_code=413, detail="file too large")
    ctype = upstream.headers.get("Content-Type") or "application/octet-stream"
    name = target.split("?")[0].rstrip("/").split("/")[-1] or "file"
    name = _NAME_RE.sub("_", name)[:120] or "file"
    # S3/UltraMsg 的对象名常常是一串哈希，没有扩展名。原样存下来，用户
    # 下载后系统无法判断类型，点开就是乱码/用错程序打开。这里按真实
    # Content-Type 补扩展名（上游没有扩展名或扩展名不对时才补）。
    name = _with_extension(name, ctype)
    disposition = "attachment" if download else "inline"

    def body():
        sent = 0
        try:
            for chunk in upstream.iter_content(64 * 1024):
                if not chunk:
                    continue
                sent += len(chunk)
                if sent > _MAX_BYTES:
                    break
                yield chunk
        finally:
            upstream.close()

    resp_headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
        # 告诉浏览器「这个地址支持分段」，PDF 阅读器/视频播放器才会用 Range 边下边看
        "Accept-Ranges": "bytes",
    }
    for header in ("Content-Range", "Content-Length"):
        upstream_value = upstream.headers.get(header)
        if upstream_value:
            resp_headers[header] = upstream_value

    return StreamingResponse(
        body(), status_code=upstream.status_code, media_type=ctype,
        headers=resp_headers)


@media_router.head("/proxy")
async def proxy_media_meta(url: str = Query(...)):
    """只返回媒体元信息（类型/文件名），不传正文。

    前端用它代替「6 秒超时猜类型」：S3 对象名没有扩展名时，只有这里能
    准确告诉前端这是 video 还是 pdf，避免视频被渲染成「文件」卡片。
    """
    target = _check(url)
    try:
        upstream = requests.head(target, timeout=(8, 20), allow_redirects=True,
                                 headers={"User-Agent": "phase27-media-proxy"})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"upstream error: {type(e).__name__}")
    try:
        if upstream.status_code in (404, 410):
            raise HTTPException(status_code=404, detail="upstream not found")
        if upstream.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"upstream {upstream.status_code}")
        ctype = upstream.headers.get("Content-Type") or "application/octet-stream"
        name = target.split("?")[0].rstrip("/").split("/")[-1] or "file"
        name = _with_extension(_NAME_RE.sub("_", name)[:120] or "file", ctype)
        return Response(
            status_code=200,
            headers={
                "Content-Type": ctype,
                "X-Media-Type": _kind_from_mime(ctype),
                "X-Media-Name": quote(name),
                "Cache-Control": "private, max-age=3600",
                "X-Content-Type-Options": "nosniff",
            })
    finally:
        upstream.close()
