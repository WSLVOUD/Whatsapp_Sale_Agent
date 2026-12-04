"""
AI 回复出口的统一"消毒"。

为什么需要：
    业务侧用 🤝 当"暂停 AI"的暗号、🤝🤝 当"接入 AI"的暗号
    （见 web/frontend/js/ai-switch.js 和 IFP-sam-业务流程.json 里的「判断表情」）。
    但模型本身非常爱用 🤝（历史聊天记录里 AI 发出去的 🤝 有 300+ 条）。
    一旦 AI 回复里出现 🤝：
        · 如果 WhatsApp 把自己发出的消息也回推到 webhook，
          这条 AI 回复就会被当成"业务员的暂停暗号"，把 AI 自己关掉；
        · 即使是客户看到的文案，混着握手表情也容易被误读成"人工接管"的信号。
    所以所有要发给客户的 AI 文案，出口统一抹掉 🤝。
"""

import re

# 🤝 本体 + 可能的肤色修饰 + 用零宽连接符连起来的连续握手（🤝🤝 / 🤝🏻 等）
_HANDSHAKE = re.compile(
    "\U0001F91D[\U0001F3FB-\U0001F3FF]?"
    "(?:\u200d\U0001F91D[\U0001F3FB-\U0001F3FF]?)*"
)
_PROVIDER_ERROR = re.compile(
    r"(?i)\b(?:Error code:\s*\d{3}\b|service_unavailable_error\b)"
)

# 破折号：— (U+2014) / – (U+2013) / ― (U+2015) / ─ / —— / -- / —
# 业务要求：AI 文案里不能出现破折号（太像 AI 写的）
_DASHES = re.compile(r"\s*(?:[\u2012\u2013\u2014\u2015\u2500]{1,3}|-{2,})\s*")

# 模型偶尔把「工具调用」当文本打出来（<tool_call>…</tool_call>、
# DeepSeek 的 ｜｜DSML｜｜ 调用块、<hand_off/> 这类自闭合标签），
# 这种东西绝对不能发给客户，出口统一抹掉。
_TOOL_BLOCK = re.compile(
    r"<\s*tool_call\b[^>]*>[\s\S]*?<\s*/\s*tool_call\s*>"
    r"|<\s*tool_call\b[^>]*>[\s\S]*$"
    r"|<\s*/\s*tool_call\s*>"
    r"|<\s*[｜|]{1,2}\s*DSML\s*[｜|]{1,2}[\s\S]*$"
    r"|<\s*/?\s*(?:hand_off|send_testimonial_video|update_info|text2img)\b[^>]*/?>",
    re.I,
)


def sanitize_reply(text: str, fallback: str = "Got it, thank you.") -> str:
    """
    去掉 AI 文案里的 🤝（含肤色修饰、变体选择符、零宽连接符），并收拾残留空白。
    抹完变成空串时返回 fallback —— 绝不给客户发空消息。
    """
    if not text or not text.strip():
        return fallback

    error_match = _PROVIDER_ERROR.search(text)
    if error_match:
        text = text[:error_match.start()].rstrip(" \t\r\n-—:;")

    cleaned = _HANDSHAKE.sub("", text)
    # 把误输出的工具调用整段删掉
    cleaned = _TOOL_BLOCK.sub("", cleaned)
    # 模型有时会把历史里的 "ai: ..." / "user: ..." 连前缀一起抄出来发出去
    cleaned = re.sub(r"^\s*(?:ai|user|assistant|customer)\s*[:：]\s*", "",
                     cleaned, flags=re.I)
    # 破折号一律不要（客户看着像 AI 写的）。
    # — (em dash) / – (en dash) / ― / —— / -- 都换成逗号，句尾的换成句号。
    cleaned = _DASHES.sub(", ", cleaned)
    cleaned = re.sub(r",\s*(?=[.!?])", "", cleaned)          # "… , ." → "… ."
    # 中文句子里的逗号用全角
    cleaned = re.sub(r"(?<=[\u4e00-\u9fff])\s*,\s*(?=[\u4e00-\u9fff])", "，", cleaned)
    # 抹掉表情后可能留下的 "  ," " ." 之类的孤零零标点，以及多余空白
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"[ \t]+([,.!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = cleaned.strip()
    # 只剩标点也算空
    if not cleaned or re.fullmatch(r"[\s,.!?;:~\-—…]*", cleaned):
        return fallback
    return cleaned


