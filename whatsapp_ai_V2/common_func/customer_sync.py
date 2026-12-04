"""Phase 25 · CRM customers 同步（从 client_data 抽出）。"""
from typing import Optional

import aiomysql
from aiomysql import Error

from common_func.client_data_utils import canonical_recipient
from common_func.db_infra import get_db_connection


async def sync_to_customers(phone: str, recipient: str, country,
                            pushname: Optional[str] = None):
    if pushname:
        pushname = str(pushname)[:70]
    recipient = canonical_recipient(recipient)
    if not recipient:
        print(f"同步customers失败: phone={phone} 缺少业务账号")
        return "error"
    from services.customer_identity_service import is_supported_customer_identity
    _is_lid = str(phone or "").strip().lower().endswith("@lid")
    if not is_supported_customer_identity(phone) and not _is_lid:
        print(f"同步customers跳过: {phone} 不是可解析的客户号码（@lid/群/非法）")
        return "skipped"
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
                    "VALUES (%s, %s)", (phone, recipient))
                await cursor.execute(
                    "SELECT id, recipient FROM customers WHERE phone_number = %s",
                    (phone,))
                existing_customer = await cursor.fetchone()

                if not existing_customer:
                    from repositories.crm_customer_write_repository import insert_whatsapp_customer
                    await insert_whatsapp_customer(
                        cursor, phone, recipient, pushname, country)
                    await connection.commit()
                    print(f"新客户已进入CRM: phone={phone}, recipient={recipient}")
                    return "created"

                existing_recipient = existing_customer.get("recipient")
                if (canonical_recipient(existing_recipient or "") == recipient
                        or existing_recipient == "Mike"):
                    from repositories.crm_customer_write_repository import update_whatsapp_customer
                    await update_whatsapp_customer(
                        cursor, phone, recipient, pushname)
                    await connection.commit()
                    print(f"更新客户记录: phone={phone}, pushname={pushname}")
                    return "updated"

                await connection.commit()
                print(f"已关联额外业务账号: 客户{phone}, 原负责人={existing_recipient}, 当前销售={recipient}")
                return "linked"
    except Error as e:
        print(f"同步customers表错误: {e}")
        return "error"


async def update_client_business_card(phone: str, consultant: str):
    try:
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        affected_rows = await LegacyClientRepository().update_business_card(
            phone, consultant)
        return affected_rows > 0
    except Error:
        return False
