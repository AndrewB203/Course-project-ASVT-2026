"""Сервис работы с IP-камерой через RTSP + ffmpeg."""

import shutil
import subprocess
import time
from pathlib import Path
from typing import Optional
from urllib.parse import quote

SNAPSHOT_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "snapshots"
SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)


class CameraConfig:
    def __init__(
        self,
        ip: str = "192.168.1.168",
        username: str = "admin",
        password: str = "ovs2026admin",
        rtsp_port: int = 554,
        rtsp_path: str = "/stream1",
    ):
        self.ip = ip
        self.username = username
        self.password = password
        self.rtsp_port = rtsp_port
        self.rtsp_path = rtsp_path

    @property
    def rtsp_url(self) -> str:
        user = quote(self.username, safe="")
        pwd = quote(self.password, safe="")
        return f"rtsp://{user}:{pwd}@{self.ip}:{self.rtsp_port}{self.rtsp_path}"


CONFIG = CameraConfig()


def get_config() -> CameraConfig:
    return CONFIG


def get_snapshot(timeout: int = 10) -> bytes:
    """Один кадр из RTSP-потока через ffmpeg."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg не найден в PATH. Установи: winget install Gyan.FFmpeg")

    tmp = SNAPSHOT_DIR / f"_tmp_{int(time.time())}.jpg"
    try:
        result = subprocess.run(
            [
                ffmpeg,
                "-loglevel", "error",
                "-rtsp_transport", "tcp",
                "-i", CONFIG.rtsp_url,
                "-frames:v", "1",
                "-q:v", "2",
                "-update", "1",
                "-y", str(tmp),
            ],
            capture_output=True,
            timeout=timeout,
        )
        if result.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 1000:
            stderr = result.stderr.decode("utf-8", errors="ignore")[:500]
            raise RuntimeError(f"ffmpeg failed: {stderr}")
        return tmp.read_bytes()
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def save_snapshot(data: bytes, filename: Optional[str] = None) -> Path:
    if not filename:
        filename = f"snap_{int(time.time())}_{time.strftime('%Y%m%d_%H%M%S')}.jpg"
    path = SNAPSHOT_DIR / filename
    path.write_bytes(data)
    return path


def list_snapshots(limit: int = 50) -> list:
    files = sorted(
        SNAPSHOT_DIR.glob("snap_*.jpg"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return [
        {"name": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime}
        for p in files[:limit]
    ]