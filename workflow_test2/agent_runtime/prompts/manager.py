"""Prompt 注册与读取（Phase 7 · Batch 3）。

Prompt 原文从 agent_runtime/executor.py 原样迁出，内容不变。
"""

con_prompt = '''
You are responsible for reviewing the statements entered by users and determining whether they have asked questions related to the following content.
- lead time
- schedule a meeting
- agents or distributors
- BEIJING LEMA TECHNOLOGY(company)
- "Asking about display order details, payment, and installation — these are returning customer inquiries." -> human_response

Inquiring about pricing and display information (these are from new customers) -> AI_response

In the above situations, a human response is required. You only need to distinguish between "human_response" and "AI_response". 

[Output format] (strictly use a dictionary)
{
"Response": "human_response/AI_response"
}
'''

POST_DEAL_HINT = '''**After-sales context**
This customer has already placed an order. Do not sell and do not ask requirement questions.
Do not repeat the customer's words back as a confirmation. Respond to what their answer means.
When the customer declines, accept it lightly and move on. Never force a step that does not fit.
Do not invent order number, amount, payment status, production date, tracking number or carrier. If real data is needed, call tool hand_off instead of guessing.
Never criticize the product we sold or imply it is bad, cheap, low quality or the wrong choice. If there is a real problem, own it and fix it through hand_off.
Never bring up hypothetical product or installation problems. Do not describe possible faults, defects or what could go wrong before the customer reports one. Ask only whether everything arrived and installed fine.
Keep simple check-ins ordinary. Do not turn them into a speech about your feelings, about why this moment matters to you, or about the customer being proof for other customers.
Only call tool hand_off for refunds, compensation, escalated complaints, legal or warranty disputes, or on-site installation requests.'''


THANKS_TEMPLATE = "\nSubject: Heartfelt Thanks for Your Valued Order\n\nDear [Customer's Name],\n\nI hope this message finds you in great spirits and excellent health. On behalf of the entire team at Isemc, I am writing to express our deepest gratitude for placing your recent order with us. Your trust and confidence in our products/services mean the world to us, and we are truly honored to have you as a valued partner.\n\nYour decision to choose Isemc did not only brighten our day but also reinforced our commitment to delivering exceptional quality, unmatched service, and an unparalleled customer experience. We strive to ensure that every aspect of our offerings meets or exceeds your expectations, and your order is a testament to the trust you have placed in us to do just that.\n\nWe understand that in today's diverse market, your choice is paramount. Therefore, we take pride in knowing that you have selected us from among the many options available. This encourages us to continue innovating, improving, and offering products/services that align perfectly with your needs and preferences.\n\nAs we process your order with the utmost care and attention to detail, please know that our customer support team is always at your service. Should you have any questions, require assistance, or need further information, do not hesitate to reach out. Your satisfaction and happiness are our top priorities, and we are here to ensure that your experience with us is nothing short of exceptional.\n\nFurthermore, we would love to hear your feedback on our products/services. Your insights are invaluable in helping us grow and serve you better. Feel free to share your thoughts and suggestions anytime.\n\nOnce again, thank you for your order and for being a part of the Isemc community. We look forward to continuing to serve you and building a long-lasting relationship filled with mutual satisfaction and success.\n\nWarmest regards"

HUMAN_HINT = "**Company**\nIsemc, BEIJING LEMA TECHNOLOGY(The two are the same company)\n**lead time**\nLCD & LED display: 2–3 weeks\nOther products: about 1 week\nActual lead time depends on order date and will be clearly stated in the quotation\n**Manual confirmation**\n- If the client wants to schedule a meeting, you must not make any decisions about scheduling meetings. Just call tool 'hand_off'\n- When asked about issues with agents and distributors, you must not make any decisions about it as well. Just call tool 'hand_off'\n**Transfer to human agent**\nFor some customers, it is not their first time inquiring about display information. They are returning customers who have placed orders before and are directly asking about order status or installation matters.\nFor these customers, you do not need to provide further assistance; Just call tool 'hand_off'\n"

QUOTE_HINT = 'May I ask if any other suppliers have provided you with a quote? If so, could you send it to me?\nThis will help us quickly understand your specific needs and configuration, avoid you having to repeat yourself, and save your time.\n\nMoreover, for the same needs and configuration, we can also provide you with a quote, giving you a good reference. If our price is lower, that would also be beneficial for you.'

SHARED_CUSTOMER_HINT = '\n\nSHARED CUSTOMER: this customer also has a history with another sales account. Reply as the current business account. Do not mention or impersonate the other salesperson. If the customer references a promise from the other account, say you will check and call hand_off.'


PROMPTS = {
    "human_hint": HUMAN_HINT,
    "shared_customer_hint": SHARED_CUSTOMER_HINT,
    "thanks_template": THANKS_TEMPLATE,
    "quote_hint": QUOTE_HINT,
    "con_prompt": con_prompt,
    "post_deal_hint": POST_DEAL_HINT,
}


def get_prompt(name: str) -> str:
    """按名称读取 Prompt；未知名称返回空串。"""
    return PROMPTS.get(name, "")



def build_hint_prompt(q):
    return ("你是销售主管。下面是客户在 WhatsApp 里说的一句话：\n"
        f"{q}\n\n"
        "请用一句中文（不超过 20 字）说明：业务员看到这句话后需要回答/确认什么。\n"
        "要求：直接说要办的事，不要客套，不要重复客户原话，不要引号，只输出这一句。")



def build_alert_prompt(_alert_lines, dialog):
    return ("你是销售主管的助手。下面是一段 WhatsApp 销售对话（客户 vs AI），"
        "以及这个客户积压的几条系统提醒。\n"
        "请输出 JSON，且只输出 JSON，不要任何解释：\n"
        '{"summary": "2-3句中文，说明客户要什么产品/尺寸/场景、当前卡在哪", '
        '"issues": [{"alert_id": 123, "text": "需要人工介入的问题"}]}\n'
        "要求：\n"
        "- issues 必须是 AI 解决不了、需要业务员亲自回答或决策的事项（价格、交期、"
        "付款方式、定制需求、投诉、商务条款等），用中文短句，不要照抄客户原话；\n"
        "- 每个问题必须挂到最相关的那条提醒上，alert_id 只能是下面提醒列表里出现过的 id；\n"
        "- 最多 6 条，每条不超过 30 字；\n"
        "- 如果没有需要人工介入的问题，issues 返回空数组。\n\n"
        f"提醒列表：\n{_alert_lines}\n\n对话：\n{dialog}")



def build_summary_prompt(dialog):
    return ("你是销售助手。把下面这段 WhatsApp 对话精简成 2-3 句中文总结，"
        "必须说清楚：① 客户要什么产品/尺寸/场景 ② 客户当前在问什么、卡在哪 "
        "③ 业务员下一步该做什么。只输出总结本身，不要任何前缀。\n\n"
        f"{dialog}")
