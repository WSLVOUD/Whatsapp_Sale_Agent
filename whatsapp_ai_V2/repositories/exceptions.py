"""6001 · Repository 层领域异常。

Phase 21 §5.1/§5.3：Repository 只负责数据访问，不依赖 FastAPI、
不抛 ``HTTPException``。记录不存在等数据访问语义用这里的异常表达，
由 Service / 兼容层 / API 层映射为原有 HTTP 响应（detail 文案保持不变）。
"""
from __future__ import annotations


class RepositoryError(Exception):
    """Repository 层异常基类。"""


class EntityNotFoundError(RepositoryError):
    """按主键/唯一键查询或更新时记录不存在。"""

    def __init__(self, entity: str, key, detail: str = ""):
        self.entity = entity
        self.key = key
        self.detail = detail or f"未找到 {entity}（{key}）"
        super().__init__(self.detail)


class DuplicateRecordError(RepositoryError):
    """唯一键冲突。"""


class ConcurrencyConflictError(RepositoryError):
    """乐观锁/版本号冲突或并发写入失败。"""
