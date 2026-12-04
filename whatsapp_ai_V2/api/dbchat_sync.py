"""Phase 25 · dbchat 客户信息同步路由（从 dbchat 拆出）。"""
import re

from fastapi import APIRouter

from common_func.client_data import get_db_connection
from services.client_infos_service import get_two_days_client_infos

db_sync_router = APIRouter(
    prefix="/db",
    tags=["测试用聊天相关接口"],
    responses={404: {"description": "Not found"}},
)


def extract_user_info(user_info):
    """从 user_info 提取 Name / Email / Website。"""
    result = {"name": None, "email": None, "website": None}
    name_match = re.search(r"Name:\s*([^,]+)", user_info, re.IGNORECASE)
    if name_match:
        result["name"] = name_match.group(1).strip()
    email_match = re.search(r"Email:\s*([^,\s]+)", user_info, re.IGNORECASE)
    if email_match:
        result["email"] = email_match.group(1).strip()
    website_match = re.search(r"Website:\s*([^,]+?)(?:,|$)", user_info, re.IGNORECASE)
    if website_match:
        result["website"] = website_match.group(1).strip()
    return result


@db_sync_router.get("/sync")
async def sync_userinfo():
    try:
        results = await get_two_days_client_infos()

        if len(results) == 0:
            return {"status": "success", "message": "今天没有收到新询盘"}

        success_count = 0
        skip_count = 0
        fail_count = 0
        for client in results:
            user_info = client.get("user_info")
            phone = client.get("phone_number")
            if not phone or not user_info:
                fail_count += 1
                continue
            extracted = extract_user_info(user_info)
            name = extracted.get("name")
            email = extracted.get("email")
            company = extracted.get("company")
            if not name:
                fail_count += 1
                continue
            try:
                from repositories.customer.customer_repository import CustomerRepository
                sync_status = await CustomerRepository(get_db_connection).insert_sync_userinfo(
                    phone, name, email, company)
                if sync_status == "exists_other":
                    skip_count += 1
                else:
                    success_count += 1
            except Exception:
                fail_count += 1

        return {
            "status": "success",
            "message": f"处理完成: 成功 {success_count} 条, 跳过 {skip_count} 条 (recipient不是Mike), 失败 {fail_count} 条"
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}