# ==================== 剥掉"分析过程"，只留成品话术 ====================

# 分节标题：===总体话术内容=== / ## 标题 / 【时间节点判断】
_SECTION_MARK = re.compile(
    r"^\s*(?:={3,}.*?={3,}|#{2,}\s*.*|【[^】]{0,40}】)\s*$"
)
# 分析特征词：整行出现这些就丢掉
_ANALYSIS_HINT = re.compile(
    r"(客户类型|类型判断|时间节点|节点判断|依据\s*[:：]|分析\s*[:：]|思路\s*[:：]|策略\s*[:：]|"
    r"建议\s*[:：]|话术\s*[:：]|回复\s*[:：]|下一步\s*[:：]|风险\s*[:：]|关注\s*[:：]|"
    r"阶段\s*[:：]|置信度|STEP\s*\d|步骤\s*\d|第[一二三四五六七八九十]步)"
)
# 行首列表符号
_LIST_PREFIX = re.compile(r"^\s*(?:\d{1,2}[.、)）]|[-*•])\s+")
# 常见"引导语"前缀（"以下是给客户的话："/"话术：" / "回复：" 等）
_LEAD_IN = re.compile(
    r"^\s*(?:以下是|下面是|这是|下面|这里)[^：:\n]{0,14}[：:]\s*"
    r"|^\s*(?:回复|话术|给客户(?:的)?话|建议回复|回复客户|发送内容)\s*[:：]\s*"
)


