"""消息来源分类（对应《防止ai误接入情况.md》§5.1）。

为什么需要：
    目前系统只有「客户 / 非客户」二分：
      * `role='user'` → 客户
      * 其它一切（业务员人工发送、AI 自动发送）→ 都被改写成业务员显示名
    写 `conversations` 时更进一步：非 `user` 一律标成 `ai`
    （`common_func/client_data.py: _mirror_to_conversations`）。
    结果 AI 读上下文时，业务员说过的话被当成 AI 自己说过的
    （`workflow_test2/api/myteam.py:383` → `role=="user" else "AI"`）。

设计原则（严格遵守实施计划）：
    1. 只做加法，不改变现有 `role` 字段的取值语义 → 所有既有消费者零影响。
    2. 无法可靠判断时不猜：返回 `unresolved`，并保留原始信息。
    3. 绝不允许「来源不明」被当作触发 AI 的依据。

已知能力边界：
    UltraMsg 的 `message_create`（己方发送）不区分「业务员在手机上发的」
    还是「AI 通过 API 发的」。因此当前 `fromMe` 消息只能标成
    `outbound_unresolved`。要区分 HUMAN / AI，需要发送方（n8n 或 6003）
    在入库时显式传 `origin`——这属于阶段七（n8n）的接入点。
"""

from __future__ import annotations

# 来源取值（写库时原样落库，长度 <= 16）
CUSTOMER = "customer"                  # 客户本人发送
HUMAN = "human"                        # 业务员人工发送（需显式声明）
AI = "ai"                              # AI 自动发送（需显式声明）
SYSTEM = "system"                      # 回执 / ACK / 系统事件
OUTBOUND_UNRESOLVED = "outbound_unresolved"  # 己方发送，但无法区分人工/AI
UNRESOLVED = "unresolved"              # 无法判断

VALID = frozenset({CUSTOMER, HUMAN, AI, SYSTEM, OUTBOUND_UNRESOLVED, UNRESOLVED})

# 这些是状态回执，不是消息
ACK_EVENTS = frozenset({
    "message_ack", "ack", "message_reaction", "message_delivered", "message_read",
})

# 客户侧角色写法
_CUSTOMER_ROLES = frozenset({"user", "customer"})
# AI 侧角色写法（显式声明时才出现）
_AI_ROLES = frozenset({"ai", "assistant", "bot"})


def normalize(value: str) -> str:
    """把来源值归一化；非法值返回空串。"""
    v = (value or "").strip().lower()
    return v if v in VALID else ""


def classify(
    role: str,
    *,
    from_me: bool | None = None,
    event_type: str = "",
    declared: str = "",
    author: str = "",
) -> str:
    """判断一条消息的来源。

    优先级：
        1. 调用方显式声明的 origin（来自 n8n / 发送链路）——最可靠
        2. ACK / 回执事件 → system
        3. 己方发送（from_me 或 message_create）：
             author 非空 → human（手机端发出的消息，author 是设备 LID）
             author 为空 → outbound_unresolved（经 API 发送：AI 或 CRM 手动）
        4. role 为 user/customer → customer
        5. role 为 ai/assistant/bot → ai
        6. 其余 → unresolved（保留原样，不推断）

    关于 `author`（2026-11-13 用生产回显验证）：
        * 手机端发送：author = "120989883044054:18@lid" 之类的设备 LID
        * API 发送：author = ""
        78 条回显里 68 条为 @lid、10 条为空；5 条已知 AI 发送全部为空。
    """
    d = normalize(declared)
    if d:
        return d

    et = (event_type or "").strip().lower()
    if et in ACK_EVENTS:
        return SYSTEM

    if from_me is True or et == "message_create":
        if (author or "").strip():
            return HUMAN
        return OUTBOUND_UNRESOLVED

    r = (role or "").strip().lower()
    if r in _CUSTOMER_ROLES:
        return CUSTOMER
    if r in _AI_ROLES:
        return AI

    return UNRESOLVED


def is_customer(origin: str) -> bool:
    return normalize(origin) == CUSTOMER


def is_outbound(origin: str) -> bool:
    """是我方发出的（人工 / AI / 待定）。"""
    return normalize(origin) in {HUMAN, AI, OUTBOUND_UNRESOLVED}


def is_ai(origin: str) -> bool:
    """确定是 AI 发出的。`outbound_unresolved` 不算。"""
    return normalize(origin) == AI


def is_human(origin: str) -> bool:
    """确定是业务员人工发出的。`outbound_unresolved` 不算。"""
    return normalize(origin) == HUMAN


def to_conversation_role(origin: str) -> str:
    """把来源映射为 `conversations.role` 的兼容值。

    目前 `conversations.role` 只有 user / ai 两个值被下游依赖
    （6003 构造上下文、n8n 获取历史）。在阶段五统一切换消费者之前，
    这里保持返回 user / ai，**不改变现有行为**：
      * 客户 → user
      * AI / 人工 / 待定 → ai（历史行为；真实来源另存 origin 列）
    阶段五会把「人工」改成业务员显示名，届时需要同步改上下文构造。
    """
    return "user" if is_customer(origin) else "ai"
