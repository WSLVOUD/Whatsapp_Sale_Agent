"""Phase 31 · Outbox 数据访问门面（供发送编排层使用）。

只转发 `dbmysql.outbox` 的公开 API，不改变入队/状态语义。
"""
from __future__ import annotations

from dbmysql.outbox import (  # noqa: F401
    enqueue, mark, get, mark_retry_wait, mark_sent_record_failed,
)

__all__ = ["enqueue", "mark", "get", "mark_retry_wait", "mark_sent_record_failed"]
