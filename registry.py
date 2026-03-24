import time
from typing import Dict, Optional
from fastapi import WebSocket
from models import ConnectedDevice


class ClientRegistry:
    def __init__(self) -> None:
        self.connections: Dict[str, WebSocket] = {}
        self.devices: Dict[str, ConnectedDevice] = {}

    def register(self, device_id: str, websocket: WebSocket, payload: dict) -> None:
        self.connections[device_id] = websocket
        self.devices[device_id] = ConnectedDevice(
            device_id=device_id,
            hostname=payload.get("hostname", "Unknown"),
            user=payload.get("user", "Unknown"),
            os=payload.get("os", "Unknown"),
            last_seen=time.time(),
        )

    def update_heartbeat(self, device_id: str) -> None:
        if device_id in self.devices:
            self.devices[device_id].last_seen = time.time()

    def remove(self, device_id: str) -> None:
        self.connections.pop(device_id, None)

    def get_connection(self, device_id: str) -> Optional[WebSocket]:
        return self.connections.get(device_id)

    def list_devices(self) -> Dict[str, ConnectedDevice]:
        return self.devices