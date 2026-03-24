from typing import Any, Dict, Optional
from pydantic import BaseModel


class AgentMessage(BaseModel):
    type: str
    device_id: Optional[str] = None
    payload: Dict[str, Any] = {}
    command: Optional[str] = None


class ConnectedDevice(BaseModel):
    device_id: str
    hostname: str = "Unknown"
    user: str = "Unknown"
    os: str = "Unknown"
    last_seen: float