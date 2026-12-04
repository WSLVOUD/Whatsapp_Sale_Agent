"""模型客户端初始化（Phase 7 · Batch 3）。

供应商、模型、超时全部沿用原环境变量，不改变调用参数。
"""
import os

from openai import OpenAI
from config.settings import load_settings


def get_client() -> OpenAI:
    _r = load_settings().research
    return OpenAI(api_key=_r.openai_api_key, base_url=_r.openai_api_base)


def get_async_http(timeout: float = 60):
    import httpx
    return httpx.AsyncClient(timeout=timeout, trust_env=False)
