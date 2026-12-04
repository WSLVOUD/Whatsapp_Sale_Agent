"""Phase 25 · 发送审计（JSONL，脱敏，不记录正文）。"""
import json
import os
from config.settings import load_settings
from datetime import datetime

_DEFAULT_PATH = os.path.join("logs", "send_audit.jsonl")


def _path() -> str:
    return load_settings().misc.send_audit_file or _DEFAULT_PATH


def _mask(value: str) -> str:
    s = str(value or "")
    return "***" + s[-4:] if len(s) > 4 else "***"


def record(*, phone: str, recipient: str, source: str, mode: str,
           ok: bool, info: str, text_len: int) -> None:
    entry = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "phone": _mask(phone),
        "recipient": recipient,
        "source": source,
        "mode": mode,
        "ok": bool(ok),
        "info": info,
        "text_len": int(text_len),
    }
    path = _path()
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[send-audit] 写入失败（忽略）: {type(e).__name__}: {e}")
