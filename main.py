import asyncio
import json
import threading
import time
from datetime import datetime

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from database import init_db, SessionLocal, Device, CommandLog, BrowserEvent
from models import AgentMessage
from registry import ClientRegistry

import utils.transport
import utils.session
print("LOADED CORRECT SERVER MAIN.PY")

app = FastAPI(title="Office Endpoint Management Server")
registry = ClientRegistry()
MAIN_LOOP = None


def upsert_device(device_id: str, payload: dict, status: str = "online"):
    db = SessionLocal()
    try:
        device = db.query(Device).filter(Device.device_id == device_id).first()

        if device:
            device.hostname = payload.get("hostname", device.hostname)
            device.user = payload.get("user", device.user)
            device.os = payload.get("os", device.os)
            device.status = status
            device.last_seen = datetime.utcnow()
        else:
            device = Device(
                device_id=device_id,
                hostname=payload.get("hostname", "Unknown"),
                user=payload.get("user", "Unknown"),
                os=payload.get("os", "Unknown"),
                status=status,
                last_seen=datetime.utcnow(),
            )
            db.add(device)

        db.commit()
    finally:
        db.close()


def update_device_heartbeat(device_id: str):
    db = SessionLocal()
    try:
        device = db.query(Device).filter(Device.device_id == device_id).first()
        if device:
            device.status = "online"
            device.last_seen = datetime.utcnow()
            db.commit()
    finally:
        db.close()


def mark_device_offline(device_id: str):
    db = SessionLocal()
    try:
        device = db.query(Device).filter(Device.device_id == device_id).first()
        if device:
            device.status = "offline"
            device.last_seen = datetime.utcnow()
            db.commit()
    finally:
        db.close()


def save_command_log(device_id: str, command: str, result: dict):
    db = SessionLocal()
    try:
        log = CommandLog(
            device_id=device_id,
            command=command,
            result=json.dumps(result)
        )
        db.add(log)
        db.commit()
    finally:
        db.close()
def save_browser_event(device_id: str, payload: dict):
    db = SessionLocal()
    try:
        event = BrowserEvent(
            device_id=device_id,
            browser=payload.get("browser", "Unknown"),
            domain=payload.get("domain", "Unknown"),
            url=payload.get("url"),
            title=payload.get("title"),
            visited_at=payload.get("visited_at"),
        )
        db.add(event)
        db.commit()
    finally:
        db.close()


@app.on_event("startup")
async def startup_event():
    global MAIN_LOOP
    init_db()
    MAIN_LOOP = asyncio.get_running_loop()
    thread = threading.Thread(target=admin_console, daemon=True)
    thread.start()


@app.get("/")
def root():
    return {"message": "Server is running"}


@app.get("/devices")
def get_devices():
    db = SessionLocal()
    try:
        devices = db.query(Device).all()
        return {
            "devices": [
                {
                    "device_id": d.device_id,
                    "hostname": d.hostname,
                    "user": d.user,
                    "os": d.os,
                    "status": d.status,
                    "last_seen": d.last_seen.isoformat() if d.last_seen else None,
                    "created_at": d.created_at.isoformat() if d.created_at else None,
                }
                for d in devices
            ]
        }
    finally:
        db.close()


@app.get("/logs")
def get_logs():
    db = SessionLocal()
    try:
        logs = db.query(CommandLog).order_by(CommandLog.created_at.desc()).all()
        return {
            "logs": [
                {
                    "id": log.id,
                    "device_id": log.device_id,
                    "command": log.command,
                    "result": log.result,
                    "created_at": log.created_at.isoformat() if log.created_at else None,
                }
                for log in logs
            ]
        }
    finally:
        db.close()

@app.get("/browser-events")
def get_browser_events():
    db = SessionLocal()
    try:
        events = db.query(BrowserEvent).order_by(BrowserEvent.created_at.desc()).all()
        return {
            "events": [
                {
                    "id": e.id,
                    "device_id": e.device_id,
                    "browser": e.browser,
                    "domain": e.domain,
                    "url": e.url,
                    "title": e.title,
                    "visited_at": e.visited_at,
                    "created_at": e.created_at.isoformat() if e.created_at else None,
                }
                for e in events
            ]
        }
    finally:
        db.close()

        
