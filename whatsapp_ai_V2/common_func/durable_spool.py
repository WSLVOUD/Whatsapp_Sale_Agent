"""Phase 17.3 · durable_shadow 失败补偿（本地磁盘 spool）。

为什么不用数据库表：durable_event 本身失败通常就是 MySQL 不可用，若补偿记录
也写同一个库，会出现"主记录失败 → 补偿也失败"的循环。这里把补偿事件落到
**本机磁盘**（独立于 MySQL/Redis），由 `durable_worker` 的补偿循环重放：

    n8n durable_shadow 失败
      → POST /db/durable_fallback
      → spool/<event_key>.json（fsync 后返回 202）
      → durable compensation worker 重放 durable_event
      → 成功删除 spool 文件；失败按指数退避；超过上限转 dlq/ 供人工恢复

幂等：spool 以 durable_event 的 event_key 命名；`durable_event` 本身是
`INSERT IGNORE`，重复重放不会产生第二条 inbox 事件。

注意：这是磁盘级补偿，不是分布式队列；单机磁盘损坏/写满仍会丢补偿记录，
报告 §风险 中明确记录。
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from datetime import datetime, timezone
from typing import Optional

from config.settings import load_settings

ENABLED = load_settings().durable.spool_enabled
MAX_ATTEMPTS = load_settings().durable.spool_max_attempts
RETRY_BASE = load_settings().durable.spool_retry_base
RETRY_MAX = load_settings().durable.spool_retry_max
LEASE_SECONDS = load_settings().durable.spool_lease_seconds


def spool_dir() -> str:
    configured = load_settings().durable.spool_dir
    return configured or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "spool", "durable_fallback")


def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def _path(event_key: str) -> str:
    safe = "".join(ch for ch in str(event_key or "") if ch.isalnum() or ch in "_-")
    if not safe:
        raise ValueError("event_key required")
    return os.path.join(spool_dir(), f"{safe}.json")


def _atomic_write(path: str, data: dict) -> None:
    _ensure_dir(os.path.dirname(path))
    fd, tmp = tempfile.mkstemp(prefix=".spool-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        try:
            dir_fd = os.open(os.path.dirname(path), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def append(payload: dict, event_key: str) -> dict:
    """幂等落盘。已存在时直接返回原记录（不覆盖 attempts）。"""
    path = _path(event_key)
    if os.path.exists(path):
        return read(event_key) or {}
    now = datetime.now(timezone.utc).isoformat()
    row = {
        "event_key": event_key,
        "payload": payload,
        "status": "pending",
        "attempts": 0,
        "created_at": now,
        "updated_at": now,
        "next_attempt_at": 0,
        "last_error": "",
        "lease_until": 0,
    }
    _atomic_write(path, row)
    return row


def read(event_key: str) -> Optional[dict]:
    try:
        with open(_path(event_key), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except Exception:
        return None


def list_rows(status: Optional[str] = None) -> list[dict]:
    d = spool_dir()
    if not os.path.isdir(d):
        return []
    out = []
    for name in sorted(os.listdir(d)):
        if not name.endswith(".json") or name.startswith("."):
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                row = json.load(f)
        except Exception:
            continue
        if status and row.get("status") != status:
            continue
        out.append(row)
    return out


def due_rows(now: Optional[float] = None, limit: int = 20) -> list[dict]:
    now = time.time() if now is None else now
    rows = []
    for row in list_rows():
        if row.get("status") != "pending":
            continue
        if float(row.get("next_attempt_at") or 0) > now:
            continue
        if float(row.get("lease_until") or 0) > now:
            continue
        rows.append(row)
        if len(rows) >= limit:
            break
    return rows


def claim(event_key: str) -> Optional[dict]:
    """软租约：多 worker 同时读取时，后到者跳过（进程崩溃后租约到期可重试）。"""
    row = read(event_key)
    if not row or row.get("status") != "pending":
        return None
    now = time.time()
    if float(row.get("lease_until") or 0) > now or float(row.get("next_attempt_at") or 0) > now:
        return None
    row["lease_until"] = now + LEASE_SECONDS
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    _atomic_write(_path(event_key), row)
    return row


def complete(event_key: str) -> None:
    try:
        os.unlink(_path(event_key))
    except FileNotFoundError:
        pass


def backoff_seconds(attempts: int) -> int:
    try:
        n = max(0, int(attempts) - 1)
    except Exception:
        n = 0
    return min(RETRY_MAX, RETRY_BASE * (2 ** min(n, 6)))


def fail(event_key: str, error: str) -> dict:
    row = read(event_key) or {"event_key": event_key, "payload": {}, "attempts": 0}
    attempts = int(row.get("attempts") or 0) + 1
    now = time.time()
    row["attempts"] = attempts
    row["last_error"] = str(error)[:2000]
    row["lease_until"] = 0
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    if attempts >= MAX_ATTEMPTS:
        row["status"] = "dlq"
        row["next_attempt_at"] = 0
    else:
        row["status"] = "pending"
        row["next_attempt_at"] = now + backoff_seconds(attempts)
    _atomic_write(_path(event_key), row)
    return row


def requeue(event_key: str) -> bool:
    """DLQ 显式恢复：attempts 清零、立即可重试。"""
    row = read(event_key)
    if not row:
        return False
    row.update(status="pending", attempts=0, lease_until=0, next_attempt_at=0,
               last_error="")
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    _atomic_write(_path(event_key), row)
    return True


def stats() -> dict:
    out = {"pending": 0, "dlq": 0, "total": 0}
    for row in list_rows():
        out["total"] += 1
        status = row.get("status") or "pending"
        if status in out:
            out[status] += 1
    return {"enabled": ENABLED, "dir": spool_dir(), **out}
