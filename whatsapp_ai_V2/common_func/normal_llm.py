import os

from openai import OpenAI
from config.settings import load_settings

_S = load_settings().image
client = OpenAI(
    api_key=_S.api_key,
    base_url=_S.base_url,
)
def qwen3_8b(system, input):

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": input}
    ]

    response = client.chat.completions.create(
        model="Qwen/Qwen3-8B",
        messages=messages,
        temperature=0.2
    )

    ai_response = response.choices[0].message.content
    return ai_response
