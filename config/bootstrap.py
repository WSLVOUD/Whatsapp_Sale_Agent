"""Phase 29：应用启动统一 Bootstrap。"""
from __future__ import annotations

from dataclasses import dataclass

from config.settings import AppSettings, load_settings, validate_test_isolation


@dataclass(frozen=True)
class BootstrapResult:
    settings: AppSettings


def bootstrap(env=None) -> AppSettings:
    settings = load_settings(env)
    if settings.env in ("test", "testing"):
        validate_test_isolation(settings)
    return settings
