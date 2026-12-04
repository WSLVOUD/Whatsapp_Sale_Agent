"""Phase 27 · 业务员 → UltraMsg 账号映射（无业务依赖）。"""
import pathlib

try:
    import config as _config
    _local = pathlib.Path(__file__).resolve().parents[1] / "config"
    if _local.is_dir() and str(_local) not in _config.__path__:
        _config.__path__.insert(0, str(_local))
except Exception:
    pass
from config.settings import load_settings

_W = load_settings().whatsapp

CASE_VIDEO_ACCOUNTS = {
    "elian.zhu": {"instance_id": "instance165793",
                  "ultramsg_token": _W.token_elian},
    "johnny": {"instance_id": "instance180338",
               "ultramsg_token": _W.token_johnny},
    "flori.fan": {"instance_id": "instance186910",
                  "ultramsg_token": _W.token_flori},
    "ethan.dai": {"instance_id": "instance163251",
                  "ultramsg_token": _W.token_ethan},
    "sam": {"instance_id": "instance195048",
            "ultramsg_token": _W.token_sam},
}
