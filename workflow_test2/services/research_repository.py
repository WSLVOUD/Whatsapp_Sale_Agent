"""Phase 31 · 兼容入口（已迁移到 `dbmysql.repositories.company_research_repository`）。"""
from dbmysql.repositories.company_research_repository import (  # noqa: F401
    get_company_research,
    save_company_research,
    query_customers,
    get_contact_name,
    get_customer_country,
)

__all__ = [
    "get_company_research", "save_company_research", "query_customers",
    "get_contact_name", "get_customer_country",
]
