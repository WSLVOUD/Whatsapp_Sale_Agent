"""
IFP 专用 Agent（Turing）

只负责一件事：和新加的 IFP WhatsApp 账号（instance195048）的客户聊 IFP 交互平板。

工具只给这几个，避免它跑去聊 LED：
    get_ifp, update_info, text2img, hand_off, search_company, send_ifp_pdf
"""

from agents import Agent, OpenAIChatCompletionsModel, set_tracing_disabled, ModelSettings
from agents_team.lazy_openai import LazyAsyncOpenAI
from llm_system.ifp_prompt import IFP_personality
from agents_team.tool_bootstrap import get_tools

set_tracing_disabled(disabled=True)

client = LazyAsyncOpenAI()
model = OpenAIChatCompletionsModel(model="deepseek-v4-flash", openai_client=client)

model_settings = ModelSettings(
    temperature=0.1,
    top_p=0.85,
    frequency_penalty=0.2,
    presence_penalty=0.1,
)

ifp_agent = Agent(
    name="IFP",
    instructions=IFP_personality,
    model=model,
    model_settings=model_settings,
    tools=get_tools("get_ifp", "update_info", "text2img", "hand_off",
                    "search_company", "send_ifp_pdf"),
)
