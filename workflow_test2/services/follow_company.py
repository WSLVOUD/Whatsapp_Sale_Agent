"""Phase 25 · 公司名/官网解析（从 follow_system_service 抽出）。"""
import json
import re

PLACEHOLDER_COMPANIES = {
    "", "no company", "n/a", "na", "none", "null", "nil", "unknown",
    "not found", "not provided", "-", "—", "无", "未知", "未找到", "没有",
}

FREE_MAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com",
    "yahoo.com", "ymail.com", "qq.com", "163.com", "126.com", "foxmail.com",
    "icloud.com", "me.com", "protonmail.com", "proton.me", "aol.com", "gmx.com",
}


def _clean_company(value) -> str:
    text = str(value or "").strip().strip("\"'").strip()
    if text.lower() in PLACEHOLDER_COMPANIES:
        return ""
    return text


def _domain_from_email(text: str) -> str:
    match = re.search(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", text or "")
    if not match:
        return ""
    domain = match.group(1).strip(".").lower()
    if domain in FREE_MAIL_DOMAINS:
        return ""
    return domain


def extract_company_from_user_info(user_info) -> tuple:
    raw = str(user_info or "").strip()
    company = ""
    website = ""

    if raw.startswith("{"):
        try:
            obj = json.loads(raw)
        except Exception:
            obj = None
        if isinstance(obj, dict):
            for key, value in obj.items():
                key = str(key).strip().lower()
                if key in ("company", "companyname", "company_name", "公司", "公司名称"):
                    company = company or _clean_company(value)
                elif key in ("website", "web", "site", "url", "官网", "网址"):
                    website = website or _clean_company(value)

    if not company or not website:
        pairs = re.findall(
            r"""["']?(company|companyname|company_name|website|web|site|公司|公司名称|官网|网址)["']?\s*[:：]\s*["']?([^"',\n;|}]+)""",
            raw, re.IGNORECASE)
        for key, value in pairs:
            key = key.lower()
            if key in ("company", "companyname", "company_name", "公司", "公司名称"):
                company = company or _clean_company(value)
            else:
                website = website or _clean_company(value)

    if not website:
        website = _domain_from_email(raw)
    if not company and website:
        company = re.sub(r"^https?://", "", website).split("/")[0]

    return _clean_company(company), _clean_company(website)
