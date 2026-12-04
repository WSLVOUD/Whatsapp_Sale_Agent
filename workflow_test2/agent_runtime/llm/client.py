"""普通（非流式）模型调用封装。"""


def chat(contexter, **kwargs):
    """薄封装：透传 model/messages/temperature/max_tokens 等参数。"""
    return contexter.chat.completions.create(**kwargs)
