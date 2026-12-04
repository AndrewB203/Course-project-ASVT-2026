"""Программный фотодатчик: управляет камерой по уровню освещения.

Каждые INTERVAL секунд берётся мини-кадр (16x9, grayscale) из RTSP-потока
и вычисляется средняя яркость 0..255. Переключение состояний происходит
с гистерезисом (пороги ON/OFF + N устойчивых замеров), чтобы камера не
"моргала" на границе освещённости.
"""

import shutil
import subprocess
import threading
import time

import numpy as np

from models.database import get_conn, _lock
from services import camera_service

_state = {"enabled": True, "light_on": True, "level": 0.0, "last_update": 0.0}
_th = threading.Lock()

ON_THRESHOLD = 60.0     # яркость выше -> считаем, что свет ВКЛ
OFF_THRESHOLD = 35.0    # яркость ниже -> свет ВЫКЛ
STABLE_SAMPLES = 2      # сколько замеров подряд подтвердить переход
INTERVAL = 3.0          # период замера, сек


def _grab_luminance():
    """Средняя яркость мини-кадра из RTSP через ffmpeg (144 байта gray)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    proc = subprocess.run(
        [
            ffmpeg, "-loglevel", "error", "-rtsp_transport", "tcp",
            "-i", camera_service.CONFIG.rtsp_url,
            "-frames:v", "1", "-vf", "scale=16:9,format=gray",
            "-f", "rawvideo", "-",
        ],
        capture_output=True, timeout=8,
    )
    data = proc.stdout
    if proc.returncode != 0 or len(data) < 144:
        return None
    return float(np.frombuffer(data[:144], dtype=np.uint8).mean())


def _log(typ, sev, title, detail):
    try:
        with _lock, get_conn() as c:
            c.execute(
                "INSERT INTO events(ts,type,severity,title,detail,zone,conf,note)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (time.time(), typ, sev, title, detail, "", None, ""),
            )
    except Exception:
        pass


def _loop():
    cnt_on = cnt_off = 0
    while True:
        try:
            lvl = _grab_luminance()
        except Exception:
            lvl = None
        with _th:
            if lvl is not None:
                _state["level"] = lvl
                cur = _state["light_on"]
                if not cur and lvl >= ON_THRESHOLD:
                    cnt_on += 1; cnt_off = 0
                    if cnt_on >= STABLE_SAMPLES:
                        _state["light_on"] = True; cnt_on = 0
                        _log("system", "info", "Освещение включено",
                             f"Яркость {lvl:.0f}/255 — камера активирована")
                elif cur and lvl < OFF_THRESHOLD:
                    cnt_off += 1; cnt_on = 0
                    if cnt_off >= STABLE_SAMPLES:
                        _state["light_on"] = False; cnt_off = 0
                        _log("system", "info", "Освещение выключено",
                             f"Яркость {lvl:.0f}/255 — камера в спящем режиме")
                else:
                    cnt_on = cnt_off = 0
            _state["last_update"] = time.time()
        time.sleep(INTERVAL)


def start_monitor():
    threading.Thread(target=_loop, daemon=True).start()


def get_state() -> dict:
    with _th:
        return dict(_state)


def is_camera_active() -> bool:
    """Камера активна, если свет-контроль выключен ИЛИ сейчас светло."""
    with _th:
        return (not _state["enabled"]) or _state["light_on"]