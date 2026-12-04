"""Phase 10 Batch 7：日志敏感信息脱敏工具。"""
import re

_TOKEN_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+")
_KV_RE = re.compile(r"(?i)(token|api[_-]?key|password|secret)=([^&\s]+)")
_PHONE_RE = re.compile(r"(\+?\d{2,4})\d{4,8}(\d{2,4})")


def mask_token(value: str) -> str:
    s = str(value or "")
    s = _TOKEN_RE.sub(r"\1***", s)
    return _KV_RE.sub(r"\1=***", s)


def mask_phone(value: str) -> str:
    return _PHONE_RE.sub(r"\1****\2", str(value or ""))


def mask_email(value: str) -> str:
    s = str(value or "")
    if "@" not in s:
        return s
    name, domain = s.split("@", 1)
    return (name[:1] + "***@" + domain) if name else "***@" + domain


def mask_authorization(value: str) -> str:
    s = str(value or "")
    if s.lower().startswith("bearer "):
        return "Bearer ***"
    return mask_token(s)


def mask_url(value: str) -> str:
    s = str(value or "")
    return re.sub(r"(?i)([?&](?:token|key|password|secret)=)[^&]+", r"\1***", s)
