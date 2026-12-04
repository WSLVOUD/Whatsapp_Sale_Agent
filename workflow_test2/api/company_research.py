"""兼容入口：公司背景调研实现已迁到 `services/company_research_service.py`。

Phase 22 §2.4：Service 与 Agent Tool 不再依赖 API 实现模块；
历史调用方仍可通过本模块导入，行为与迁移前一致。
"""
from services.company_research_service import (  # noqa: F401
    RESEARCH_ASYNC,
    research_company,
    research_company_background,
)
