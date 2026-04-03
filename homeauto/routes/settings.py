from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Tuple

from dotenv import load_dotenv
from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import login_required

from homeauto.config import get_env_path, load_config
from homeauto.esp32.detect import detect_esptool_candidates
from homeauto.esp32.settings import (
    DEFAULT_FLASH_ADDRESS,
    _normalize_flash_address,
    load_esp_config,
)
from homeauto.forms import SettingsForm
from homeauto.routes import admin_required


bp = Blueprint("settings", __name__)


def _env_path() -> Path:
    return get_env_path()


def _parse_env_file() -> Tuple[Dict[str, str], list[str]]:
    """Return a mapping of keys->values and the raw lines from ``.env``."""

    env_path = _env_path()
    if not env_path.exists():
        return {}, []

    lines = env_path.read_text(encoding="utf-8").splitlines()
    values: Dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip()
    return values, lines


def _coerce_bool(value: object) -> bool:
    return str(value).lower() in {"1", "true", "yes", "on"}


def _current_settings() -> Dict[str, object]:
    env_values, _ = _parse_env_file()
    cfg = load_config()
    esp_cfg = load_esp_config()

    def _get(key: str, default: object = "") -> object:
        return env_values.get(key) or os.getenv(key, default)

    def _get_int(key: str, default: int) -> int:
        raw = _get(key, default)
        try:
            return int(raw)
        except (TypeError, ValueError):
            return default

    def _get_float(key: str, default: float) -> float:
        raw = _get(key, default)
        try:
            return float(raw)
        except (TypeError, ValueError):
            return default

    return {
        "log_level": _get("LOG_LEVEL", "WARNING"),
        "app_log": _get("APP_LOG", "/tmp/prometheos.log"),
        "audio_service_port": _get_int("AUDIO_SERVICE_PORT", 5001),
        "audio_base_url": _get("AUDIO_BASE_URL", ""),
        "shutdown_timeout": _get_float(
            "HOMEAUTO_SHUTDOWN_TIMEOUT", cfg.SHUTDOWN_TIMEOUT
        ),
        "timezone": _get("TZ", "UTC"),
        "ignore_locks": _coerce_bool(_get("IGNORE_LOCKS", cfg.IGNORE_LOCKS)),
        "sensor_debug": _coerce_bool(_get("SENSOR_DEBUG", "0")),
        "mock_gpio": _coerce_bool(_get("MOCK_GPIO", "0")),
        "secret_key": _get("SECRET_KEY", cfg.SECRET_KEY),
        "homeauto_sse_secret": _get("HOMEAUTO_SSE_SECRET", ""),
        "homeauto_firmware_base_url": _get("HOMEAUTO_FIRMWARE_BASE_URL", ""),
        "homeauto_esptool": esp_cfg.esptool_path or _get("HOMEAUTO_ESPTOOL", ""),
        "homeauto_esp_port": esp_cfg.serial_port or _get("HOMEAUTO_ESP_PORT", "auto"),
        "homeauto_esp_flash_address": esp_cfg.flash_address
        or _get("HOMEAUTO_ESP_FLASH_ADDRESS", DEFAULT_FLASH_ADDRESS),
    }


def _write_env(updates: Dict[str, str]) -> None:
    """Persist ``updates`` to ``.env`` while preserving comments."""

    _, lines = _parse_env_file()
    if not lines:
        lines = []
    new_lines = list(lines)
    written: set[str] = set()

    for idx, line in enumerate(new_lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if key in updates:
            new_lines[idx] = f"{key}={updates[key]}"
            written.add(key)

    for key, val in updates.items():
        if key not in written:
            new_lines.append(f"{key}={val}")

    env_path = _env_path()
    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(new_lines).rstrip() + "\n", encoding="utf-8")


@bp.route("/settings/esptool-detection", methods=["POST"])
@login_required
@admin_required
def esptool_detection():
    """Run a quick esptool/port detection and return the results as JSON."""

    result = detect_esptool_candidates()
    ok = [c for c in result.get("candidates", []) if c.get("status") == "ok"]
    suggested = ok[0]["path"] if ok else ""
    return jsonify(
        {
            "candidates": result.get("candidates", []),
            "ports": result.get("ports", []),
            "suggested": suggested,
        }
    )


@bp.route("/settings", methods=["GET", "POST", "PUT"])
@login_required
@admin_required
def settings():
    """Display and persist editable application settings."""

    prefers_json = request.method == "PUT" or request.is_json
    if request.method == "GET":
        accept = (request.headers.get("Accept") or "").strip().lower()
        prefers_json = prefers_json or accept in {"", "*/*"} or (
            "application/json" in accept and "text/html" not in accept
        )

    if prefers_json:
        return current_app.view_functions["settings_route"]()

    form = SettingsForm()
    if not form.is_submitted():
        form.process(data=_current_settings())

    if form.validate_on_submit():
        updates = {
            "LOG_LEVEL": form.log_level.data,
            "APP_LOG": form.app_log.data,
            "AUDIO_SERVICE_PORT": str(form.audio_service_port.data),
            "AUDIO_BASE_URL": form.audio_base_url.data or "",
            "HOMEAUTO_SHUTDOWN_TIMEOUT": str(form.shutdown_timeout.data),
            "TZ": form.timezone.data or "",
            "IGNORE_LOCKS": "true" if form.ignore_locks.data else "false",
            "SENSOR_DEBUG": "1" if form.sensor_debug.data else "0",
            "MOCK_GPIO": "1" if form.mock_gpio.data else "0",
            "SECRET_KEY": form.secret_key.data,
            "HOMEAUTO_SSE_SECRET": form.homeauto_sse_secret.data or "",
            "HOMEAUTO_FIRMWARE_BASE_URL": form.homeauto_firmware_base_url.data or "",
            "HOMEAUTO_ESPTOOL": form.homeauto_esptool.data or "",
            "HOMEAUTO_ESP_PORT": form.homeauto_esp_port.data or "auto",
            "HOMEAUTO_ESP_FLASH_ADDRESS": _normalize_flash_address(
                form.homeauto_esp_flash_address.data
            ),
        }

        try:
            _write_env(updates)
            load_dotenv(_env_path(), override=True)
            os.environ.update(updates)
            current_app.config.update(load_config().as_dict())
            flash("Settings updated successfully.", "success")
            return redirect(url_for("settings.settings"))
        except Exception as exc:  # pragma: no cover - defensive
            flash(f"Failed to update settings: {exc}", "danger")

    return render_template("settings.html", form=form)


__all__ = ["bp"]
