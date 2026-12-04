"""Phase 25 · sales 兼容数据访问（从 client_data 抽出）。"""
from typing import Optional

from aiomysql import Error


async def get_sales_by_conversation(conversation_id: str):
    try:
        from repositories.customer.sales_repository import SalesRepository
        return await SalesRepository().get_by_conversation(conversation_id)
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None


async def update_sales_info(conversation_id: str, **kwargs):
    try:
        from repositories.customer.sales_repository import SalesRepository
        return await SalesRepository().update_fields(conversation_id, dict(kwargs))
    except Error as e:
        print(f"更新sales表错误: {e}")
        return False


async def check_pushname_exists(phone: str, recipient: str = None):
    try:
        from repositories.customer.sales_repository import SalesRepository
        return await SalesRepository().exists_pushname(phone, recipient)
    except Error:
        return False


async def update_pushname_by_phone(phone: str, pushname: str,
                                   recipient: str = None):
    try:
        from repositories.customer.sales_repository import SalesRepository
        await SalesRepository().update_pushname_pair(phone, pushname, recipient)
        return True
    except Error as e:
        print(f"修改数据库失败: {e}")
        return False


async def insert_sales_record(conversation_id: str,
                              pushname: Optional[str] = None):
    try:
        from repositories.customer.sales_repository import SalesRepository
        return await SalesRepository().insert_record(conversation_id, pushname)
    except Exception as e:
        print(f"插入sales记录失败: {e}")
        return False


async def update_customer_pushname(phone: str, pushname: Optional[str],
                                   recipient: str):
    try:
        if phone.endswith("@c.us"):
            from repositories.customer.customer_repository import CustomerRepository
            status, existing_recipient = await CustomerRepository().update_pushname_if_owner(
                phone, pushname, recipient)
            if status == "updated":
                print(f"更新客户pushname: phone={phone}, pushname={pushname}")
            elif status == "mismatch":
                print(f"跳过更新pushname: 客户{phone}负责人不匹配, 当前负责人={existing_recipient}")
            elif status == "missing":
                print(f"警告: 客户{phone}不存在于customers表")
    except Error as e:
        print(f"更新customers pushname错误: {e}")


async def get_or_create_customer(phone: str, recipient: str,
                                 pushname: Optional[str] = None):
    try:
        from services.customer_identity_service import is_supported_customer_identity
        if not is_supported_customer_identity(phone):
            print(f"获取或创建客户跳过: {phone} 不是可解析的客户号码（@lid/群/非法）")
            return None
        from repositories.customer.customer_repository import CustomerRepository
        repo = CustomerRepository()
        existing = await repo.get_id_by_phone(phone)
        if existing is not None:
            return existing
        return await repo.create(phone, recipient, pushname)
    except Error as e:
        print(f"获取或创建客户错误: {e}")
        return None