@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    print("[WS] WebSocket connected")
    current_device_id = None

    try:
        while True:
            raw_message = await websocket.receive_text()
            data = AgentMessage(**json.loads(raw_message))

            if data.type == "REGISTER":
                if not data.device_id:
                    await websocket.send_text(json.dumps({
                        "type": "ERROR",
                        "payload": {"message": "Missing device_id"}
                    }))
                    continue

                current_device_id = data.device_id
                registry.register(current_device_id, websocket, data.payload)
                upsert_device(current_device_id, data.payload, status="online")

                print(f"\n[REGISTER] {current_device_id}")
                print(f"Hostname: {data.payload.get('hostname')}")
                print(f"User: {data.payload.get('user')}")
                print(f"OS: {data.payload.get('os')}")

            elif data.type == "HEARTBEAT":
                if data.device_id:
                    registry.update_heartbeat(data.device_id)
                    update_device_heartbeat(data.device_id)

            elif data.type == "RESPONSE":
                print(f"\n[RESPONSE] from {data.device_id}")
                print(json.dumps(data.payload, indent=2))

                result_command = data.payload.get("_command", "UNKNOWN")
                save_command_log(
                    device_id=data.device_id or "UNKNOWN",
                    command=result_command,
                    result=data.payload
                )
            elif data.type == "BROWSER_EVENT":
                if data.device_id:
                    save_browser_event(data.device_id, data.payload)
                    print(
                        f"[BROWSER_EVENT] {data.device_id} | "
                        f"{data.payload.get('browser')} | "
                        f"{data.payload.get('domain')}"
                    )
            else:
                print(f"[UNKNOWN MESSAGE] {raw_message}")

    except WebSocketDisconnect:
        if current_device_id:
            registry.remove(current_device_id)
            mark_device_offline(current_device_id)
            print(f"\n[DISCONNECTED] {current_device_id}")


async def send_command_to_device(device_id: str, command: str) -> None:
    websocket = registry.get_connection(device_id)
    if websocket is None:
        print("Device not connected.")
        return

    message = {
        "type": "COMMAND",
        "command": command
    }

    await websocket.send_text(json.dumps(message))
    print(f"[*] Sent {command} to {device_id}")


def admin_console() -> None:
    allowed_commands = [
        "PING",
        "GET_INFO",
        "GET_RUNNING_APPS",
        "GET_FOREGROUND_APP",
        "GET_NETWORK_ACTIVITY",
        "GET_CHROME_DOMAINS",
    ]

    while True:
        print("\n=== Admin Console ===")
        print("1. List connected devices")
        print("2. Send command")
        print("3. Exit console")

        choice = input("Choose: ").strip()

        if choice == "1":
            devices = list(registry.list_devices().values())
            if not devices:
                print("No connected devices.")
                continue

            now = time.time()
            for idx, device in enumerate(devices, start=1):
                print(
                    f"{idx}. {device.hostname} | {device.user} | "
                    f"{device.os} | {device.device_id} | "
                    f"last seen {int(now - device.last_seen)}s ago"
                )

        elif choice == "2":
            devices = list(registry.list_devices().values())
            if not devices:
                print("No connected devices.")
                continue

            for idx, device in enumerate(devices, start=1):
                print(f"{idx}. {device.hostname} | {device.device_id}")

            try:
                device_index = int(input("Select device number: ").strip()) - 1
                if device_index < 0 or device_index >= len(devices):
                    print("Invalid device number.")
                    continue
            except ValueError:
                print("Invalid input.")
                continue

            print("\nAllowed commands:")
            for idx, cmd in enumerate(allowed_commands, start=1):
                print(f"{idx}. {cmd}")

            try:
                cmd_index = int(input("Select command number: ").strip()) - 1
                if cmd_index < 0 or cmd_index >= len(allowed_commands):
                    print("Invalid command number.")
                    continue
            except ValueError:
                print("Invalid input.")
                continue

            selected_device = devices[device_index]
            selected_command = allowed_commands[cmd_index]

            future = asyncio.run_coroutine_threadsafe(
                send_command_to_device(selected_device.device_id, selected_command),
                MAIN_LOOP
            )
            try:
                future.result(timeout=5)
            except Exception as exc:
                print(f"Failed to send command: {exc}")

        elif choice == "3":
            print("Admin console stopped.")
            break

        else:
            print("Invalid choice.")