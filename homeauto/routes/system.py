"""System setup and dependency related routes.

This blueprint exposes a small API for checking the installation state of
system components and triggering installation scripts.  It also provides a
simple page to inspect the current status.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Dict, Any

from flask import Blueprint, jsonify, render_template, send_from_directory
from flask_login import login_required

from homeauto.routes.auth import admin_required

bp = Blueprint("system", __name__)

# Paths are resolved relative to the repository root.
REPO_ROOT = Path(__file__).resolve().parents[2]
STATUS_FILE = REPO_ROOT / "install_status.json"
INSTALL_SCRIPT = REPO_ROOT / "install.sh"
LOG_DIR = REPO_ROOT / "logs"

def _read_status() -> Dict[str, Any]:
    """Return contents of ``install_status.json`` if present."""
    try:
        with STATUS_FILE.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


@bp.route("/api/dependencies", methods=["GET"])
@login_required
@admin_required
def api_dependencies():
    """Return the raw dependency status mapping."""
    return jsonify(_read_status())


@bp.route("/api/dependencies/<name>/install", methods=["POST"])
@login_required
@admin_required
def install_dependency(name: str):
    """Invoke ``install.sh`` with ``--component <name>``.

    The output and return code from the script are returned as JSON.  If the
    script is missing the caller receives a 404 response.
    """
    if not INSTALL_SCRIPT.exists():
        return jsonify({"error": "install.sh not found"}), 404

    proc = subprocess.run(
        [str(INSTALL_SCRIPT), "--component", name],
        capture_output=True,
        text=True,
    )
    return jsonify(
        {
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
        }
    )


@bp.route("/dependencies", methods=["GET"])
@login_required
@admin_required
def dependencies_page():
    """Render a simple page listing dependency install state."""
    raw = _read_status()
    deps: Dict[str, Dict[str, Any]] = {}
    for key, info in raw.items():
        if isinstance(info, dict):
            installed = bool(info.get("installed"))
            code = info.get("code") or info.get("returncode")
            log_path = info.get("log")
            log_name = Path(log_path).name if log_path else None
        else:
            installed = bool(info)
            code = None
            log_name = None
        deps[key] = {
            "status": "installed" if installed else "missing",
            "code": code,
            "log": log_name,
        }
    return render_template("dependencies.html", dependencies=deps)


@bp.route("/logs/<path:filename>", methods=["GET"])
@login_required
@admin_required
def view_log(filename: str):
    """Serve log files from the logs directory."""
    return send_from_directory(LOG_DIR, filename)


__all__ = ["bp"]
