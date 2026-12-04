"""
从客户消息里自动提取联系方式（姓名 / 邮箱 / 网站 / 公司）

背景：
    AI 有一个 update_info 工具可以写客户资料，但它「要不要调用」全看模型心情，
    经常不调，于是 CRM 里「客户信息」长期是空的。
    这里用确定性规则补一层：客户只要在消息里说了邮箱、网站、名字、公司，
    就立刻落库，不依赖模型。

原则：
    · 只写「客户自己说过的」内容，绝不猜测、绝不编造
    · 已有值不覆盖（人工填的更不会动），只补空缺
    · 拿不准的宁可不写
"""

import json
import re
from typing import Dict, Optional

# ------------------------------------------------------------------ #
#  邮箱
# ------------------------------------------------------------------ #
_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}",
    re.IGNORECASE,
)

# 明显不是邮箱的（图片文件名之类）
_EMAIL_BAD_SUFFIX = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".pdf", ".zip")


def _clean_email(raw: str) -> Optional[str]:
    e = (raw or "").strip().strip(".,;:()<>[]\"'").lower()
    if not e or "@" not in e:
        return None
    if e.endswith(_EMAIL_BAD_SUFFIX):
        return None
    if len(e) > 100:
        return None
    return e


# ------------------------------------------------------------------ #
#  网站 / 域名
# ------------------------------------------------------------------ #
_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?([a-z0-9\-]+(?:\.[a-z0-9\-]+)+)(?:/[^\s]*)?",
    re.IGNORECASE,
)

# 这些后缀肯定不是客户官网
_NOT_WEBSITE = (
    "gmail.com", "googlemail.com", "qq.com", "163.com", "126.com", "yeah.net",
    "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
    "yahoo.co.uk", "icloud.com", "me.com", "aol.com", "mail.ru", "yandex.ru",
    "protonmail.com", "proton.me", "gmx.com", "web.de", "sina.com", "sohu.com",
    "foxmail.com", "wa.me", "whatsapp.com", "facebook.com", "instagram.com",
    "linkedin.com", "twitter.com", "x.com", "youtube.com", "tiktok.com",
    "amazonaws.com", "ultramsg.com", "google.com", "gstatic.com",
)

# 这些后缀基本就是公司域名
_BIZ_TLDS = (".com", ".net", ".org", ".co", ".biz", ".info", ".cn", ".io",
             ".ae", ".sa", ".com.br", ".co.za", ".com.au", ".co.uk", ".de",
             ".fr", ".es", ".it", ".nl", ".ru", ".in", ".pk", ".ng", ".ke")


def _clean_website(raw: str) -> Optional[str]:
    d = (raw or "").strip().lower().strip(".,;:()<>[]\"'")
    d = re.sub(r"^https?://", "", d)
    d = re.sub(r"^www\.", "", d)
    d = d.split("/")[0]
    if not d or "." not in d:
        return None
    if d in _NOT_WEBSITE or any(d.endswith("." + x) for x in _NOT_WEBSITE):
        return None
    if not any(d.endswith(t) or t in d for t in _BIZ_TLDS):
        return None
    # 至少有一个字母
    if not re.search(r"[a-z]", d):
        return None
    return d


# ------------------------------------------------------------------ #
#  姓名
# ------------------------------------------------------------------ #
# 只认「明确自报」的句式，避免把普通句子里的词当名字
_NAME_PATTERNS = [
    re.compile(r"\bmy name is\s+([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff' .\-]{1,40})", re.I),
    re.compile(r"\bmy name's\s+([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff' .\-]{1,40})", re.I),
    re.compile(r"\bthis is\s+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})\s+(?:from|here|speaking)\b"),
    re.compile(r"\bi am\s+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})\s+(?:from|here|speaking)\b"),
    re.compile(r"\bi'm\s+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})\s+(?:from|here|speaking)\b"),
    re.compile(r"\bname\s*[:：]\s*([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff' .\-]{1,40})", re.I),
    re.compile(r"\bcall me\s+([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff' .\-]{1,30})", re.I),
    re.compile(r"我(?:的名字)?叫\s*([\u4e00-\u9fff]{2,10})"),
    re.compile(r"我是\s*([\u4e00-\u9fff]{2,10})"),
]

