"""
客户公司背景调研模块

准确率策略（两阶段检索 + 来源分级）：
    阶段0 实体确认：官网锚定 / Wikipedia·LinkedIn 身份锚点 → 得到官方全称、别名、国家、域名
    阶段1 定向深挖：用确认后的实体跑 规模业务 / 招标 / 不良记录 / 渠道类型
    阶段2 来源分级：官网 > 身份锚点 > 招投标·企业库·新闻 > 聚合站，低质来源不单独采信
    阶段3 结构化：大模型按固定 8 字段整理，并做交叉验证与存疑标注
    最后落库 company_research 并通过 WebSocket 推送前端

对外主要函数：
    research_company(phone, company, website)            —— 搜索+整理+落库+推送
    research_company_background(phone, company, website) —— 后台执行，不阻塞 AI 回复
"""

import os
import re
import ssl
import ast
import json
import asyncio
from datetime import datetime
from urllib.parse import urlparse

import aiohttp
from dotenv import load_dotenv
from openai import AsyncOpenAI

from dbmysql.repositories.company_research_repository import (
    get_company_research,
    save_company_research,
    query_customers,
)


from config.settings import load_settings


def _research():
    """按需读取研究配置；模块导入阶段不读取密钥。"""
    return load_settings().research

# 搜索接口地址（可用环境变量 _research().tavily_search_url 覆盖）
# Tavily Hub（tavily.sharyuke.com）的接入方式：
#   网关 https://tavily.sharyuke.com + 前缀 /api/proxy + /search
#   认证 Authorization: <API Key>（thb- 开头，不带 Bearer 也能用）
# Authorization 头的前缀：默认直接放 key；如果哪天要求 "Bearer xxx"，把
# 环境变量 _research().tavily_auth_prefix 设成 "Bearer " 即可。


def _parse_tavily_body(body: str) -> dict:
    """
    解析搜索接口返回，两种格式都兼容：
      1) 标准 JSON：{"results": [...], "answer": "..."} 或 {"code":0,"data":{...}}
      2) 代理服务的文本：R(code=40101, message=..., data=null, timestamp=...)
    文本格式解析不出来时，把服务端的 message 带进异常，方便排查。
    """
    try:
        return json.loads(body)
    except Exception:
        pass
    m_code = re.search(r"code=([^,\s)]+)", body)
    m_msg = re.search(r"message=(.*?),\s*data=", body, re.S)
    code = m_code.group(1) if m_code else "?"
    msg = m_msg.group(1).strip() if m_msg else body[:200]
    data = None
    m_data = re.search(r"\bdata=(.*?),\s*timestamp=", body, re.S)
    if m_data:
        txt = (m_data.group(1).strip()
               .replace("null", "None").replace("true", "True").replace("false", "False"))
        try:
            data = ast.literal_eval(txt)
        except Exception:
            data = None
    return {"code": code, "message": msg, "data": data}

# 用于把搜索结果整理成表格的小模型
STRUCT_MODEL = "deepseek-chat"

# 是否后台执行调研：True = AI 不等结果直接继续聊天

# 正在调研中的 key，防止重复触发重复扣搜索额度
_inflight = set()

# 前端表格固定展示这些字段（顺序即展示顺序）
TABLE_FIELDS = [
    "公司名称",
    "公司网址",
    "公司规模（人员 / 销售额）",
    "公司地址",
    "公司业务及定位",
    "招标项目（时间 / 项目 / 中标金额 / 产品）",
    "客户类型（代理商 / 贸易商 / 经销商 / 终端 / 集成商）",
    "公司不良记录",
    "联系人在公司的职位",
]

# ==================== 来源分级 ====================

# tier1 官网（动态判断），tier2 身份锚点，tier3 招投标/企业库/新闻，tier4 低质聚合站
IDENTITY_DOMAINS = {
    "wikipedia.org", "linkedin.com", "opencorporates.com", "crunchbase.com",
    "bloomberg.com", "reuters.com", "sec.gov", "annualreports.com",
}
TENDER_DOMAINS = {
    "ccgp.gov.cn", "qianlima.com", "bidcenter.com.cn", "chinabidding.cn",
    "ted.europa.eu", "dgmarket.com", "devex.com", "undp.org", "worldbank.org",
    "tendersinfo.com", "globaltenders.com", "biddetail.com",
}
AGGREGATOR_DOMAINS = {
    "rocketreach.co", "tracxn.com", "zoominfo.com", "growjo.com", "apollo.io",
    "lead411.com", "kona.company", "signalhire.com", "lusha.com", "dnb.com",
    "tofler.in", "thecompanycheck.com", "indiafilings.com", "zaubacorp.com",
}
# 招聘/社交/视频站，对背景调研基本无用
JUNK_DOMAINS = {
    "indeed.com", "glassdoor.com", "facebook.com", "instagram.com", "twitter.com",
    "x.com", "youtube.com", "pinterest.com", "tiktok.com", "ziprecruiter.com",
    "simplyhired.com", "monster.com", "quora.com",
}

TIER_LABEL = {1: "官网", 2: "身份锚点", 3: "企业库/招投标/新闻", 4: "聚合站（低可信）"}


def _host(url: str) -> str:
    try:
        host = urlparse(url or "").netloc.lower().split(":")[0]
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _domain_of(website: str) -> str:
    """从 'https://www.leyard.com/about' → 'leyard.com'"""
    website = (website or "").strip()
    if not website:
        return ""
    if not website.startswith("http"):
        website = "http://" + website
    return _host(website)


