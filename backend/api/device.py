"""Приём телеметрии с платы Luckfox и отдача её на сайт."""

import time

from fastapi import APIRouter, HTTPException, Request

from models.database import get_conn, _lock

router = APIRouter(prefix="/api/device", tags=["device"])
DEVICE_TOKEN = "ovs-device-2026"


@router.post("/telemetry")
async def telemetry(request: Request):
    if request.headers.get("X-Device-Token", "") != DEVICE_TOKEN:
        raise HTTPException(403, "bad device token")
    body = await request.json()
    now = time.time()
    with _lock, get_conn() as c:
        c.execute("INSERT INTO device_telemetry(ts, temp_c, uptime_s, load1, daemon_pid, mode)"
                  " VALUES(?,?,?,?,?,?)",
                  (now, body.get("temp_c"), body.get("uptime_s"),
                   body.get("load"), body.get("daemon_pid"), body.get("mode", "active")))
        c.execute("DELETE FROM device_telemetry WHERE ts < ?", (now - 3600,))
    return {"ok": True}


@router.get("/status")
def status():
    with _lock, get_conn() as c:
        row = c.execute("SELECT * FROM device_telemetry ORDER BY ts DESC LIMIT 1").fetchone()
    if not row:
        return {"online": False}
    return {
        "online": (time.time() - row["ts"]) < 15,
        "last_seen": row["ts"],
        "temp_c": row["temp_c"],
        "uptime_s": row["uptime_s"],
        "load1": row["load1"],
        "daemon_pid": row["daemon_pid"],
        "mode": row["mode"],
    }