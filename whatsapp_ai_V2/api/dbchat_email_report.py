"""Phase 25 · /db/email 日报路由（从 dbchat 抽出）。"""
from datetime import datetime

from fastapi import APIRouter

db_email_report_router = APIRouter(
    prefix="/db",
    tags=["测试用聊天相关接口"],
    responses={404: {"description": "Not found"}},
)


@db_email_report_router.post("/email")
async def daily_email():
    """发送每日邮件并记录到 email_manage，公平分配给业务员。"""
    from api import dbchat as _d
    from distributor import email_distributor

    try:
        results = await _d.get_two_days_client_infos()
        if len(results) == 0:
            return {
                "status": "success",
                "message": "今天没有收到新询盘",
                "data": {"total_clients": 0, "sent_count": 0,
                         "distribution_details": []},
            }

        sent_count = 0
        distribution_details = []
        failed_clients = []
        from config.settings import load_settings
        base_url = load_settings().crm.base_url

        for client in results:
            if client["email"] == 0 and client["phone_number"].endswith("c.us"):
                phone_number = client.get("phone_number", "")
                try:
                    confirm_url = (
                        f"{base_url}/db/email/confirm?phone_number={phone_number}")
                    html_content = _d.EMAIL_HTML_TEMPLATE_WITH_CONFIRM.format(
                        phone_number=phone_number,
                        user_info=client.get("user_info", "暂时未获取客户信息"),
                        project_info=str(client.get("project_info", "暂时未获取项目信息")),
                        chat_history=client["chat_history"],
                        confirm_url=confirm_url,
                    )

                    if client["web"] == "isemc":
                        if client["phone_number"].startswith("62"):
                            business_email = "crystal.zhang@isemc.com"
                            recipient_name = "crystal.zhang"
                            is_special_case = True
                            special_reason = "印尼号码"
                            record = await _d.get_recipient_by_phone(phone_number=phone_number)
                            if not record:
                                await _d.insert_email_record(phone_number, recipient_name)
                            await _d.update_client_email_by_id(record_id=client["id"], value=1)
                        else:
                            record = await _d.get_recipient_by_phone(phone_number=phone_number)
                            if record:
                                business_email = record.get("recipient") + "@isemc.com"
                                recipient_name = record.get("recipient")
                                is_special_case = False
                                special_reason = None
                                await _d.update_client_email_by_id(record_id=client["id"], value=1)
                            else:
                                business_email = email_distributor.get_next_business_email()
                                recipient_name = business_email.split("@")[0]
                                is_special_case = False
                                special_reason = None
                                await _d.insert_email_record(phone_number, recipient_name)
                                await _d.update_client_email_by_id(record_id=client["id"], value=1)
                        receivers = [business_email, "info@isemc.com"]
                        subject = f"isemc询盘-客户{phone_number}"
                        web_source = "isemc"
                    elif client["web"] == "wiliang":
                        if client["phone_number"].startswith("62"):
                            business_email = "crystal.zhang@isemc.com"
                            recipient_name = "crystal.zhang"
                            is_special_case = True
                            special_reason = "印尼号码"
                            record = await _d.get_recipient_by_phone(phone_number=phone_number)
                            if not record:
                                await _d.insert_email_record(phone_number, recipient_name)
                            await _d.update_client_email_by_id(record_id=client["id"], value=1)
                        else:
                            record = await _d.get_recipient_by_phone(phone_number=phone_number)
                            if record:
                                business_email = record.get("recipient") + "@isemc.com"
                                recipient_name = record.get("recipient")
                                is_special_case = False
                                special_reason = None
                                await _d.update_client_email_by_id(record_id=client["id"], value=1)
                            else:
                                business_email = email_distributor.get_next_business_email()
                                recipient_name = business_email.split("@")[0]
                                is_special_case = False
                                special_reason = None
                                await _d.insert_email_record(phone_number, recipient_name)
                                await _d.update_client_email_by_id(record_id=client["id"], value=1)
                        receivers = [business_email, "info@wiliang.com"]
                        subject = f"wiliang询盘-客户{phone_number}"
                        web_source = "wiliang"
                    else:
                        failed_clients.append({
                            "phone_number": phone_number,
                            "web_source": client.get("web", "unknown"),
                            "reason": "未知的web来源",
                        })
                        continue

                    _d.send_exmail(
                        sender=_d.SENDER_EMAIL,
                        password=_d.SENDER_PASSWORD,
                        receivers=receivers,
                        subject=subject,
                        content=html_content,
                        content_type="html",
                        attachments=_d.ATTACHMENTS,
                    )
                    sent_count += 1
                    distribution_details.append({
                        "phone_number": phone_number,
                        "web_source": web_source,
                        "assigned_to": recipient_name,
                        "assigned_email": business_email,
                        "cc_emails": receivers[1:] if len(receivers) > 1 else [],
                        "subject": subject,
                        "is_special_case": is_special_case,
                        "special_reason": special_reason,
                        "send_status": "success",
                        "send_time": datetime.now().isoformat(),
                    })
                except Exception as e:
                    failed_clients.append({
                        "phone_number": phone_number,
                        "web_source": client.get("web", "unknown"),
                        "reason": f"发送失败: {str(e)}",
                        "assigned_to": recipient_name if "recipient_name" in locals() else None,
                    })
                    continue

        stats = email_distributor.get_stats()
        response_data = {
            "status": "success",
            "message": f"成功发送{sent_count}封邮件，失败{len(failed_clients)}封",
            "data": {
                "total_clients": len(results),
                "sent_count": sent_count,
                "failed_count": len(failed_clients),
                "distribution_stats": stats,
                "distribution_details": distribution_details,
                "failed_details": failed_clients if failed_clients else None,
            },
        }
        if failed_clients:
            response_data["warning"] = (
                f"有{len(failed_clients)}个客户邮件发送失败，请检查日志")
        return response_data
    except Exception as e:
        return {
            "status": "error",
            "message": f"发送邮件错误: {str(e)}",
            "data": {"total_clients": 0, "sent_count": 0,
                     "distribution_details": []},
        }