def _classify_tier(url: str, domain: str) -> int:
    host = _host(url)
    if not host:
        return 5
    if domain and (host == domain or host.endswith("." + domain)):
        return 1
    for d in IDENTITY_DOMAINS:
        if host == d or host.endswith("." + d):
            return 2
    for d in AGGREGATOR_DOMAINS:
        if host == d or host.endswith("." + d):
            return 4
    for d in TENDER_DOMAINS:
        if host == d or host.endswith("." + d):
            return 3
    return 3


def _is_junk(url: str) -> bool:
    host = _host(url)
    return any(host == d or host.endswith("." + d) for d in JUNK_DOMAINS)


def _name_match(text: str, names) -> bool:
    """正文/标题里是否出现公司名或别名"""
    if not text:
        return False
    low = text.lower()
    for name in names:
        name = (name or "").strip().lower()
        if len(name) >= 3 and name in low:
            return True
    return False


def _domain_plausible(company: str, domain: str, blocks) -> bool:
    """
    域名可信度校验：该域名抓到的页面里，至少要有一页在标题/正文中提到公司名。
    防止客户（或 AI）给了一个错误/无关的域名，把整个调研带偏。
    """
    if not domain:
        return False
    names = [company, company.replace(" ", "")]
    for _, block in blocks:
        for item in block.get("results") or []:
            host = _host(item.get("url") or "")
            if host == domain or host.endswith("." + domain):
                if _name_match((item.get("title") or "") + " " + (item.get("content") or ""), names):
                    return True
    return False


def _collect_sources(blocks, names, domain) -> list:
    """
    合并去重 + 分级过滤：
      - 官网来源全保留
      - 提到公司名/域名的保留
      - 身份锚点（Wikipedia/LinkedIn）保留（用于实体确认）
      - 其它没提到公司名的一律丢弃（避免把别家的中标公告算到客户头上）
    """
    seen = set()
    sources = []
    for _, block in blocks:
        for item in block.get("results") or []:
            url = item.get("url") or ""
            if not url or url in seen:
                continue
            seen.add(url)
            if _is_junk(url):
                continue

            title = item.get("title") or ""
            content = item.get("content") or ""
            tier = _classify_tier(url, domain)
            matched = _name_match(title + " " + content, names)

            # 提到公司名的都保留；官网必须也提到公司名，否则可能是客户给错/给偏的域名；
            # 身份锚点（Wikipedia/LinkedIn）即使片段没提名字也保留，用于实体确认。
            if matched or tier == 2:
                sources.append({
                    "title": _shorten(title, 200),
                    "url": url,
                    "content": _shorten(content, 800),
                    "tier": tier,
                    "matched": bool(matched),
                })
    # 高可信在前，同级保持原始顺序
    sources.sort(key=lambda s: s["tier"])
    return sources


# ==================== 准确率评分 ====================

# 综合分 = 55% × 字段平均分 + 45% × 检索可信度
FIELD_WEIGHT = 0.55
TRUST_WEIGHT = 0.45


def _field_score(value: str, field_sources, domain: str, uncertain: bool) -> int:
    """
    单个字段的准确率分（0-100）：
      - “未找到”这类空结论得分很低；“未发现公开不良记录”是有依据的结论，给中等分
      - 有来源才有分，来源越多越高；官网来源额外加分，Wikipedia/LinkedIn 次之
      - 带“存疑/推测/待核实/单一来源/仅供参考”字样的扣分
    """
    value = str(value or "").strip()
    sources = [str(s) for s in (field_sources or []) if str(s).strip()]

    # “未发现公开不良记录”是一个有依据的结论，不是“查不到”
    if "未发现公开不良记录" in value:
        return 65

    if not value or value.startswith("未找到"):
        # 带补充说明的“未找到”比纯“未找到”信息量略高
        return 15 if len(value) > 6 else 5

    count = len(sources)
    if count >= 3:
        score = 92
    elif count == 2:
        score = 78
    elif count == 1:
        score = 55
    else:
        # 模型没给出结构化来源时，退化为看正文里的引用括号数量
        score = 70 if value.count("（") >= 2 else 45

    tiers = [_classify_tier("http://" + d, domain) for d in sources]
    if 1 in tiers:
        score += 8      # 有官网来源
    elif 2 in tiers:
        score += 5      # 有 Wikipedia/LinkedIn 等身份锚点

    if uncertain:
        score -= 20

    return max(0, min(100, score))


def _confidence_label(score: int) -> str:
    if score >= 80:
        return "高"
    if score >= 60:
        return "中"
    if score >= 40:
        return "偏低"
    return "低"


def _compute_confidence(entity: dict, sources: list, rows: list, domain_verified: bool,
                        had_website: bool) -> tuple:
    """
    综合准确率 = 55% × 8 个字段得分的平均值 + 45% × 检索可信度。
    返回 (分数, 等级, 明细原因列表)。
    """
    reasons = []

    # ---- 字段平均分 ----
    field_scores = [int(r.get("score") or 0) for r in rows]
    avg_field = round(sum(field_scores) / len(field_scores)) if field_scores else 0
    weak = [r.get("field") for r in rows if int(r.get("score") or 0) < 40]
    reasons.append(f"{len(rows)} 个字段平均分 {avg_field} 分（权重 55%）")
    if weak:
        reasons.append("低分字段：" + "、".join(str(f) for f in weak[:4]))

    # ---- 检索可信度 ----
    trust_reasons = []
    if domain_verified:
        trust = 45
        trust_reasons.append("有已验证的官方网站，实体可锚定（+45）")
    elif entity.get("ambiguous"):
        trust = 0
        trust_reasons.append("未提供官网，且资料中存在多家同名公司（+0）")
    else:
        trust = 30
        trust_reasons.append("未提供官网，仅凭公司名检索，但未见同名歧义（+30）")

    official = sum(1 for s in sources if s.get("tier") == 1)
    anchors = sum(1 for s in sources if s.get("tier") == 2)
    aggr = sum(1 for s in sources if s.get("tier") == 4)
    if official:
        trust += 25
        trust_reasons.append(f"命中官网来源 {official} 条（+25）")
    if anchors:
        trust += 15
        trust_reasons.append(f"命中 Wikipedia/LinkedIn 等身份锚点 {anchors} 条（+15）")
    if sources and (aggr / len(sources)) <= 0.2:
        trust += 15
        trust_reasons.append("低可信聚合站占比低（+15）")
    elif aggr:
        trust_reasons.append(f"含 {aggr} 条低可信聚合站数据，已降权（+0）")
    trust = max(0, min(100, trust))

    reasons.append(f"检索可信度 {trust} 分（权重 45%）")
    reasons.extend("　" + r for r in trust_reasons)

    total = max(0, min(100, round(avg_field * FIELD_WEIGHT + trust * TRUST_WEIGHT)))

    if not had_website:
        reasons.append("提示：让 AI 向客户要到官网，可显著提升准确率")

    return total, _confidence_label(total), reasons


