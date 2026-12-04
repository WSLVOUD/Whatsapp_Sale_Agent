"""
向客户发送 WhatsApp 文本消息（成交感谢信用）

设计说明：
  · 只做"发一条文本"，不掺业务逻辑
  · 业务员 -> UltraMsg 账号的映射与 agents_tools/sale_tool.py 保持一致
  · 发送失败不抛异常，返回 (False, 原因)，由调用方决定怎么兜底
"""
import os
import pathlib
import requests

try:
    import config as _config
    _local = pathlib.Path(__file__).resolve().parent / "config"
    if _local.is_dir() and str(_local) not in _config.__path__:
        _config.__path__.insert(0, str(_local))
except Exception:
    pass
from config.settings import load_settings

_S = load_settings()

# 业务员 -> UltraMsg 账号（与 agents_tools/sale_tool.py 的 CASE_VIDEO_ACCOUNTS 保持一致）
WHATSAPP_ACCOUNTS = {
    "elian.zhu": {"instance_id": "instance165793", "token": _S.whatsapp.token_elian},
    "johnny":    {"instance_id": "instance180338", "token": _S.whatsapp.token_johnny},
    "flori.fan": {"instance_id": "instance186910", "token": _S.whatsapp.token_flori},
    "ethan.dai": {"instance_id": "instance163251", "token": _S.whatsapp.token_ethan},
    "sam":       {"instance_id": "instance195048", "token": _S.whatsapp.token_sam},
}

DOCS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'docs')
LETTER_PATH = os.path.join(DOCS_DIR, 'thank_you_letter.txt')


def salesperson_display_name(recipient: str) -> str:
    """johnny -> Johnny；elian.zhu -> Elian"""
    if not recipient:
        return 'iSEMC Team'
    name = str(recipient).split('.')[0].strip()
    if not name:
        return 'iSEMC Team'
    return name[:1].upper() + name[1:]


def load_thanks_letter(recipient: str) -> str:
    """读取感谢信模板，替换 {salesperson_name}"""
    with open(LETTER_PATH, encoding='utf-8') as f:
        text = f.read()
    return text.replace('{salesperson_name}', salesperson_display_name(recipient))


def has_whatsapp_account(recipient: str) -> bool:
    return recipient in WHATSAPP_ACCOUNTS


def classify_http(status_code: int, text: str):
    """把 Provider 的 HTTP 结果分类成可执行的状态。

    返回 (outcome, provider_id, error)：
      accepted  -> Provider 明确接受并给了消息 ID
      unknown   -> 无法判断是否已被接受（绝不能自动重发）
      retryable -> 明确未被接受，可安全重试
      failed    -> 明确的业务失败，不重试
    """
    code = int(status_code or 0)
    body = (text or "")[:200]

    if code == 200:
        try:
            import json as _json
            data = _json.loads(text or "{}")
        except Exception:
            return "unknown", "", f"non_json: {body}"
        if str(data.get("sent", "")).lower() == "false":
            return "failed", "", f"sent_false: {str(data.get('message') or '')[:150]}"
        pid = str(data.get("id") or data.get("msgId") or "").strip()
        if pid:
            return "accepted", pid, ""
        return "unknown", "", "no_provider_id"

    # 明确的限流/服务端错误：请求没被接受，可以重试
    if code in (408, 425, 429, 500, 502, 503, 504):
        return "retryable", "", f"HTTP {code}: {body}"
    # 其余 4xx：参数/账号问题，重试无意义
    if 400 <= code < 500:
        return "failed", "", f"HTTP {code}: {body}"
    # 3xx / 0 / 其它：结果不确定
    return "unknown", "", f"HTTP {code}: {body}"


