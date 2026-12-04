"""Phase 27 · 单实例任务锁。

同一台主机上同一任务只允许一个进程运行；进程退出自动释放。
用于 Outbox Worker、消息对账等后台任务，防止多进程重复执行。
"""
from __future__ import annotations

import os

try:
    import fcntl
except Exception:  # pragma: no cover - Windows 本地
    fcntl = None


class TaskLock:
    def __init__(self, name: str, directory: str = "/tmp"):
        self.path = os.path.join(directory, f"phase27_{name}.lock")
        self._fh = None

    def acquire(self) -> bool:
        if fcntl is None:
            return True
        try:
            fh = open(self.path, "a+")
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._fh = fh
            return True
        except Exception:
            try:
                fh.close()
            except Exception:
                pass
            return False

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            self._fh.close()
        except Exception:
            pass
        finally:
            self._fh = None


_locks = {}


def acquire(name: str) -> bool:
    lock = _locks.get(name) or TaskLock(name)
    _locks[name] = lock
    return lock.acquire()


def release(name: str) -> None:
    lock = _locks.pop(name, None)
    if lock:
        lock.release()