# ==================== Tavily ====================

async def _tavily_search(
    query: str,
    max_results: int = 5,
    search_depth: str = "basic",
    include_domains=None,
    timeout: int = 30,
) -> dict:
    """调用 Tavily /search 接口，返回原始 JSON"""
    if not _research().tavily_api_key:
        raise RuntimeError("TAVILY_API_KEY is not configured")

    payload = {
        "api_key": _research().tavily_api_key,
        "query": query,
        "topic": "general",
        "search_depth": search_depth,
        "include_answer": True,
        "include_images": False,
        "include_raw_content": False,
        "max_results": max_results,
    }
    if include_domains:
        payload["include_domains"] = list(include_domains)

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"{_research().tavily_auth_prefix}{_research().tavily_api_key}",
    }

    client_timeout = aiohttp.ClientTimeout(total=timeout)
    # 用 certifi 的根证书而不是系统证书库：Windows 的系统库里这条证书链校验不过
    # （报 certificate verify failed），certifi 可以，Linux/Windows 行为也一致。
    try:
        import certifi
        ssl_ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ssl_ctx = ssl.create_default_context()
    connector = aiohttp.TCPConnector(ssl=ssl_ctx)
    async with aiohttp.ClientSession(timeout=client_timeout, connector=connector) as session:
        async with session.post(_research().tavily_search_url, json=payload, headers=headers) as response:
            body = await response.text()
            if response.status != 200:
                raise RuntimeError(f"Tavily HTTP {response.status}: {body[:200]}")
            raw = _parse_tavily_body(body)

    # 返回值有三种可能，统一成官方那种 {results, answer} 结构：
    #   1) 官方 Tavily：{results, answer}
    #   2) Tavily Hub 代理：{code:0, message, data:{ok, credits, data:{results, answer}}}
    #   3) 代理出错：{code:40101, message:..., data:null}
    if isinstance(raw, dict) and "results" not in raw and ("code" in raw or "data" in raw):
        code = raw.get("code")
        payload = raw.get("data")
        if payload is None or str(code) not in ("0", "200", "None"):
            raise RuntimeError(f"Tavily {code}: {raw.get('message') or body[:200]}")
        # 代理在外层又套了一层 {ok, credits, data}
        if isinstance(payload, dict) and "results" not in payload \
                and isinstance(payload.get("data"), dict):
            payload = payload["data"]
        if isinstance(payload, dict):
            return payload
        if isinstance(payload, list):
            return {"results": payload}
    return raw


async def _run_queries(queries: list) -> list:
    """并发执行多路检索，返回 [(query, result), ...]；单路失败不影响其它"""
    async def one(item):
        query, depth, domains = item
        try:
            return (query, await _tavily_search(query, max_results=5, search_depth=depth,
                                                include_domains=domains))
        except Exception as e:
            print(f"Tavily 搜索失败 [{query}]: {e}")
            return None

    results = await asyncio.gather(*(one(q) for q in queries))
    return [r for r in results if r]


# ==================== 阶段0：实体确认 ====================

ENTITY_PROMPT = """你是公司实体识别助手。根据下面的搜索结果，判断客户口中的这家公司，在公开资料里究竟对应哪一家实体。

严格只输出 JSON，不要解释、不要 markdown：
{
  "official_name": "官方全称；查不到就填客户给的原名",
  "aliases": ["其它语言的名称、简称、曾用名，最多3个"],
  "search_terms": ["最适合拿去做检索的关键词，2-4个。例如中文名简称、英文名、不含后缀的短名（如“利亚德”“Leyard”），不要用超长的工商全称或带括号的组合名"],
  "domain": "官方域名，只填域名；查不到填空字符串",
  "country": "总部所在国家；查不到填空字符串",
  "ambiguous": true 或 false,
  "candidates": ["如果资料里出现了多家同名/近名的不同公司，列出它们，最多3个"],
  "evidence": "一句话说明判断依据"
}

规则：
- 只能依据资料判断，绝对不要编造。
- **客户所在国家（重要）**：{country_hint}。同一个公司名在不同国家经常是两家完全不同的公司。
  如果资料里出现的同名/近名公司主要位于**别的国家**，而找不到客户所在国家的实体，
  ambiguous 必须填 true，并在 candidates 里写清每家公司的国家，例如 "Virtus Energy Partners（美国德州）"。
- 如果资料显示有多家同名公司、或无法确认是哪一家，ambiguous 必须填 true，并在 candidates 里列出你看到的名字。
- search_terms 是关键：检索用的是短关键词，不是工商全称，务必简短、可召回。
"""