# 这些词开头的小写片段不是名字
_NOT_NAME_WORDS = {
    "not", "sorry", "here", "from", "the", "a", "an", "very", "so", "just",
    "still", "also", "interested", "looking", "asking", "writing", "happy",
    "glad", "available", "based", "currently", "now", "going", "trying",
}

_COMPANY_PREFIX_PATTERNS = [
    re.compile(r"\b(?:from|represent|work(?:ing)? (?:for|at)|with)\s+([A-Z][A-Za-z0-9&'\-. ]{2,50}?)(?:\s*[,.]|\s+and\b|$)"),
    re.compile(r"\bcompany(?: name)?\s*(?:is|:)\s*([A-Za-z0-9&'\-. ]{2,50})", re.I),
    re.compile(r"\bwe are\s+([A-Z][A-Za-z0-9&'\-. ]{2,50}?)(?:\s*[,.]|\s+and\b|$)"),
]

_COMPANY_KW = (
    "ltd", "limited", "llc", "inc", "corp", "company", "group", "holdings",
    "trading", "enterprise", "solutions", "technolog", "system", "industr",
    "international", "ministr", "church", "dynamics", "ventures", "services",
    "supplies", "equipment", "studio", "agency", "consulting", "import",
    "export", "factory", "store", "shop", "center", "centre", "institute",
    "公司", "集团", "有限", "科技", "实业", "贸易", "电子", "商行", "工厂",
)


def _looks_like_person(name: str) -> bool:
    n = (name or "").strip(" .,-")
    if not n or len(n) > 40:
        return False
    low = n.lower()
    if low in _NOT_NAME_WORDS:
        return False
    if any(k in low for k in _COMPANY_KW):
        return False
    if sum(ch.isdigit() for ch in n) > 0:
        return False
    words = [w for w in n.split() if w]
    if len(words) > 4:
        return False
    return True


def _extract_name(text: str) -> Optional[str]:
    for pat in _NAME_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        cand = m.group(1).strip(" .,-")
        # 截断到第一个明显的边界词
        cand = re.split(r"\s+(?:from|at|of|and|with|in)\b", cand, flags=re.I)[0].strip(" .,-")
        if _looks_like_person(cand):
            return cand
    return None


def _extract_company(text: str) -> Optional[str]:
    for pat in _COMPANY_PREFIX_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        cand = m.group(1).strip(" .,-")
        cand = re.split(r"\s+(?:and|with|in|based)\b", cand, flags=re.I)[0].strip(" .,-")
        if len(cand) < 2 or len(cand) > 60:
            continue
        low = cand.lower()
        if low in _NOT_NAME_WORDS:
            continue
        # 公司名要么带公司特征词，要么是多个单词的专名
        if any(k in low for k in _COMPANY_KW) or len(cand.split()) >= 2:
            return cand
    return None


