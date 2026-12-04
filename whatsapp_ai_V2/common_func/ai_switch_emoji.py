"""握手表情（AI 开关暗号）的唯一解析规则。

背景：这个暗号原本有两套实现，判定口径还不一样——
  · `api/client.py` 的 `/client/emoji` 用**子串**匹配：`"🤝" in body`
  · `api/dbchat.py` 的存消息入口用**整条等值**匹配
结果：
  · 「Any questions or thoughts, feel free to let me know🤝」这种正常句子
    只要带一个握手，就把 AI 停了（线上真实发生过）；
  · 「🤝🤝🤝」在两个入口判出不同结果（一个恢复、一个忽略）；
  · 双握手（恢复）到底灵不灵，取决于消息还夹带了什么、走的哪条链路。

现在两个入口共用本模块，只有一条规则：

    整条消息只有 1 个 🤝          → "pause"   暂停 AI
    整条消息有 2 个或更多 🤝       → "resume"  恢复 AI
    夹带了任何其它字符             → None      不是暗号，一律忽略

变体选择符（FE0F/FE0E）、零宽连接符（ZWJ）、肤色修饰符都先清掉再判断，
所以 🤝️🤝 和 🤝🤝 等价。
"""

HANDSHAKE_EMOJI = "\U0001F91D"

# 这些字符只是表情的“修饰”，不影响暗号含义，判断前统一去掉
_NOISE_CHARS = (
    "\ufe0f",   # VS16
    "\ufe0e",   # VS15
    "\u200d",   # ZWJ
    "\U0001F3FB",
    "\U0001F3FC",
    "\U0001F3FD",
    "\U0001F3FE",
    "\U0001F3FF",
)

PAUSE = "pause"
RESUME = "resume"


def clean(text) -> str:
    """去掉表情修饰符与首尾空白，得到用于判定的正文。"""
    out = str(text or "")
    for ch in _NOISE_CHARS:
        out = out.replace(ch, "")
    return out.strip()


def classify(text) -> str | None:
    """把一条消息判定成 pause / resume / None。"""
    body = clean(text)
    if not body:
        return None
    if any(ch != HANDSHAKE_EMOJI for ch in body):
        return None
    return PAUSE if len(body) == 1 else RESUME