def _looks_like_company(name: str) -> bool:
    """联系人姓名看起来像公司名时不拿去做"人名"检索（pushname 常常是公司名）"""
    if not name:
        return True
    low = name.lower()
    markers = (" ltd", " ltd.", " limited", " pty", " inc", " inc.", " llc", " l.l.c",
               " gmbh", " corp", " co.", " company", " group", " holdings", " systems",
               " technologies", " solutions", " s.a", " s.r.o", " plc", " enterprises",
               " international", " industries", " engineering", " trading", " services")
    if any(m in low for m in markers):
        return True
    # 句子很长、或含多个大写词根，也按公司名处理
    return len(name) > 40


# 客户国家（customers.country 存中文）→ 检索用的英文国名
_COUNTRY_EN = {
    "中国": "China", "菲律宾": "Philippines", "印度": "India", "印度尼西亚": "Indonesia",
    "印尼": "Indonesia", "马来西亚": "Malaysia", "越南": "Vietnam", "泰国": "Thailand",
    "新加坡": "Singapore", "阿联酋": "United Arab Emirates", "沙特": "Saudi Arabia",
    "沙特阿拉伯": "Saudi Arabia", "埃及": "Egypt", "尼日利亚": "Nigeria", "南非": "South Africa",
    "美国": "United States", "加拿大": "Canada", "墨西哥": "Mexico", "巴西": "Brazil",
    "智利": "Chile", "哥伦比亚": "Colombia", "秘鲁": "Peru", "阿根廷": "Argentina",
    "英国": "United Kingdom", "德国": "Germany", "法国": "France", "意大利": "Italy",
    "西班牙": "Spain", "荷兰": "Netherlands", "波兰": "Poland", "俄罗斯": "Russia",
    "土耳其": "Turkey", "巴基斯坦": "Pakistan", "孟加拉国": "Bangladesh",
    "斯里兰卡": "Sri Lanka", "尼泊尔": "Nepal", "柬埔寨": "Cambodia", "缅甸": "Myanmar",
    "老挝": "Laos", "澳大利亚": "Australia", "新西兰": "New Zealand", "日本": "Japan",
    "韩国": "South Korea", "以色列": "Israel", "伊拉克": "Iraq", "伊朗": "Iran",
    "约旦": "Jordan", "黎巴嫩": "Lebanon", "叙利亚": "Syria", "科威特": "Kuwait",
    "卡塔尔": "Qatar", "阿曼": "Oman", "巴林": "Bahrain", "摩洛哥": "Morocco",
    "阿尔及利亚": "Algeria", "突尼斯": "Tunisia", "肯尼亚": "Kenya", "加纳": "Ghana",
    "埃塞俄比亚": "Ethiopia", "乌干达": "Uganda", "坦桑尼亚": "Tanzania",
    "塞内加尔": "Senegal", "喀麦隆": "Cameroon", "科特迪瓦": "Ivory Coast",
    "阿塞拜疆": "Azerbaijan", "乌兹别克斯坦": "Uzbekistan", "哈萨克斯坦": "Kazakhstan",
}


async def _customer_country(phone: str) -> tuple:
    """
    取客户所在国家，返回 (中文, 英文)。
    背调必须以客户国家为准：同一个公司名在不同国家经常是两家完全不同的公司。
    """
    zh = ""
    try:
        from dbmysql.repositories.company_research_repository import get_customer_country
        zh = await get_customer_country(phone)
    except Exception as e:
        print(f"[背调] 取客户国家失败（忽略）: {e}")
    en = _COUNTRY_EN.get(zh, zh)
    return zh, en


def _immediate_queries(company: str, domain: str, contact_name: str = "",
                       country_en: str = "", country_cn: str = "") -> list:
    """
    第一批检索：不依赖实体确认，可以立刻并发发出。

    经验（实测）：**带引号的精确匹配召回很差**——像
        "NBF Electrical and Industrial Supplies Trading"
    只召回几条同名 Instagram 帖子；去掉引号、加上国家和联系方式关键词，
    同一个搜索 API 就能正常召回 Maptons / Facebook / 黄页等真实条目。
    所以这里两种都发：带引号的用于精确身份，不带引号的用于召回。
    """
    queries = []
    if domain:
        queries.append(("company profile products services headquarters address about us", "basic", [domain]))
        queries.append((f'"{domain}" official company name headquarters country employees', "basic", None))
    queries += [
        (f'"{company}" company profile business headquarters address employees revenue', "basic", None),
        (f'"{company}" 中标 OR 中标公告 OR tender award contract amount', "basic", None),
        (f'"{company}" 失信 OR 被执行人 OR 行政处罚 OR 诉讼 OR lawsuit OR fraud OR penalty', "basic", None),
        (f'"{company}" distributor OR dealer OR reseller OR agent OR system integrator OR end user', "basic", None),
    ]
    # 联系人职位：用"人名 + 公司名"一起搜，避免重名
    if contact_name:
        queries.append((
            f'"{contact_name}" "{company}" role OR position OR title OR director OR manager OR linkedin',
            "basic", None
        ))
    # 客户国家：把国名一起搜，避免抓到别国的同名公司（最常见的就是美国同名公司）
    if country_en:
        queries.append((f'"{company}" "{country_en}" company profile address', "basic", None))
        queries.append((f'"{company}" {country_en} 公司 简介 地址 OR office OR distributor',
                        "basic", None))
        # ⭐ 不带引号 + advanced：召回真实条目（地图/黄页/Facebook/LinkedIn）
        queries.append((f'{company} {country_en}', "advanced", None))
        queries.append((f'{company} {country_en} contact email phone address', "basic", None))
        queries.append((f'{company} linkedin {country_en}', "basic", None))
    else:
        queries.append((f'{company} company contact email phone address', "basic", None))
        queries.append((f'{company} linkedin', "basic", None))
    return queries


