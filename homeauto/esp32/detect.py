"""Helpers for locating available ``esptool`` binaries and defaults."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Iterable, List

from .flash import list_serial_ports
from .settings import load_esp_config


ESPNAME_CANDIDATES = ("esptool.py", "esptool")


def _unique_candidates() -> List[str]:
    """Return a de-duplicated list of potential esptool executables."""

    cfg = load_esp_config()
    search: List[str] = []
    if cfg.esptool_path:
        search.append(cfg.esptool_path)
    search.extend(ESPNAME_CANDIDATES)

    unique: list[str] = []
    seen: set[str] = set()
    for entry in search:
        resolved = shutil.which(entry) or entry
        key = str(Path(resolved).expanduser())
        if key in seen:
            continue
        seen.add(key)
        unique.append(key)
    return unique


def _extract_version(output: str) -> str:
    match = re.search(r"v?(\d+\.\d+\.\d+)", output)
    return match.group(1) if match else ""


def describe_esptool(path: str, timeout: float = 5.0) -> Dict[str, str]:
    """Return metadata for an esptool candidate.

    The function attempts to run ``<path> --help`` quickly to verify the
    executable works and to capture its version banner.
    """

    detail: Dict[str, str] = {"path": path}
    try:
        proc = subprocess.run(
            [path, "--help"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        detail.update(status="missing", message="Executable not found")
        return detail
    except subprocess.TimeoutExpired:
        detail.update(status="timeout", message="Detection timed out")
        return detail
    except Exception as exc:  # pragma: no cover - best effort surface
        detail.update(status="error", message=str(exc))
        return detail

    stdout = proc.stdout or ""
    stderr = proc.stderr or ""
    combined = stdout + "\n" + stderr
    detail["status"] = "ok" if proc.returncode == 0 else "error"
    detail["version"] = _extract_version(combined)
    summary = stdout.splitlines()[0] if stdout else stderr.strip()
    if summary:
        detail["message"] = summary
    elif detail["status"] == "error":
        detail["message"] = combined.strip()
    return detail


def detect_esptool_candidates(timeout: float = 5.0) -> Dict[str, Iterable[Dict[str, str]]]:
    """Probe the PATH for esptool binaries and list available ports."""

    results = [describe_esptool(path, timeout=timeout) for path in _unique_candidates()]
    try:
        ports = list_serial_ports()
    except Exception as exc:  # pragma: no cover - optional dependency
        ports = []
        results.append({"path": "serial", "status": "error", "message": str(exc)})

    return {"candidates": results, "ports": ports}


__all__ = ["detect_esptool_candidates", "describe_esptool"]
