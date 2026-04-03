"""Audio service HTTP interface using FastAPI.

Exposes endpoints to control playback and manage a simple queue. All
responses include the current playback status.
"""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - for type checkers only
    # Use absolute import so type checkers can resolve even when executed as a script
    from audio_service import Player


class PathRequest(BaseModel):
    """Request body containing a file path."""

    path: str


class LoopRequest(BaseModel):
    """Request body for loop state."""

    loop: bool


class UsbActionRequest(BaseModel):
    """Request body for USB playback actions."""

    device: str
    path: str


DEFAULT_CORS_ORIGINS = [
    "http://localhost",
    "http://127.0.0.1",
    "https://localhost",
    "https://127.0.0.1",
]
PRIVATE_NETWORK_ORIGIN_REGEX = (
    r"^https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0"
    r"|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3}"
    r"|172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})(?::\d+)?$"
)


def _cors_settings() -> tuple[list[str], str | None]:
    """Return allowed origins for browser CORS requests.

    Configure with AUDIO_SERVICE_ALLOWED_ORIGINS as a comma-separated list of
    explicit origins. Wildcards like "*" are ignored; when no origins are
    configured the service defaults to loopback origins plus private network
    hosts via a regex.
    """

    raw = os.environ.get("AUDIO_SERVICE_ALLOWED_ORIGINS", "")
    origins = [origin.strip() for origin in raw.split(",") if origin.strip() and origin.strip() != "*"]
    if origins:
        return origins, None
    return DEFAULT_CORS_ORIGINS, PRIVATE_NETWORK_ORIGIN_REGEX


app = FastAPI()
_cors_origins, _cors_origin_regex = _cors_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=_cors_origin_regex,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRFToken"],
)
player: Optional["Player"] = None
_status = "stopped"


def _queue_state(p: "Player") -> dict:
    """Return a serialized view of the player's queues."""

    return {
        "status": _status,
        "current": p.current_track(),
        "queue": p.get_queue(),
        "priority": p.priority_queue(),
        "clips": p.clip_queue(),
        "loop": p.loop_enabled(),
    }


def _handle_queue_idle() -> None:
    """Update the service status when playback stops after draining the queue."""

    _update_status("stopped")

LIBRARY_PATH = Path(os.environ.get("AUDIO_LIBRARY_PATH", "static/audio"))
ALLOWED_EXTS = {".mp3", ".wav", ".ogg"}
NAME_RE = re.compile(r"^[\w\-]+\.[A-Za-z0-9]+$")
INVALID_NAME_CHARS = re.compile(r"[^A-Za-z0-9_-]+")
DEFAULT_USB_PATHS = ("/media", "/run/media", "/mnt")


def _init_usb_roots() -> list[Path]:
    """Return configured USB search roots."""

    raw = os.environ.get("AUDIO_USB_PATHS")
    parts = [p for p in (raw.split(":") if raw else DEFAULT_USB_PATHS) if p]
    roots: list[Path] = []
    seen: set[Path] = set()
    for part in parts:
        candidate = Path(part).expanduser().resolve(strict=False)
        if candidate in seen:
            continue
        roots.append(candidate)
        seen.add(candidate)
    return roots


USB_ROOTS = _init_usb_roots()
DEFAULT_USB_ROOT_SET = {Path(p).expanduser().resolve(strict=False) for p in DEFAULT_USB_PATHS}


def sanitize_filename(raw_name: str) -> tuple[str, bool]:
    """Return a filesystem-safe filename derived from ``raw_name``."""

    name = Path(raw_name or "").name
    if not name:
        return "", False

    stem, ext = os.path.splitext(name)
    sanitized = INVALID_NAME_CHARS.sub("_", stem)
    sanitized = re.sub(r"_+", "_", sanitized)
    sanitized = sanitized.strip("_-.")
    if not sanitized:
        return "", True

    safe_name = f"{sanitized}{ext}"
    return safe_name, safe_name != name


def _resolve_track(path: str) -> str:
    """Return an absolute path within ``LIBRARY_PATH`` for ``path``."""

    full = (LIBRARY_PATH / path).resolve()
    base = LIBRARY_PATH.resolve()
    if not str(full).startswith(str(base)):
        raise HTTPException(status_code=400, detail="invalid path")
    return str(full)


def _encode_device_id(path: Path) -> str:
    """Return a stable identifier for a USB device path."""

    normalized = str(path.resolve(strict=False))
    encoded = base64.urlsafe_b64encode(normalized.encode("utf-8")).decode("ascii")
    return encoded.rstrip("=")


def _decode_device_id(value: str) -> Path:
    """Decode a previously encoded USB device identifier."""

    if not value:
        raise HTTPException(status_code=400, detail="invalid device")
    padding = "=" * (-len(value) % 4)
    try:
        raw = base64.urlsafe_b64decode((value + padding).encode("ascii")).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:  # pragma: no cover - invalid base64 input
        raise HTTPException(status_code=400, detail="invalid device") from exc
    path = Path(raw)
    if not path.is_absolute():
        raise HTTPException(status_code=400, detail="invalid device")
    return path


