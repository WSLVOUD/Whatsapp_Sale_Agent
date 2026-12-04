from fastapi import WebSocket
from typing import Dict, List

class ConnectionManager:
    """管理所有 WebSocket 连接, 按业务员名字分组"""

    def __init__(self):
        self.active_connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, recipient: str):
        await websocket.accept()
        if recipient not in self.active_connections:
            self.active_connections[recipient] = []
        self.active_connections[recipient].append(websocket)

    def disconnect(self, websocket: WebSocket, recipient: str):
        if recipient in self.active_connections:
            self.active_connections[recipient] = [
                ws for ws in self.active_connections[recipient] if ws != websocket
            ]
            if not self.active_connections[recipient]:
                del self.active_connections[recipient]

    async def broadcast_to_recipient(self, recipient: str, message: dict):
        """向指定业务员的所有连接推送消息（同一页面只应有一条连接，见前端 connectWebSocket）"""
        for ws in self.active_connections.get(recipient, []):
            try:
                await ws.send_json(message)
            except Exception:
                pass


manager = ConnectionManager()