def _entity_queries(entity: dict, company: str) -> list:
    """
    第二批检索：只有实体确认给出了"新名字"（中文名/别名/简称）时才需要，
    用短关键词补搜——这是"利亚德 vs Leyard"能搜到招标的关键。
    """
    terms = [t for t in (entity.get("search_terms") or []) if t]
    if not terms:
        terms = [entity.get("official_name") or company]
    terms = [t for t in dict.fromkeys(terms) if t and t.strip().lower() != company.strip().lower()][:3]
    if not terms:
        return []

    main = terms[0]
    alt = terms[1] if len(terms) > 1 else main
    queries = [
        (f'"{main}" OR "{alt}" 中标 OR 中标公告 OR tender award contract amount', "basic", None),
        (f'{main} 中标 项目 金额', "basic", list(TENDER_DOMAINS)),
    ]
    if len(terms) > 1 or main.lower() != (entity.get("official_name") or "").lower():
        queries.append((f'"{main}" OR "{alt}" employees revenue products business', "basic", None))
    return queries


async def _resolve_entity(company: str, domain: str, blocks, country_hint: str = "") -> dict:
    """用阶段0的结果确认公司实体；失败则退化为只用原始公司名"""
    fallback = {"official_name": company, "aliases": [], "search_terms": [company], "domain": domain,
                "country": "", "ambiguous": False, "candidates": [], "evidence": ""}
    _r = _research()
    if not (_r.openai_api_base and _r.openai_api_key) or not blocks:
        return fallback

    snippets = []
    for _, block in blocks:
        if block.get("answer"):
            snippets.append("[概述] " + str(block["answer"]))
        for item in (block.get("results") or [])[:6]:
            snippets.append(f"- {item.get('title','')} | {item.get('url','')} | {_shorten(item.get('content'), 400)}")
    text = (f"客户提供的公司名：{company}\n"
            f"客户提供的官网：{domain or '未提供'}\n"
            f"客户所在国家：{country_hint or '未知'}\n\n搜索结果：\n" + "\n".join(snippets))

    try:
        client = AsyncOpenAI(api_key=_r.openai_api_key, base_url=_r.openai_api_base)
        entity_prompt = ENTITY_PROMPT.replace(
            "{country_hint}", country_hint or "未知（客户资料里没有国家）")
        response = await client.chat.completions.create(
            model=STRUCT_MODEL,
            messages=[{"role": "system", "content": entity_prompt}, {"role": "user", "content": text}],
            temperature=0,
            response_format={"type": "json_object"},
        )
        data = _parse_json_response(response.choices[0].message.content)
        entity = {
            "official_name": (data.get("official_name") or company).strip(),
            "aliases": [str(a).strip() for a in (data.get("aliases") or []) if str(a).strip()][:3],
            "search_terms": [str(s).strip() for s in (data.get("search_terms") or []) if str(s).strip()][:4],
            "domain": (data.get("domain") or domain or "").strip().lower(),
            "country": (data.get("country") or "").strip(),
            "ambiguous": bool(data.get("ambiguous")),
            "candidates": [str(c).strip() for c in (data.get("candidates") or []) if str(c).strip()][:3],
            "evidence": _shorten(data.get("evidence"), 200),
        }
        if not entity["search_terms"]:
            entity["search_terms"] = [company]
        if entity["domain"].startswith("http"):
            entity["domain"] = _domain_of(entity["domain"])
        return entity
    except Exception as e:
        print(f"实体确认失败，退化为公司名直搜: {e}")
        return fallback


# ==================== 阶段1：定向深挖 ====================

def _phase1_queries(entity: dict, company: str, domain: str) -> list:
    # 检索用短关键词（search_terms），不要用带括号的工商全称
    terms = [t for t in (entity.get("search_terms") or []) if t]
    if not terms:
        terms = [entity.get("official_name") or company, company]
    terms = [t for t in dict.fromkeys(terms) if t][:4]
    main = terms[0]
    alt = terms[1] if len(terms) > 1 else main
    country = entity.get("country") or ""

    queries = [
        (f'"{main}" employees number of staff annual revenue sales {country}'.strip(), "advanced", None),
        (f'"{main}" OR "{alt}" 中标 OR 中标公告 OR tender award contract amount', "basic", None),
        (f'{alt} 中标 项目 金额', "basic", list(TENDER_DOMAINS)),
        (f'"{main}" OR "{alt}" 失信 OR 被执行人 OR 行政处罚 OR 诉讼 OR lawsuit OR fraud OR penalty OR blacklist', "basic", None),
        (f'"{main}" OR "{alt}" distributor OR dealer OR reseller OR agent OR system integrator OR end user', "basic", None),
    ]
    if domain:
        queries.append(("about us management products services locations", "basic", [domain]))
    return queries


# ==================== 阶段3：结构化 ====================

