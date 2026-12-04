"""Phase 25 · email_manage / new_client 兼容入口（从 client_data 抽出）。"""
from datetime import datetime
from typing import Dict, List


async def insert_email_record(phone_number: str, recipient: str = None):
    try:
        from repositories.email_repository import EmailRepository
        send_time = datetime.now()
        await EmailRepository().insert_record(phone_number, recipient, send_time)
        return True
    except Exception as e:
        print(f"插入邮件记录失败: {e}")
        return False


async def insert_NewClient(phone_number: str):
    try:
        from repositories.customer.customer_repository import CustomerRepository
        await CustomerRepository().insert_legacy_new_client(phone_number)
        return True
    except Exception:
        return False


async def query_mails_by_recipient(recipient_email: str) -> List[Dict]:
    try:
        from repositories.email_repository import EmailRepository
        return await EmailRepository().find_by_email(recipient_email)
    except Exception as e:
        print(f"查询邮件失败: {e}")
        return []
