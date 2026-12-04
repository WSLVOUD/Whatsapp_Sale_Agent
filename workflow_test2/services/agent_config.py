"""Agent/IFP 共享配置（Phase 29：统一由 Settings 读取）。"""
import pathlib

try:
    import config as _config
    _local = pathlib.Path(__file__).resolve().parents[1] / "config"
    if _local.is_dir() and str(_local) not in _config.__path__:
        _config.__path__.insert(0, str(_local))
except Exception:
    pass

from config.settings import load_settings

_cfg = load_settings().ifp
IFP_RECIPIENTS = {
    x.strip().lower()
    for x in _cfg.recipients.split(",")
    if x.strip()
}
IFP_DEFAULT_RECIPIENT = _cfg.default_recipient
