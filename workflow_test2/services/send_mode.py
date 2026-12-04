"""Phase 26/28 · 发送模式：默认 DRY_RUN，非法值也按 DRY_RUN。"""
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

MODE_LIVE = "LIVE"
MODE_DRY_RUN = "DRY_RUN"


def message_mode() -> str:
    from config.settings import load_settings
    value = load_settings().message.mode
    return value if value in (MODE_LIVE, MODE_DRY_RUN) else MODE_DRY_RUN


def is_dry_run() -> bool:
    return message_mode() == MODE_DRY_RUN
