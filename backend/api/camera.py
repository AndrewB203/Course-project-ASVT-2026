"""Эндпоинты IP-камеры: конфиг, снимок, MJPEG-поток, захват с детекцией, галерея."""

import shutil
import subprocess
import time

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse

from services import camera_service, detection_service
from services import light_service
from models.database import get_conn, _lock

router = APIRouter(prefix="/api/camera", tags=["camera"])


@router.get("/config")
def get_camera_config():
    cfg = camera_service.get_config()
    return {
        "ip": cfg.ip,
        "port": cfg.rtsp_port,
        "protocol": "rtsp+ffmpeg",
        "rtsp_url": cfg.rtsp_url.replace(cfg.password, "***"),
    }


@router.get("/snapshot")
def get_snapshot(detect: bool = False):
    if not light_service.is_camera_active():
        raise HTTPException(503, "Нет освещения — камера в спящем режиме")
    try:
        data = camera_service.get_snapshot()
    except Exception as e:
        raise HTTPException(503, f"Камера недоступна: {e}")
    if detect:
        try:
            det = detection_service.detect_person_and_faces(data)
            data = detection_service.annotate_image(data, det)
        except Exception as e:
            print(f"Ошибка детекции: {e}")
    return Response(content=data, media_type="image/jpeg")


@router.get("/stream")
def stream():
    if not light_service.is_camera_active():
        raise HTTPException(503, "Нет освещения — камера в спящем режиме")
    """MJPEG-поток: ffmpeg -> multipart/x-mixed-replace (живое видео в <img>)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise HTTPException(503, "ffmpeg не найден на сервере")

    url = camera_service.CONFIG.rtsp_url

    def gen():
        proc = subprocess.Popen(
            [
                ffmpeg,
                "-loglevel", "error",
                "-rtsp_transport", "tcp",
                "-i", url,
                "-an",
                "-vf", "scale=1024:-2",
                "-r", "6",
                "-q:v", "5",
                "-f", "mpjpeg",
                "-boundary_tag", "ovsboundary",
                "-",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            proc.kill()
            try:
                proc.wait(timeout=3)
            except Exception:
                pass

    return StreamingResponse(
        gen(),
        media_type="multipart/x-mixed-replace; boundary=ovsboundary",
    )


@router.post("/capture")
def capture_and_detect():
    if not light_service.is_camera_active():
        raise HTTPException(503, "Нет освещения — камера в спящем режиме")
    try:
        data = camera_service.get_snapshot()
    except Exception as e:
        raise HTTPException(503, f"Камера недоступна: {e}")
    try:
        det = detection_service.detect_person_and_faces(data)
    except Exception as e:
        raise HTTPException(500, f"Ошибка детекции: {e}")

    annotated = detection_service.annotate_image(data, det)
    ts = int(time.time())
    orig = camera_service.save_snapshot(data, f"snap_{ts}_orig.jpg")
    ann = camera_service.save_snapshot(annotated, f"snap_{ts}_detected.jpg")

    if det["detected"]:
        sev, etype, title = "crit", "person", "Обнаружен человек"
        detail = f"Силуэтов: {det['persons']}, лиц: {det['faces']}, уверенность: {det['confidence']:.2f}"
    else:
        sev, etype, title = "info", "motion", "Снимок по запросу"
        detail = "Человек не обнаружен"

    with _lock, get_conn() as c:
        c.execute(
            "INSERT INTO events(ts, type, severity, title, detail, zone, conf, note) VALUES(?,?,?,?,?,?,?,?)",
            (time.time(), etype, sev, title, detail,
             f"IP-камера {camera_service.CONFIG.ip}",
             det["confidence"] if det["detected"] else None,
             f"Фото: {ann.name}"),
        )

    return {
        "detected": det["detected"],
        "persons": det["persons"],
        "faces": det["faces"],
        "confidence": det["confidence"],
        "original_image": orig.name,
        "annotated_image": ann.name,
    }


@router.get("/images/{filename}")
def get_image(filename: str):
    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(400, "Некорректное имя файла")
    path = camera_service.SNAPSHOT_DIR / filename
    if not path.exists():
        raise HTTPException(404, "Файл не найден")
    return FileResponse(str(path), media_type="image/jpeg")


@router.get("/gallery")
def gallery(limit: int = 50):
    return camera_service.list_snapshots(limit=limit)

@router.get("/light")
def light_state():
    st = light_service.get_state()
    return {
        "enabled": st["enabled"],
        "light_on": st["light_on"],
        "level": round(st["level"], 1),
        "camera_active": light_service.is_camera_active(),
    }