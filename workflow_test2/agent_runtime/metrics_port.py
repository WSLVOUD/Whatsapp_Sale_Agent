"""Phase 30：AI Gate 指标端口。"""
from __future__ import annotations


class MetricsPort:
    def record(self, reason: str, phone: str = "", recipient: str = "",
               extra: str = "") -> None:
        from services.gate_metrics import record
        try:
            record(reason, phone, recipient, extra=extra)
        except TypeError:
            record(reason, phone, recipient)
