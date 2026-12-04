"""6001 · UltraMsg Provider 适配器（唯一允许拼接 Provider URL 的发送实现）。

Phase 21 §8 要求：

* 业务模块 / Agent Tool 不再自行拼接 Provider URL 与 Token；
* 凭证只从环境变量读取，代码中不保留明文；
* 缺少凭证时 **fail closed**（明确拒绝并返回原因），绝不带着空 Token 发请求；
* 测试模式沿用现有 ``config/phase18.py`` 四层 Gate，生产模式 Gate 不生效，
  保持生产发送行为不变。

账号来源（按优先级）：

1. ``ULTRAMSG_ACCOUNTS``：JSON，形如
   ``{"ethan.dai": ["instance163251", "<token>"], ...}``（兼容旧格式）；
2. 逐账号环境变量：``ULTRAMSG_INSTANCE_<NAME>`` / ``ULTRAMSG_TOKEN_<NAME>``，
   例如 ``ULTRAMSG_TOKEN_ETHAN_DAI``。instance 缺省使用历史值（instance 不是密钥）。

本模块在 import 时只定义函数与常量，不发任何 HTTP 请求。
"""
from __future__ import annotations

import json
import os
from typing import Dict, Optional, Tuple

DEFAULT_BASE_URL = "https://api.ultramsg.com"

# 业务员 -> 默认 instance（历史值；instance id 不是密钥，可由环境变量覆盖）
INSTANCES: Dict[str, str] = {
    "elian.zhu": "instance165793",
    "johnny": "instance180338",
    "flori.fan": "instance186910",
    "ethan.dai": "instance163251",
    "sam": "instance195048",
}

from config.settings import load_settings

_S = load_settings()
DEFAULT_ACCOUNT = _S.whatsapp.default_account


def _env_key(name: str) -> str:
    return "ULTRAMSG_TOKEN_" + "".join(
        ch if ch.isalnum() else "_" for ch in name.upper()).strip("_")


def base_url() -> str:
    return _S.whatsapp.base_url.rstrip("/")