def _discover_usb_devices() -> list[Path]:
    """Return a sorted list of available USB device directories."""

    devices: list[Path] = []
    seen: set[Path] = set()
    for root in USB_ROOTS:
        if not root.exists() or not root.is_dir():
            continue
        root_resolved = root.resolve(strict=False)
        include_root = root_resolved not in DEFAULT_USB_ROOT_SET
        if include_root and root_resolved not in seen:
            devices.append(root_resolved)
            seen.add(root_resolved)
        try:
            children = sorted((child for child in root.iterdir() if child.is_dir()), key=lambda c: c.name.lower())
        except OSError:  # pragma: no cover - filesystem failure
            continue
        for child in children:
            resolved = child.resolve(strict=False)
            if resolved in seen:
                continue
            devices.append(resolved)
            seen.add(resolved)
    devices.sort(key=lambda p: (p.name.lower(), str(p)))
    return devices


def _resolve_usb_device(device_id: str) -> Path:
    """Return the filesystem path for ``device_id`` if available."""

    decoded = _decode_device_id(device_id)
    resolved = decoded.resolve(strict=False)
    available = {p.resolve(strict=False): p for p in _discover_usb_devices()}
    path = available.get(resolved)
    if path is None or not path.exists() or not path.is_dir():
        raise HTTPException(status_code=404, detail="device unavailable")
    return path


def _format_usb_label(path: Path) -> str:
    """Return a friendly label for ``path``."""

    name = path.name.strip()
    return name or str(path)


def _resolve_usb_path(device_id: str, relative_path: str) -> Path:
    """Return a validated filesystem path for a USB device file."""

    if not relative_path:
        raise HTTPException(status_code=400, detail="invalid path")
    base = _resolve_usb_device(device_id).resolve(strict=True)
    candidate = base / Path(relative_path)
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="path not found") from exc
    if not str(resolved).startswith(str(base)):
        raise HTTPException(status_code=400, detail="invalid path")
    if not resolved.is_file() or resolved.suffix.lower() not in ALLOWED_EXTS:
        raise HTTPException(status_code=400, detail="not an audio file")
    return resolved


def _serialize_usb_directory(base: Path, path: Path) -> dict:
    """Return directory metadata for USB browse results."""

    directories: list[dict[str, str]] = []
    tracks: list[dict[str, str]] = []
    try:
        entries = sorted(path.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        raise HTTPException(status_code=500, detail="unable to read device") from exc
    for entry in entries:
        rel = entry.relative_to(base).as_posix()
        if entry.is_dir():
            directories.append({"name": entry.name, "path": rel})
        elif entry.is_file() and entry.suffix.lower() in ALLOWED_EXTS:
            tracks.append({"name": entry.name, "path": rel})
    breadcrumbs: list[dict[str, str]] = []
    if path != base:
        parts = path.relative_to(base).parts
        walked: list[str] = []
        for part in parts:
            walked.append(part)
            breadcrumbs.append({"name": part, "path": Path(*walked).as_posix()})
    parent = ""
    if breadcrumbs:
        parent = Path(*breadcrumbs[:-1]).as_posix() if len(breadcrumbs) > 1 else ""
    return {
        "directories": directories,
        "tracks": tracks,
        "breadcrumbs": breadcrumbs,
        "parent": parent,
    }


@app.on_event("startup")
def _ensure_library_path() -> None:
    """Create the library directory if it does not exist."""

    LIBRARY_PATH.mkdir(parents=True, exist_ok=True)


def _update_status(new_status: str) -> None:
    global _status
    _status = new_status


def _get_player():
    """Return the singleton :class:`Player`, creating it on demand."""
    global player
    if player is None:
        try:  # Prefer relative import when running as a package
            from . import Player  # type: ignore
        except ImportError:  # Fallback when executed as a script
            from audio_service import Player

        player = Player()
        if hasattr(player, "set_idle_callback"):
            player.set_idle_callback(_handle_queue_idle)
    return player


@app.post("/play")
def play(req: PathRequest) -> dict:
    """Load and play a track from ``req.path``."""

    p = _get_player()
    p.load_track(_resolve_track(req.path))
    p.play()
    _update_status("playing")
    return _queue_state(p)


@app.post("/pause")
def pause() -> dict:
    """Pause playback."""

    p = _get_player()
    p.pause()
    _update_status("paused")
    return _queue_state(p)


@app.post("/stop")
def stop() -> dict:
    """Stop playback."""

    p = _get_player()
    p.stop()
    _update_status("stopped")
    return _queue_state(p)


@app.post("/queue")
def queue_track(req: PathRequest) -> dict:
    """Add a track to the playback queue."""

    p = _get_player()
    p.enqueue_track(_resolve_track(req.path))
    return _queue_state(p)


@app.post("/clip")
def clip(req: PathRequest) -> dict:
    """Queue a non-interrupting clip."""

    p = _get_player()
    p.enqueue_clip(_resolve_track(req.path))
    return _queue_state(p)


@app.post("/interrupt")
def interrupt(req: PathRequest) -> dict:
    """Play ``req.path`` immediately, pausing current playback."""

    p = _get_player()
    p.enqueue_interrupt(_resolve_track(req.path))
    _update_status("playing")
    return _queue_state(p)


@app.post("/loop")
def loop(req: LoopRequest) -> dict:
    """Enable or disable looping."""

    p = _get_player()
    p.set_loop(req.loop)
    return _queue_state(p)


@app.get("/usb/devices")
def usb_devices() -> dict:
    """Return a list of available USB audio sources."""

    devices = [
        {
            "id": _encode_device_id(path),
            "label": _format_usb_label(path),
            "mount_path": str(path),
        }
        for path in _discover_usb_devices()
    ]
    return {"devices": devices}


@app.get("/usb/browse")
def usb_browse(device: str, path: str = "") -> dict:
    """Return directories and tracks for ``device`` under ``path``."""

    base = _resolve_usb_device(device).resolve(strict=True)
    target = base if not path else (base / Path(path))
    try:
        resolved = target.resolve(strict=True)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="path not found") from exc
    if not str(resolved).startswith(str(base)):
        raise HTTPException(status_code=400, detail="invalid path")
    if not resolved.is_dir():
        raise HTTPException(status_code=400, detail="not a directory")
    serialized = _serialize_usb_directory(base, resolved)
    return {
        "device": {
            "id": device,
            "label": _format_usb_label(base),
            "mount_path": str(base),
        },
        "path": resolved.relative_to(base).as_posix() if resolved != base else "",
        **serialized,
    }


