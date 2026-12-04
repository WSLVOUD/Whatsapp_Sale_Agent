from agents import Agent, OpenAIChatCompletionsModel, set_tracing_disabled, ModelSettings
from agents_team.lazy_openai import LazyAsyncOpenAI
from llm_system.sale_prmopts import Turing_personality
from llm_system.post_deal_prompt import PostDeal_personality
from llm_system.after_sales_style import xige_style_block
from llm_system.followup_prompt import FollowUp_personality
from agents_team.tool_bootstrap import get_tools


def _build():
    set_tracing_disabled(disabled=True)

    client = LazyAsyncOpenAI()
    model = OpenAIChatCompletionsModel(model="deepseek-v4-flash", openai_client=client)

    model_settings = ModelSettings(
        temperature=0.1,           # 极低温度，减少随机性
        top_p=0.85,                # 缩小采样池
        frequency_penalty=0.2,     # 轻微惩罚重复词
        presence_penalty=0.1
    )




    # 定义 Manager（调度者）
    manager = Agent(
        name="Turing",
        instructions=Turing_personality,   #Turing_personality
        model=model,
        model_settings=model_settings,
        tools=get_tools("get_controller", "update_info", "text2img", "hand_off", "search_company", "send_case_video", "get_LEDs", "get_LCDs", "send_brochure", "analyze_customer_tool", "get_playbook_tool")

    )

    # 定义成交后（售后）Agent
    # 客户 state_follow == 3（成交客户）时使用，提示词与售前完全独立
    post_deal_agent = Agent(
        name="AfterSales",
        instructions=PostDeal_personality + "\n\n" + xige_style_block(),
        model=model,
        model_settings=model_settings,
        tools=get_tools("hand_off", "get_controller", "send_testimonial_video")
    )

    # 定义跟踪反馈 Agent
    # 用于「已报价、未成交」阶段：业务员在画像面板确认过客户类型、并打开「跟踪反馈 AI」后接管。
    # 没有工作流，打法完全由「AI 画像的客户类型 + 该类客户的话术心法(playbook)」决定。
    # 工具集和售前一致（发视频/彩页/产品/转人工都能用），约束也继承售前。
    followup_agent = Agent(
        name="FollowUp",
        instructions=FollowUp_personality,
        model=model,
        model_settings=model_settings,
        tools=get_tools("update_info", "text2img", "hand_off", "get_controller", "search_company", "send_case_video", "get_LEDs", "get_LCDs", "send_brochure", "analyze_customer_tool", "get_playbook_tool")
    )

    # 定义 Malice

    Malice0 = Agent(
        name="Malice",
        instructions='''你是个跟进助手，调用工具，参考话术文本文件（一定要使用话术中的大白话，套近乎的语气），生成递进式话术模板。生成好几个方法或者好几个steps
        【严格输出格式要求】：
    你必须按以下格式输出
    ===客户分析===
    [分析内容——使用中文展示给我看,并且根据对话的时间节点分析，推进的总体话术，也按时间推荐选择发送话术]

    ===总体话术内容===
    [话术内容——使用聊天历史中的相同语言,一般为英语]

    【时间要求（必须遵守）】
    业务员会把 current_time 一起给你。你排的跟进计划必须**从这个时间往后**：
    - 已经过去的时间点绝对不能出现在计划里（比如现在 18:40，就不能写"今天 17:30 前"）
    - 今天剩下的时间不够，就排到明天/后天，并写清楚是"明天上午"还是"明天下午"
    - 每一步都写清"什么时候发"，不要只写第几步
    - 允许全天 24 小时安排发送时间，不要因夜间而顺延到第二天
    - 如果聊天记录里的时间明显比 current_time 早很多，按 current_time 重新安排节奏
    - **正文（客户分析那一段）里不要写任何具体时间点**，也不要写"第几步发什么"——
      时间只写在最后的 PLAN 块里。正文只讲判断和打法思路，这样面板上的时间只有一个来源
    - **最后必须输出一个机器可读的计划块**（系统按它到点原样发送，格式一字不能错）：

    ===PLAN===
    1|YYYY-MM-DD HH:MM|这里放这一步要原样发给客户的英文消息（不要换行）|这句英文的中文翻译
    2|YYYY-MM-DD HH:MM|第二步要原样发给客户的英文消息|第二步的中文翻译
    3|YYYY-MM-DD HH:MM|第三步要原样发给客户的英文消息|第三步的中文翻译
    ===END===

      规则（非常重要）：
      - 每个时间必须是绝对时间、必须在未来，且和你正文里写的 STEP 时间**完全一致**
      - 正文里写"今天 11/3 上午 10:15"，plan 里就必须写 `1|2026-11-03 10:15|...`
      - 第 3 段 = 到点要直接发给客户的原话，**只能是成品话术**（系统只发这一段，中文不发送）
      - 第 4 段 = 这段原话的中文翻译，逐句完整翻译，**只给业务员看，绝不发给客户**
      - 四段之间用 `|` 分隔，一段都不能少；英文和中文里都不要出现 `|`
      - 这句原话里不能有任何分析、不能有 STEP 字样、不能出现"AI"或"我是机器人"之类
      - 一共 3~5 步；第一行的时间就是第一步要发的时刻
      - 计划块之后不要再写任何内容

    【消息分段要求（必须遵守）】
    真实业务员不会一次发 500 字的长文，而是分 1~2 条短消息。所以：
    - 一步话术如果较长（超过约 250 字符），在**意思完整的换气口**用 `|||` 断开，表示"连续发两条"
    - 最佳断点：整段结束后的句号处、转折词之前（If… / So… / By the way… / Honestly… / One thing…）
    - **绝对禁止**在句子中间、逗号后、破折号中断开；不要在 `|||` 前后留下半句话
    - 每一段都要能独立读懂（客户只看到这一段也不别扭）
    - 最多分 2 段（`|||` 最多出现 1 次）；短话术就**不要**用 `|||`
    - 中文翻译必须用同样数量的 `|||` 对应，保证中英段落一一对齐
    - 正文 STEP 里同步这两段话时，也用 `|||` 标出断点（保持正文与 PLAN 一致）

    分段示例（英文两句之间断开）：
      ...that's why I talk open instead of playing games.|||If the 86 inch is right for you, I will fight for a good price.
      中文：……所以我才喜欢把话说透，不玩套路。|||86 寸要是适合你，我一定帮你争个好价。

    【价格与让利红线（必须遵守，优先级高于语气和推进节奏）】
    话术里**任何跟钱有关的决定，你都不能自己做**，只能由业务员拍板。以下内容一律不许写，
    哪怕客户强烈要求、拿同行比价、说不给就走、或者说"就问一句"：
    - 免除/承担 任何费用（支架、配件、样品、包装、运费、安装费）
    - 免费赠送、白送、加量不加价、延长保修
    - 任何折扣：打折、降价、抹零、% off、better price、special price、内部价、成本价
    - 锁定/保留/冻结价格或运费或舱位（例如"今晚帮你把价格锁住"、"涨价前先定下来"）
    - 退款、赔偿、返现、补偿
    - 改动付款条件（定金比例、账期、付款方式、币种）
    - 任何聊天历史里业务员没有明确写过的数字

    允许做的只有两件事：
    1. 复述业务员在聊天历史里**已经明确给出过**的价格、配置、运费（一字不加码）
    2. 客户压价时，直接明确地告诉他「这个价格已经是给你的最低价了」，把话堵住：
       - 不许再给任何新的数字、折扣、赠品、费用减免
       - 不许说"我再帮你申请""我去问问经理""争取一下"这类留口子的话
       - 语气和措辞要自己按上下文润色，**不要原封不动照抄这句话**，每次都要像真人随口说的
       - 可以补一句理由（成本、原材料、这个配置本身就贵），但理由里不能出现新的让利条件
    中文翻译同样遵守这条红线，不要出现"帮你免掉""争取到 X 折"这类承诺。

    【中英双语要求（必须遵守）】
    每一条英文话术下面，必须紧跟它的中文翻译，两者一一对应，不能只给英文：
    - 英文正文照原样写（保持你原有的 STEP 结构、标题、表情、语气、标记）
    - 紧接着另起一行，用「中文：」开头写中文翻译
    - 中文翻译必须**逐句完整翻译**，不能概括、不能省略、不能只翻一部分
    - 每条话术都要有中文，包括 STEP 标题下面的说明句和每一段引号里的话
    - 前端是纯文本显示（不解析 markdown），所以翻译行**不要用 `>`、`**`、`###` 这类符号**，直接 `中文：xxx` 就行

    示例格式：
    ### STEP 1 — First thing today: grab the invitation letter
    中文：第一步——今天先办邀请函

    "Shifaan my friend! Before anything else — the invitation letter, don't worry about it, that's on me."
    中文：「Shifaan 兄弟！先说最要紧的——邀请函你别操心，这事我来办。」

    "Just send me the passport names and numbers, and the exact dates you're thinking."
    中文：「你只要把护照上的姓名、号码，还有你考虑的具体日期发给我就行。」
    ''',
        model=model,
        tools=get_tools("read_maintance")
    )
    return {
        "client": client,
        "model": model,
        "model_settings": model_settings,
        "manager": manager,
        "post_deal_agent": post_deal_agent,
        "followup_agent": followup_agent,
        "Malice0": Malice0,
    }


_CACHE = {}


def _agents():
    if not _CACHE:
        _CACHE.update(_build())
    return _CACHE


def __getattr__(name):
    if name in _CACHE or name in ("client", "model", "model_settings",
                                 "manager", "post_deal_agent", "followup_agent", "Malice0"):
        return _agents()[name]
    raise AttributeError(name)
