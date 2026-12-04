"""Phase 25 · Follow System 客户编辑/公司调研接口（从 follow_system_service 抽出）。"""

from dbmysql.pmodels import UpdateCustomerInfoRequest
from services.follow_company import extract_company_from_user_info
from services.follow_data_access import (
    get_company_research,
    get_user_info_by_phone,
    update_customer_info,
)


async def impl_update_client_info_endpoint(data: UpdateCustomerInfoRequest):
    success = await update_customer_info(
        phone=data.phone, email=data.email, company=data.company,
        pushname=data.pushname, project_info=data.project_info,
        country=data.country)
    if success:
        return {"state": "success", "message": "客户信息已更新"}
    return {"state": "failed", "message": "数据库更新失败"}


async def impl_read_company_research(
    phone: str  = "",
):
    data = await get_company_research(phone)
    if not data:
        return {"state": "empty", "message": "暂无该客户的公司调研记录", "data": None}
    return {"state": "success", "data": data}


async def impl_run_company_research(
    phone: str  = "",
    company: str  = "",
    website: str  = "",
    force: bool  = False,
):
    from services.company_research_service import research_company

    company = (company or "").strip()
    website = (website or "").strip()
    if not company or not website:
        record = await get_user_info_by_phone(phone) or {}
        db_company, db_website = extract_company_from_user_info(record.get("user_info"))
        company = company or db_company
        website = website or db_website

    if not company and not website:
        return {"state": "failed", "message": "没有可用的公司名，请先填写或让 AI 问到公司名"}

    result = await research_company(
        phone=phone, company=company, website=website, force=force)
    if not result.get("ok"):
        return {"state": "failed", "message": result.get("error", "搜索失败")}
    return {"state": "success", "data": result.get("data")}
