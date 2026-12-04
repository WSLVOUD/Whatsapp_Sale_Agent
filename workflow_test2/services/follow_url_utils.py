"""Phase 25 · URL/文件类型工具（从 follow_system_service 抽出）。"""
import ipaddress
import urllib.parse


def _is_public_http_url(url: str) -> bool:
    try:
        p = urllib.parse.urlparse((url or "").strip())
    except Exception:
        return False
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        ip = ipaddress.ip_address(p.hostname)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    except ValueError:
        if p.hostname.lower() in ("localhost",):
            return False
    return True


def _sniff_file_type(path: str) -> str:
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except Exception:
        return ""
    if head.startswith(b"\xff\xd8\xff"):
        return "image"
    if head.startswith(b"\x89PNG") or head.startswith(b"GIF8"):
        return "image"
    if head.startswith(b"RIFF") and b"WEBP" in head:
        return "image"
    if head.startswith(b"%PDF"):
        return "document"
    if b"ftyp" in head[:12] or head.startswith(b"\x1aE\xdf\xa3"):
        return "video"
    return ""
