"""兼容门面：实现位于 services/outbox_service.py。"""
import sys
from services import outbox_service as _impl
sys.modules[__name__] = _impl
