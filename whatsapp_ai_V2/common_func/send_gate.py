"""Phase 19.10 · 6001 侧发送边界统一 Gate。

6003 已有 `phase18_gate.py`，但 6001 仍存在直接的 UltraMsg HTTP 调用
（`/client/contact`、通讯录接口、agent_tools）。本模块让 6001 的所有真实
发送/Provider 写操作复用仓库根目录的唯一配置源 `config/phase18.py`：

* 生产运行（未设置 ``PHASE18_TEST_MODE``）：Gate 不生效，行为与改造前一致；
* 测试模式：四层条件不满足一律拒绝，绝不发 HTTP；
* Gate 自身异常：测试模式 Fail Closed，生产模式保持原行为。
"""
from __future__ import annotations

import os
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    # 追加而不是插到最前，避免仓库根目录遮蔽服务自身模块。
    sys.path.append(_REPO_ROOT)


def check_send(target) -> tuple[bool, str]:
    """返回 (allowed, reason)。生产模式默认放行，测试模式默认拒绝。"""
    try:
        from config.phase18 import check_real_send  # noqa: WPS433
        return check_real_send(target)
    except Exception as exc:  # noqa: BLE001
        from config.settings import load_settings
        if load_settings().security.phase18_test_mode:
            return False, f"gate_error:{type(exc).__name__}"
        return True, "gate_unavailable_production"


def deny_payload(reason: str) -> dict:
    return {"status": "failed", "reason": f"phase18_gate:{reason}",
            "sent": False}
