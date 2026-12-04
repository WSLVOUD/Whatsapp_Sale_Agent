"""本地兼容补丁（必须在导入 agents 之前 import）"""
from pydantic import BaseModel, ConfigDict


def _apply():
    try:
        import openai.types.responses.response_usage as ru

        class _In(BaseModel):
            model_config = ConfigDict(extra="allow")
            cache_write_tokens: int = 0
            cached_tokens: int = 0

        class _Out(BaseModel):
            model_config = ConfigDict(extra="allow")
            cache_write_tokens: int = 0
            reasoning_tokens: int = 0

        ru.InputTokensDetails = _In
        ru.OutputTokensDetails = _Out
        ru.ResponseUsage.__annotations__["input_tokens_details"] = _In
        ru.ResponseUsage.__annotations__["output_tokens_details"] = _Out
        ru.ResponseUsage.model_fields["input_tokens_details"].annotation = _In
        ru.ResponseUsage.model_fields["output_tokens_details"].annotation = _Out
        ru.ResponseUsage.model_rebuild(force=True)
        print("[patch] openai usage fields patched")
    except Exception as e:
        print(f"[patch] skipped: {e}")


_apply()
