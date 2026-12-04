"""UltraMsg 传输适配器（Phase 5 · Batch 3/4）。

所有对 UltraMsg 的 HTTP 调用集中在这里，供：
- `MessageSendService` 的默认媒体发送器（服务路径）
- `outbox_worker`（队列最终发送）
- `wa_send`（文本，保持既有实现）

业务模块（sale_tool / greeting / ifp_video / follow_system）不再自己拼 URL、
不再直接 `requests.post`。
"""
from __future__ import annotations

import asyncio
import os
from typing import Optional, Tuple

import requests

from config.settings import load_settings

BASE = "https://api.ultramsg.com"
TIMEOUT_TEXT = (10, 60)
TIMEOUT_MEDIA = (10, 180)


def _phase18_gate(to: str):
    """Phase 18 最终 Provider 边界 Gate。

    * 生产模式（未设 PHASE18_TEST_MODE）：返回 None，行为不变；
    * 测试模式：非白名单目标返回拒绝结果（5 元组），不发 HTTP；
    * Gate 自身异常时测试模式 Fail Closed，生产模式保持放行。
    """
    try:
        from phase18_gate import check_real_send
        from config.settings import load_settings
        allowed, reason = check_real_send(to)
    except Exception as exc:  # noqa: BLE001
        if load_settings().security.phase18_test_mode:
            allowed, reason = False, f"gate_error:{type(exc).__name__}"
        else:
            allowed, reason = True, "gate_unavailable_production"
    if allowed:
        return None
    return ("failed", "", f"phase18_gate:{reason}", 0, "")


def _post(url: str, data: dict, timeout, action_id: str = "") -> Tuple[str, str, str, int, str]:
    """返回 (outcome, provider_id, error, http_status, body)。异常一律 unknown。"""
    from wa_send import classify_http

    # Phase 18：文本/图片/文档/视频最终都走这里，Gate 只在这一层判断一次。
    try:
        from services.send_guard import check_real_send as _p26_check
        _p26_type = ("image" if url.endswith("/messages/image") else
                     "video" if url.endswith("/messages/video") else
                     "document" if url.endswith("/messages/document") else "text")
        _p26_payload = {k: v for k, v in data.items() if k != "token"}
        _p26_ok, _p26_reason = _p26_check(
            data.get("to"), _p26_payload, _p26_type, action_id=action_id)
    except Exception as _p26_err:
        _p26_ok, _p26_reason = False, f"guard_error:{type(_p26_err).__name__}"
    if not _p26_ok:
        return ("failed", "", f"send_guard:{_p26_reason}", 0, "")

    denied = _phase18_gate(data.get("to"))
    if denied is not None:
        return denied
    try:
        resp = requests.post(
            url, data=data,
            headers={"content-type": "application/x-www-form-urlencoded"},
            timeout=timeout)
        outcome, pid, err = classify_http(resp.status_code, resp.text)
        return outcome, pid, err, resp.status_code, resp.text
    except Exception as e:
        return "unknown", "", f"{type(e).__name__}: {e}", 0, ""


def send_text(account: dict, to: str, body: str,
              quoted_msg_id: str = "", action_id: str = "") -> Tuple[str, str, str, int, str]:
    data = {"token": account.get("token") or account.get("ultramsg_token", ""),
            "to": to, "body": body}
    if quoted_msg_id:
        data["quotedMsgId"] = quoted_msg_id
    return _post(f"{BASE}/{account['instance_id']}/messages/chat", data,
                 TIMEOUT_TEXT, action_id=action_id)


def send_image(account: dict, to: str, image: str,
               caption: str = "", action_id: str = "") -> Tuple[str, str, str, int, str]:
    data = {"token": account.get("token") or account.get("ultramsg_token", ""),
            "to": to, "image": image, "caption": caption or ""}
    return _post(f"{BASE}/{account['instance_id']}/messages/image", data,
                 TIMEOUT_MEDIA, action_id=action_id)


def send_document(account: dict, to: str, document: str, filename: str,
                  caption: str = "", action_id: str = "") -> Tuple[str, str, str, int, str]:
    data = {"token": account.get("token") or account.get("ultramsg_token", ""),
            "to": to, "document": document,
            "filename": filename or "document.pdf", "caption": caption or ""}
    return _post(f"{BASE}/{account['instance_id']}/messages/document", data,
                 TIMEOUT_MEDIA, action_id=action_id)


