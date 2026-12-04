"""Phase 18 真实发送 Gate 的 6003（workflow_test2）侧统一入口。

真正的规则只写在仓库根目录 ``config/phase18.py``，本模块只负责：

* 让以 ``workflow_test2`` 为工作目录 / ``PYTHONPATH`` 的服务进程也能导入
  仓库根目录的统一配置；
* 给发送边界提供一个稳定的导入名，避免每个调用点各自处理 ``sys.path``。
"""
from __future__ import annotations

import os
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    # 追加而不是插到最前，避免仓库根目录的目录名遮蔽服务自己的模块。
    sys.path.append(_REPO_ROOT)

from config.phase18 import (  # noqa: E402,F401
    ALLOW_REAL_SEND_ENV,
    PHASE17_TEST_PHONE,
    PHASE18_TEST_PHONE,
    TEST_MODE_ENV,
    check_real_send,
    is_allowed_test_recipient,
    is_valid_target_phone,
    mask_phone,
    normalize_phone,
    real_send_allowed,
    test_script_real_send_allowed,
)

__all__ = [
    "ALLOW_REAL_SEND_ENV",
    "PHASE17_TEST_PHONE",
    "PHASE18_TEST_PHONE",
    "TEST_MODE_ENV",
    "check_real_send",
    "is_allowed_test_recipient",
    "is_valid_target_phone",
    "mask_phone",
    "normalize_phone",
    "real_send_allowed",
    "test_script_real_send_allowed",
]
