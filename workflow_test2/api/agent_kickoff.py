"""兼容门面：实现位于 services/kickoff_service.py。"""
import sys
from services import kickoff_service as _impl
sys.modules[__name__] = _impl
