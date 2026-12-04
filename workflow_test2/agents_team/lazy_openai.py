"""Phase 28/31 · 惰性 OpenAI 客户端，避免 import 时创建连接或读取密钥。"""
from __future__ import annotations

from typing import Optional


class LazyAsyncOpenAI:
    """首次访问属性时才解析配置并创建 AsyncOpenAI。

    不传 api_key/base_url 时，首次使用时才从 Settings 读取；
    模块导入阶段不读取任何敏感配置。
    """

    def __init__(self, api_key: Optional[str] = None,
                 base_url: Optional[str] = None):
        self._api_key = api_key
        self._base_url = base_url
        self._client = None

    def _resolve(self):
        key, base = self._api_key, self._base_url
        if key is None or base is None:
            from config.settings import load_settings
            research = load_settings().research
            key = research.openai_api_key if key is None else key
            base = research.openai_api_base if base is None else base
        return key, base

    def _get(self):
        if self._client is None:
            from agents import AsyncOpenAI
            key, base = self._resolve()
            self._client = AsyncOpenAI(api_key=key, base_url=base)
        return self._client

    def __getattr__(self, name):
        return getattr(self._get(), name)