def strip_analysis(text: str) -> str:
    """
    把 AI 输出里的"分析过程"剥掉，只留真正要发给客户的那段话。

    典型输入：
        ===客户分析===
        【时间节点判断——现在是 2026/11/2 15:57】
        1. 今天 13:05 客户主动来问「有价了没有」…
        依据：客户一上来就追问…
        ===总体话术内容===
        朋友，快了，下午可以发给你。CAD 图我一起给你。

    输出：
        朋友，快了，下午可以发给你。CAD 图我一起给你。

    规则（宁可多删，不能把分析发给客户）：
      1. 有 "===总体话术内容===" 这类分节 → 只取那一段之后的正文
      2. 丢弃分节标题、markdown 标题/分隔线/引用标记
      3. 丢弃带分析特征词的行（依据/客户类型/时间节点/STEP…）
      4. 去掉 "以下是/话术：" 这类引导语前缀
      5. 清掉加粗/斜体/行内代码残留符号
    """
    if not text:
        return ""
    raw = str(text).replace("\r\n", "\n").replace("\r", "\n")

    # 1) 优先取「总体话术内容」之后的内容
    m = re.search(r"={2,}\s*(?:总体话术|话术内容|回复内容|发送内容)[^=]*={2,}", raw)
    if m:
        raw = raw[m.end():]
    else:
        m2 = re.search(r"={2,}\s*客户分析\s*={2,}", raw)
        if m2:
            nxt = re.search(r"={2,}[^=\n]{1,20}={2,}", raw[m2.end():])
            if nxt:
                raw = raw[:m2.start()] + raw[m2.end() + nxt.end():]
            else:
                raw = raw[:m2.start()]

    # 2) 去掉代码块围栏
    raw = re.sub(r"```[a-zA-Z]*", "", raw)

    kept = []
    for line in raw.split("\n"):
        s = line.strip()
        if not s:
            continue
        if re.fullmatch(r"#{1,6}\s*.*", s):      # markdown 标题
            continue
        if re.fullmatch(r"[-=_*]{3,}", s):       # 分隔线
            continue
        if s.startswith(">"):                    # 引用块
            s = s.lstrip(">").strip()
            if not s:
                continue
        # 先去掉行首列表符号和「话术：/以下是…：」这类引导语，
        # 再判断是不是分析行 —— 否则 "话术：正文" 会被当成分析整行删掉
        s = _LIST_PREFIX.sub("", s)
        s = _LEAD_IN.sub("", s)
        if not s:
            continue
        if _SECTION_MARK.match(s):
            continue
        if _ANALYSIS_HINT.search(s):
            continue
        # "客户 13:05 追问价格" 这种带时间点的复盘句：我们回复客户时不会自称"客户"，
        # 也不会写时间点，命中就当成分析删掉
        if "客户" in s and re.search(r"\d{1,2}[:：]\d{2}", s):
            continue
        kept.append(s)

    out = "\n".join(kept)
    out = re.sub(r"\*\*(.+?)\*\*", r"\1", out)
    out = re.sub(r"`([^`]*)`", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()

# ==================== 防复读 ====================

def is_echo_of(reply: str, snippet: str, min_ratio: float = 0.85) -> bool:
    """
    判断模型是不是把历史里的某句话原样复读了一遍（最常见：把视频说明又发一次）。

    用相似度而不是完全相等，因为模型可能只改一个标点。
    """
    try:
        import difflib
        a = re.sub(r"\s+", " ", (reply or "")).strip().lower()
        b = re.sub(r"\s+", " ", (snippet or "")).strip().lower()
        if not a or not b:
            return False
        return difflib.SequenceMatcher(None, a, b).ratio() >= min_ratio
    except Exception:
        return False


# ==================== 业务员身份纠错 ====================
# 为什么需要：同一个客户可能先后给两个业务员的 WhatsApp 发过消息
#   （官网表单提交两次，拿到两个 service code），聊天历史里就混着
#   "I am Ethan" 这种自我介绍。模型会跟着历史模仿，于是出现了
#   **elian 的号码发出「I am Ethan」** 的错位。
# 这里在出口按「这条消息实际由谁发出」把名字纠正回来。

_SALE_DISPLAY = {
    "elian.zhu": "Elian",
    "elian": "Elian",
    "ethan.dai": "Ethan",
    "ethan": "Ethan",
    "johnny": "Johnny",
    "flori.fan": "Flori",
    "flori": "Flori",
    "sam": "Sam",
}


def _sale_display(recipient: str) -> str:
    r = (recipient or "").strip().lower()
    if r in _SALE_DISPLAY:
        return _SALE_DISPLAY[r]
    r = r.replace("@isemc.com", "")
    if r in _SALE_DISPLAY:
        return _SALE_DISPLAY[r]
    base = r.replace(".", " ").split(" ")[0] if r else ""
    return _SALE_DISPLAY.get(base, "")


def enforce_sale_identity(text: str, recipient: str) -> str:
    """
    把回复里「说错人」的自我介绍改成正确的业务员名字。

    只改明确自我介绍的句式，不碰正文里提到的客户/第三方人名：
        I am Ethan / this is Ethan / Ethan here / 我是Ethan
    返回修正后的文本；没有收件人信息时原样返回。
    """
    if not text:
        return text
    correct = _sale_display(recipient)
    if not correct:
        return text

    def _keep_case(m, repl: str) -> str:
        """原句首字母大写时，替换后也保持大写（避免 'This is' 变成 'this is'）"""
        seg = m.group(0)
        return repl[0].upper() + repl[1:] if seg[:1].isupper() else repl

    others = sorted({v for v in _SALE_DISPLAY.values() if v.lower() != correct.lower()},
                    key=len, reverse=True)
    out = text
    for other in others:
        o = re.escape(other)
        out = re.sub(rf"(?i)\bI am {o}\b", lambda m: _keep_case(m, f"I am {correct}"), out)
        out = re.sub(rf"(?i)\bI'm {o}\b", lambda m: _keep_case(m, f"I'm {correct}"), out)
        out = re.sub(rf"(?i)\bthis is {o}\b", lambda m: _keep_case(m, f"this is {correct}"), out)
        out = re.sub(rf"(?i)\b{o} here\b", lambda m: _keep_case(m, f"{correct} here"), out)
        out = re.sub(rf"(?i)^\s*{o}\s*(?:from|@)\s*iSEMC",
                     lambda m: _keep_case(m, f"{correct} from iSEMC"), out, flags=re.M)
        out = re.sub(rf"(?i)\b我是\s*{o}\b", f"我是{correct}", out)
    if out != text:
        print(f"[身份纠错] 回复里的业务员名已纠正为 {correct}（收件人 {recipient}）")
    return out