def send_video(account: dict, to: str, video: str,
               caption: str = "", action_id: str = "") -> Tuple[str, str, str, int, str]:
    data = {"token": account.get("token") or account.get("ultramsg_token", ""),
            "to": to, "video": video, "caption": caption or ""}
    return _post(f"{BASE}/{account['instance_id']}/messages/video", data,
                 TIMEOUT_MEDIA, action_id=action_id)


def upload_media(account: dict, url: str, filename: str = "") -> Tuple[str, str]:
    """上传媒体到 UltraMsg；Phase 27 默认禁止外部上传。"""
    if not load_settings().security.allow_media_upload:
        return "", "media_upload_disabled"
    try:
        resp = requests.post(
            f"{BASE}/{account['instance_id']}/media/upload",
            data={"token": account.get("token") or account.get("ultramsg_token", ""),
                  "url": url, "filename": filename or ""},
            timeout=TIMEOUT_MEDIA)
        data = resp.json() if resp.text else {}
        hosted = str((data.get("data") or {}).get("url") or data.get("url") or "")
        if hosted:
            return hosted, ""
        return "", f"upload_no_url: {resp.text[:150]}"
    except Exception as e:
        return "", f"{type(e).__name__}: {e}"


def upload_media_bytes(account: dict, content: bytes, filename: str = "file.mp4",
                       mime: str = "video/mp4") -> Tuple[str, str]:
    """上传二进制到 UltraMsg；Phase 27 默认禁止外部上传。"""
    if not load_settings().security.allow_media_upload:
        return "", "media_upload_disabled"
    try:
        resp = requests.post(
            f"{BASE}/{account['instance_id']}/media/upload",
            files={"file": (filename, content, mime)},
            data={"token": account.get("token") or account.get("ultramsg_token", "")},
            timeout=(10, 240))
        try:
            data = resp.json()
        except Exception:
            return "", f"non_json: {resp.text[:120]}"
        link = data.get("success") or data.get("url") or ""
        return (link, "") if link else ("", f"no_url: {str(data)[:150]}")
    except Exception as e:
        return "", f"{type(e).__name__}: {e}"


def delete_message(account: dict, msg_id: str):
    """撤回消息（非发送动作）。返回 (ok, http_status, data, error)。"""
    token = account.get("token") or account.get("ultramsg_token", "")
    instance = account.get("instance_id", "")
    if not token or not instance or not (msg_id or "").strip():
        return False, 0, {}, "invalid_param"
    try:
        resp = requests.post(
            f"{BASE}/{instance}/messages/delete",
            data={"token": token, "msgId": msg_id},
            timeout=(10, 30),
        )
        try:
            data = resp.json()
        except Exception:
            data = {"raw": resp.text[:200]}
        return resp.status_code == 200, resp.status_code, data, ""
    except Exception as e:
        return False, 0, {}, f"{type(e).__name__}: {e}"


def fetch_chat_messages(instance: str, token: str, chat_id: str,
                        limit: int = 20) -> list:
    """读取会话消息（只读，不发送）。Provider 访问统一收敛在本模块。"""
    try:
        resp = requests.get(
            f"{BASE}/{instance}/chats/messages",
            params={"token": token, "chatId": chat_id, "limit": limit},
            timeout=(5, 30),
        )
        data = resp.json()
        return data if isinstance(data, list) else []
    except Exception:
        return []


async def send_image_async(account: dict, to: str, image: str,
                           caption: str = "", action_id: str = "") -> Tuple[str, str, str]:
    outcome, pid, err, _s, _b = await asyncio.to_thread(
        send_image, account, to, image, caption, action_id)
    return outcome, pid, err


async def send_document_async(account: dict, to: str, document: str,
                              filename: str, caption: str = "",
                              action_id: str = "") -> Tuple[str, str, str]:
    outcome, pid, err, _s, _b = await asyncio.to_thread(
        send_document, account, to, document, filename, caption, action_id)
    return outcome, pid, err


async def send_video_async(account: dict, to: str, video: str,
                           caption: str = "", action_id: str = "") -> Tuple[str, str, str]:
    outcome, pid, err, _s, _b = await asyncio.to_thread(
        send_video, account, to, video, caption, action_id)
    return outcome, pid, err
