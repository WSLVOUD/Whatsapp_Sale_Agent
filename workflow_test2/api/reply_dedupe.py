"""兼容门面：实现已迁移到 `services/reply_dedupe.py`。

Phase 21 §7.3：去掉 `import *`，只导出公开入口。
"""
from services.reply_dedupe import is_duplicate  # noqa: F401
