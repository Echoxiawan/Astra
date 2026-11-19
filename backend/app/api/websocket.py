from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from typing import Dict, Set

from app.core.logger import get_logger

router = APIRouter()
logger = get_logger()


class ConnectionManager:
    """WebSocket 连接管理器（仅用于设备状态更新）"""
    
    def __init__(self):
        self.active_connections: Dict[str, Set[WebSocket]] = {
            "devices": set(),
            "appium_servers": set()
        }
    
    async def connect(self, websocket: WebSocket, channel: str = "devices"):
        await websocket.accept()
        if channel not in self.active_connections:
            self.active_connections[channel] = set()
        self.active_connections[channel].add(websocket)
        client = websocket.client.host if websocket.client else "unknown"
        logger.info(f"WebSocket连接建立: channel={channel} client={client}")
    
    def disconnect(self, websocket: WebSocket, channel: str = "devices"):
        if channel in self.active_connections:
            self.active_connections[channel].discard(websocket)
        client = websocket.client.host if websocket.client else "unknown"
        logger.info(f"WebSocket连接断开: channel={channel} client={client}")
    
    async def broadcast(self, message: dict, channel: str = "devices"):
        if channel not in self.active_connections:
            return
        dead_connections = set()
        for connection in self.active_connections[channel]:
            try:
                await connection.send_json(message)
            except Exception:
                dead_connections.add(connection)
        
        for conn in dead_connections:
            self.active_connections[channel].discard(conn)


manager = ConnectionManager()


def get_manager() -> ConnectionManager:
    return manager


@router.websocket("/ws/devices")
async def websocket_devices(websocket: WebSocket):
    """设备状态实时更新 WebSocket"""
    await manager.connect(websocket, "devices")
    try:
        while True:
            data = await websocket.receive_text()
            if data != "ping":
                logger.info(f"WebSocket消息: channel=devices payload={_preview_text(data)}")
            if data == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(websocket, "devices")
    except Exception as exc:
        logger.exception(f"WebSocket异常: channel=devices error={exc}")
        manager.disconnect(websocket, "devices")


@router.websocket("/ws/appium-servers")
async def websocket_appium_servers(websocket: WebSocket):
    """Appium 服务器状态实时更新 WebSocket"""
    await manager.connect(websocket, "appium_servers")
    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(websocket, "appium_servers")
    except Exception as exc:
        logger.exception(f"WebSocket异常: channel=appium_servers error={exc}")
        manager.disconnect(websocket, "appium_servers")


def _preview_text(text: str, limit: int = 300) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}... [截断]"


def _preview_message(message: dict, limit: int = 300) -> str:
    try:
        text = str(message)
    except Exception:
        return "<无法序列化>"
    return _preview_text(text, limit=limit)
