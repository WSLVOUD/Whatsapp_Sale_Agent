"""Phase 25 · Executor 杂项 API（从 executor 抽出）。"""
import asyncio

from fastapi import Query

from agent_runtime.llm.factory import get_client
from agent_runtime.llm.client import chat as llm_chat


def _con_prompt() -> str:
    try:
        from agent_runtime.prompts.manager import PROMPTS
        return getattr(PROMPTS, "con_prompt", "") or ""
    except Exception:
        return "你是一个乐于助人的销售助手，请用客户使用的语言简洁回答。"


_TRANSLATE_LANGS = {
    "zh": "简体中文", "zh-tw": "繁体中文", "ja": "日语", "ko": "韩语",
    "vi": "越南语", "th": "泰语", "id": "印尼语", "ms": "马来语",
    "tl": "菲律宾语（他加禄语）", "hi": "印地语", "ur": "乌尔都语",
    "bn": "孟加拉语", "ta": "泰米尔语", "my": "缅甸语", "km": "高棉语",
    "lo": "老挝语", "ne": "尼泊尔语", "si": "僧伽罗语", "mn": "蒙古语",
    "fa": "波斯语",
    "en": "英语", "es": "西班牙语", "pt": "葡萄牙语", "ar": "阿拉伯语",
    "fr": "法语", "ru": "俄语", "de": "德语", "it": "意大利语",
    "tr": "土耳其语",
}


async def impl_translate_text(
    text: str = Query(..., description="要翻译的原文"),
    to: str = Query("zh", description="目标语言：zh 中文 / en 英文"),
):
    """客户消息翻译：默认翻成中文，只返回译文。"""
    from agent_runtime import executor as _ex

    try:
        target = "中文" if (to or "zh").lower().startswith("zh") else "英文"
        messages = [
            {"role": "system",
             "content": f"你是一个翻译器。把用户发来的内容翻译成{target}，只输出译文本身，不要解释、不要加引号、不要重复原文。如果原文已经是{target}，就原样返回。"
                        "这是 LED/LCD 显示屏销售聊天。行业术语固定翻译：screen=屏幕/显示屏，display=显示屏，"
                        "video wall=拼接屏/视频墙，panel=屏体/面板，cabinet=箱体。"
                        "绝对不要把 screen 翻成“纱窗”“窗帘”等家居用品。"},
            {"role": "user", "content": text},
        ]

        def sync_call():
            response = llm_chat(
                get_client(), model="deepseek-chat", messages=messages,
                temperature=0)
            return response.choices[0].message.content

        result = await asyncio.to_thread(sync_call)
        return {"state": "success", "translation": result.strip()}
    except Exception as e:
        return {"state": "failed", "translation": "", "message": str(e)}


async def impl_call_ds(
    latest_msg: str = Query(..., description="用户最新输入"),
    translate: bool = False,
    target_lang: str = "en",
):
    from agent_runtime import executor as _ex

    try:
        if translate:
            lang_code = (target_lang or "en").strip().lower()
            lang_name = _TRANSLATE_LANGS.get(lang_code, "英语")
            messages = [
                {"role": "system", "content":
                    f"你是专业翻译。把用户输入的内容翻译成{lang_name}。"
                    f"只输出译文，不要解释、不要加引号、不要保留原文。"},
                {"role": "user", "content": latest_msg}]
        else:
            messages = [
                {"role": "system", "content": _con_prompt()},
                {"role": "user", "content": latest_msg}]

        def sync_call():
            response = llm_chat(
                get_client(), model="deepseek-chat", messages=messages,
                temperature=0)
            return response.choices[0].message.content

        ai_response = await asyncio.to_thread(sync_call)
        return {"state": "success", "message": ai_response}
    except Exception as e:
        return {"state": "failed", "message": str(e)}


async def impl_gate_stats():
    """AI 闸门拒绝统计（只读）。"""
    from services import gate_metrics as ai_gate
    return ai_gate.snapshot()
