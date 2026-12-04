"""Phase 25 · legacy client 查询（从 client_data 抽出）。"""
import json

from aiomysql import Error


async def delete_client_by_phone(phone_number: str) -> tuple[bool, str]:
    if not phone_number or not isinstance(phone_number, str):
        return False, "电话号码不能为空且必须为字符串类型"
    try:
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        affected_rows = await LegacyClientRepository().delete_by_phone(phone_number)
        if affected_rows > 0:
            return True, f"成功删除电话号码 {phone_number} 的 {affected_rows} 条记录"
        return False, f"未找到电话号码 {phone_number} 的记录，无需删除"
    except Error as e:
        error_msg = f"数据库操作错误: {str(e)}"
        print(error_msg)
        return False, error_msg


async def query_client_by_phone(phone_number):
    try:
        from repositories.customer.customer_identity_repository import CustomerIdentityRepository
        record = await CustomerIdentityRepository().get_latest_client_info(phone_number)
        if not record:
            return None
        record["user_info"] = record.get("user_info", "") or ""
        project_raw = record.get("project_info")
        if project_raw is not None and project_raw != "":
            if isinstance(project_raw, bytes):
                project_raw = project_raw.decode("utf-8")
            try:
                project_data = json.loads(project_raw)
                if isinstance(project_data, list) and len(project_data) > 0:
                    record["project_info"] = project_data[-1]
                elif isinstance(project_data, dict):
                    record["project_info"] = project_data
                else:
                    record["project_info"] = project_raw
            except json.JSONDecodeError:
                record["project_info"] = project_raw
        else:
            record["project_info"] = None
        return record
    except Exception:
        return None


async def query_card_by_phone(phone_number):
    try:
        from repositories.customer.customer_identity_repository import CustomerIdentityRepository
        return await CustomerIdentityRepository().get_card(phone_number)
    except Exception:
        return None


async def update_client_email_by_phone(phone: str):
    try:
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        affected_rows = await LegacyClientRepository().update_email_by_phone(phone, 0)
        if affected_rows > 0:
            print(f"成功修改{phone}的记录，email字段已设为1（影响行数：{affected_rows}）")
            return True
        print(f"未找到{phone}的记录，或email字段已是1（影响行数：{affected_rows}）")
        return False
    except Error as e:
        print(f"修改数据库失败: {e}")
        return False


async def update_client_locker(phone: str, value: int):
    try:
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        affected_rows = await LegacyClientRepository().update_locker(phone, value)
        return affected_rows > 0
    except Error as e:
        print(f"修改数据库失败: {e}")
        return False


async def get_client_by_phone(phone_number: str):
    try:
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        return await LegacyClientRepository().get_client_info_by_phone(phone_number)
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None


async def customers_tables():
    try:
        from repositories.customer.customer_repository import CustomerRepository
        return await CustomerRepository().list_with_sales()
    except Error as e:
        print(f"查询数据库错误: {e}")
        return []


async def get_recipient_by_phone(phone_number: str):
    try:
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        return await LegacyClientRepository().get_email_recipient_by_phone(phone_number)
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None


async def get_country_by_phone(phone_number: str):
    try:
        from repositories.customer.customer_repository import CustomerRepository
        return await CustomerRepository().get_contact_by_phone(phone_number)
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None
