"""邮件 → 客户资料 / 项目信息（自动总结写入右栏）

业务背景：
    客户常常用邮件发 RFQ（尺寸、点间距、安装方式、送货地点、税/清关…），
    这些内容以前只留在邮件正文里，CRM 右侧「客户资料 / 项目信息」还是空的。
    这里用模型把邮件正文压成结构化信息，写进 client_infos（右侧那两栏读的就是它）。

写入规则：
    · 只补空字段，不覆盖业务员已经手填的内容
    · project_info 保留原有 details，把新总结「追加」进去（同一条不重复追加）
    · 项目信息格式与 AI 工具 update_info 一致：{"details": "...", "follow_time": "YYYY-MM-DD"}
"""

import json
import os
from datetime import datetime

import aiomysql
from openai import OpenAI

from dbmysql.caozuo import get_db_connection
from config.settings import load_settings

_S = load_settings().research
_client = None

# Phase 15.7：邮件总结写库使用进程级共享 CrmClient（测试仍可覆盖本模块变量）。
_CRM_CLIENT = None


def _get_crm_client():
    global _CRM_CLIENT
    if _CRM_CLIENT is None:
        from clients.crm_client import get_shared_crm_client
        _CRM_CLIENT = get_shared_crm_client()
    return _CRM_CLIENT


def _llm():
    global _client
    if _client is None:
        _client = OpenAI(api_key=_S.openai_api_key,
                         base_url=_S.openai_api_base)
    return _client


_PROMPT = """You extract structured sales information from a customer email.

Return ONLY a JSON object, no prose, no markdown. Keys (use "" when unknown):
{
  "name": "customer contact name",
  "company": "company name",
  "email": "sender email",
  "country": "country/city of the project",
  "product": "LED / LCD / IFP / Video Wall / controller / other",
  "indoor_outdoor": "indoor / outdoor / rental / fixed installation",
  "size": "screen size, e.g. 3.5m x 2m",
  "pitch": "pixel pitch, e.g. P2",
  "quantity": "quantity if stated",
  "requirements": "other technical requirements in one short sentence",
  "delivery": "delivery / installation / customs requirements in one short sentence",
  "details": "one dense sentence in Chinese summarising the whole inquiry: product, size, pitch, quantity, scene, and what the customer asked us to quote"
}

Rules:
- "details" MUST be Chinese, concrete, and under 120 Chinese characters.
- Never invent numbers that are not in the email.
- If the email is not a sales inquiry, return every field as ""."""


def _extract(subject: str, body: str) -> dict:
    """调模型抽取结构化信息，失败返回空 dict"""
    body = (body or "")[:4000]
    if not body.strip():
        return {}
    try:
        resp = _llm().chat.completions.create(
            model="deepseek-v4-flash",
            messages=[
                {"role": "system", "content": _PROMPT},
                {"role": "user", "content": f"Subject: {subject}\n\n{body}"},
            ],
            temperature=0.1,
            max_tokens=2500,
        )
        text = (resp.choices[0].message.content or "").strip()
        i, j = text.find("{"), text.rfind("}")
        if i < 0 or j <= i:
            return {}
        data = json.loads(text[i:j + 1])
        return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"[邮件总结] 模型抽取失败: {type(e).__name__}: {e}")
        return {}


def _clean(v) -> str:
    return str(v or "").strip()


async def _find_customer_by_email(email_addr: str):
    """按邮箱找客户（customers.email），返回 (phone_number, recipient) 或 None"""
    email_addr = _clean(email_addr).lower()
    if not email_addr or "@" not in email_addr:
        return None
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT phone_number, recipient, pushname, company, country, product "
                    "FROM customers WHERE LOWER(email)=%s LIMIT 1", (email_addr,))
                return await cur.fetchone()
    except Exception as e:
        print(f"[邮件总结] 按邮箱查客户失败: {e}")
        return None


async def summarize_email_to_customer(phone: str, subject: str, body: str,
                                      from_email: str = "") -> dict:
    """把一封邮件的项目内容总结进该客户的右侧资料栏。

    Phase 13 · Batch 2：合并与写库经 6001
    `POST /internal/crm/email_summary_batch2`（client_infos + customers
    同一连接、一次 commit）；LLM 抽取与「跳过」判断仍在 6003。
    """
    data = _extract(subject, body)
    if not data or not _clean(data.get("details")):
        return {"state": "skipped", "reason": "模型没抽出内容"}

    details = _clean(data.get("details"))
    today = datetime.now().strftime("%Y-%m-%d")

    try:
        result = await _get_crm_client().summarize_email_to_customer(
            phone, data, from_email, today)
        if not isinstance(result, dict):
            print(f"[邮件总结] email_summary_batch2 响应非法: {phone}")
            return {"state": "failed", "reason": "invalid crm response"}
        if not result.get("ok"):
            reason = str(result.get("reason") or "write_failed")
            print(f"[邮件总结] email_summary_batch2 被拒绝: {phone} reason={reason}")
            return {"state": "failed", "reason": reason}
        merged_details = result.get("details") or details
        print(f"[邮件总结] {phone} 已写入项目信息: {merged_details[:60]}")
        return {"state": "ok", "details": merged_details, "fields": data}
    except Exception as e:
        print(f"[邮件总结] 写库失败: {type(e).__name__}: {e}")
        return {"state": "failed", "reason": str(e)[:200]}


async def summarize_email_by_sender(sender_raw: str, subject: str, body: str) -> dict:
    """收件箱里来了一封信：按发件人邮箱找到客户 → 总结写进去。"""
    import re
    m = re.search(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", sender_raw or "")
    if not m:
        return {"state": "skipped", "reason": "没有发件人邮箱"}
    email_addr = m.group(0).lower()
    cust = await _find_customer_by_email(email_addr)
    if not cust:
        print(f"[邮件总结] 发件人 {email_addr} 不是已知客户，跳过")
        return {"state": "skipped", "reason": "不是已知客户"}
    return await summarize_email_to_customer(
        cust["phone_number"], subject, body, from_email=email_addr)
