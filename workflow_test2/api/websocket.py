"""兼容门面：实现位于 services/websocket_manager.py。"""
import sys
from services import websocket_manager as _impl
sys.modules[__name__] = _impl