STRUCT_PROMPT = """你是资深的ToB销售情报分析师。下面是通过联网搜索得到的资料，每条都标注了来源等级，请整理成结构化表格。

【来源等级（必须遵守）】
- 【官网】= 该公司自己的网站，最可信，优先采信。
- 【身份锚点】= Wikipedia / LinkedIn / 官方注册库，用于确认公司身份与规模。
- 【企业库/招投标/新闻】= 一般可信，需与其它来源印证。
- 【聚合站（低可信）】= RocketReach、Tracxn、ZoomInfo、Tofler 这类数据聚合站，**规模/营收/地址经常张冠李戴，不得单独作为事实**；若必须引用，要在数值后写明来源名；与【官网】/【身份锚点】冲突时，一律以高等级来源为准。

【总原则】
只能使用资料中出现的信息，绝对不要编造。资料里没有的字段一律填“未找到”。
每个字段尽量精简（一般控制在 120 字以内），不要照抄资料原文；只有招标项目、不良记录需要按条列出，可适当放宽。
**严禁仅凭姓名猜测性别、职位、级别**；重名很常见，证据不足时必须如实写“未找到”。

【客户所在国家（最重要，必须遵守）】
客户所在国家：{country_hint}
- **公司地址、公司业务、公司规模、不良记录里的这家公司，必须是这个国家的实体。**
- 如果资料里找到的是**另一个国家的同名/近名公司**（例如客户在菲律宾，但只搜到美国德州的同名公司），
  那家公司**不能**当作客户的公司：公司地址必须写
  `未找到（检索到的同名公司 xxx 位于 A 国，疑似他公司）`，其余字段同样不要用它的数据。
- **重要：名字不需要一字不差。** 中小企业经常在黄页/地图/社媒上写成简称、缩写或少了几个词
  （例如客户给的是 `NBF ELECTRICAL AND INDUSTRIAL SUPPLIES TRADING`，资料里只有
  `NBF industrial supplies trading` 或 `NBF` + 同一个城市/电话）。只要同时满足：
  ① 位于客户所在国家；② 核心词（如 NBF）一致；③ 有地址/电话/行业能对上，
  就可以当作同一个实体，并在值后面注明依据（来源域名 + 匹配点），不要因为名字差几个词就说"未找到"。
- 只有在资料能把这个国家的实体和客户给的公司名对上时，才按正常方式填写。
- summary 里要明确指出“已确认是 X 国实体”还是“只找到别国同名公司，需向客户确认”。

【逐字段要求】
1. 公司名称：官方全称。若资料显示存在多家同名/近名公司、无法确认是哪一家，必须写成
   `XXX（存疑：资料中可能包含多家同名公司，候选：A / B / C，需向客户确认）`。
2. 公司网址：官方域名，只填域名，不要 http:// 前缀和路径。
3. 公司规模（人员 / 销售额）：分开写清楚，例如“员工约 120 人（LinkedIn）；年营收约 3500 万美元（2023，Bloomberg）”。
   都查不到填“未找到”。**只有单一来源时，在末尾加“（单一来源）”**；只有低可信聚合站给出时，写“XXX（来源：RocketReach，仅供参考）”。
4. 公司地址：总部/注册地址，含城市与国家。**必须是客户所在国家（{country_hint}）的地址**；
   如果只找到别国同名公司的地址，写 `未找到（检索到的同名公司位于 X 国，疑似他公司）`。
   若不同来源给出不同国家的地址，只保留与该公司身份一致的那个，并在末尾注明“（另一来源显示：……，疑似他公司，已排除）”。
5. 公司业务及定位：主营产品与服务，以及它在产业链里的位置（制造商/总包/服务商/渠道等），两三句话。
6. 招标项目（时间 / 项目 / 中标金额 / 产品）：**每一条中标/招标记录单独一行**，用竖线分隔：
   `时间 | 招标方或项目名 | 中标金额（含币种） | 涉及产品`
   多条用换行分隔。**只有当资料明确显示是“这家公司”中标或投标时才能写；如果中标公告属于其它公司，禁止写入。**
   缺某个子项就写“时间未注明”“金额未注明”，**不要因为缺一项就丢掉整条记录**；
   确实一条记录都找不到时才填“未找到”。
7. 客户类型（代理商 / 贸易商 / 经销商 / 终端 / 集成商）：判断的是**这家公司自己**在供应链里扮演什么角色
   （也就是：它是我司的哪一类潜在客户），**不是它的客户是谁**。只能在这五类里选（可多选，用“、”连接），必须紧跟依据：
   `终端用户（依据：资料显示其为自建工厂/自用项目）`。
   - 如果这家公司本身就在生产同类产品（显示屏/视听设备制造商），不要硬套五类，直接写
     `同业制造商（依据：资料显示其自产 LED 显示屏）`。
   - 证据不足时填“未找到（推测：……）”。
   - 禁止把“它给学校/政府/电视台供货”当成它是终端用户的理由。
8. 公司不良记录：只收录明确归因到该公司的诉讼、失信被执行、行政处罚、重大纠纷、欺诈指控、负面新闻，
   每条注明时间与来源网站域名：`2023-05 | 买卖合同纠纷（裁判文书网）`，多条用换行分隔。
   **必须来自 [资料片段] 里带网址的具体来源**；如果只有 [搜索概述] 提到、却找不到对应的来源链接，
   不要写成正式记录，最多在末尾补一句“（另有概述提及，未找到原始来源，待核实）”。
   **如果资料中没有出现任何此类记录，必须填“未发现公开不良记录”**，不要写成“无”或留空。
9. 联系人在公司的职位：跟客户聊天的人叫 “{contact_name}”。依据资料判断这个人在**这家公司**里的职位/角色，
   例如：创始人/老板、总经理、采购经理、技术总监、项目经理、市场经理、工程师、普通员工等。
   格式：`采购经理（依据：LinkedIn 显示其在 XX 公司任 Procurement Manager）`。
   - 必须有**同时指向这个人和这家公司**的资料才能下结论（LinkedIn 个人页、官网团队页、新闻署名、招投标联系人等都算）。
   - 重名很常见：如果资料里是同名但明显对不上这家公司的人，**不要采用**。
   - 找不到该联系人的信息，填 `未找到（资料中未出现该联系人，建议直接向客户确认）`；有线索但不能确定时写 `未找到（推测：……）`。
   - **绝对不要仅凭姓名猜测职位、级别或性别**。

【summary】
一到两句话概括：做什么的、规模量级、属于哪类客户。

【输出】
严格输出 JSON，不要任何解释、不要 markdown 代码块：
{
  "summary": "……",
  "rows": [
    {"field": "公司名称", "value": "……", "sources": ["leyard.com", "wikipedia.org"], "uncertain": false},
    ...（字段名与下面给定字段完全一致、顺序一致）
  ]
}

每个字段除了 value 还必须给出两个元信息：
- sources：支撑该字段结论的**来源域名**（只写域名，不要 http、不要路径），1~4 个；该字段没有来源就填空数组 []。
- uncertain：该字段结论是否不确定。只要 value 里写了“存疑 / 推测 / 待核实 / 单一来源 / 仅供参考”等字样，这里必须填 true，否则填 false。
这两个元信息会用于给每个字段单独打准确率分，务必如实填写，不要为了好看而多写来源。

字段列表（顺序不可变）：
""" + "\n".join(f"- {f}" for f in TABLE_FIELDS)