def _from_json_env() -> Optional[Dict[str, Tuple[str, str]]]:
    raw = (os.getenv("ULTRAMSG_ACCOUNTS") or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except Exception as exc:  # noqa: BLE001
        print(f"[ultramsg] ULTRAMSG_ACCOUNTS 解析失败，回退逐账号环境变量: {exc}")
        return None
    out: Dict[str, Tuple[str, str]] = {}
    for name, value in data.items():
        instance = token = ""
        if isinstance(value, (list, tuple)) and len(value) >= 2:
            instance, token = str(value[0]), str(value[1])
        elif isinstance(value, dict):
            instance = str(value.get("instance") or value.get("instance_id") or "")
            token = str(value.get("token") or value.get("ultramsg_token") or "")
        if instance and token:
            out[name] = (instance, token)
    return out


def accounts() -> Dict[str, Tuple[str, str]]:
    """返回 ``{name: (instance, token)}``，只包含凭证完整的账号。

    凭证缺失的账号会被跳过（调用方拿不到账号 -> 明确失败），
    不会使用明文默认值，也不会带空 Token 发请求。
    """
    from_json = _from_json_env()
    if from_json is not None:
        return from_json

    out: Dict[str, Tuple[str, str]] = {}
    for name, default_instance in INSTANCES.items():
        instance = (os.getenv(f"ULTRAMSG_INSTANCE_{name.upper().replace('.', '_')}")
                    or default_instance)
        token = os.getenv(_env_key(name), "").strip()
        if instance and token:
            out[name] = (instance, token)
    return out


def get_account(name: str) -> Optional[Dict[str, str]]:
    pair = accounts().get(name)
    if not pair:
        return None
    return {"name": name, "instance": pair[0], "token": pair[1]}


def _gate_allows(target: str, payload: dict = None,
                 message_type: str = "text") -> Tuple[bool, str]:
    # Phase 27：最终 Provider 出口 fail-closed（一次性批准令牌）。
    try:
        from common_func.send_guard import check_real_send
        allowed, reason = check_real_send(target, payload, message_type)
    except Exception as exc:  # noqa: BLE001
        return False, f"send_guard_error:{type(exc).__name__}"
    if not allowed:
        return False, f"send_guard:{reason}"

    try:
        from common_func.send_gate import check_send
        return check_send(target)
    except Exception as exc:  # noqa: BLE001
        if load_settings().security.phase18_test_mode:
            return False, f"gate_error:{type(exc).__name__}"
        return True, "gate_unavailable_production"


def _denied(reason: str, **extra) -> dict:
    payload = {"sent": False, "status": "denied", "reason": reason,
               "provider_id": "", "http_status": 0, "response": ""}
    payload.update(extra)
    return payload


def send_media(kind: str, to: str, media_url: str,
               account_name: Optional[str] = None,
               filename: str = "", caption: str = "") -> dict:
    """发送 image / video / document。返回统一结果 dict。

    ``kind`` 与 UltraMsg 路径一一对应：image -> /messages/image，
    video -> /messages/video，document -> /messages/document。
    """
    allowed, reason = _gate_allows(
        to, {kind: media_url, "filename": filename, "caption": caption}, kind)
    if not allowed:
        return _denied(f"phase18_gate:{reason}")

    account = get_account(account_name or DEFAULT_ACCOUNT)
    if not account:
        # fail closed：没有凭证就不发，避免 401 假成功/静默失败
        return _denied("no_credentials")

    target = str(to or "").strip()
    if not target:
        return _denied("invalid_target")
    if target.lower().endswith("@lid"):
        return _denied("unresolved_lid")

    payload = {"token": account["token"], "to": target, "caption": caption}
    if kind == "image":
        payload["image"] = media_url
    elif kind == "video":
        payload["video"] = media_url
    elif kind == "document":
        payload["document"] = media_url
        payload["filename"] = filename or "document.pdf"
    else:
        return _denied(f"unsupported_kind:{kind}")

    import requests  # 延迟导入，保证 import 本模块无任何网络副作用

    url = f"{base_url()}/{account['instance']}/messages/{kind}"
    try:
        resp = requests.post(
            url, data=payload,
            headers={"content-type": "application/x-www-form-urlencoded"},
            timeout=(10, 60),
        )
    except Exception as exc:  # noqa: BLE001
        return {"sent": False, "status": "unknown", "reason": str(exc),
                "provider_id": "", "http_status": 0, "response": ""}

    text = resp.text or ""
    provider_id = ""
    try:
        data = json.loads(text or "{}")
        provider_id = str(data.get("id") or data.get("msgId") or "").strip()
        sent_false = str(data.get("sent", "")).lower() == "false"
    except Exception:  # noqa: BLE001
        sent_false = False

    ok = resp.status_code == 200 and not sent_false
    return {
        "sent": ok,
        "status": "accepted" if ok else "failed",
        "reason": "" if ok else f"HTTP {resp.status_code}",
        "provider_id": provider_id,
        "http_status": resp.status_code,
        "response": text,
    }


def _resolve_credentials(instance: Optional[str] = None,
                         token: Optional[str] = None) -> Optional[Tuple[str, str]]:
    """优先使用调用方传入的 instance+token（历史 n8n 路径），否则读环境账号。"""
    if instance and token:
        return str(instance), str(token)
    account = get_account(DEFAULT_ACCOUNT)
    if not account:
        return None
    return account["instance"], account["token"]


def send_contact(to: str, contact: str, instance: Optional[str] = None,
                 token: Optional[str] = None, number_wa: Optional[str] = None,
                 when: Optional[str] = None) -> dict:
    """发送联系人名片（`/messages/contact`）。

    保持调用方原有参数语义：instance/token 显式传入时优先使用（n8n 请求体），
    否则回退到环境变量账号。发送前统一过 Phase 18 Gate；无凭证 fail-closed。

    网络异常（requests.Timeout / RequestException）不在此捕获，由调用方保持原有
    504/500 映射。
    """
    import urllib.parse

    allowed, reason = _gate_allows(to, {"contact": contact}, "contact")
    if not allowed:
        return {"sent": False, "status": "denied", "reason": f"phase18_gate:{reason}",
                "http_status": 0, "response": "", "data": None}

    creds = _resolve_credentials(instance, token)
    if not creds:
        return _denied("no_credentials")
    instance_id, token_value = creds

    payload = {"token": token_value, "to": to, "contact": contact}
    if number_wa:
        payload["number_wa"] = number_wa
    if when:
        payload["time"] = when

    import requests  # 延迟导入，保证 import 本模块无副作用

    resp = requests.post(
        f"{base_url()}/{instance_id}/messages/contact",
        data=urllib.parse.urlencode(payload),
        headers={"content-type": "application/x-www-form-urlencoded"},
        timeout=15,
    )
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        data = None
    return {
        "sent": resp.status_code == 200,
        "status": "accepted" if resp.status_code == 200 else "failed",
        "reason": "" if resp.status_code == 200 else f"HTTP {resp.status_code}",
        "http_status": resp.status_code,
        "response": resp.text,
        "data": data,
    }


async def lookup_contact_async(instance: str, token: str, chat_id: str) -> dict:
    """只读查询联系人资料（`/contacts/contact`），供 `/db/sales_name` 使用。

    不属于消息发送，因此不过发送 Gate；异常（超时/HTTP 错误）原样抛出，
    由调用方保持原有 code/message 映射。
    """
    import httpx

    url = f"{base_url()}/{instance}/contacts/contact"
    async with httpx.AsyncClient() as client:
        response = await client.get(url, params={"token": token, "chatId": chat_id})
        response.raise_for_status()
        return response.json()
