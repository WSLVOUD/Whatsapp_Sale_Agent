"""Phase 25 · Follow System 语音/媒体文件名（从 follow_system_service 抽出）。"""
import asyncio
import os
from config.settings import load_settings

import requests


def _asr_provider() -> tuple:
    silicon = (load_settings().image.api_key or "").strip()
    if silicon:
        return ("siliconflow", "https://api.siliconflow.cn/v1/audio/transcriptions",
                silicon, load_settings().misc.silicon_asr_model or "FunAudioLLM/SenseVoiceSmall")
    return ("", "", "", "")


def _transcribe_sync(url: str) -> tuple:
    provider, endpoint, key, model = _asr_provider()
    if not provider:
        return ("", "", "没有可用的语音识别服务：请在 .env 配置 silicon_api_key")

    try:
        r = requests.get(url, timeout=(10, 60))
        if r.status_code != 200 or not r.content:
            return ("", provider, f"下载语音失败 HTTP {r.status_code}")
        audio = r.content
    except Exception as e:
        return ("", provider, f"下载语音异常: {type(e).__name__}")

    try:
        resp = requests.post(
            endpoint,
            headers={"Authorization": f"Bearer {key}"},
            files={"file": ("voice.ogg", audio, "audio/ogg")},
            data={"model": model, "response_format": "json"},
            timeout=(15, 180))
        if resp.status_code != 200:
            detail = resp.text[:160]
            if resp.status_code == 402 or "insufficient" in detail.lower():
                return ("", provider, "语音识别账户余额不足，请给硅基流动充值")
            if resp.status_code in (401, 403):
                return ("", provider, f"硅基流动鉴权失败（HTTP {resp.status_code}），请检查 silicon_api_key")
            return ("", provider, f"识别失败 HTTP {resp.status_code}: {detail}")
        data = resp.json() or {}
        text = (data.get("text") or "").strip()
        if not text:
            return ("", provider, "识别结果为空（可能是纯音乐或太短的语音）")
        return (text, provider, "")
    except Exception as e:
        return ("", provider, f"识别异常: {type(e).__name__}: {e}")


async def impl_voice_to_text(
    url: str  = "",
    phone: str  = "",
):
    try:
        raw = (url or "").strip()
        if not raw:
            return {"state": "failed", "text": "", "message": "缺少 url"}
        from services import follow_system_service as _fs
        if not _fs._is_public_http_url(raw):
            return {"state": "failed", "text": "", "message": "unsafe_url"}

        # 下载用**完整地址**：签名 URL / 带参数的媒体地址去掉 query 就下载不到了。
        # 缓存键去掉 query，避免同一段语音因为签名变化被重复识别。
        cache_key = raw.split("?")[0]

        from services.agent_data_service import AgentDataService
        cached = await AgentDataService().voice_text(cache_key)
        if cached.strip():
            return {"state": "success", "text": cached, "cached": True}

        text, provider, err = await asyncio.to_thread(_transcribe_sync, raw)
        if not text:
            return {"state": "failed", "text": "", "message": err, "provider": provider}

        try:
            await AgentDataService().save_voice_text(cache_key, phone or "", text, provider)
        except Exception as e:
            print(f"[语音转文字] 缓存失败（不影响返回）: {e}")

        print(f"[语音转文字] {raw[-12:]} → {text[:60]}")
        return {"state": "success", "text": text, "cached": False, "provider": provider}
    except Exception as e:
        return {"state": "failed", "text": "", "message": f"{type(e).__name__}: {e}"}


async def impl_get_media_file_name(url: str  = ""):
    from services.media_record_service import MediaRecordService
    try:
        return {"filename": await MediaRecordService().get_filename_by_url(url)}
    except Exception as e:
        return {"filename": "", "error": str(e)}


async def impl_set_media_file_name(
    url: str  = "",
    filename: str  = "",
):
    try:
        name = (filename or "").strip()[:255]
        if not url or not name:
            return {"state": "failed", "message": "url / filename 不能为空", "updated": 0}
        from services.media_record_service import MediaRecordService
        updated = await MediaRecordService().set_filename_by_url(url, name)
        return {"state": "success", "updated": updated}
    except Exception as e:
        return {"state": "failed", "message": str(e), "updated": 0}
