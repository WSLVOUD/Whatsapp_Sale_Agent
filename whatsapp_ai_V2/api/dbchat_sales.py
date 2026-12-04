"""Phase 25 · dbchat 销售路由（从 dbchat 拆出）。"""
import os
from typing import Optional

import aiohttp
import httpx
import phonenumbers
from fastapi import APIRouter, Header
from phonenumbers import geocoder

from common_func.client_data import (
    check_pushname_exists,
    get_sales_by_conversation,
    insert_manage_clue,
    insert_sales_record,
    sync_to_customers,
    update_pushname_by_phone,
)
from common_func.pmodels import ClueInsertRequest
from config.settings import load_settings

FOLLOWER_BASE_URL = load_settings().crm.follower_base_url or "http://127.0.0.1:6003"

db_sales_router = APIRouter(
    prefix="/db",
    tags=["测试用聊天相关接口"],
    responses={404: {"description": "Not found"}},
)


@db_sales_router.put("/sales")
async def record_sales(conversation_id: str, clue_data: ClueInsertRequest,
                       x_internal_token: Optional[str] = Header(None)):
    """把客户写入 sales，同时同步 manage_clue 和 customers。"""
    from common_func.internal_token import check_crm_token
    check_crm_token(x_internal_token)
    customer = await get_sales_by_conversation(conversation_id=conversation_id)

    parts = conversation_id.split("+", 1)
    phone = parts[0] if len(parts) > 0 else conversation_id
    recipient = parts[1] if len(parts) > 1 else ""

    if customer:
        return {"status": "success", "message": "已经存在记录"}

    await insert_sales_record(conversation_id=conversation_id)
    country_name = "解析失败"
    try:
        clean_number = phone.split("@")[0]
        parsed_number = phonenumbers.parse(f"+{clean_number}", None)
        country_name = geocoder.description_for_number(parsed_number, "zh")
    except Exception as e:
        print(f"处理号码时发生未知错误，phone: {phone}, 错误: {e}")

    await insert_manage_clue(data=clue_data)
    await sync_to_customers(phone=phone, recipient=recipient, country=country_name)

    try:
        if recipient:
            async with aiohttp.ClientSession() as session:
                notify_data = {
                    "phone": phone,
                    "recipient": recipient,
                    "conversation_id": conversation_id,
                }
                async with session.post(
                    f"{FOLLOWER_BASE_URL}/follower/notify_new_customer",
                    json=notify_data,
                    timeout=aiohttp.ClientTimeout(total=2),
                ) as resp:
                    if resp.status == 200:
                        print(f"已推送新客户通知: {phone} → {recipient}")
                    else:
                        print(f"新客户通知失败: {resp.status}")
    except Exception as e:
        print(f"新客户通知异常(不影响主流程): {str(e)}")

    return {"status": "success", "message": "成功记录该客户到sales并同步到customers"}


@db_sales_router.put("/sales_name")
async def update_name(phone: str, instanceid: str, token: str, recipient: str,
                      x_internal_token: Optional[str] = Header(None)):
    from common_func.internal_token import check_crm_token
    check_crm_token(x_internal_token)
    has_name = await check_pushname_exists(phone=phone, recipient=recipient)
    if has_name:
        return {"code": 200, "message": "数据库中已存在客户名称，无需更新"}

    from common_func.ultramsg_provider import lookup_contact_async

    try:
        data = await lookup_contact_async(instanceid, token, phone)
        name = (data.get("pushname") or "").strip()
        if not name:
            name = (data.get("name") or "").strip()
        if not name:
            return {"code": 400, "message": "第三方接口未返回客户名称"}

        update_success = await update_pushname_by_phone(
            phone=phone, pushname=name, recipient=recipient)
        if update_success:
            return {"code": 200, "message": "Success", "data": data}
        return {"code": 500, "message": "数据库更新失败"}
    except httpx.TimeoutException:
        return {"code": 504, "message": "Request timeout"}
    except httpx.HTTPStatusError as e:
        return {"code": e.response.status_code, "message": f"HTTP error: {str(e)}"}
    except Exception as e:
        return {"code": 500, "message": f"Internal error: {str(e)}"}
