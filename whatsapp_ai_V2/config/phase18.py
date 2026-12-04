"""Phase 18 真实发送安全 Gate（唯一配置源）。

规则（见 `rebuild/rebuild_phase18.md` 第二、三、四、六节）：

* 唯一允许真实发送的测试号码：``8619926823167``（Phase 21 用户确认）。
* 真实发送必须同时满足四层：
    1. ``PHASE18_TEST_MODE=1``（明确进入测试模式）
    2. ``PHASE18_ALLOW_REAL_SEND=YES``（环境授权）
    3. 目标号码在测试白名单内（仅 ``PHASE18_TEST_PHONE``）
    4. 目标号码格式校验通过（非空、E.164 风格、非 ``@lid`` 等不可解析目标）
* 生产运行（未设置 ``PHASE18_TEST_MODE``）时 Gate 不生效，
  保持既有生产发送行为不变。

说明：
* 显式设置 ``PHASE18_TEST_MODE`` 为 ``1`` 以外的值视为“测试模式配置错误”，
  一律拒绝，避免把 ``0``/``true`` 之类的写法误当成放行。
* 本模块不读取、不打印任何 token / credential。
"""
from __future__ import annotations

import os
import re
from typing import Mapping, Optional, Tuple

# 唯一允许真实发送的测试账号（Phase 21 用户确认，与计划 §3.1 一致）
PHASE18_TEST_PHONE = "8619926823167"

# 历史误写号码：仅用于回归断言与审计，明确拒绝。
PHASE17_TEST_PHONE = "8619926832167"

TEST_MODE_ENV = "PHASE18_TEST_MODE"
ALLOW_REAL_SEND_ENV = "PHASE18_ALLOW_REAL_SEND"

_WHATSAPP_DOMAINS = frozenset({"c.us", "s.whatsapp.net", "g.us", "lid"})
_DIRECT_USER_DOMAINS = frozenset({"c.us", "s.whatsapp.net"})
_DIGITS_ONLY_RE = re.compile(r"[^0-9]")
_VALID_TARGET_RE = re.compile(r"^[1-9][0-9]{7,14}$")


def normalize_phone(value) -> str:
    """把手机号 / WhatsApp ChatID 规范化为纯数字。

    ``8619926832167@c.us`` / ``+86 199-2683-2167`` / ``008619926832167``
    都会规范化为 ``8619926832167``。
    无法识别的域名（例如 ``@broadcast``）返回空串，交给目标校验拒绝。
    """
    if value is None:
        return ""
    text = str(value).strip().lower()
    if not text:
        return ""
    if "@" in text:
        local, _, domain = text.partition("@")
        if domain not in _WHATSAPP_DOMAINS:
            return ""
        text = local
    digits = _DIGITS_ONLY_RE.sub("", text)
    if digits.startswith("00"):
        digits = digits[2:]
    return digits


def is_valid_target_phone(value) -> bool:
    """目标校验：必须是可直接发送的单聊号码（8–15 位，首位非 0）。

    测试模式只允许单聊目标：``@g.us``（群）、``@lid``（隐私 ID）、
    ``@broadcast`` 等一律视为无效目标，避免“号码相同但发到群里”。
    """
    text = str(value or "").strip().lower()
    if "@" in text:
        _, _, domain = text.partition("@")
        if domain not in _DIRECT_USER_DOMAINS:
            return False
    normalized = normalize_phone(text)
    return bool(normalized and _VALID_TARGET_RE.match(normalized))


def is_allowed_test_recipient(phone) -> bool:
    """规范化后是否等于 Phase 18 唯一测试号码。"""
    return normalize_phone(phone) == PHASE18_TEST_PHONE


def _env(env: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if env is None else env


def check_real_send(target_phone, env: Optional[Mapping[str, str]] = None) -> Tuple[bool, str]:
    """在 Provider 调用边界执行四层 Gate。

    返回 ``(allowed, reason)``：

    * ``PHASE18_TEST_MODE`` 未设置 -> 生产模式，Gate 不生效，返回 ``True``。
    * 测试模式（且配置正确）下，任一层不满足 -> ``False`` 与拒绝原因。
    * 四层齐全 -> ``True, "allowed"``。
    """
    environ = _env(env)

    mode = str(environ.get(TEST_MODE_ENV, "") or "").strip()
    if not mode:
        # 生产运行：Gate 不生效，保持原行为。
        return True, "gate_inactive_production"

    # ---- 第 1 层：测试模式 ----
    if mode != "1":
        return False, "test_mode_not_enabled"

    # ---- 第 2 层：环境授权 ----
    if str(environ.get(ALLOW_REAL_SEND_ENV, "") or "").strip() != "YES":
        return False, "env_not_authorized"

    # ---- 第 4 层：目标校验（先校验格式，再判白名单）----
    normalized = normalize_phone(target_phone)
    if not is_valid_target_phone(target_phone):
        return False, "invalid_target"

    # ---- 第 3 层：测试号码白名单 ----
    if normalized != PHASE18_TEST_PHONE:
        return False, "recipient_not_whitelisted"

    return True, "allowed"


def real_send_allowed(target_phone, env: Optional[Mapping[str, str]] = None) -> bool:
    """四层 Gate 的布尔入口；Provider 调用边界统一使用它。"""
    return check_real_send(target_phone, env)[0]


def test_script_real_send_allowed(
    target_phone, env: Optional[Mapping[str, str]] = None
) -> Tuple[bool, str]:
    """测试脚本专用入口：未显式进入 Phase 18 测试模式时默认 DENY。

    与 :func:`real_send_allowed` 的区别只在于：

    * Provider 调用边界必须让生产流量继续工作，所以未设 ``PHASE18_TEST_MODE``
      时放行；
    * 任何会主动发起真实发送的测试脚本必须显式 ``PHASE18_TEST_MODE=1``，
      否则一律拒绝（Default DENY）。
    """
    environ = _env(env)
    if str(environ.get(TEST_MODE_ENV, "") or "").strip() != "1":
        return False, "test_mode_not_enabled"
    return check_real_send(target_phone, environ)


def mask_phone(value) -> str:
    """日志脱敏：不打印完整客户号码。"""
    normalized = normalize_phone(value)
    if not normalized:
        return "***"
    if len(normalized) <= 6:
        return "*" * len(normalized)
    return normalized[:4] + "*" * (len(normalized) - 7) + normalized[-3:]