def _shorten(text, limit: int = 900) -> str:
    if not text:
        return ""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit] + "..."


def _parse_json_response(text: str) -> dict:
    """容错解析模型返回的 JSON（去掉可能的 ```json 包裹）"""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start:end + 1]
    return json.loads(text)


def _build_raw_report(company: str, entity: dict, blocks, sources,
                      contact_name: str = "", contact_source: str = "") -> str:
    """拼给大模型看的资料，标注来源等级"""
    lines = [
        f"客户提供的公司名：{company}",
        f"确认后的官方全称：{entity.get('official_name') or company}",
        f"别名：{'、'.join(entity.get('aliases') or []) or '无'}",
        f"官网域名：{entity.get('domain') or '未提供'}",
        f"总部国家：{entity.get('country') or '未知'}",
        f"是否存在同名歧义：{'是' if entity.get('ambiguous') else '否'}",
        f"跟客户聊天的人（联系人）姓名：{contact_name or '未知'}"
        + (f"（来源：{contact_source}）" if contact_source else ""),
    ]
    if entity.get("candidates"):
        lines.append(f"同名候选：{'、'.join(entity['candidates'])}")

    lines.append("\n[搜索概述]")
    for _, block in blocks:
        if block.get("answer"):
            lines.append("- " + _shorten(block["answer"], 500))

    lines.append("\n[资料片段]")
    for i, src in enumerate(sources[:12], 1):
        label = TIER_LABEL.get(src.get("tier"), "其它")
        lines.append(f"{i}. 【{label}】{src['title']} — {src['url']}")
        if src.get("content"):
            lines.append(f"   {src['content']}")
    return "\n".join(lines)


def _fallback_rows(company: str, blocks) -> list:
    """整理失败时的兜底表格：只放搜索概述，不编造字段"""
    overview = ""
    for _, block in blocks:
        if block.get("answer"):
            overview = _shorten(block["answer"], 600)
            break
    rows = [{"field": f, "value": "未找到", "sources": [], "uncertain": True, "score": 5}
            for f in TABLE_FIELDS]
    rows[0] = {"field": TABLE_FIELDS[0], "value": company, "sources": [], "uncertain": True, "score": 30}
    if overview:
        rows[4] = {"field": TABLE_FIELDS[4], "value": overview, "sources": [], "uncertain": True, "score": 40}
    return rows


async def _structure_table(company: str, entity: dict, raw_report: str, blocks,
                           domain: str = "", contact_name: str = "",
                           country_hint: str = "") -> tuple:
    """调用大模型把资料整理成表格，返回 (summary, rows)。rows 每项含 field/value/sources/uncertain/score"""
    _r = _research()
    if not (_r.openai_api_base and _r.openai_api_key):
        return "", _fallback_rows(company, blocks)

    try:
        client = AsyncOpenAI(api_key=_r.openai_api_key, base_url=_r.openai_api_base)
        system_prompt = STRUCT_PROMPT.replace(
            "{contact_name}",
            contact_name or "（客户资料里没有姓名，该字段填“未找到”）"
        ).replace(
            "{country_hint}", country_hint or "未知（客户资料里没有国家）"
        )
        response = await client.chat.completions.create(
            model=STRUCT_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": raw_report},
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )
        data = _parse_json_response(response.choices[0].message.content)

        # 按固定字段顺序重排、补齐缺失字段，并逐字段打分
        raw_rows = {r.get("field"): r for r in (data.get("rows") or []) if isinstance(r, dict)}
        rows = []
        for field in TABLE_FIELDS:
            item = raw_rows.get(field) or {}
            value = str(item.get("value") or "未找到")
            field_sources = [s for s in (item.get("sources") or []) if str(s).strip()][:4]
            uncertain = bool(item.get("uncertain")) or any(
                mark in value for mark in ("存疑", "推测", "待核实", "单一来源", "仅供参考")
            )
            rows.append({
                "field": field,
                "value": value,
                "sources": [str(s) for s in field_sources],
                "uncertain": uncertain,
                "score": _field_score(value, field_sources, domain, uncertain),
            })
        summary = _shorten(data.get("summary"), 300)
        return summary, rows
    except Exception as e:
        print(f"整理公司调研表格失败，使用兜底表格: {e}")
        return "", _fallback_rows(company, blocks)


# ==================== 主流程 ====================

async def research_company(phone: str, company: str, website: str = "", force: bool = False) -> dict:
    """
    搜索一家公司的公开信息并整理成表格落库。

    :param phone: 客户手机号（带 @c.us）
    :param company: 公司名
    :param website: 官网（可选，用于锚定实体，能显著提高准确率）
    :param force: True 时忽略已有结果强制重搜
    :return: {"ok": bool, "cached": bool, ...}
    """
    company = (company or "").strip()
    if not company:
        return {"ok": False, "error": "company is required"}

    key = f"{phone}|{company.lower()}"
    if key in _inflight:
        return {"ok": True, "cached": True, "running": True, "data": None}
    _inflight.add(key)
    try:
        return await _research_company_inner(phone, company, website, force)
    finally:
        _inflight.discard(key)