@app.post("/usb/play")
def usb_play(req: UsbActionRequest) -> dict:
    """Load and play a USB track immediately."""

    track = _resolve_usb_path(req.device, req.path)
    p = _get_player()
    p.load_track(str(track))
    p.play()
    _update_status("playing")
    return _queue_state(p)


@app.post("/usb/queue")
def usb_queue(req: UsbActionRequest) -> dict:
    """Queue a USB track for playback."""

    track = _resolve_usb_path(req.device, req.path)
    p = _get_player()
    p.enqueue_track(str(track))
    return _queue_state(p)


@app.get("/status")
def status() -> dict:
    """Return the current playback status and queue."""

    p = _get_player()
    return _queue_state(p)


@app.get("/queue")
def queue_state() -> dict:
    """Return detailed queue information."""

    p = _get_player()
    return _queue_state(p)


@app.post("/skip")
def skip() -> dict:
    """Skip the active item and advance immediately."""

    p = _get_player()
    started = p.skip_current()
    _update_status("playing" if started else "stopped")
    return _queue_state(p)


@app.delete("/queue")
def clear_queue() -> dict:
    """Clear the pending track queue."""

    p = _get_player()
    p.clear_queue()
    return _queue_state(p)


@app.post("/upload")
async def upload(file: UploadFile = File(...)) -> dict:
    """Upload an audio file to the configured directory."""

    original = file.filename or ""
    filename = Path(original).name
    ext = Path(filename).suffix
    if ext.lower() not in ALLOWED_EXTS:
        raise HTTPException(status_code=400, detail="invalid file")

    safe_name, changed = sanitize_filename(filename)
    if not safe_name or Path(safe_name).suffix.lower() != ext.lower() or not NAME_RE.fullmatch(safe_name):
        raise HTTPException(status_code=400, detail="could not derive a safe filename")

    destination = (LIBRARY_PATH / safe_name).resolve()
    base = LIBRARY_PATH.resolve()
    if destination.parent != base:
        raise HTTPException(status_code=400, detail="invalid path")

    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as handle:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            handle.write(chunk)
    response: dict[str, str] = {"filename": Path(safe_name).name}
    if changed:
        response["detail"] = f"filename sanitized from {filename}"
    return response


@app.get("/tracks")
def tracks() -> dict:
    """List available audio tracks in the upload directory."""

    files = [p.name for p in LIBRARY_PATH.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_EXTS]
    return {"tracks": sorted(files)}


def create_app() -> FastAPI:
    """Return the configured FastAPI app."""

    return app


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("AUDIO_SERVICE_PORT", "5001"))
    try:
        uvicorn.run(app, host="0.0.0.0", port=port)
    except OSError as exc:  # pragma: no cover - startup error
        if exc.errno == 98:  # Address already in use
            raise RuntimeError(
                f"Port {port} already in use. Set AUDIO_SERVICE_PORT to a free port."
            ) from exc
        raise