# ------------------------------------------------------------------ #
#  对外接口
# ------------------------------------------------------------------ #
def extract_contact_info(text: str) -> Dict[str, str]:
    """从一条消息里能认出什么就返回什么（认不出就返回空 dict）"""
    body = (text or "").strip()
    if not body:
        return {}

    out: Dict[str, str] = {}

    emails = [_clean_email(m.group(0)) for m in _EMAIL_RE.finditer(body)]
    emails = [e for e in emails if e]
    if emails:
        out["email"] = emails[0]

    # 网站：优先 www./http 开头的，其次像域名的
    site = None
    for m in _URL_RE.finditer(body):
        cand = _clean_website(m.group(1))
        if not cand:
            continue
        if emails and cand in emails[0]:
            continue
        site = cand
        break
    if site:
        out["website"] = site

    name = _extract_name(body)
    company = _extract_company(body)

    # 客户常常这样发：
    #     Tirhani Baloyi
    #     tirhanibaloyi9@gmail.com
    #     Strong Tower Prophetic International Ministries
    # 没有 "my name is" 这种句式，但顺序说明了含义。
    # 只在「这条消息里确实有邮箱」时才按行猜，避免把普通句子切错。
    if out.get("email") and not (name and company):
        lines = [ln.strip(" .,;:-") for ln in re.split(r"[\n\r]+", body) if ln.strip()]
        cand_lines = [ln for ln in lines
                      if ln and "@" not in ln and not re.search(r"\d", ln)
                      and len(ln) <= 60 and len(ln.split()) <= 8]

        def _is_company_line(ln: str) -> bool:
            """这一行看起来像公司名（Co / Ltd / LLC / Group / Trading …）"""
            low = (ln or "").lower()
            if any(k in low for k in _COMPANY_KW):
                return True
            return bool(re.search(
                r"\b(co|corp|inc|ltd|llc|gmbh|sarl|srl|bv|nv|pte|sdn|bhd|plc)\b\.?",
                low))

        company_lines = [ln for ln in cand_lines if _is_company_line(ln)]
        person_lines = [ln for ln in cand_lines if not _is_company_line(ln)]

        # 姓名优先从「不像公司」的行里挑，避免把 "Cayan co" 当成客户姓名
        if not name:
            for ln in person_lines:
                if _looks_like_person(ln):
                    name = ln
                    break
        # 公司从「像公司」的行里挑
        if not company:
            for ln in company_lines:
                if ln != name:
                    company = ln
                    break
        # 还找不到公司，再看其它行有没有公司关键词
        if not company:
            for ln in cand_lines:
                low = ln.lower()
                if any(k in low for k in _COMPANY_KW) and ln != name:
                    company = ln
                    break

    if name:
        out["name"] = name

    if company and company != name:
        out["company"] = company

    return out


def _parse_existing(user_info: str) -> Dict[str, str]:
    """把库里的 user_info 解析成 dict（兼容 JSON / "Name: x, Email: y" / 多行）"""
    raw = (user_info or "").strip()
    if not raw:
        return {}
    if raw.startswith("{") or raw.startswith("["):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                return {str(k).lower(): str(v) for k, v in obj.items() if v}
        except Exception:
            pass

    out: Dict[str, str] = {}
    for line in re.split(r"[,，\n;；]", raw):
        m = re.match(r"\s*([A-Za-z\u4e00-\u9fff ]{2,12})\s*[:：]\s*(.+?)\s*$", line)
        if not m:
            continue
        key = m.group(1).strip().lower()
        val = m.group(2).strip().strip("'\"")
        if not val:
            continue
        alias = {
            "姓名": "name", "名字": "name", "name": "name",
            "邮箱": "email", "邮件": "email", "email": "email", "e-mail": "email",
            "网站": "website", "官网": "website", "网址": "website",
            "website": "website", "web": "website",
            "公司": "company", "公司名": "company", "company": "company",
        }.get(key)
        if alias:
            out[alias] = val
    return out


def merge_user_info(existing: str, found: Dict[str, str]) -> Optional[str]:
    """
    把新发现的信息合并进库里的 user_info。
    返回 None 表示不需要更新。
    """
    if not found:
        return None

    cur = _parse_existing(existing)
    changed = False
    for k, v in found.items():
        if not v:
            continue
        if k in ("name", "email", "website", "company") and not cur.get(k):
            cur[k] = v
            changed = True

    if not changed:
        return None

    # 统一输出成 "Name: x, Email: y, Website: z, Company: c"
    parts = []
    for key, label in (("name", "Name"), ("email", "Email"),
                       ("website", "Website"), ("company", "Company")):
        if cur.get(key):
            parts.append(f"{label}: {cur[key]}")
    return ", ".join(parts) if parts else None