def send_whatsapp_text_detailed(recipient: str, phone: str, text: str,
                                quoted_msg_id: str = "",
                                action_id: str = "") -> dict:
    """发一条文本，返回带分类的结果。

    {'ok': bool, 'outcome': accepted|unknown|retryable|failed,
     'provider_id': str, 'error': str, 'http_status': int}
    """
    def _fail(outcome, error, http_status=0):
        return {"ok": False, "outcome": outcome, "provider_id": "",
                "error": error, "http_status": http_status}

    account = WHATSAPP_ACCOUNTS.get(recipient)
    if not account:
        return _fail("failed", "no_account")

    # 单 instance 熔断：运维可临时停某一个 WhatsApp 账号
    disabled_instances = {
        x.strip() for x in _S.whatsapp.disabled_instances.split(",") if x.strip()
    }
    if account.get("instance_id") in disabled_instances:
        return _fail("failed", "instance_disabled")

    # @lid 是隐私 ID，不是手机号；没解析成真实号码前不能直接发，
    # 否则 UltraMsg 会返回成功但客户收不到。
    if str(phone or '').strip().lower().endswith('@lid'):
        return _fail("failed", "unresolved_lid")

    # UltraMsg 的 /messages/chat 接收裸号码（不要 @c.us）
    to = str(phone or '').replace('@c.us', '').replace('@lid', '').strip()
    if not to:
        return _fail("failed", "invalid_phone")

    # Phase 26：最终发送出口强制 Fail Closed。
    try:
        from services.send_guard import check_real_send
        _send_ok, _send_reason = check_real_send(phone, {"body": text}, "text",
                                                 action_id=action_id)
    except Exception as _se:
        _send_ok, _send_reason = False, f"guard_error:{type(_se).__name__}"
    if not _send_ok:
        print(f"[SendGuard] 拒绝真实发送 {recipient} -> {phone}: {_send_reason}")
        return _fail("failed", f"send_guard:{_send_reason}")

    # Phase 18：最终 Provider 调用边界统一 Gate。
    # 生产运行（未设 PHASE18_TEST_MODE）时 Gate 不生效，行为与改造前一致；
    # 测试模式下非白名单目标在发 HTTP 之前就被拒绝。
    try:
        from phase18_gate import check_real_send, mask_phone as _mask_phone
        _gate_ok, _gate_reason = check_real_send(phone)
    except Exception as _ge:
        # 安全边界 Fail Closed：Gate 自身异常时测试模式必须拒绝，
        # 生产模式（Gate 不生效）保持原行为，避免影响线上发送。
        _mask_phone = lambda _v: "***"  # noqa: E731
        if _S.security.phase18_test_mode:
            _gate_ok, _gate_reason = False, f"gate_error:{type(_ge).__name__}"
        else:
            _gate_ok, _gate_reason = True, "gate_unavailable_production"
    if not _gate_ok:
        print(f"[Phase18 Gate] 拒绝真实发送 {recipient} -> {_mask_phone(phone)}: {_gate_reason}")
        return _fail("failed", f"phase18_gate:{_gate_reason}")

    try:
        _base = _S.whatsapp.base_url.rstrip("/")
        _data = {
            'token': account['token'],
            'to': to,
            'body': text,
        }
        if quoted_msg_id:
            _data['quotedMsgId'] = quoted_msg_id
        resp = requests.post(
            f"{_base}/{account['instance_id']}/messages/chat",
            data=_data,
            headers={'content-type': 'application/x-www-form-urlencoded'},
            timeout=(10, 60),
        )
        print(f"[感谢信] {recipient} -> {phone} HTTP {resp.status_code} {resp.text[:150]}")
        outcome, provider_id, error = classify_http(resp.status_code, resp.text)
        return {
            "ok": outcome == "accepted",
            "outcome": outcome,
            "provider_id": provider_id,
            "error": error,
            "http_status": resp.status_code,
        }
    except Exception as e:
        # 超时/连接中断：请求可能已经到达 Provider，绝不能当失败重发
        print(f"[感谢信] 发送异常 {recipient} -> {phone}: {e}")
        return _fail("unknown", str(e))


def send_whatsapp_text(recipient: str, phone: str, text: str,
                       action_id: str = ""):
    """
    用该业务员的 WhatsApp 账号给客户发一条文本
    返回 (成功?, 附加信息)：
      成功            -> (True, 'ok')
      业务员没账号     -> (False, 'no_account')
      发送失败/异常    -> (False, 错误详情)
    """
    r = send_whatsapp_text_detailed(recipient, phone, text,
                                    action_id=action_id)
    if r["outcome"] == "accepted":
        return True, f"ok:{r['provider_id']}"
    if r["outcome"] == "unknown" and r.get("http_status") == 200:
        # Provider 接受了但没给 id：客户大概率收到了，调用方要记 unknown。
        return True, "ok:no_provider_id"
    return False, r["error"]
