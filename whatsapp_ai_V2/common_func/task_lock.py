"""Phase 27 · 6001 单实例任务锁。"""
from __future__ import annotations

import os

try:
    import fcntl
except Exception:  # pragma: no cover
    fcntl = None

_locks = {}


def acquire(name: str, directory: str = "/tmp") -> bool:
    if fcntl is None:
        return True
    path = os.path.join(directory, f"phase27_{name}.lock")
    fh = None
    try:
        fh = open(path, "a+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        _locks[name] = fh
        return True
    except Exception:
        try:
            if fh:
                fh.close()
        except Exception:
            pass
        return False


def release(name: str) -> None:
    fh = _locks.pop(name, None)
    if not fh:
        return
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()
    except Exception:
        pass