async def _research_company_inner(phone: str, company: str, website: str, force: bool) -> dict:
    # 已有结果直接返回，避免重复消耗搜索额度
    if not force:
        existing = await get_company_research(phone)
        if existing and existing.get("status") == "done":
            return {"ok": True, "cached": True, "data": existing}

    if not _research().tavily_api_key:
        return {"ok": False, "error": "TAVILY_API_KEY is not configured"}

    domain = _domain_of(website)
    had_website = bool(domain)

    # ---------- 客户所在国家（背调必须以客户国家为准）----------
    country_zh, country_en = await _customer_country(phone)
    country_hint = f"{country_zh}（{country_en}）" if country_zh else ""
    if country_hint:
        print(f"[背调] 客户所在国家: {country_hint}")

    # ---------- 取联系人姓名（用于搜"他在公司的职位"）----------
    contact_name = ""
    contact_source = ""
    try:
        from dbmysql.repositories.company_research_repository import get_contact_name
        raw_name, contact_source = await get_contact_name(phone)
        # pushname 经常是公司名，这种不拿去做"人名"检索，避免搜出一堆无关内容
        if raw_name and not (contact_source == "pushname" and _looks_like_company(raw_name)):
            contact_name = raw_name
        else:
            contact_source = ""
    except Exception as e:
        print(f"取联系人姓名失败: {e}")

    # ---------- 第一批：立刻并发检索（官网锚定 + 名称检索 + 联系人职位 + 国家限定）----------
    first_blocks = await _run_queries(
        _immediate_queries(company, domain, contact_name,
                           country_en=country_en, country_cn=country_zh))

    # 官网域名校验：抓到的页面里必须提到公司名，否则判定域名不可信，回退成按名称检索
    domain_verified = False
    if domain:
        if _domain_plausible(company, domain, first_blocks):
            domain_verified = True
        else:
            print(f"官网域名 {domain} 的页面未提到「{company}」，判定不可信，改为按名称检索")
            domain = ""

    # ---------- 实体确认 ----------
    entity = await _resolve_entity(company, domain, first_blocks, country_hint=country_hint)

    # 实体确认给出的域名同样要过校验，否则不采信
    entity_domain = entity.get("domain") or ""
    if entity_domain and entity_domain != domain:
        if _domain_plausible(company, entity_domain, first_blocks):
            domain, domain_verified = entity_domain, True
        else:
            entity["domain"] = ""
    domain = entity.get("domain") or domain

    # 参与"是否提到这家公司"判断的名称（不含域名，避免自我印证）
    names = [company, entity.get("official_name") or ""] + list(entity.get("aliases") or []) + \
            list(entity.get("candidates") or [])
    names = [n for n in dict.fromkeys(names) if n]

    # ---------- 第二批：只有拿到新名字时补搜 ----------
    extra_blocks = await _run_queries(_entity_queries(entity, company))

    blocks = first_blocks + extra_blocks
    if not blocks:
        await save_company_research(
            phone_number=phone, company=company, website=website,
            status="failed", summary="搜索失败", table_data=[], sources=[],
        )
        return {"ok": False, "error": "all searches failed"}

    # ---------- 来源分级过滤 ----------
    sources = _collect_sources(blocks, names, domain)

    # ---------- 结构化 ----------
    raw_report = _build_raw_report(company, entity, blocks, sources, contact_name, contact_source)
    summary, rows = await _structure_table(company, entity, raw_report, blocks, domain, contact_name,
                                           country_hint=country_hint)

    # ---------- 准确率评分 ----------
    confidence, label, reasons = _compute_confidence(entity, sources, rows, domain_verified, had_website)

    await save_company_research(
        phone_number=phone,
        company=entity.get("official_name") or company,
        website=website,
        status="done",
        summary=summary,
        table_data=rows,
        raw_report=raw_report,
        sources=sources,
        searched_by="ai",
        confidence=confidence,
        confidence_label=label,
        confidence_reasons=reasons,
    )

    data = await get_company_research(phone)

    # 推送前端，业务员不用刷新就能看到
    await _push_to_owner(phone, entity.get("official_name") or company, summary, confidence, label)

    return {"ok": True, "cached": False, "data": data}


async def research_company_background(phone: str, company: str, website: str = "", force: bool = False):
    """
    后台跑一次调研：立刻返回，不阻塞 AI 回复客户。
    结果落库后由 WebSocket 推给业务员的聊天页面。
    返回 asyncio.Task，调用方可以不等（也可以 await 它做测试）。
    """
    try:
        task = asyncio.create_task(research_company(phone, company, website, force))
    except Exception as e:
        print(f"启动后台调研失败，改为同步执行: {e}")
        return await research_company(phone, company, website, force)

    # 任务异常不能把事件循环搞脏
    task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
    return task


async def _push_to_owner(phone: str, company: str, summary: str, confidence: int = 0, label: str = ""):
    """通过 WebSocket 把调研完成事件推给负责该客户的业务员"""
    try:
        from services.websocket_manager import manager

        customer = await query_customers(phone_number=phone)
        recipient = (customer or {}).get("recipient")
        if not recipient:
            return

        await manager.broadcast_to_recipient(recipient, {
            "type": "company_research",
            "phone": phone,
            "company": company,
            "summary": summary or "",
            "confidence": confidence,
            "confidence_label": label,
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
    except Exception as e:
        print(f"推送公司调研结果失败: {e}")
