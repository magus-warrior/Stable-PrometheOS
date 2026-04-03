#!/usr/bin/env python3
"""
PrometheOS – compact all‑in‑one backend (2025‑06‑21)
===================================================
Single file; supports native GPIO and MCP23017; config has `interfaces` + `devices`.
"""
from __future__ import annotations
import json, sys, time, signal, queue, threading, logging, os, subprocess, shutil, uuid, heapq, socket, http.client
import logging.handlers
import traceback
import inspect
import re
from datetime import date, datetime, timedelta, time as dt_time, timezone
from functools import wraps
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple, Optional, Set, Mapping
from collections.abc import Mapping as MappingABC
from urllib.parse import urlsplit, urlunsplit
from copy import deepcopy
import importlib.util
import random
from .short_trigger import parse_short_trigger, ALLOWED_ACTIONS as allowed_actions
from flask import (
    Flask,
    jsonify,
    abort,
    request,
    Response,
    stream_with_context,
    make_response,
    render_template,
    g,
    redirect,
    url_for,
    current_app,
    has_app_context,
    has_request_context,
)
from werkzeug.exceptions import HTTPException
from dateutil import rrule
from jsonschema import Draft202012Validator, ValidationError
import sqlalchemy
from flask_login import login_required, current_user
from flask_wtf.csrf import generate_csrf
from homeauto.extensions import bcrypt, db, login_manager, csrf
from homeauto.models import (
    Interface,
    Device,
    Category,
    Setting,
    Timer,
    Lock,
    Role,
    User,
    AccessLevel,
    DeviceAccess,
    UserDeviceAccess,
    AccessSchedule,
    accesslevel_device,
    device_category,
    IpTrigger,
    Profile,
    IpTriggerProfileAction,
)
from sqlalchemy import text as sql_text
from homeauto.esp32.flash import (
    FirmwarePreflightError,
    audit_serial_port,
    flash_and_provision,
    get_flash_diagnostics,
    recover_and_flash_factory,
    reset_serial_port,
)
from homeauto.esp32.pins import (
    ESP32_PIN_MAP,
    FORBIDDEN_PINS,
    USABLE_PINS,
    detect_board_schema,
    load_schema,
)
from homeauto.esp32.settings import load_esp_config
from homeauto.esp32 import firmware as esp32_firmware_utils
from voice_panel import ASR, parse_intent
from sqlalchemy.exc import IntegrityError
from homeauto.forms import UserForm, AccessLevelForm
from homeauto.metrics import DEVICE_STATE, DEVICE_STATE_CHANGES, ASR_REQUESTS
from homeauto.config import (
    DevelopmentConfig,
    TestingConfig,
    ProductionConfig,
    load_config,
)
from homeauto.core.mqtt_topics import build_device_acl, build_device_topics, build_topic_base
from homeauto.core.esp32_commands import (
    CommandTimeoutError,
    CommandValidationError,
    ESP32CommandDispatcher,
)
from homeauto.services.scheduler import SchedulerService
from .i2c_transport import I2CTransport, normalize_i2c_route


def _normalize_mac(mac: str | None) -> str | None:
    """Normalize MAC addresses for consistent comparison and storage.

    Returns an uppercase, colon-delimited MAC when valid, otherwise ``None``.
    """

    if not mac:
        return None
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", mac)
    if len(cleaned) != 12:
        return None
    pairs = [cleaned[i : i + 2] for i in range(0, 12, 2)]
    return ":".join(pairs).upper()


def _normalize_cooldown_group_label(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = re.sub(r"\s+", " ", value).strip()
    if not cleaned:
        return None
    words = cleaned.split(" ")
    return " ".join(w[:1].upper() + w[1:].lower() if w else w for w in words)


def _canonicalize_cooldown_group(value: Any, *, devices: Iterable[Dict[str, Any]] | None = None) -> str | None:
    normalized = _normalize_cooldown_group_label(value)
    if not normalized:
        return None
    source = devices if devices is not None else DEVICES
    normalized_key = normalized.casefold()
    for dev in source:
        existing = _normalize_cooldown_group_label(dev.get('cooldown_group'))
        if existing and existing.casefold() == normalized_key:
            return existing
    return normalized


def _list_cooldown_groups() -> List[str]:
    groups: Dict[str, str] = {}
    for dev in DEVICES:
        if dev.get('type') not in ('sensor', 'touch'):
            continue
        label = _normalize_cooldown_group_label(dev.get('cooldown_group'))
        if not label:
            continue
        key = label.casefold()
        groups.setdefault(key, label)
    return sorted(groups.values(), key=lambda name: name.casefold())


_ALLOWED_SCHEMA_SOURCES = {
    'auto-detected',
    'file upload',
    'schema library',
    'manual',
}


def _normalize_schema_source(source: Any) -> str | None:
    if not isinstance(source, str):
        return None
    cleaned = source.strip().lower()
    if cleaned in _ALLOWED_SCHEMA_SOURCES:
        return cleaned
    return None


def _mark_esp32_connection_status(
    name: str,
    *,
    status: str,
    detail: str | None = None,
    now_ts: float | None = None,
) -> None:
    """Store human-readable ESP32 Wi-Fi registration state for diagnostics."""

    iface = INTERFACES.get(name)
    if not iface or iface.get('type') != 'ESP32':
        return
    if now_ts is None:
        now_ts = time.time()
    iface['connection_status'] = status
    if detail:
        iface['connection_detail'] = detail
    else:
        iface.pop('connection_detail', None)
    iface['connection_updated_at'] = now_ts

from homeauto.services.sse import SSEService, AssignmentConflictError
from homeauto.routes.auth import bp as auth_bp, admin_required
from .state import state, State, DEFAULT_TZ_NAME, LOCAL_TZ
from .locks import load_locks, save_locks
from homeauto.migrations import (
    ensure_ip_trigger_table,
    ensure_strobe_columns,
    ensure_auto_off_columns,
    ensure_profile_tables,
    ensure_user_password_bootstrap_flag,
)

BASE_DIR = Path(__file__).resolve().parents[2]
app = Flask(
    __name__,
    static_folder=str(BASE_DIR / 'static'),
    template_folder=str(BASE_DIR / 'templates'),
)


def _noop_mqtt_publish(*, topic: str, payload: str, qos: int) -> None:
    log.debug('ESP32 command dropped; no MQTT publisher configured topic=%s qos=%s payload=%s', topic, qos, payload)


ESP32_COMMAND_DISPATCHER = ESP32CommandDispatcher(_noop_mqtt_publish)


def publish_esp32_command(*, device_id: str, cmd: str, params: Mapping[str, Any] | None = None, timeout_s: float | None = None, retries: int | None = None) -> Dict[str, Any]:
    """Publish an ESP32 command over MQTT QoS 1 and wait for correlated ack."""

    return ESP32_COMMAND_DISPATCHER.send_command(
        device_id,
        cmd=cmd,
        params=params,
        timeout_s=timeout_s,
        retries=retries,
    )


def record_esp32_command_ack(*, device_id: str, payload: str | bytes) -> bool:
    """Record an incoming command ack payload for correlation-based completion."""

    return ESP32_COMMAND_DISPATCHER.handle_ack(device_id=device_id, payload=payload)

def _ensure_required_flask_config(flask_app: Flask) -> None:
    """Backfill Flask default config keys removed by runtime/test mutations."""
    for key, default in Flask.default_config.items():
        flask_app.config.setdefault(key, default)


_original_app_context = app.app_context


def _app_context_with_required_config(*args, **kwargs):
    _ensure_required_flask_config(app)
    return _original_app_context(*args, **kwargs)


app.app_context = _app_context_with_required_config

DEFAULT_AUDIO_PORT = 5001
DEFAULT_AUDIO_URL = f"http://localhost:{DEFAULT_AUDIO_PORT}"
ASSET_VERSION = os.getenv('HOMEAUTO_ASSET_VERSION') or str(int(time.time()))
_IP_MONITOR_REFRESH_INTERVAL = 5  # seconds
IP_MONITOR_SSE_SLUG = "monitor-ip-announcements"

# Strobe configuration bounds (Hz)
STROBE_RATE_MIN = 0.5
STROBE_RATE_MAX = 20.0

# Relay auto-off minimum pulse duration (ms)
AUTO_OFF_MS_MIN = 500

# ── Globals & config paths ─────────────────────────────────────────────
EXIT_EVENT = state.exit_event
START_TIME = state.start_time
SCHED_EVENT = state.sched_event
SCHEDULE_HEAP = state.schedule_heap
SCHED_COUNTER = state.sched_counter
_LAST_SCHEDULE_HEAP_SIZE: int | None = None
_LAST_EMPTY_HEAP_LOG_AT = 0.0
EVENT_QUEUE = state.event_queue
TIMERS = state.timers
LOCK_UNTIL = state.lock_until
IP_ALLOWLIST = state.ip_allowlist
IP_BLOCKLIST = state.ip_blocklist
SSE_UI_SERVICE = SSEService()
DB_WRITE_LOCK = state.db_write_lock
CFG_LOCK = state.cfg_lock
PERIODIC_SAVE_INTERVAL = state.periodic_save_interval
_last_save_time = state.last_save_time
_last_config_save_time = state.last_config_save_time
_last_timers_save_time = state.last_timers_save_time
_last_locks_save_time = state.last_locks_save_time
LOCKS_DIRTY = state.locks_dirty
MAINTENANCE_MODE = state.maintenance_mode
MAINTENANCE_ERROR = state.maintenance_error

# Scheduler service instance – set during ``create_app``
scheduler: SchedulerService | None = state.scheduler
_CHANGE_EVENT_SEQ_LOCK = threading.Lock()
_CHANGE_EVENT_SEQ: Dict[Tuple[str, Any], int] = {}


def enrich_change_payload(
    payload: Dict[str, Any],
    *,
    quality: str = 'ok',
    advance_seq: bool = True,
) -> Dict[str, Any]:
    """Append additive transport metadata for change/snapshot payloads."""

    interface = payload.get('interface')
    pin = payload.get('pin')
    key = (str(interface), pin)
    with _CHANGE_EVENT_SEQ_LOCK:
        seq = _CHANGE_EVENT_SEQ.get(key, 0)
        if advance_seq:
            seq += 1
            _CHANGE_EVENT_SEQ[key] = seq
    payload['server_ts'] = int(time.time() * 1000)
    payload['seq'] = seq
    payload['quality'] = quality
    return payload

_MONITOR_ARRIVAL_TITLES = [
    "Docking Granted",
    "Welcome Beacon",
    "Arrival Signal",
]
_MONITOR_DEPARTURE_TITLES = [
    "Departure Drift",
    "Portal Cooling",
    "Adiós Wave",
]


@login_manager.user_loader
def load_user(user_id: str) -> User | None:
    return User.query.get(int(user_id))


def _normalize_audio_base(url: str) -> str:
    return url.rstrip('/') if url else url


def _scheme_from_forwarded_headers() -> Optional[str]:
    if not has_request_context():
        return None

    forwarded = request.headers.get("Forwarded", "")
    if forwarded:
        for entry in forwarded.split(","):
            for part in entry.split(";"):
                part = part.strip()
                if part.lower().startswith("proto="):
                    value = part.split("=", 1)[1].strip().strip('"')
                    if value:
                        return value

    proto = request.headers.get("X-Forwarded-Proto", "")
    if proto:
        return proto.split(",")[0].strip()

    return None


def _derive_audio_url_from_request() -> Optional[str]:
    if not has_request_context():
        return None

    try:
        parts = urlsplit(request.host_url)
    except Exception:  # pragma: no cover - defensive guard
        return None

    hostname = parts.hostname or 'localhost'
    # Wrap IPv6 addresses in brackets when reconstructing the URL
    if ':' in hostname and not hostname.startswith('['):
        hostname = f'[{hostname}]'
    scheme = _scheme_from_forwarded_headers() or parts.scheme or 'http'
    if scheme == 'https':
        # Prefer same-origin proxy path for HTTPS so install.sh nginx setup
        # works out-of-the-box without requiring TLS directly on :5001.
        return '/audio'
    netloc = f"{hostname}:{DEFAULT_AUDIO_PORT}"
    derived = urlunsplit((scheme, netloc, '', '', ''))
    return _normalize_audio_base(derived)


def _audio_setting_uses_local_tls_port(audio_url: str) -> bool:
    """Return ``True`` when ``audio_url`` points at this host on :5001 over HTTPS."""

    if not has_request_context():
        return False

    try:
        parsed_audio = urlsplit(audio_url)
    except Exception:  # pragma: no cover - defensive guard
        return False

    if parsed_audio.scheme != 'https' or parsed_audio.port != DEFAULT_AUDIO_PORT:
        return False

    request_host = request.host.split(':', 1)[0].strip('[]').lower()
    audio_host = (parsed_audio.hostname or '').strip('[]').lower()
    if not request_host or not audio_host:
        return False
    return request_host == audio_host


def get_audio_base_url() -> str:
    """Return the base URL for the audio service."""

    audio_setting = SETTINGS.get('audio_url') or os.getenv("AUDIO_BASE_URL", "")
    if audio_setting:
        normalized = _normalize_audio_base(str(audio_setting).strip())
        effective_scheme = _scheme_from_forwarded_headers() or request.scheme if has_request_context() else None
        if effective_scheme == 'https' and _audio_setting_uses_local_tls_port(normalized):
            normalized = '/audio'
        state.derived_audio_url = normalized or None
        return normalized or DEFAULT_AUDIO_URL

    if state.derived_audio_url:
        return state.derived_audio_url

    derived = _derive_audio_url_from_request()
    if derived:
        state.derived_audio_url = derived
        return derived

    return DEFAULT_AUDIO_URL


def enable_maintenance_mode(msg: str) -> None:
    """Activate maintenance mode with the given error message."""
    global MAINTENANCE_MODE, MAINTENANCE_ERROR
    MAINTENANCE_MODE = True
    MAINTENANCE_ERROR = msg
    log.error("Maintenance mode enabled: %s", msg)


def _summarize_interface(iface: Interface) -> str:
    """Return a short, human friendly description for ``iface``."""

    bits: List[str] = []
    if iface.type:
        bits.append(str(iface.type))
    bus = iface.bus
    address = iface.address
    serial = iface.serial_port
    if bus is not None and address:
        bits.append(f"Bus {bus} @ {address}")
    elif bus is not None:
        bits.append(f"Bus {bus}")
    elif address:
        bits.append(f"Addr {address}")
    if serial:
        bits.append(str(serial))
    return " · ".join(bits)


def get_sorted_interfaces() -> List[Dict[str, Any]]:
    """Return interface metadata sorted alphabetically by name."""

    rows = []
    for iface in Interface.query.order_by(Interface.name.asc()).all():
        meta = _summarize_interface(iface)
        rows.append(
            {
                "name": iface.name,
                "ip": iface.ip or "",
                "details": meta or None,
            }
        )
    return rows


def _ip_monitor_payload() -> Dict[str, Any]:
    """Return a JSON serializable payload for the IP monitor view."""

    try:
        from homeauto.background import get_ip_trigger_presence_snapshot  # type: ignore
    except Exception:
        presence: list[Dict[str, Any]] = []
    else:
        presence = get_ip_trigger_presence_snapshot()

    if not presence:
        with CFG_LOCK:
            triggers = [trig for trig in IP_TRIGGERS if trig.get("enabled", True)]

        presence = [
            {
                "id": trig.get("id"),
                "name": trig.get("name") or "",
                "label": trig.get("label") or "",
                "ip_address": trig.get("ip_address") or "",
                "display_name": (trig.get("label") or trig.get("name") or trig.get("ip_address") or "").strip()
                or None,
                "online": None,
                "last_seen": None,
                "last_change": None,
            }
            for trig in triggers
        ]

    return {
        "interfaces": get_sorted_interfaces(),
        "ip_triggers": presence,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def _build_monitor_slide(event: str, iface_name: str, ip_value: str) -> Dict[str, Any]:
    ip_display = ip_value or "unknown IP"
    if event == "departure":
        title = random.choice(_MONITOR_DEPARTURE_TITLES)
        body = f"{iface_name} slipped away from {ip_display}."
    else:
        title = random.choice(_MONITOR_ARRIVAL_TITLES)
        body = f"{iface_name} just docked at {ip_display}."
    return {
        "title": title,
        "body": body,
        "tone": event,
        "interface": iface_name,
        "ip": ip_value,
    }


def _handle_monitor_announcement(forced_event: Optional[str] = None) -> Response:
    """Return a playful slide for monitor-specific announcements."""

    data = request.get_json(silent=True) or {}
    event = (forced_event or data.get("event") or "arrival").strip().lower()
    if event not in {"arrival", "departure"}:
        return jsonify({"error": "event must be arrival or departure"}), 400

    iface_name = str(data.get("interface") or "").strip()
    if not iface_name:
        return jsonify({"error": "interface name is required"}), 400

    ip_value = str(data.get("ip") or "").strip()
    slide = _build_monitor_slide(event, iface_name, ip_value)
    try:
        SSE_UI_SERVICE.publish_slide(IP_MONITOR_SSE_SLUG, 0, slide)
    except Exception:  # pragma: no cover - defensive guard
        log.exception("Failed to broadcast IP monitor slide")

    return jsonify({"slide": slide})


def _ip_monitor_wants_sse() -> bool:
    fmt = (request.args.get("format") or "").lower()
    if fmt == "sse":
        return True
    stream_flag = (request.args.get("stream") or "").lower()
    if stream_flag in {"1", "true", "yes"}:
        return True
    accept = request.accept_mimetypes
    best = accept.best
    if best and best == "text/event-stream":
        return True
    return "text/event-stream" in (request.headers.get("Accept") or "")


def _ip_monitor_wants_json() -> bool:
    fmt = (request.args.get("format") or "").lower()
    if fmt == "json":
        return True
    accept = request.accept_mimetypes
    json_quality = accept.quality("application/json") or 0
    html_quality = accept.quality("text/html") or 0
    return json_quality > html_quality and json_quality > 0


def _ip_monitor_stream() -> Iterable[str]:
    """Yield Server-Sent Events payloads for the IP monitor."""

    retry_ms = max(int(_IP_MONITOR_REFRESH_INTERVAL * 1000), 1000)
    last_payload: Optional[str] = None
    yield f"retry: {retry_ms}\n\n"
    try:
        while True:
            payload = json.dumps(_ip_monitor_payload(), separators=(",", ":"))
            if payload != last_payload:
                last_payload = payload
                yield f"data: {payload}\n\n"
            else:
                yield ": keep-alive\n\n"
            if EXIT_EVENT.wait(_IP_MONITOR_REFRESH_INTERVAL):
                break
    except GeneratorExit:  # pragma: no cover - client disconnected
        return

# ── Logging ────────────────────────────────────────────────────────────
log_env = os.getenv('LOG_LEVEL') or os.getenv('LOGLEVEL')
if log_env:
    log_level = getattr(logging, log_env.upper(), logging.DEBUG)
else:
    # Default to DEBUG so scheduling messages pass through the filter
    log_level = logging.DEBUG

log_path = os.getenv('APP_LOG', '/tmp/prometheos.log')
handler = logging.handlers.RotatingFileHandler(
    log_path, maxBytes=1_000_000, backupCount=3
)
logging.basicConfig(
    level=log_level,
    format='%(asctime)s %(levelname)s %(message)s',
    handlers=[
        handler,
        logging.StreamHandler()
    ]
)
log = logging.getLogger('prometheos')


def notify_ip_triggers_updated() -> None:
    """Request the IP trigger worker to rebuild its cache.

    CRUD handlers mutate :data:`IP_TRIGGERS` while holding ``CFG_LOCK``.
    Rather than importing the background module at the top of this file—which
    would introduce an import cycle—we import lazily when a reload request is
    needed.  Any failure to import or signal the worker is logged and ignored
    because the worker will rebuild the cache the next time it wakes up.
    """

    try:
        from homeauto.background import request_ip_trigger_reload  # type: ignore
    except Exception:  # pragma: no cover - background not initialised yet
        return

    try:
        request_ip_trigger_reload()
    except Exception:  # pragma: no cover - defensive guard
        log.exception("Failed to request IP trigger worker reload")
# Dedicated logger for sensor-related activity so it can be filtered
# independently from the rest of the application logs.
sensor_log = log.getChild('sensor')

class SchedulerDebugFilter(logging.Filter):
    """Allow DEBUG messages only if they relate to scheduling.

    Set ``SENSOR_DEBUG=1`` to bypass this filter and emit all DEBUG logs.
    """

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D401
        if os.getenv("SENSOR_DEBUG"):
            return True
        if record.levelno == logging.DEBUG:
            return 'sched' in record.getMessage().lower()
        return True

# Only install the filter when full debug output isn't explicitly enabled.
if not os.getenv("SENSOR_DEBUG"):
    for h in logging.getLogger().handlers:
        h.addFilter(SchedulerDebugFilter())


def sched_log(msg: str, *args: Any) -> None:
    """Log schedule-related messages with process and call-site context."""
    frame = inspect.currentframe()
    caller = frame.f_back if frame else None
    module_name = '__unknown__'
    func_name = '__unknown__'
    line_no = 0
    if caller is not None:
        module_name = caller.f_globals.get('__name__', '__unknown__').split('.')[-1]
        func_name = caller.f_code.co_name
        line_no = caller.f_lineno
    prefix = f'sched pid={os.getpid()} src={module_name}.{func_name}:{line_no}'
    log.info(prefix + ' ' + msg, *args)
    try:
        print(f'[{prefix}]', msg % args, flush=True)
    except BrokenPipeError:
        return
    except Exception:
        # Fallback if formatting fails
        try:
            print(f'[{prefix}]', msg, *args, flush=True)
        except BrokenPipeError:
            return


def log_form_errors(form) -> None:
    """Log detailed information about form validation failures."""
    for field_name, errors in getattr(form, 'errors', {}).items():
        field = getattr(form, field_name, None)
        log.debug(
            "Form field %s invalid: data=%r choices=%s errors=%s",
            field_name,
            getattr(field, "data", None),
            getattr(field, "choices", None),
            errors,
        )
        try:
            print(
                "Form field %s invalid: data=%r choices=%s errors=%s"
                % (
                    field_name,
                    getattr(field, "data", None),
                    getattr(field, "choices", None),
                    errors,
                ),
                flush=True,
            )
        except BrokenPipeError:
            return


# ── JSON‑Schema ────────────────────────────────────────────────────────
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$defs": {
        "esp32_interfaces": {"enum": []}
    },
    "type": "object",
    "required": ["interfaces", "devices"],
    "properties": {
        "interfaces": {
            "type": "object",
            "patternProperties": {
                "^[a-zA-Z0-9_]+$": {
                    "type": "object",
                    "required": ["type"],
                    "properties": {
                        "type": {"enum": ["GPIO", "MCP23017", "ESP32", "PCA9685", "TCA9548A"]},
                        "bus": {"type": ["integer", "null"]},
                        "address": {"type": ["string", "integer", "null"]},
                        "mux_interface": {"type": ["string", "null"]},
                        "mux_channel": {"type": ["integer", "null"], "minimum": 0, "maximum": 7},
                        "serial_port": {"type": ["string", "null"], "description": "e.g. /dev/ttyUSB0"},
                        "ip": {"type": ["string", "null"], "description": "filled after Wi-Fi provisioning"},
                        "token": {"type": ["string", "null"], "description": "shared-secret for auth"}
                    },
                    "allOf": []
                }
            }
        },
        "categories": {
            "type": "array",
            "items": {"type": "string"}
        },
        "sequence_categories": {
            "type": "array",
            "items": {"type": "string"}
        },
        "sequences": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "category", "moves"],
                "properties": {
                    "name": {"type": "string"},
                    "category": {"type": "string"},
                    "moves": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "interface": {"type": "string"},
                                "pin": {"type": "integer"},
                                "value": {"type": "integer"},
                                "sleep": {"type": "number"}
                            }
                        }
                    }
                }
            }
        },
        "settings": {
            "type": "object",
            "properties": {
                "touch_debounce": {"type": "number"},
                "sensor_debounce": {"type": "number"},
                "touch_sensitivity": {"type": "number"},
                "touch_alpha": {"type": "number"},
                "sensor_alpha": {"type": "number"},
                "sensor_threshold": {"type": "number"},
                "show_intro": {"type": "boolean"},
                "force_pins": {"type": "boolean"},
                "ignore_locks": {"type": "boolean"}
            }
        },
        "ip_access": {
            "type": "object",
            "properties": {
                "allow": {"type": "array", "items": {"type": "string"}},
                "block": {"type": "array", "items": {"type": "string"}}
            }
        },
        "ip_triggers": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "ip_address", "device_id"],
                "properties": {
                    "id": {"type": ["integer", "null"]},
                    "name": {"type": "string"},
                    "label": {"type": ["string", "null"]},
                    "ip_address": {"type": "string"},
                    "device_id": {"type": "integer"},
                    "online_action": {"type": "object"},
                    "offline_action": {"type": "object"},
                    "created_at": {"type": ["string", "null"]},
                    "updated_at": {"type": ["string", "null"]},
                }
            }
        },
        "devices": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["interface", "pin", "type", "name"],
                "properties": {
                    "interface": {"type": "string"},
                    "pin": {"type": "integer"},
                    "type": {"enum": ["relay", "touch", "sensor", "dht22", "rfid"]},
                    "name": {"type": "string"},
                    "group": {"type": "string"},
                    "cooldown_group": {"type": "string"},
                    "categories": {
                        "type": "array",
                        "items": {"type": "string"}
                    },
                    "value": {"type": "integer"},
                    "timer": {"type": "integer"},
                    "timer_on": {"type": "number"},
                    "timer_off": {"type": "number"},
                    "active_low": {"type": "boolean"},
                    "pull": {"enum": ["up", "down", "tri"]},
                    "strobe_enabled": {"type": "boolean"},
                    "strobe_rate": {
                        "type": "number",
                        "minimum": STROBE_RATE_MIN,
                        "maximum": STROBE_RATE_MAX,
                    },
                    "auto_off_enabled": {"type": "boolean"},
                    "auto_off_ms": {"type": "integer", "minimum": AUTO_OFF_MS_MIN},
                    "schedule": {"type": "array"},
                    "use_ema": {"type": "boolean"},
                    "force_rearm": {"type": "boolean"},
                    "pwm_duty": {"type": "number"},
                    "angle": {"type": "number"},
                    "pins": {
                        "type": "array",
                        "items": {
                            "anyOf": [
                                {"type": "integer"},
                                {
                                    "type": "object",
                                    "required": ["pin"],
                                    "properties": {
                                        "pin": {"type": "integer"},
                                        "label": {"type": "string"}
                                    }
                                }
                            ]
                        },
                        "minItems": 2
                    }
                  },
                  "allOf": [
                      {
                          "if": {"properties": {"type": {"const": "rfid"}}},
                          "then": {
                              "properties": {
                                  "interface": {"$ref": "#/$defs/esp32_interfaces"}
                              }
                          }
                      }
                  ]
              }
          }
      }
}


class ConfigValidator(Draft202012Validator):
    def validate(self, instance, _schema=None):
        self.schema["$defs"]["esp32_interfaces"]["enum"] = [
            name
            for name, iface in instance.get("interfaces", {}).items()
            if iface.get("type") == "ESP32"
        ]
        super().validate(instance, _schema)


_val = ConfigValidator(deepcopy(SCHEMA))

# ── Minimal GPIO / MCP helpers (stubbed) ───────────────────────────────
try:
    import smbus2
except ImportError:
    smbus2 = None

I2C_TRANSPORT = I2CTransport(tolerant=True)

GPIO_BASE = Path('/sys/class/gpio')
MOCK_GPIO = os.getenv('MOCK_GPIO') == '1'

def _export_gpio(pin: int, direction: str, pull: str | None = None) -> None:
    """Configure a GPIO pin using the ``gpio`` command."""
    if MOCK_GPIO:
        return
    try:
        subprocess.run(
            ['gpio', 'mode', str(pin), direction],
            check=True,
            capture_output=True,
            text=True,
        )
        if pull:
            subprocess.run(
                ['gpio', 'mode', str(pin), pull],
                check=True,
                capture_output=True,
                text=True,
            )
        log.debug('Set GPIO %s mode %s%s', pin, direction, f' {pull}' if pull else '')
    except Exception as e:
        log.warning('GPIO mode fail: %s', e)

def _gpio_get(iface_name: str, pin: int) -> int:
    """Return the value of a GPIO pin using the ``gpio`` command."""
    if MOCK_GPIO:
        log.debug('MOCK GPIO read %s:%s -> %s', iface_name, pin, PIN_STATE.get((iface_name, pin), 0))
        return PIN_STATE.get((iface_name, pin), 0)
    try:
        value_str = subprocess.check_output(
            ['gpio', 'read', str(pin)], text=True
        ).strip()
        val = int(value_str)
        log.debug('GPIO read pin %s -> %s', pin, val)
        return val
    except Exception as e:
        log.warning('GPIO read fail: %s', e)
        return 0

def _gpio_set(iface_name: str, pin: int, val: int) -> None:
    """Set a GPIO pin using the ``gpio`` command."""
    if MOCK_GPIO:
        log.debug('MOCK GPIO write %s:%s -> %s', iface_name, pin, val)
        PIN_STATE[(iface_name, pin)] = val
        return
    try:
        _export_gpio(pin, 'out')
        subprocess.run(
            ['gpio', 'write', str(pin), str(val)],
            check=True,
            capture_output=True,
            text=True,
        )
        log.debug('GPIO write pin %s -> %s', pin, val)
    except Exception as e:
        log.warning('GPIO write fail: %s', e)

class MCP:
    """Minimal MCP23017 helper that tolerates missing hardware."""

    def __init__(self, route: Mapping[str, Any] | int, address: int):
        if isinstance(route, int):
            route = {'bus': route}
        self.route = I2C_TRANSPORT.normalize_route(route)
        log.debug('Init MCP route=%s addr=0x%x', self.route, address)
        self.bus_num = int(self.route['bus'])
        self.addr = address
        self.bus = I2C_TRANSPORT._open_bus(self.bus_num)

    def setup(self, pin: int, direction: int, pull: str | None = None) -> None:
        """Configure pin direction and optional pull‑up resistor."""

        bus = I2C_TRANSPORT._open_bus(self.bus_num)
        self.bus = bus
        if bus is None or not I2C_TRANSPORT._select_mux(bus, self.route):
            return
        reg = 0x00 if pin < 8 else 0x01
        bit = pin % 8
        cur = bus.read_byte_data(self.addr, reg)
        if direction:
            cur |= 1 << bit
        else:
            cur &= ~(1 << bit)
        bus.write_byte_data(self.addr, reg, cur)
        if pull is not None:
            preg = 0x0C if pin < 8 else 0x0D
            pcur = bus.read_byte_data(self.addr, preg)
            if pull == 'up':
                pcur |= 1 << bit
            else:
                pcur &= ~(1 << bit)
            bus.write_byte_data(self.addr, preg, pcur)

    def read(self, pin: int) -> int:
        bank = 0x12 if pin < 8 else 0x13
        bit = pin % 8

        for attempt in (1, 2):
            bus = I2C_TRANSPORT._open_bus(self.bus_num)
            self.bus = bus
            if bus is None or not I2C_TRANSPORT._select_mux(bus, self.route):
                return 0
            try:
                return (bus.read_byte_data(self.addr, bank) >> bit) & 1
            except OSError:
                try:
                    bus.close()
                except Exception:
                    pass
                I2C_TRANSPORT._buses.pop(self.bus_num, None)
                if attempt == 2:
                    raise IOError(f"MCP read failed on bus {self.bus_num} addr 0x{self.addr:x}")
            except Exception:
                return 0
        return 0

    def write(self, pin: int, val: int) -> None:
        bank = 0x14 if pin < 8 else 0x15
        bit = pin % 8

        for attempt in (1, 2):
            bus = I2C_TRANSPORT._open_bus(self.bus_num)
            self.bus = bus
            if bus is None or not I2C_TRANSPORT._select_mux(bus, self.route):
                return
            try:
                cur = bus.read_byte_data(self.addr, bank)
                cur = (cur & ~(1 << bit)) | (val << bit)
                bus.write_byte_data(self.addr, bank, cur)
                return
            except OSError:
                try:
                    bus.close()
                except Exception:
                    pass
                I2C_TRANSPORT._buses.pop(self.bus_num, None)
                if attempt == 2:
                    raise IOError(f"MCP write failed on bus {self.bus_num} addr 0x{self.addr:x}")
            except Exception:
                return


class PCA9685:
    """Minimal PCA9685 helper using shared I2C transport."""

    def __init__(self, route: Mapping[str, Any] | int, address: int):
        if isinstance(route, int):
            route = {'bus': route}
        self.route = I2C_TRANSPORT.normalize_route(route)
        self.addr = address
        I2C_TRANSPORT.with_device(self.route, lambda bus: bus.write_byte_data(address, 0x00, 0x00))

    def setup(self, channel: int) -> None:
        _ = channel

    def write_duty(self, channel: int, duty: float) -> None:
        if duty < 0:
            duty = 0
        if duty > 100:
            duty = 100
        off_val = int(duty / 100 * 4095)
        base = 0x06 + 4 * channel
        I2C_TRANSPORT.with_device(
            self.route,
            lambda bus: bus.write_i2c_block_data(self.addr, base, [0, 0, off_val & 0xFF, off_val >> 8]),
        )

    def write_angle(self, channel: int, angle: float) -> None:
        duty = 2.5 + max(0, min(180, angle)) / 180 * 10
        self.write_duty(channel, duty)

def detect_board() -> str:
    """Return simplified board name based on /proc/device-tree/model."""
    try:
        model = Path('/proc/device-tree/model').read_text().lower()
        if 'raspberry' in model:
            return 'raspberrypi'
        if 'banana' in model:
            return 'bananapi'
        if 'orange' in model:
            return 'orangepi'
    except Exception:
        pass
    return 'unknown'

def ensure_gpio(password: str | None = 'orangepi') -> tuple[bool, bool]:
    """Ensure the gpio command is available, attempting install if absent.

    Returns ``(ok, password_failed)``. ``password_failed`` indicates sudo
    authentication failed during installation.
    """
    if shutil.which('gpio'):
        return True, False
    log.warning('gpio command not found; attempting wiringOP install')
    try:
        subprocess.run(
            ['git', 'clone', 'https://github.com/orangepi-xunlong/wiringOP.git'],
            cwd='/tmp', check=True
        )
        cmd = ['bash', 'build']
        need_sudo = os.geteuid() != 0
        if need_sudo:
            cmd.insert(0, '-S')
            cmd.insert(0, 'sudo')
        result = subprocess.run(
            cmd,
            cwd='/tmp/wiringOP',
            check=False,
            text=True,
            input=(password or '') + '\n' if need_sudo else None,
            capture_output=True,
        )
        if result.returncode != 0:
            log.error('wiringOP build failed: %s', result.stderr)
            if 'try again' in (result.stderr or '').lower():
                return False, True
            return False, False
    except Exception as e:
        log.error('Failed to install wiringOP: %s', e)
        return False, False
    return shutil.which('gpio') is not None, False

def parse_gpio_readall(text: str) -> Dict[int, Dict[str, Optional[str]]]:
    """Parse ``gpio readall`` output into ``wPi`` → metadata mappings."""

    pins: Dict[int, Dict[str, Optional[str]]] = {}
    for line in text.splitlines():
        stripped = line.lstrip()
        if not stripped.startswith('|'):
            continue
        segments = stripped.strip().strip('|').split('||')
        for idx, segment in enumerate(segments):
            cells = [c.strip() for c in segment.split('|') if c.strip() != '']
            if not cells:
                continue
            if idx == 0:
                wpi_idx, name_idx, mode_idx = 1, 2, 3
            else:
                wpi_idx, name_idx, mode_idx = -2, -3, -4
            try:
                wpi_val = cells[wpi_idx]
                mode_val = cells[mode_idx]
                name_val = cells[name_idx]
            except IndexError:
                continue
            if not wpi_val.isdigit():
                continue
            entry: Dict[str, Optional[str]] = {'mode': mode_val or None}
            name_val = name_val or ''
            if name_val:
                entry['name'] = name_val
            pins[int(wpi_val)] = entry
    return pins


def _normalize_pin_info_map(
    raw: Mapping[int, Any] | None,
) -> Dict[int, Dict[str, Optional[str]]]:
    """Return a normalized mapping of pin metadata."""

    normalized: Dict[int, Dict[str, Optional[str]]] = {}
    if not raw:
        return normalized
    for key, value in raw.items():
        try:
            pin = int(key)
        except (TypeError, ValueError):  # pragma: no cover - defensive guard
            continue
        entry: Dict[str, Optional[str]]
        if isinstance(value, MappingABC):
            mode = value.get('mode')
            if mode in ('', None):
                mode = value.get('MODE')
            name = value.get('name')
            if name in ('', None):
                for candidate in ('NAME', 'label', 'Label'):
                    cand_val = value.get(candidate)
                    if cand_val not in ('', None):
                        name = cand_val
                        break
            alt = value.get('alt')
            if alt in ('', None):
                for candidate in ('ALT', 'alt_name', 'alternate'):
                    cand_val = value.get(candidate)
                    if cand_val not in ('', None):
                        alt = cand_val
                        break
            aliases = value.get('aliases') or value.get('alias') or value.get('names')
            description = value.get('description')
            if description in ('', None):
                for candidate in ('desc', 'Desc', 'DESC', 'note', 'Note', 'notes', 'Notes', 'info', 'Info'):
                    cand_val = value.get(candidate)
                    if cand_val not in ('', None):
                        description = cand_val
                        break
            alias_list: List[str] = []
            if isinstance(aliases, str):
                alias_list = [aliases]
            elif isinstance(aliases, (list, tuple, set)):
                alias_list = [str(a) for a in aliases if a not in ('', None)]
            elif aliases not in (None, ''):
                alias_list = [str(aliases)]
            entry = {
                'mode': str(mode).strip() if mode not in (None, '') else None,
            }
            if name not in (None, ''):
                entry['name'] = str(name).strip()
            if alt not in (None, ''):
                entry['alt'] = str(alt).strip()
            cleaned_aliases = [
                str(alias).strip()
                for alias in alias_list
                if str(alias).strip()
            ]
            if cleaned_aliases:
                entry['aliases'] = cleaned_aliases
            if description not in (None, ''):
                entry['description'] = str(description).strip()
        else:
            entry = {'mode': str(value).strip() if value not in (None, '') else None}
        if 'mode' not in entry:
            entry['mode'] = None
        normalized[pin] = entry
    return normalized


def _normalize_auto_caps_map(raw: Mapping[int, Any] | None) -> Dict[int, Set[str]]:
    """Normalize stored auto-detected capability mappings."""

    normalized: Dict[int, Set[str]] = {}
    if not raw:
        return normalized
    for key, value in raw.items():
        try:
            pin = int(key)
        except (TypeError, ValueError):  # pragma: no cover - defensive guard
            continue
        caps: Set[str] = set()
        if isinstance(value, str):
            cap = value.strip()
            if cap:
                caps.add(cap)
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                cap = str(item).strip()
                if cap:
                    caps.add(cap)
        elif isinstance(value, MappingABC):
            for cap, enabled in value.items():
                if not enabled:
                    continue
                cap_str = str(cap).strip()
                if cap_str:
                    caps.add(cap_str)
        if caps:
            normalized[pin] = caps
    return normalized


def detect_pin_capabilities(
    pin_info: Mapping[int, Any],
) -> Dict[int, List[str]]:
    """Infer capability tags from parsed ``gpio readall`` metadata."""

    normalized = _normalize_pin_info_map(pin_info)
    detected: Dict[int, List[str]] = {}

    def _tokenize(value: str) -> List[str]:
        tokens = re.split(r'[^A-Z0-9]+', value.upper())
        return [tok for tok in tokens if tok]

    for pin, meta in normalized.items():
        tokens: List[str] = []
        for key in ('name', 'alt'):
            val = meta.get(key)
            if val:
                tokens.extend(_tokenize(str(val)))
        aliases = meta.get('aliases')
        if isinstance(aliases, str):
            tokens.extend(_tokenize(aliases))
        elif isinstance(aliases, (list, tuple, set)):
            for alias in aliases:
                if alias:
                    tokens.extend(_tokenize(str(alias)))

        if not tokens:
            continue

        caps: Set[str] = set()
        for token in tokens:
            if token.startswith('SDA'):
                caps.add('I2C_SDA')
            elif token.startswith('SCL'):
                caps.add('I2C_SCL')
            elif token.startswith('MOSI'):
                caps.add('SPI_MOSI')
            elif token.startswith('MISO'):
                caps.add('SPI_MISO')
            elif token.startswith('SCLK') or token.startswith('SCK'):
                caps.add('SPI_SCK')
            elif token.startswith('CE') and token[2:]:
                suffix = token[2:]
                if suffix.isdigit():
                    caps.add(f'SPI_CE{suffix}')
                else:
                    caps.add('SPI_CE')
            elif token == 'CE':
                caps.add('SPI_CE')
            elif token.startswith('SS') and token[2:]:
                suffix = token[2:]
                if suffix.isdigit():
                    caps.add(f'SPI_SS{suffix}')
                else:
                    caps.add('SPI_SS')
            elif token == 'SS':
                caps.add('SPI_SS')
            elif token.startswith('TXD') or token == 'TX':
                caps.add('UART_TX')
            elif token.startswith('RXD') or token == 'RX':
                caps.add('UART_RX')
            elif token.startswith('RTS'):
                caps.add('UART_RTS')
            elif token.startswith('CTS'):
                caps.add('UART_CTS')

        if caps:
            detected[pin] = sorted(caps)

    return detected


def _has_cap_family(caps: Iterable[str], family: str) -> bool:
    """Return ``True`` if any capability in ``caps`` belongs to ``family``."""

    prefix = family.upper()
    return any(cap.upper().startswith(prefix) for cap in caps)


def _caps_include_role(caps: Iterable[str], target: str) -> bool:
    """Return ``True`` when ``caps`` contains ``target`` or an equivalent role."""

    target = target.upper()
    upper_caps = [cap.upper() for cap in caps]
    if target in upper_caps:
        return True
    if target.startswith('I2C_'):
        suffix = target.split('_', 1)[1]
        return any(cap.startswith('I2C') and cap.endswith(suffix) for cap in upper_caps)
    if target.startswith('SPI_'):
        suffix = target.split('_', 1)[1]
        return any(cap.startswith('SPI') and cap.endswith(suffix) for cap in upper_caps)
    return False


def _expanded_pin_caps(base_caps: Iterable[str]) -> set[str]:
    """Return ``base_caps`` plus inferred device roles for presentation."""

    caps = set(base_caps)
    if 'IN' in base_caps:
        caps.update({'SENSOR', 'TOUCH'})
    if 'OUT' in base_caps:
        caps.add('RELAY')
    if 'ADC' in base_caps:
        caps.add('ANALOG')
    if _has_cap_family(base_caps, 'I2C'):
        caps.add('I2C')
    if _has_cap_family(base_caps, 'SPI'):
        caps.add('SPI')
    return caps

# ── Load configuration ─────────────────────────────────────────────────
INTERFACES: Dict[str, Any] = {}
DEVICES: List[Dict[str, Any]] = []
IP_TRIGGERS: List[Dict[str, Any]] = []
CATEGORIES: List[str] = []
DEFAULT_CATEGORY = 'Unused'
I2C_SCREENS_CATEGORY = 'i2c Screens'
PROTECTED_CATEGORIES = (DEFAULT_CATEGORY, I2C_SCREENS_CATEGORY)
# General sequences and their categories
SEQUENCE_CATEGORIES: List[str] = []
SEQUENCES: List[Dict[str, Any]] = []
SEQUENCE_GROUPS: List[Dict[str, Any]] = []
# Global settings for sensor behavior
SETTING_INFO: Dict[str, Dict[str, Any]] = {
    'touch_debounce': {
        'default': 0.5,
        'description': 'Seconds to ignore repeated touch activation (values >1s reduce responsiveness)',
    },
    'sensor_debounce': {
        'default': 1.0,
        'description': 'Seconds to ignore repeated sensor activation',
    },
    'touch_sensitivity': {
        'default': 0.2,
        'description': 'Baseline sensitivity for touch sensors',
    },
    'touch_alpha': {
        'default': 0.3,
        'description': 'EMA alpha for touch sensors',
    },
    'touch_on_threshold': {
        'default': 0.6,
        'description': 'Normalized value to detect touch activation',
    },
    'touch_off_threshold': {
        'default': 0.4,
        'description': 'Normalized value to detect touch release',
    },
    'sensor_alpha': {
        'default': 0.3,
        'description': 'EMA alpha for generic sensors',
    },
    'sensor_threshold': {
        'default': 0.1,
        'description': 'Minimum normalized value for sensors to register as active',
    },
    'show_intro': {
        'default': True,
        'description': 'Display intro overlay on load',
    },
    'force_pins': {
        'default': False,
        'description': 'Synchronize GPIO pins on start',
    },
    'ignore_locks': {
        'default': False,
        'description': 'Ignore device locks when toggling',
    },
    'asr_engine': {
        'default': 'vosk',
        'description': 'Automatic speech recognition engine',
    },
    'poll_interval': {
        'default': 0.1,
        'description': 'Background sensor polling interval',
    },
    'timezone': {
        'default': DEFAULT_TZ_NAME,
        'description': 'Application timezone',
    },
    'machine': {
        'default': detect_board(),
        'description': 'Detected hardware type',
    },
    'screen_i2c_bus': {
        'default': 1,
        'description': 'I2C bus number for the OLED display',
    },
    'screen_i2c_address': {
        'default': '0x3C',
        'description': 'I2C address for the OLED display',
    },
    'screen_message_slug': {
        'default': 'screen-display',
        'description': 'Slug for the generated OLED reel',
    },
    'screen_message_text': {
        'default': '',
        'description': 'Most recent OLED message text',
    },
    'screen_interface': {
        'default': '',
        'description': 'Interface assigned to the OLED display',
    },
    'screen_sda_pin': {
        'default': '',
        'description': 'SDA pin used by the OLED display',
    },
    'screen_scl_pin': {
        'default': '',
        'description': 'SCL pin used by the OLED display',
    },
    'i2c_screens': {
        'default': [],
        'description': 'I2C/OLED screen profiles with interface, pin, and rendering preferences',
    },
    'gpio_pin_modes': {
        'default': {},
        'description': 'Metadata captured from ``gpio readall`` keyed by wPi pin',
    },
    'gpio_pin_auto_caps': {
        'default': {},
        'description': 'Auto-detected GPIO capability tags derived from ``gpio readall``',
    },
    'esp32_schema_library': {
        'default': {},
        'description': 'Stored ESP32 schemas keyed by label with metadata',
    },
    'esp32_schema_assignments': {
        'default': {},
        'description': 'ESP32 schema selections keyed by interface name',
    },
    'esp32_mqtt_bootstrap': {
        'default': {},
        'description': 'Optional MQTT bootstrap payload template returned by ESP32 registration',
    },
}

SETTINGS: Dict[str, Any] = {k: v['default'] for k, v in SETTING_INFO.items()}
# Settings that should be persisted as JSON mappings with integer keys
JSON_MAPPING_SETTINGS: Set[str] = {
    'gpio_pin_modes',
    'gpio_pin_auto_caps',
}

# Settings that should be stored as JSON objects with string keys
JSON_OBJECT_SETTINGS: Set[str] = {
    'esp32_schema_library',
    'esp32_schema_assignments',
    'esp32_mqtt_bootstrap',
    'ip_trigger_master_schedule',
}

# Settings that should be stored as JSON arrays
JSON_LIST_SETTINGS: Set[str] = {
    'i2c_screens',
}

# Track active strobes keyed by (interface, pin)
STROBE_STATE: Dict[Tuple[str, int], Dict[str, Any]] = {}
STROBE_LOCK = threading.RLock()


def _normalize_i2c_screen_profile(raw: Any, *, fallback_id: str | None = None) -> Dict[str, Any] | None:
    """Validate and normalize an I2C screen profile payload."""

    if not isinstance(raw, MappingABC):
        return None

    profile_id = str(raw.get('id') or fallback_id or uuid.uuid4().hex).strip()
    if not profile_id:
        profile_id = uuid.uuid4().hex
    name = str(raw.get('name') or f"Screen {profile_id[:8]}").strip()
    interface = str(raw.get('interface') or '').strip()
    if not interface:
        return None

    def _coerce_int(value: Any) -> int | None:
        try:
            if value in ('', None):
                return None
            return int(value)
        except (TypeError, ValueError):
            return None

    bus = _coerce_int(raw.get('bus'))
    if bus is None:
        bus = 1

    address = str(raw.get('address') or '0x3C').strip() or '0x3C'
    slug = str(raw.get('slug') or 'screen-display').strip() or 'screen-display'
    render_mode = str(raw.get('render_mode') or 'text').strip() or 'text'
    message_text = str(raw.get('message_text') or '').strip()

    mode = str(raw.get('mode') or 'static').strip().lower() or 'static'
    if mode not in ('static', 'scroll'):
        mode = 'static'

    def _coerce_float(value: Any, default: float, *, minimum: float = 0.0) -> float:
        try:
            parsed = float(value)
            if parsed < minimum:
                return default
            return parsed
        except (TypeError, ValueError):
            return default

    speed = _coerce_float(raw.get('speed'), 0.08, minimum=0.01)
    pause = _coerce_float(raw.get('pause'), 0.75, minimum=0.0)

    loop_raw = raw.get('loop', raw.get('repeat', 1))
    loop = 1
    if isinstance(loop_raw, bool):
        loop = -1 if loop_raw else 1
    elif isinstance(loop_raw, str):
        lowered = loop_raw.strip().lower()
        if lowered in ('infinite', 'forever', 'true'):
            loop = -1
        else:
            maybe_int = _coerce_int(lowered)
            if maybe_int is not None and maybe_int > 0:
                loop = maybe_int
    else:
        maybe_int = _coerce_int(loop_raw)
        if maybe_int is not None and maybe_int > 0:
            loop = maybe_int

    profile: Dict[str, Any] = {
        'id': profile_id,
        'name': name,
        'interface': interface,
        'bus': bus,
        'address': address,
        'slug': slug,
        'render_mode': render_mode,
        'message_text': message_text,
        'mode': mode,
        'speed': speed,
        'pause': pause,
        'loop': loop,
    }
    sda = _coerce_int(raw.get('sda'))
    scl = _coerce_int(raw.get('scl'))
    if sda is not None:
        profile['sda'] = sda
    if scl is not None:
        profile['scl'] = scl
    return profile


def _normalize_i2c_screens(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = []
    if not isinstance(raw, list):
        return []
    seen: Set[str] = set()
    out: List[Dict[str, Any]] = []
    for item in raw:
        normalized = _normalize_i2c_screen_profile(item)
        if not normalized:
            continue
        if normalized['id'] in seen:
            normalized['id'] = uuid.uuid4().hex
        seen.add(normalized['id'])
        out.append(normalized)
    return out


def _legacy_screen_to_profile() -> Dict[str, Any] | None:
    interface = str(SETTINGS.get('screen_interface') or '').strip()
    if not interface:
        return None
    profile = _normalize_i2c_screen_profile(
        {
            'id': 'default-screen',
            'name': 'Default Screen',
            'interface': interface,
            'bus': SETTINGS.get('screen_i2c_bus', 1),
            'address': SETTINGS.get('screen_i2c_address', '0x3C'),
            'sda': SETTINGS.get('screen_sda_pin'),
            'scl': SETTINGS.get('screen_scl_pin'),
            'slug': SETTINGS.get('screen_message_slug', 'screen-display'),
            'message_text': SETTINGS.get('screen_message_text', ''),
            'render_mode': 'text',
            'mode': 'static',
            'speed': 0.08,
            'pause': 0.75,
            'loop': 1,
        },
        fallback_id='default-screen',
    )
    return profile


def _ensure_protected_categories() -> None:
    """Ensure built-in categories always exist in-memory."""

    for name in PROTECTED_CATEGORIES:
        if name not in CATEGORIES:
            CATEGORIES.append(name)
    ordered = [name for name in PROTECTED_CATEGORIES if name in CATEGORIES]
    remaining = [name for name in CATEGORIES if name not in PROTECTED_CATEGORIES]
    CATEGORIES[:] = ordered + remaining


def _assign_i2c_screen_category(profile: Mapping[str, Any]) -> None:
    """Assign matching I2C screen devices to the dedicated screen category."""

    interface_name = str(profile.get('interface') or '').strip()
    if not interface_name:
        return
    sda = profile.get('sda')
    scl = profile.get('scl')
    for dev in DEVICES:
        if dev.get('type') != 'i2c' or dev.get('interface') != interface_name:
            continue
        if sda is not None and dev.get('pin') != sda:
            continue
        if scl is not None:
            pins = dev.get('pins') if isinstance(dev.get('pins'), list) else []
            dev_scl = next((p.get('pin') for p in pins if isinstance(p, dict) and p.get('label') == 'scl'), None)
            if dev_scl != scl:
                continue
        categories = dev.get('categories')
        if not isinstance(categories, list):
            categories = []
            dev['categories'] = categories
        if I2C_SCREENS_CATEGORY not in categories:
            categories.append(I2C_SCREENS_CATEGORY)
            dev['categories'] = sorted(set(categories))


def _parse_int_keyed_mapping(raw: Any, setting_name: str) -> Dict[int, Any]:
    """Return a mapping with integer keys from a JSON string or mapping."""

    if raw in (None, ''):
        return {}
    if isinstance(raw, dict):
        items = raw.items()
    else:
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            log.warning('Invalid %s %r; using empty mapping', setting_name, raw)
            return {}
        if not isinstance(parsed, dict):
            log.warning('Invalid %s type %s; using empty mapping', setting_name, type(parsed).__name__)
            return {}
        items = parsed.items()
    result: Dict[int, Any] = {}
    for key, value in items:
        try:
            int_key = int(key)
        except (TypeError, ValueError):
            log.warning('Invalid %s key %r; skipping', setting_name, key)
            continue
        result[int_key] = value
    return result
# Cache for effective IGNORE_LOCKS value
_IGNORE_LOCKS_PREV: bool | None = None

def get_ignore_locks() -> bool:
    """Return whether locks should be ignored.

    Reads from both ``app.config`` and ``SETTINGS`` so changes propagate
    across threads.  Emits a debug log whenever the effective value changes.
    """
    global _IGNORE_LOCKS_PREV
    val = bool(app.config.get('IGNORE_LOCKS', False) or SETTINGS.get('ignore_locks', False))
    if _IGNORE_LOCKS_PREV is not None and _IGNORE_LOCKS_PREV != val:
        log.debug('IGNORE_LOCKS updated to %s', val)
    _IGNORE_LOCKS_PREV = val
    return val

# Track the last known output state for each pin. This is updated whenever a pin
# is read or written and allows sensor triggers to reliably toggle relays even
# if hardware reads lag behind.
PIN_STATE: Dict[Tuple[str, int], int] = {}
# Store latest DHT22 readings
DHT22_STATE: Dict[Tuple[str, int], Dict[str, float | None]] = {}
# Interval for SSE heartbeat comments (seconds)
SSE_HEARTBEAT_SECONDS = 15

log.debug("Devices before load: %s", len(DEVICES))

def _sanitize_types(obj: Any) -> None:
    """Recursively convert numeric and boolean strings."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("address", "mux_interface"):
                # keep interface names/addresses as strings to satisfy schema
                continue
            if isinstance(v, str):
                lv = v.lower()
                if lv in ("true", "false"):
                    obj[k] = lv == "true"
                    continue
                if v.isdigit() or (v.startswith("-") and v[1:].isdigit()):
                    try:
                        obj[k] = int(v)
                    except Exception:
                        pass
                    continue
                try:
                    obj[k] = float(v)
                except (TypeError, ValueError):
                    pass
            else:
                _sanitize_types(v)
    elif isinstance(obj, list):
        for item in obj:
            _sanitize_types(item)

def _coerce_short_trigger_list(d: Dict[str, Any], field: str) -> None:
    """Normalise short trigger style fields for ``d`` in-place."""

    if field not in d:
        return

    iface_default = d.get('interface')
    raw = d.get(field)
    if isinstance(raw, list):
        seen: Dict[Tuple[str, int], Tuple[str, Optional[float], bool, Optional[str], bool]] = {}
        seq_seen: Set[str] = set()
        for v in raw:
            if isinstance(v, str) and v.strip().lower().startswith(('seq:', 'sequence:')):
                name = v.split(':', 1)[1].strip()
                if name:
                    seq_seen.add(name)
                continue
            iface = str(iface_default).strip().lower() if iface_default is not None else None
            pin = None
            action = 'toggle'
            timer: Optional[float] = None
            force = False
            audio_clip: Optional[str] = None
            interrupt = False
            if isinstance(v, str):
                parts = [p.strip() for p in v.split(':')]
                extras: List[str] = []
                if len(parts) >= 5:
                    iface, pin_str, action, timer_str = parts[:4]
                    if timer_str:
                        try:
                            timer = float(timer_str)
                        except (TypeError, ValueError):
                            continue
                    force_str = parts[4]
                    force = force_str.lower() in ("1", "true", "yes", "on")
                    extras = parts[5:]
                elif len(parts) == 4:
                    iface, pin_str, action, timer_str = parts
                    if timer_str:
                        try:
                            timer = float(timer_str)
                        except (TypeError, ValueError):
                            continue
                elif len(parts) == 3:
                    iface, pin_str, action = parts
                elif len(parts) == 2:
                    if parts[1].lower() in ("on", "off", "toggle"):
                        pin_str, action = parts
                    else:
                        iface, pin_str = parts
                elif len(parts) == 1:
                    pin_str = parts[0]
                else:
                    continue
                truthy = {"1", "true", "yes", "on"}
                falsy = {"0", "false", "no", "off"}
                for extra in extras:
                    stripped = extra.strip()
                    if not stripped:
                        continue
                    key, sep, value = stripped.partition('=')
                    key = key.strip().lower()
                    if sep:
                        value = value.strip()
                        if key in {"audio", "clip", "audio_clip"}:
                            audio_clip = value or None
                            continue
                        if key in {"interrupt", "intr"}:
                            low = value.lower()
                            if low in truthy:
                                interrupt = True
                            elif low in falsy:
                                interrupt = False
                            continue
                        if key == "force":
                            low = value.lower()
                            if low in truthy:
                                force = True
                            elif low in falsy:
                                force = False
                            continue
                        if key == "timer":
                            try:
                                timer = float(value)
                            except (TypeError, ValueError):
                                continue
                            continue
                    else:
                        low = stripped.lower()
                        if low in truthy | falsy:
                            force = low in truthy
                            continue
                        if stripped.endswith('m'):
                            try:
                                timer = float(stripped[:-1])
                                continue
                            except Exception:
                                pass
                        if stripped in {"interrupt", "intr"}:
                            interrupt = True
                            continue
                        audio_clip = stripped
                if iface is None and iface_default is not None:
                    iface = str(iface_default).strip().lower()
                if iface is None:
                    continue
                try:
                    pin = int(pin_str)
                except (TypeError, ValueError, UnboundLocalError):
                    continue
                action = str(action or 'toggle').strip().lower()
            elif isinstance(v, dict):
                action = str(v.get('action', 'toggle')).strip().lower()
                iface = v.get('interface')
                if iface is not None:
                    iface = str(iface).strip().lower()
                elif iface_default is not None:
                    iface = str(iface_default).strip().lower()
                pin = v.get('pin')
                try:
                    pin = int(pin)
                except (TypeError, ValueError):
                    continue
                timer = v.get('timer')
                if timer is not None:
                    try:
                        timer = float(timer)
                    except (TypeError, ValueError):
                        continue
                force = bool(v.get('force'))
                interrupt = bool(v.get('interrupt'))
                audio_clip = v.get('audio_clip')
                if audio_clip is not None:
                    audio_clip = str(audio_clip)
            else:
                continue
            if not iface:
                continue
            if action not in allowed_actions:
                continue
            if audio_clip is not None:
                audio_clip = audio_clip.strip() or None
            key = (iface, pin)
            seen[key] = (action, timer, force, audio_clip, interrupt)
        normalised: List[Any] = [f'seq:{name}' for name in sorted(seq_seen)]
        for (iface, pin), (act, tim, frc, clip, intr) in seen.items():
            if clip is not None or intr:
                trig_dict: Dict[str, Any] = {'interface': iface, 'pin': pin, 'action': act}
                if tim is not None:
                    trig_dict['timer'] = tim
                if frc:
                    trig_dict['force'] = True
                if clip is not None:
                    trig_dict['audio_clip'] = clip
                if intr:
                    trig_dict['interrupt'] = True
                normalised.append(trig_dict)
            elif tim is None:
                if frc:
                    normalised.append({'interface': iface, 'pin': pin, 'action': act, 'force': True})
                else:
                    normalised.append(f"{iface}:{pin}:{act}")
            else:
                trig = f"{iface}:{pin}:{act}:{tim}"
                if frc:
                    trig += ":true"
                normalised.append(trig)
        normalised.sort(key=lambda x: json.dumps(x, sort_keys=True) if isinstance(x, dict) else str(x))
        d[field] = normalised
    else:
        d[field] = []


def _coerce_device_types(d:Dict[str,Any]) -> None:
    """Convert numeric strings to their proper types in-place."""
    int_keys = {'pin', 'value', 'timer', 'auto_off_ms'}
    float_keys = {'timer_on', 'timer_off', 'debounce', 'touch_sensitivity', 'sensor_threshold', 'touch_on_threshold', 'touch_off_threshold', 'pwm_duty', 'angle', 'strobe_rate'}
    bool_keys = {'active_low', 'enabled', 'use_ema', 'force_rearm', 'strobe_enabled', 'auto_off_enabled'}
    for k in int_keys:
        if k in d:
            try:
                d[k] = int(d[k])
            except (TypeError, ValueError):
                pass
    for k in float_keys:
        if k in d:
            try:
                d[k] = float(d[k])
            except (TypeError, ValueError):
                pass
    for k in bool_keys:
        if k in d:
            val = str(d[k]).lower()
            d[k] = val in ('1', 'true', 'yes', 'on')
    if 'pins' in d:
        if isinstance(d['pins'], str):
            items = [p.strip() for p in d['pins'].split(',') if p.strip()]
            parsed = []
            for item in items:
                if ':' in item:
                    pin_str, label = item.split(':', 1)
                    try:
                        parsed.append({'pin': int(pin_str), 'label': label.strip() or None})
                    except (TypeError, ValueError):
                        continue
                else:
                    try:
                        parsed.append({'pin': int(item)})
                    except (TypeError, ValueError):
                        continue
            d['pins'] = parsed
        elif isinstance(d['pins'], list):
            fixed = []
            for v in d['pins']:
                if isinstance(v, dict):
                    try:
                        pin = int(v.get('pin'))
                    except (TypeError, ValueError):
                        continue
                    label = v.get('label')
                    if label is not None:
                        label = str(label)
                    fixed.append({'pin': pin, 'label': label})
                else:
                    try:
                        fixed.append({'pin': int(v)})
                    except (TypeError, ValueError):
                        continue
            d['pins'] = fixed
    for field in ('short_triggers', 'short_triggers_on', 'short_triggers_off'):
        _coerce_short_trigger_list(d, field)
    if d.get('type') == 'sensor':
        if 'short_triggers_on' not in d and 'short_triggers' in d:
            d['short_triggers_on'] = deepcopy(d.get('short_triggers') or [])
        if 'short_triggers_off' not in d:
            d['short_triggers_off'] = d.get('short_triggers_off') or []
        if 'short_triggers_on' in d:
            d['short_triggers'] = deepcopy(d.get('short_triggers_on') or [])
    elif d.get('type') != 'touch':
        d.pop('short_triggers_on', None)
        d.pop('short_triggers_off', None)
    # Do not default relays to active low; honor explicit flag only
    if 'category' in d and 'categories' not in d:
        d['categories'] = [str(d.pop('category'))]
    if 'categories' in d:
        if isinstance(d['categories'], str):
            d['categories'] = [c.strip() for c in d['categories'].split(',') if c.strip()]
        elif not isinstance(d['categories'], list):
            d['categories'] = []
        d['categories'] = sorted(set(d['categories']))


def _strobe_key(dev: Dict[str, Any]) -> Tuple[str, int]:
    iface = dev.get('interface')
    pin = dev.get('pin')
    try:
        pin = int(pin)
    except (TypeError, ValueError):  # pragma: no cover - defensive
        pass
    return iface, pin


def _strobe_rate_valid(rate: float | None) -> bool:
    return rate is not None and STROBE_RATE_MIN <= rate <= STROBE_RATE_MAX


def _stop_strobe(dev: Dict[str, Any]) -> None:
    key = _strobe_key(dev)
    with STROBE_LOCK:
        STROBE_STATE.pop(key, None)


def _start_strobe(dev: Dict[str, Any], rate: float, *, force_write: bool = False) -> None:
    key = _strobe_key(dev)
    interval = max(0.01, 0.5 / rate)
    now = time.monotonic()
    need_write = False
    with STROBE_LOCK:
        entry = STROBE_STATE.get(key)
        if entry is None:
            entry = STROBE_STATE[key] = {}
            need_write = True
        entry['device'] = dev
        entry['rate'] = rate
        entry['interval'] = interval
        entry['next_toggle'] = now + interval
        if force_write or entry.get('logical') not in (0, 1):
            entry['logical'] = 1
            need_write = True
        else:
            entry['logical'] = entry.get('logical', 1)
    if need_write:
        write_pin(dev, 1)


def _apply_strobe_runtime(dev: Dict[str, Any], requested_value: int, *, force_write: bool = False) -> bool:
    try:
        val = int(requested_value)
    except (TypeError, ValueError):  # pragma: no cover - defensive
        val = 0
    logical = 1 if val else 0
    if dev.get('type') != 'relay':
        _stop_strobe(dev)
        write_pin(dev, logical)
        return False
    rate_raw = dev.get('strobe_rate')
    try:
        rate = float(rate_raw) if rate_raw is not None else None
    except (TypeError, ValueError):  # pragma: no cover - defensive
        rate = None
    if logical and dev.get('strobe_enabled') and _strobe_rate_valid(rate):
        _start_strobe(dev, rate, force_write=force_write)
        return True
    _stop_strobe(dev)
    write_pin(dev, logical)
    return False


def list_strobe_entries() -> list[tuple[Tuple[str, int], float, float]]:
    """Return a snapshot of active strobe entries."""

    with STROBE_LOCK:
        return [
            (key, entry.get('next_toggle', 0.0), entry.get('interval', 0.5))
            for key, entry in STROBE_STATE.items()
        ]


def toggle_strobe_entry(key: Tuple[str, int]) -> float | None:
    """Toggle the logical state for ``key`` and return the interval used."""

    with STROBE_LOCK:
        entry = STROBE_STATE.get(key)
        if not entry:
            return None
        dev = entry.get('device')
        if dev is None:
            STROBE_STATE.pop(key, None)
            return None
        interval = float(entry.get('interval', 0.5))
        next_val = 0 if entry.get('logical', 1) else 1
        entry['logical'] = next_val
        entry['next_toggle'] = time.monotonic() + interval
    try:
        write_pin(dev, next_val)
    except Exception as exc:  # pragma: no cover - defensive
        log.warning('Strobe write failed for %s:%s: %s', key[0], key[1], exc)
    return interval


def _normalize_strobe_settings(
    device_type: str,
    data: Dict[str, Any],
    current: Dict[str, Any] | None = None,
) -> tuple[bool, float | None]:
    """Validate and normalize strobe configuration fields."""

    if device_type != 'relay':
        return False, None
    current = current or {}
    enabled = bool(current.get('strobe_enabled'))
    if 'strobe_enabled' in data:
        enabled = bool(data.get('strobe_enabled'))
    rate_value = current.get('strobe_rate')
    if 'strobe_rate' in data:
        rate_value = data.get('strobe_rate')
    if rate_value in (None, ''):
        rate = None
    else:
        try:
            rate = float(rate_value)
        except (TypeError, ValueError):
            abort(400, description='strobe_rate must be a number')
        if not _strobe_rate_valid(rate):
            abort(
                400,
                description=(
                    f'strobe_rate must be between {STROBE_RATE_MIN} and {STROBE_RATE_MAX}'
                ),
            )
    if enabled and rate is None:
        abort(400, description='strobe_rate required when strobe_enabled')
    return enabled, rate


def _normalize_auto_off_settings(
    device_type: str,
    data: Dict[str, Any],
    current: Dict[str, Any] | None = None,
) -> tuple[bool, int | None]:
    """Validate and normalize relay auto-off fields."""

    if device_type != 'relay':
        return False, None
    current = current or {}
    enabled = bool(current.get('auto_off_enabled'))
    if 'auto_off_enabled' in data:
        enabled = bool(data.get('auto_off_enabled'))
    ms_value = current.get('auto_off_ms')
    if 'auto_off_ms' in data:
        ms_value = data.get('auto_off_ms')
    if ms_value in (None, ''):
        ms = None
    else:
        try:
            ms = int(float(ms_value))
        except (TypeError, ValueError):
            abort(400, description='auto_off_ms must be a number')
        if ms < AUTO_OFF_MS_MIN:
            abort(400, description=f'auto_off_ms must be at least {AUTO_OFF_MS_MIN}')
    if enabled and ms is None:
        abort(400, description='auto_off_ms required when auto_off_enabled')
    return enabled, ms


def _validate_short_triggers(
    triggers: List[Any] | None,
    *,
    coerced: bool = False,
    field: str = 'short_triggers',
) -> None:
    """Validate short trigger lists ensuring allowed actions and format."""

    error_msg = f"Invalid {field}"
    if not triggers:
        return
    for item in triggers:
        if isinstance(item, str):
            low = item.strip().lower()
            if low.startswith(('seq:', 'sequence:')):
                if not low.split(':', 1)[1]:
                    abort(400, description=error_msg)
                continue
            parts = [p.strip() for p in item.split(":")]
            if parts:
                parts[0] = parts[0].lower()
            if len(parts) >= 3:
                parts[2] = parts[2].lower()
            if coerced:
                if len(parts) not in (3, 4, 5) or parts[2] not in allowed_actions:
                    abort(400, description=error_msg)
                if len(parts) >= 4:
                    try:
                        float(parts[3])
                    except (TypeError, ValueError):
                        abort(400, description=error_msg)
                if len(parts) == 5 and parts[4].lower() not in ("1", "0", "true", "false", "yes", "no", "on", "off"):
                    abort(400, description=error_msg)
            else:
                if len(parts) > 5:
                    abort(400, description=error_msg)
                if len(parts) >= 3 and parts[2] not in allowed_actions:
                    abort(400, description=error_msg)
                if len(parts) >= 4:
                    try:
                        float(parts[3])
                    except (TypeError, ValueError):
                        abort(400, description=error_msg)
                if len(parts) == 5 and parts[4].lower() not in ("1", "0", "true", "false", "yes", "no", "on", "off"):
                    abort(400, description=error_msg)
        elif isinstance(item, dict):
            if 'sequence' in item:
                name = str(item.get('sequence')).strip()
                if not name:
                    abort(400, description=error_msg)
                continue
            act = str(item.get("action", "toggle")).strip().lower()
            iface = item.get("interface")
            if iface is not None:
                iface = str(iface).strip().lower()
            if act not in allowed_actions:
                abort(400, description=error_msg)
            if item.get("timer") is not None:
                try:
                    float(item.get("timer"))
                except (TypeError, ValueError):
                    abort(400, description=error_msg)
            if item.get("force") is not None and str(item.get("force")).strip().lower() not in (
                "1",
                "0",
                "true",
                "false",
                "yes",
                "no",
                "on",
                "off",
            ):
                abort(400, description=error_msg)
            if (
                item.get("interrupt") is not None
                and str(item.get("interrupt")).strip().lower()
                not in ("1", "0", "true", "false", "yes", "no", "on", "off")
            ):
                abort(400, description=error_msg)
            if item.get("audio_clip") is not None and not str(item.get("audio_clip")).strip():
                abort(400, description=error_msg)
            default = "" if not coerced else None
            parsed = parse_short_trigger(item, default)
            if parsed is None:
                abort(400, description=error_msg)


def _validate_device_short_trigger_fields(data: Mapping[str, Any], *, coerced: bool = False) -> None:
    for field in ('short_triggers', 'short_triggers_on', 'short_triggers_off'):
        if field in data:
            _validate_short_triggers(data.get(field), coerced=coerced, field=field)

def _localize(dt: datetime) -> datetime:
    """Attach ``LOCAL_TZ`` to ``dt`` handling pytz/zoneinfo objects."""
    if dt.tzinfo is None:
        loc = getattr(LOCAL_TZ, "localize", None)
        if callable(loc):
            dt = loc(dt)
        else:
            dt = dt.replace(tzinfo=LOCAL_TZ)
    else:
        dt = dt.astimezone(LOCAL_TZ)
    return dt


def build_rrule(
    freq: str,
    byday: str,
    hour: int,
    minute: int,
    tz_name: str = "UTC",
    after: datetime | None = None,
) -> str:
    """Build a simple weekly RRULE string with a deterministic DTSTART.

    This compatibility helper is used by tests and legacy call sites that
    expect ``homeauto.build_rrule`` to exist on the package module.
    """

    freq_norm = (freq or "").strip().upper()
    if freq_norm != "WEEKLY":
        raise ValueError("Only WEEKLY rules are supported")

    day = (byday or "").strip().upper()
    valid_days = {"MO", "TU", "WE", "TH", "FR", "SA", "SU"}
    if day not in valid_days:
        raise ValueError(f"Invalid weekday: {byday}")

    if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
        raise ValueError("Hour/minute out of range")

    try:
        tz = ZoneInfo(tz_name or "UTC")
    except Exception as exc:
        raise ValueError(f"Invalid timezone: {tz_name}") from exc

    anchor = after or datetime.now(tz)
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=tz)
    else:
        anchor = anchor.astimezone(tz)

    dtstart = anchor.replace(second=0, microsecond=0)
    r = rrule.rrulestr(
        f"RRULE:FREQ=WEEKLY;BYDAY={day};BYHOUR={int(hour)};BYMINUTE={int(minute)}",
        dtstart=dtstart,
    )
    first = r.after(anchor, inc=True)
    if first is None:
        first = anchor

    dt_txt = first.strftime("%Y%m%dT%H%M%S")
    if (tz_name or "").upper() == "UTC":
        return f"DTSTART:{dt_txt}Z\nRRULE:FREQ=WEEKLY;BYDAY={day};BYHOUR={int(hour)};BYMINUTE={int(minute)}"
    return f"DTSTART:{dt_txt}\nRRULE:FREQ=WEEKLY;BYDAY={day};BYHOUR={int(hour)};BYMINUTE={int(minute)}"


def _human_to_rrule(text: str) -> str:
    """Convert human friendly schedule text to an RRULE string."""

    days_map = {
        "MON": "MO",
        "TUE": "TU",
        "WED": "WE",
        "THU": "TH",
        "FRI": "FR",
        "SAT": "SA",
        "SUN": "SU",
    }
    ordered_days = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]

    def _expand_day_token(token: str) -> list[str]:
        token = token.strip().strip(",").upper()
        if not token:
            return []
        # Support comma-delimited chunks by splitting recursively.
        if "," in token:
            expanded: list[str] = []
            for part in token.split(","):
                expanded.extend(_expand_day_token(part))
            return expanded
        if "-" in token:
            start_txt, end_txt = token.split("-", 1)
            start = start_txt[:3]
            end = end_txt[:3]
            if start not in days_map or end not in days_map:
                raise ValueError(f"Unknown day token: {token}")
            start_idx = ordered_days.index(start)
            end_idx = ordered_days.index(end)
            expanded: list[str] = []
            idx = start_idx
            while True:
                expanded.append(ordered_days[idx])
                if idx == end_idx:
                    break
                idx = (idx + 1) % len(ordered_days)
            return expanded
        abbrev = token[:3]
        if abbrev not in days_map:
            raise ValueError(f"Unknown day token: {token}")
        return [abbrev]

    tokens = text.replace("->", " -> ").split()
    days: list[str] = []
    i = 0
    while i < len(tokens) and ":" not in tokens[i]:
        expanded = _expand_day_token(tokens[i])
        for day in expanded:
            mapped = days_map[day]
            if mapped not in days:
                days.append(mapped)
        i += 1
    if not days:
        raise ValueError("No day specified")
    if i >= len(tokens):
        raise ValueError("Missing time")
    time_token = tokens[i]
    if ":" not in time_token:
        raise ValueError("Missing time delimiter ':'")
    hour_str, minute_str = time_token.split(":", 1)
    try:
        hour = int(hour_str)
        minute = int(minute_str)
    except ValueError:
        raise ValueError("Time must be HH:MM") from None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Time must be within 00:00-23:59")
    i += 1
    if i < len(tokens) and tokens[i] == "->":
        i += 1
    if i >= len(tokens):
        raise ValueError("Missing action")
    action = tokens[i].upper()
    i += 1
    persist_until = None
    if i < len(tokens) and tokens[i].lower() == "persist":
        i += 1
        if i < len(tokens) and tokens[i].lower() == "until":
            i += 1
            if i < len(tokens):
                persist_until = tokens[i]
    rrule = (
        f"RRULE:FREQ=WEEKLY;BYDAY={','.join(days)};"
        f"BYHOUR={hour};BYMINUTE={minute}"
    )
    if persist_until:
        return f"{rrule}={action};PERSIST={persist_until}"
    return f"{rrule}={action}"


def _split_schedule(rule: str) -> tuple[str, str]:
    """Split a schedule string into RRULE and action components."""
    rule = rule.strip()
    if not rule.upper().startswith('RRULE'):
        try:
            rule = _human_to_rrule(rule)
        except Exception as e:
            log.warning('Invalid schedule %s: %s', rule, e)
            sched_log('invalid schedule %s: %s', rule, e)
            raise
    m = re.search(r"([=|])(on|off)\b", rule, re.IGNORECASE)
    if m:
        idx = m.start()
    else:
        idx = max(rule.rfind("="), rule.rfind("|"))
        sched_log(
            "missing ON/OFF, falling back to last '=' or '|': %s", rule
        )
        if idx == -1:
            raise ValueError("Schedule missing ON/OFF")
    rrule_part, action_part = rule[:idx].strip(), rule[idx + 1:].strip()
    sched_log("split %s -> %s | %s", rule, rrule_part, action_part)
    return rrule_part, action_part


def _fmt_schedule(data: Any) -> str:
    """Convert a schedule entry dict to the legacy string format."""
    if isinstance(data, str):
        return data
    rrule_part = data.get('rrule', '')
    if not rrule_part.upper().startswith('RRULE'):
        rrule_part = f'RRULE:{rrule_part}'
    action = 'ON' if int(data.get('state', 0)) else 'OFF'
    if data.get('persist'):
        if data.get('until'):
            action += f';PERSIST={data["until"]}'
        else:
            action += ';PERSIST'
    return f'{rrule_part}={action}'


def _parse_device_schedule(dev: Dict[str, Any], anchor: datetime | None = None) -> None:
    """Compile RRULE strings for a device's schedule."""
    compiled = []
    if anchor is None:
        anchor = datetime.now(LOCAL_TZ)
    elif anchor.tzinfo is None:
        # Guard against naive datetimes so rrule has consistent timezone info
        anchor = _localize(anchor)
    today = anchor.astimezone(LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    for rule in dev.get('schedule', []):
        try:
            if isinstance(rule, dict):
                rrule_part = rule.get('rrule', '')
                action_state = int(rule.get('state', 0))
                persist = bool(rule.get('persist', False))
                persist_until = rule.get('until')
                raw = _fmt_schedule(rule)
            else:
                rrule_part, action = _split_schedule(rule)
                parts = [a.strip() for a in action.split(';')]
                action_state = 1 if parts[0].upper() == 'ON' else 0
                persist = False
                persist_until = None
                for p in parts[1:]:
                    if p.upper() == 'PERSIST':
                        persist = True
                    elif p.upper().startswith('PERSIST='):
                        persist = True
                        persist_until = p.split('=', 1)[1]
                raw = rule

            rrule_expr = rrule_part.replace('RRULE:', '')
            dtstart = today
            tokens = []
            for token in rrule_expr.split(';'):
                if token.upper().startswith('DTSTART='):
                    dt_raw = token.split('=', 1)[1].strip()
                    try:
                        dtstart = datetime.strptime(dt_raw, '%Y%m%dT%H%M%S').replace(tzinfo=LOCAL_TZ)
                    except ValueError:
                        dtstart = datetime.strptime(dt_raw, '%Y%m%dT%H%M').replace(tzinfo=LOCAL_TZ)
                else:
                    tokens.append(token)
            r = rrule.rrulestr(';'.join(tokens), dtstart=dtstart)
            compiled.append({'rule': r, 'state': action_state, 'persist': persist, 'until': persist_until, 'raw': raw})
            nxt = r.after(anchor, inc=True)
            sched_log(
                'parse rule=%s state=%s next=%s now=%s nowtz=%s tz=%s',
                raw,
                action_state,
                nxt,
                datetime.now(timezone.utc),
                datetime.now(LOCAL_TZ),
                getattr(nxt, 'tzinfo', None),
            )
        except Exception as e:
            sched_log('invalid schedule %s: %s', rule, e)
    dev['schedule_objs'] = compiled


def _next_schedule_after(dev: Dict[str, Any], after: datetime) -> datetime | None:
    """Return the next scheduled time for a device after the given moment."""
    after = _localize(after)
    if 'schedule_objs' not in dev:
        _parse_device_schedule(dev, anchor=after)
    next_time = None
    for entry in dev.get('schedule_objs', []):
        try:
            t = entry['rule'].after(after, inc=False)
            sched_log('rule %s next after %s -> %s', entry.get('raw'), after, t)
            if t and (next_time is None or t < next_time):
                next_time = t
        except Exception as e:
            log.warning('Invalid schedule %s: %s', entry.get('raw'), e)
            sched_log('invalid schedule %s: %s', entry.get('raw'), e)
    sched_log('next schedule for %s:%s after %s -> %s', dev.get('interface'), dev.get('pin'), after, next_time)
    return next_time


def _schedule_persist_end(
    dev: Dict[str, Any],
    entry: Dict[str, Any],
    occurrence: datetime,
) -> datetime | None:
    """Return the persist end datetime for a scheduled occurrence."""

    end_dt: datetime | None = None
    until_value = entry.get('until')
    if until_value:
        try:
            h, m = map(int, str(until_value).split(':', 1))
            end_dt = datetime.combine(
                occurrence.date(),
                dt_time(hour=h, minute=m, tzinfo=LOCAL_TZ),
            )
            if end_dt <= occurrence:
                end_dt += timedelta(days=1)
        except Exception as e:
            log.warning('Invalid persist time %s: %s', until_value, e)
            end_dt = None
    if end_dt is None:
        end_dt = _next_schedule_after(dev, occurrence)
    return end_dt


def apply_schedule_persist_lock(
    dev: Dict[str, Any],
    entry: Dict[str, Any],
    occurrence: datetime,
    *,
    now: datetime | None = None,
) -> None:
    """Apply persistent schedule lock state for a fired schedule entry."""

    if not entry.get('persist'):
        return

    now_dt = _localize(now) if now is not None else datetime.now(LOCAL_TZ)
    end_dt = _schedule_persist_end(dev, entry, occurrence)
    key = (dev['interface'], dev['pin'])

    if entry.get('until') and end_dt:
        mins = (end_dt - now_dt).total_seconds() / 60
        if mins > 0:
            add_timer(
                dev['interface'],
                dev['pin'],
                mins,
                0 if entry['state'] else 1,
            )

    with CFG_LOCK:
        LOCK_UNTIL[key] = {
            'until': end_dt.timestamp() if end_dt else float('inf'),
            'source': 'schedule',
        }
        state.locks_dirty = True
    _queue_lock_snapshot_event()

def _build_schedule_heap() -> None:
    """Recompute the priority queue of upcoming scheduled events."""
    now = datetime.now(LOCAL_TZ)
    global _LAST_SCHEDULE_HEAP_SIZE, _LAST_EMPTY_HEAP_LOG_AT
    pending: list[tuple[Dict[str, Any], Dict[str, Any], datetime | None]] = []
    local_heap: list[tuple[datetime, int, Dict[str, Any], Dict[str, Any]]] = []
    global SCHED_COUNTER
    counter = 0
    with CFG_LOCK:
        devices = list(DEVICES)
    for dev in devices:
        with CFG_LOCK:
            _parse_device_schedule(dev, anchor=now)
            schedule_objs = list(dev.get('schedule_objs', []))
        active_start: datetime | None = None
        active: tuple[Dict[str, Any], datetime | None] | None = None
        for entry in schedule_objs:
            if entry.get('persist'):
                prev = entry['rule'].before(now, inc=True)
                if prev:
                    end_dt = _schedule_persist_end(dev, entry, prev)
                    if ((end_dt is None and prev <= now) or
                            (end_dt and prev <= now < end_dt)):
                        if active_start is None or prev > active_start:
                            active_start = prev
                            active = (entry, end_dt)
            t = entry['rule'].after(now, inc=True)
            if t:
                heapq.heappush(local_heap, (t, counter, dev, entry))
                sched_log('heap push rule=%s device=%s time=%s now=%s tz=%s',
                          entry.get('raw'),
                          dev.get('name'),
                          t,
                          datetime.now(timezone.utc),
                          LOCAL_TZ)
                counter += 1
        if active:
            pending.append((dev, *active))
    for t_fire, _, d, ent in local_heap:
        sched_log(
            'heap entry device=%s rule=%s time=%s tz=%s now=%s nowtz=%s',
            d.get('name'),
            ent.get('raw'),
            t_fire,
            getattr(t_fire, 'tzinfo', None),
            datetime.now(timezone.utc),
            datetime.now(LOCAL_TZ),
        )
    heap_size = len(local_heap)
    now_mono = time.monotonic()
    should_log_heap_size = heap_size != _LAST_SCHEDULE_HEAP_SIZE
    if heap_size == 0 and not should_log_heap_size:
        should_log_heap_size = (now_mono - _LAST_EMPTY_HEAP_LOG_AT) >= 60
    if should_log_heap_size:
        sched_log('heap rebuilt size=%d devices=%d now=%s', heap_size, len(devices), now)
        if heap_size == 0:
            sched_log('heap empty: no active schedule entries found (rate-limited to once per 60s)')
            _LAST_EMPTY_HEAP_LOG_AT = now_mono
    _LAST_SCHEDULE_HEAP_SIZE = heap_size
    upcoming = heapq.nsmallest(5, local_heap)
    if upcoming:
        upcoming_str = ", ".join(
            f"{d.get('name')}:{ent.get('raw')}@{t_fire}" for t_fire, _, d, ent in upcoming
        )
        sched_log('upcoming %s', upcoming_str)
    with CFG_LOCK:
        SCHEDULE_HEAP.clear()
        SCHEDULE_HEAP.extend(local_heap)
        SCHED_COUNTER = counter
        if SCHEDULE_HEAP:
            SCHED_EVENT.set()
        else:
            SCHED_EVENT.clear()
    for dev, entry, end_dt in pending:
        set_device_state(dev, entry['state'], force=True, actor='scheduler')
        apply_schedule_persist_lock(dev, entry, now, now=now)

def update_device(dev: dict, data: dict) -> None:
    """Update a device's schedule and refresh scheduler state."""
    rules = data.get("schedule", [])
    seen: set[str] = set()
    normalized = []
    for r in rules:
        key = _fmt_schedule(r)
        if key not in seen:
            seen.add(key)
            normalized.append(r)
    dev["schedule"] = normalized
    dev.pop("schedule_objs", None)
    _parse_device_schedule(dev)
    if not dev["schedule"]:
        key = (dev["interface"], dev["pin"])
        if key in LOCK_UNTIL:
            LOCK_UNTIL.pop(key, None)
            state.locks_dirty = True
            save_locks()
            _queue_lock_snapshot_event()
    now_utc = datetime.now(timezone.utc)
    now_tz = datetime.now(LOCAL_TZ)
    sched_log(
        'update_device %s at %s (%s) tz=%s schedules=%s',
        dev.get('name'),
        now_utc,
        now_tz,
        LOCAL_TZ,
        dev.get('schedule'),
    )
    for e in dev.get('schedule_objs', []):
        nxt = e['rule'].after(now_tz, inc=True)
        sched_log(
            'schedule_obj rule=%s next=%s tz=%s',
            e.get('raw'),
            nxt,
            getattr(nxt, 'tzinfo', None),
        )
    _build_schedule_heap()

def rebuild_db_from_config(flask_app: Flask) -> None:
    """Recreate all tables and import ``config.json``."""
    cfg_path = Path(flask_app.config['CFG_FILE'])
    if not cfg_path.exists():
        raise FileNotFoundError('config.json missing')
    log.warning('Rebuilding database from %s', cfg_path)
    with flask_app.app_context():
        db.drop_all()
        db.create_all()
    try:
        raw = cfg_path.read_text(encoding='utf-8')
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(f'invalid config.json: {e}') from e
    import_config(data)
    save_cfg()


def ensure_master_accesslevel() -> None:
    """Ensure a 'master' access level exists containing all devices."""
    with app.app_context():
        master = AccessLevel.query.filter_by(name="master").first()
        all_devices = Device.query.all()
        if master is None:
            master = AccessLevel(name="master")
            master.devices = list(all_devices)
            db.session.add(master)
        else:
            existing = {d.id for d in master.devices}
            missing = [d for d in all_devices if d.id not in existing]
            if missing:
                master.devices.extend(missing)
        db.session.commit()


@sqlalchemy.event.listens_for(Device, "after_insert")
def _add_device_to_master(mapper, connection, target) -> None:
    """Automatically add new devices to the 'master' access level."""
    access_tbl = AccessLevel.__table__
    assoc_tbl = accesslevel_device
    master_id = connection.execute(
        sqlalchemy.select(access_tbl.c.id).where(access_tbl.c.name == "master")
    ).scalar()
    if master_id is None:
        result = connection.execute(access_tbl.insert().values(name="master"))
        master_id = result.inserted_primary_key[0]
    connection.execute(
        assoc_tbl.insert().values(accesslevel_id=master_id, device_id=target.id)
    )

def load_cfg(flask_app: Flask | None = None) -> None:
    """Load configuration from the database into in-memory structures."""
    global INTERFACES, DEVICES, CATEGORIES, SETTINGS, SEQUENCE_CATEGORIES, SEQUENCES, SEQUENCE_GROUPS, IP_TRIGGERS
    if flask_app is None:
        flask_app = app
    log.debug('Loading configuration from DB')
    with CFG_LOCK:
        INTERFACES = {}
        DEVICES.clear()
        CATEGORIES.clear()
        IP_TRIGGERS.clear()
    def _query_db() -> None:
        global SEQUENCE_CATEGORIES, SEQUENCE_GROUPS
        with flask_app.app_context():
            auto_off_resets = (
                Device.query.filter(Device.auto_off_enabled.is_(True)).update(
                    {Device.auto_off_enabled: False},
                    synchronize_session=False,
                )
            )
            if auto_off_resets:
                db.session.commit()
                log.info(
                    'Reset auto-off enabled state to off for %s relay device(s) during startup',
                    auto_off_resets,
                )
            for iface in Interface.query.all():
                INTERFACES[iface.name] = {
                    'type': iface.type,
                    'bus': iface.bus,
                    'address': iface.address,
                    'mux_interface': iface.mux_interface,
                    'mux_channel': iface.mux_channel,
                    'serial_port': iface.serial_port,
                    'ip': iface.ip,
                    'token': iface.token,
                }
            CATEGORIES.extend(
                [c.name for c in Category.query.order_by(Category.name).all()]
            )
            _ensure_protected_categories()
            for s in Setting.query.all():
                if s.key in JSON_MAPPING_SETTINGS:
                    SETTINGS[s.key] = _parse_int_keyed_mapping(s.value, s.key)
                    continue
                if s.key in JSON_OBJECT_SETTINGS:
                    try:
                        SETTINGS[s.key] = json.loads(s.value)
                    except Exception:
                        SETTINGS[s.key] = {}
                    continue
                if s.key in JSON_LIST_SETTINGS:
                    SETTINGS[s.key] = _normalize_i2c_screens(s.value)
                    continue
                if s.key in (
                    'touch_sensitivity',
                    'sensor_threshold',
                    'touch_alpha',
                    'sensor_alpha',
                ):
                    try:
                        SETTINGS[s.key] = float(s.value)
                    except (TypeError, ValueError):
                        default = SETTINGS.get(
                            s.key,
                            0.2
                            if s.key == 'touch_sensitivity'
                            else 0.1
                            if s.key == 'sensor_threshold'
                            else 0.3,
                        )
                        log.warning(
                            'Invalid %s %r in DB; using default %.2f',
                            s.key,
                            s.value,
                            default,
                        )
                        try:
                            SETTINGS[s.key] = float(default)
                        except (TypeError, ValueError):
                            SETTINGS[s.key] = (
                                0.2
                                if s.key == 'touch_sensitivity'
                                else 0.1
                                if s.key == 'sensor_threshold'
                                else 0.3
                            )
                else:
                    try:
                        SETTINGS[s.key] = float(s.value)
                    except (TypeError, ValueError):
                        val_lower = str(s.value).lower()
                        if val_lower in ('true', 'false'):
                            SETTINGS[s.key] = val_lower == 'true'
                        else:
                            SETTINGS[s.key] = s.value
                if s.key == 'ignore_locks':
                    flask_app.config['IGNORE_LOCKS'] = bool(SETTINGS['ignore_locks'])
            SETTINGS.setdefault('ignore_locks', flask_app.config.get('IGNORE_LOCKS', False))
            tz_name = SETTINGS.get('timezone', DEFAULT_TZ_NAME)
            try:
                globals()['LOCAL_TZ'] = ZoneInfo(str(tz_name))
                SETTINGS['timezone'] = tz_name
            except Exception:
                log.warning('Invalid timezone %s; using %s', tz_name, DEFAULT_TZ_NAME)
                globals()['LOCAL_TZ'] = ZoneInfo(DEFAULT_TZ_NAME)
                SETTINGS['timezone'] = DEFAULT_TZ_NAME
            SETTINGS['ip_trigger_master_schedule_enabled'] = bool(
                SETTINGS.get('ip_trigger_master_schedule_enabled', False)
            )
            master_schedule_raw = SETTINGS.get('ip_trigger_master_schedule')
            if isinstance(master_schedule_raw, str):
                try:
                    SETTINGS['ip_trigger_master_schedule'] = json.loads(
                        master_schedule_raw
                    )
                except Exception:
                    SETTINGS['ip_trigger_master_schedule'] = []
            elif isinstance(master_schedule_raw, list):
                SETTINGS['ip_trigger_master_schedule'] = master_schedule_raw
            else:
                SETTINGS['ip_trigger_master_schedule'] = []
            SETTINGS['machine'] = SETTINGS.get('machine', detect_board())
            existing_screens = _normalize_i2c_screens(SETTINGS.get('i2c_screens'))
            if not existing_screens:
                legacy = _legacy_screen_to_profile()
                if legacy:
                    existing_screens = [legacy]
            SETTINGS['i2c_screens'] = existing_screens
            SEQUENCE_CATEGORIES = json.loads(SETTINGS.pop('sequence_categories', '[]'))
            SEQUENCES = json.loads(SETTINGS.pop('sequences', '[]'))
            SEQUENCE_GROUPS = json.loads(SETTINGS.pop('sequence_groups', '[]'))
            IP_ALLOWLIST.clear()
            IP_BLOCKLIST.clear()
            if 'ip_allow' in SETTINGS:
                try:
                    IP_ALLOWLIST.update(json.loads(SETTINGS['ip_allow']))
                except Exception:
                    pass
                SETTINGS.pop('ip_allow', None)
            if 'ip_block' in SETTINGS:
                try:
                    IP_BLOCKLIST.update(json.loads(SETTINGS['ip_block']))
                except Exception:
                    pass
                SETTINGS.pop('ip_block', None)
            _apply_schema_assignments()
            STROBE_STATE.clear()
            for d in Device.query.all():
                dev = {
                    'id': d.id,
                    'interface': d.interface_name,
                    'pin': d.pin,
                    'type': d.type,
                    'name': d.name,
                    'group': d.group,
                    'cooldown_group': d.cooldown_group,
                    'value': d.value,
                    'timer': d.timer,
                    'timer_on': d.timer_on,
                    'timer_off': d.timer_off,
                    'active_low': d.active_low,
                    'pull': d.pull,
                    'schedule': deepcopy(d.schedule) if d.schedule else [],
                    'debounce': d.debounce,
                    'short_triggers': deepcopy(d.short_triggers) if d.short_triggers else [],
                    'short_triggers_on': deepcopy(d.short_triggers_on) if d.short_triggers_on else [],
                    'short_triggers_off': deepcopy(d.short_triggers_off) if d.short_triggers_off else [],
                    'strobe_enabled': d.strobe_enabled,
                    'strobe_rate': d.strobe_rate,
                    'auto_off_enabled': d.auto_off_enabled,
                    'auto_off_ms': d.auto_off_ms,
                    'touch_sensitivity': d.touch_sensitivity,
                    'sensor_threshold': d.sensor_threshold,
                    'touch_on_threshold': d.touch_on_threshold,
                    'touch_off_threshold': d.touch_off_threshold,
                    'use_ema': d.use_ema,
                    'force_rearm': d.force_rearm,
                    'pwm_duty': d.pwm_duty,
                    'angle': d.angle,
                    'enabled': d.enabled,
                }
                dev['categories'] = sorted(c.name for c in d.categories)
                _coerce_device_types(dev)
                dev['cooldown_group'] = _canonicalize_cooldown_group(dev.get('cooldown_group'))
                if dev.get('type') != 'relay':
                    dev.pop('strobe_enabled', None)
                    dev.pop('strobe_rate', None)
                    dev.pop('auto_off_enabled', None)
                    dev.pop('auto_off_ms', None)
                _parse_device_schedule(dev)
                DEVICES.append(dev)
            for screen_profile in existing_screens:
                _assign_i2c_screen_category(screen_profile)
            IP_TRIGGERS.clear()
            for trigger in IpTrigger.query.order_by(IpTrigger.name).all():
                IP_TRIGGERS.append(
                    {
                        'id': trigger.id,
                        'name': trigger.name,
                        'label': trigger.label,
                        'ip_address': trigger.ip_address,
                        'device_id': trigger.device_id,
                        'enabled': trigger.enabled,
                        'online_action': deepcopy(trigger.online_action) if trigger.online_action else {},
                        'offline_action': deepcopy(trigger.offline_action) if trigger.offline_action else {},
                        'rearm_seconds': trigger.rearm_seconds,
                        'poll_interval_seconds': trigger.poll_interval_seconds,
                        'offline_grace_checks': trigger.offline_grace_checks,
                        'online_grace_checks': trigger.online_grace_checks,
                        'respect_schedule': trigger.respect_schedule,
                        'schedule': deepcopy(trigger.schedule) if trigger.schedule else [],
                        'created_at': trigger.created_at,
                        'updated_at': trigger.updated_at,
                        'profile_actions': [
                            {
                                'profile_id': mapping.profile_id,
                                'profile_name': mapping.profile.name if mapping.profile else None,
                                'device_id': mapping.device_id,
                                'online_action': deepcopy(mapping.online_action) if mapping.online_action else {},
                                'offline_action': deepcopy(mapping.offline_action) if mapping.offline_action else {},
                            }
                            for mapping in (trigger.profile_actions or [])
                        ],
                    }
                )

    try:
        _query_db()
    except sqlalchemy.exc.OperationalError as e:
        log.error('Database load failed: %s', e)
        rebuild_db_from_config(flask_app)
        DEVICES.clear()
        INTERFACES.clear()
        CATEGORIES.clear()
        _query_db()
    ensure_master_accesslevel()
    if len(DEVICES) == 0:
        if not flask_app.testing and 'pytest' not in sys.modules:
            enable_maintenance_mode(
                "No devices configured. <a href='/maintenance#restoreSection'>Restore from backup</a>"
            )
            return
    log.debug('Loaded %d devices on %d interfaces', len(DEVICES), len(INTERFACES))
    log.debug('Interfaces: %s', INTERFACES)
    log.debug('Devices: %s', DEVICES)
    if SETTINGS.get('force_pins'):
        force_pin_states()
    else:
        setup_pins()
        init_pin_states()

    notify_ip_triggers_updated()
    state.config_dirty = False
    _build_schedule_heap()

def save_cfg() -> bool:
    """Persist INTERFACES / DEVICES / SETTINGS to DB; log on failure.

    Returns True on success, False if an error occurred during persistence.
    """
    try:
        with DB_WRITE_LOCK:
            with app.app_context():
                Interface.query.delete()
                for name, data in INTERFACES.items():
                    db.session.add(Interface(
                        name=name,
                        type=data.get('type'),
                        bus=data.get('bus'),
                        address=data.get('address'),
                        mux_interface=data.get('mux_interface'),
                        mux_channel=data.get('mux_channel'),
                        serial_port=data.get('serial_port'),
                        ip=data.get('ip'),
                        token=data.get('token'),
                    ))
                Category.query.delete()
                _ensure_protected_categories()
                for c in CATEGORIES:
                    db.session.add(Category(name=c))
                Setting.query.delete()
                for k, v in SETTINGS.items():
                    if k in (
                        'ip_allow',
                        'ip_block',
                        'sequence_categories',
                        'sequences',
                        'sequence_groups',
                    ):
                        continue
                    if k in JSON_MAPPING_SETTINGS:
                        db.session.add(Setting(key=k, value=json.dumps(v or {})))
                    elif k in JSON_OBJECT_SETTINGS:
                        db.session.add(Setting(key=k, value=json.dumps(v or {})))
                    elif k in JSON_LIST_SETTINGS:
                        db.session.add(Setting(key=k, value=json.dumps(v or [])))
                    else:
                        db.session.add(Setting(key=k, value=str(v)))
                db.session.add(Setting(key='ip_allow', value=json.dumps(list(IP_ALLOWLIST))))
                db.session.add(Setting(key='ip_block', value=json.dumps(list(IP_BLOCKLIST))))
                db.session.add(Setting(key='sequence_categories', value=json.dumps(SEQUENCE_CATEGORIES)))
                db.session.add(Setting(key='sequences', value=json.dumps(SEQUENCES)))
                db.session.add(Setting(key='sequence_groups', value=json.dumps(SEQUENCE_GROUPS)))
                db.session.execute(device_category.delete())
                IpTrigger.query.delete()
                Device.query.delete()
                db.session.commit()
                for dev in DEVICES:
                    d_obj = Device(
                        interface_name=dev['interface'],
                        pin=dev['pin'],
                        name=dev['name'],
                        type=dev['type'],
                        group=dev.get('group'),
                        cooldown_group=dev.get('cooldown_group'),
                        value=dev.get('value'),
                        timer=dev.get('timer'),
                        timer_on=dev.get('timer_on'),
                        timer_off=dev.get('timer_off'),
                        active_low=dev.get('active_low'),
                        pull=dev.get('pull'),
                        schedule=dev.get('schedule'),
                        debounce=dev.get('debounce'),
                        short_triggers=dev.get('short_triggers'),
                        short_triggers_on=dev.get('short_triggers_on'),
                        short_triggers_off=dev.get('short_triggers_off'),
                        strobe_enabled=dev.get('strobe_enabled'),
                        strobe_rate=dev.get('strobe_rate'),
                        auto_off_enabled=dev.get('auto_off_enabled'),
                        auto_off_ms=dev.get('auto_off_ms'),
                        touch_sensitivity=dev.get('touch_sensitivity'),
                        sensor_threshold=dev.get('sensor_threshold'),
                        touch_on_threshold=dev.get('touch_on_threshold'),
                        touch_off_threshold=dev.get('touch_off_threshold'),
                        use_ema=dev.get('use_ema'),
                        force_rearm=dev.get('force_rearm'),
                        pwm_duty=dev.get('pwm_duty'),
                        angle=dev.get('angle'),
                        enabled=dev.get('enabled', True),
                    )
                    db.session.add(d_obj)
                    for cname in dev.get('categories', []):
                        cat = Category.query.filter_by(name=cname).first()
                        if cat:
                            d_obj.categories.append(cat)
                profile_name_to_obj = {p.name: p for p in Profile.query.all()}
                for trigger in IP_TRIGGERS:
                    trig_data = {
                        'name': trigger['name'],
                        'label': trigger.get('label'),
                        'ip_address': trigger['ip_address'],
                        'device_id': trigger['device_id'],
                        'online_action': deepcopy(trigger.get('online_action') or {}),
                        'offline_action': deepcopy(trigger.get('offline_action') or {}),
                        'rearm_seconds': trigger.get('rearm_seconds', 0),
                        'enabled': trigger.get('enabled', True),
                        'poll_interval_seconds': trigger.get('poll_interval_seconds'),
                        'offline_grace_checks': trigger.get('offline_grace_checks'),
                        'online_grace_checks': trigger.get('online_grace_checks'),
                        'respect_schedule': trigger.get('respect_schedule', True),
                        'schedule': deepcopy(trigger.get('schedule') or []),
                    }
                    if trigger.get('created_at'):
                        trig_data['created_at'] = trigger['created_at']
                    if trigger.get('updated_at'):
                        trig_data['updated_at'] = trigger['updated_at']
                    trig_obj = IpTrigger(**trig_data)
                    db.session.add(trig_obj)
                    db.session.flush()
                    for mapping in trigger.get('profile_actions') or []:
                        pname = str(mapping.get('profile_name') or '').strip()
                        if not pname:
                            continue
                        profile = profile_name_to_obj.get(pname)
                        if profile is None:
                            profile = Profile(name=pname, label=mapping.get('profile_label'))
                            db.session.add(profile)
                            db.session.flush()
                            profile_name_to_obj[pname] = profile
                        db.session.add(IpTriggerProfileAction(
                            trigger_id=trig_obj.id,
                            profile_id=profile.id,
                            device_id=mapping.get('device_id'),
                            online_action=deepcopy(mapping.get('online_action') or {}),
                            offline_action=deepcopy(mapping.get('offline_action') or {}),
                        ))
                db.session.commit()
        now_local = datetime.now(LOCAL_TZ)
        now_utc = datetime.now(timezone.utc)
        log.debug(
            "Configuration saved at %s (%s)",
            now_local.isoformat(),
            now_utc.isoformat(),
        )
        state.config_dirty = False
        now_ts = time.time()
        state.last_config_save_time = now_ts
        globals()['_last_config_save_time'] = now_ts
        return True
    except Exception as e:
        log.exception("Failed to save configuration: %s", e)
        return False

def import_config(data: Dict[str, Any]) -> None:
    """Replace current configuration with provided JSON."""
    _sanitize_types(data)
    global INTERFACES, DEVICES, CATEGORIES, SETTINGS, SEQUENCE_CATEGORIES, SEQUENCES, SEQUENCE_GROUPS
    _val.validate(data)
    with CFG_LOCK:
        INTERFACES = {}
        DEVICES.clear()
        IP_TRIGGERS.clear()
        CATEGORIES.clear()
        SETTINGS.clear()
        SEQUENCE_CATEGORIES.clear()
        SEQUENCES.clear()
        SEQUENCE_GROUPS.clear()
        STROBE_STATE.clear()
    for name, iface in data.get('interfaces', {}).items():
        INTERFACES[name] = {
            'type': iface.get('type'),
            'bus': iface.get('bus'),
            'address': iface.get('address'),
            'mux_interface': iface.get('mux_interface'),
            'mux_channel': iface.get('mux_channel'),
            'serial_port': iface.get('serial_port'),
            'ip': iface.get('ip'),
            'token': iface.get('token'),
        }
    CATEGORIES.extend(data.get('categories', []))
    _ensure_protected_categories()
    SETTINGS.update(data.get('settings', {}))
    for key in JSON_MAPPING_SETTINGS:
        if key in SETTINGS:
            SETTINGS[key] = _parse_int_keyed_mapping(SETTINGS.get(key), key)
    for key in JSON_OBJECT_SETTINGS:
        if key in SETTINGS:
            val = SETTINGS.get(key)
            if isinstance(val, str):
                try:
                    val = json.loads(val)
                except Exception:
                    val = {}
            if not isinstance(val, dict):
                val = {}
            SETTINGS[key] = val
    raw_sens = SETTINGS.get('touch_sensitivity')
    if raw_sens is not None:
        try:
            SETTINGS['touch_sensitivity'] = float(raw_sens)
        except (TypeError, ValueError):
            log.warning(
                'Invalid touch_sensitivity %r in config; using default 0.20',
                raw_sens,
            )
            SETTINGS['touch_sensitivity'] = 0.2
    raw_on = SETTINGS.get('touch_on_threshold')
    if raw_on is not None:
        try:
            SETTINGS['touch_on_threshold'] = float(raw_on)
        except (TypeError, ValueError):
            log.warning(
                'Invalid touch_on_threshold %r in config; using default 0.60',
                raw_on,
            )
            SETTINGS['touch_on_threshold'] = 0.6
    raw_off = SETTINGS.get('touch_off_threshold')
    if raw_off is not None:
        try:
            SETTINGS['touch_off_threshold'] = float(raw_off)
        except (TypeError, ValueError):
            log.warning(
                'Invalid touch_off_threshold %r in config; using default 0.40',
                raw_off,
            )
            SETTINGS['touch_off_threshold'] = 0.4
    raw_thresh = SETTINGS.get('sensor_threshold')
    if raw_thresh is not None:
        try:
            SETTINGS['sensor_threshold'] = float(raw_thresh)
        except (TypeError, ValueError):
            log.warning(
                'Invalid sensor_threshold %r in config; using default 0.10',
                raw_thresh,
            )
            SETTINGS['sensor_threshold'] = 0.1
    app.config['IGNORE_LOCKS'] = bool(SETTINGS.get('ignore_locks', False))
    get_ignore_locks()
    tz_name = SETTINGS.get('timezone', DEFAULT_TZ_NAME)
    try:
        globals()['LOCAL_TZ'] = ZoneInfo(str(tz_name))
        SETTINGS['timezone'] = tz_name
    except Exception:
        log.warning('Invalid timezone %s; using %s', tz_name, DEFAULT_TZ_NAME)
        globals()['LOCAL_TZ'] = ZoneInfo(DEFAULT_TZ_NAME)
        SETTINGS['timezone'] = DEFAULT_TZ_NAME
    SETTINGS['machine'] = SETTINGS.get('machine', detect_board())
    SEQUENCE_CATEGORIES.extend(data.get('sequence_categories', []))
    SEQUENCES.extend(data.get('sequences', []))
    SEQUENCE_GROUPS.extend(data.get('sequence_groups', []))
    ip_cfg = data.get('ip_access', {})
    with CFG_LOCK:
        IP_ALLOWLIST.clear()
        IP_BLOCKLIST.clear()
        IP_ALLOWLIST.update(ip_cfg.get('allow', []))
        IP_BLOCKLIST.update(ip_cfg.get('block', []))

    IP_TRIGGERS.clear()
    for raw_trigger in data.get('ip_triggers', []):
        if not isinstance(raw_trigger, MappingABC):
            continue
        trigger: Dict[str, Any] = {
            'name': raw_trigger.get('name'),
            'label': raw_trigger.get('label'),
            'ip_address': raw_trigger.get('ip_address'),
            'device_id': raw_trigger.get('device_id'),
            'online_action': deepcopy(raw_trigger.get('online_action') or {}),
            'offline_action': deepcopy(raw_trigger.get('offline_action') or {}),
            'poll_interval_seconds': raw_trigger.get('poll_interval_seconds'),
            'offline_grace_checks': raw_trigger.get('offline_grace_checks'),
            'online_grace_checks': raw_trigger.get('online_grace_checks'),
            'respect_schedule': raw_trigger.get('respect_schedule', True),
            'schedule': deepcopy(raw_trigger.get('schedule') or []),
            'profile_actions': deepcopy(raw_trigger.get('profile_actions') or []),
        }
        if raw_trigger.get('id') is not None:
            trigger['id'] = raw_trigger.get('id')
        if raw_trigger.get('created_at') is not None:
            trigger['created_at'] = raw_trigger.get('created_at')
        if raw_trigger.get('updated_at') is not None:
            trigger['updated_at'] = raw_trigger.get('updated_at')
        IP_TRIGGERS.append(trigger)
    for orig in data.get('devices', []):
        dev = json.loads(json.dumps(orig))
        _coerce_device_types(dev)
        _parse_device_schedule(dev)
        if 'categories' in dev:
            dev['categories'] = sorted(dev['categories'])
        if 'cooldown_group' in dev:
            dev['cooldown_group'] = _canonicalize_cooldown_group(dev.get('cooldown_group'))
        if dev.get('type') in ('sensor', 'touch'):
            dev['force_rearm'] = bool(dev.get('force_rearm'))
        else:
            dev.pop('cooldown_group', None)
            dev.pop('force_rearm', None)
        if dev.get('type') == 'relay':
            dev['strobe_enabled'], dev['strobe_rate'] = _normalize_strobe_settings(
                'relay', dev
            )
        else:
            dev.pop('strobe_enabled', None)
            dev.pop('strobe_rate', None)
        if 'enabled' not in dev:
            dev['enabled'] = True
        DEVICES.append(dev)
    for screen_profile in _normalize_i2c_screens(SETTINGS.get('i2c_screens')):
        _assign_i2c_screen_category(screen_profile)
    notify_ip_triggers_updated()
    setup_pins()
    _build_schedule_heap()

def export_config() -> Dict[str, Any]:
    """Return current database contents in config.json format."""
    with app.app_context():
        data = {
            'interfaces': {},
            'devices': [],
            'settings': {},
            'categories': [],
            'ip_access': {
                'allow': list(IP_ALLOWLIST),
                'block': list(IP_BLOCKLIST),
            },
        }

        for iface in Interface.query.all():
            iface_cfg = {'type': iface.type}
            if iface.bus is not None:
                iface_cfg['bus'] = iface.bus
            if iface.address is not None:
                iface_cfg['address'] = iface.address
            if iface.mux_interface is not None:
                iface_cfg['mux_interface'] = iface.mux_interface
            if iface.mux_channel is not None:
                iface_cfg['mux_channel'] = iface.mux_channel
            if iface.serial_port is not None:
                iface_cfg['serial_port'] = iface.serial_port
            if iface.ip is not None:
                iface_cfg['ip'] = iface.ip
            if iface.token is not None:
                iface_cfg['token'] = iface.token
            data['interfaces'][iface.name] = iface_cfg

        data['categories'] = [
            c.name for c in Category.query.order_by(Category.name).all()
        ]
        for protected_name in reversed(PROTECTED_CATEGORIES):
            if protected_name not in data['categories']:
                data['categories'].insert(0, protected_name)

        for s in Setting.query.all():
            if s.key in (
                'ip_allow',
                'ip_block',
                'sequence_categories',
                'sequences',
            ):
                continue
            if s.key in JSON_MAPPING_SETTINGS | JSON_OBJECT_SETTINGS:
                try:
                    data['settings'][s.key] = json.loads(s.value)
                except Exception:
                    data['settings'][s.key] = {}
                continue
            try:
                val = float(s.value)
                if val.is_integer():
                    val = int(val)
                data['settings'][s.key] = val
            except (TypeError, ValueError):
                data['settings'][s.key] = s.value

        for d in Device.query.all():
            dev = {
                'interface': d.interface_name,
                'pin': d.pin,
                'name': d.name,
                'type': d.type,
                'schedule': [_fmt_schedule(s) for s in (d.schedule or [])],
                'categories': sorted(c.name for c in d.categories),
            }
            if d.group:
                dev['group'] = d.group
            if d.cooldown_group:
                dev['cooldown_group'] = d.cooldown_group
            if d.value is not None:
                dev['value'] = d.value
            if d.active_low is not None:
                dev['active_low'] = d.active_low
            if d.pull is not None:
                dev['pull'] = d.pull
            if d.timer is not None:
                dev['timer'] = d.timer
            if d.timer_on is not None:
                dev['timer_on'] = d.timer_on
            if d.timer_off is not None:
                dev['timer_off'] = d.timer_off
            if d.debounce is not None:
                dev['debounce'] = d.debounce
            if d.short_triggers:
                dev['short_triggers'] = d.short_triggers
            if getattr(d, 'short_triggers_on', None):
                dev['short_triggers_on'] = d.short_triggers_on
            if getattr(d, 'short_triggers_off', None):
                dev['short_triggers_off'] = d.short_triggers_off
            if d.strobe_enabled is not None:
                dev['strobe_enabled'] = d.strobe_enabled
            if d.strobe_rate is not None:
                dev['strobe_rate'] = d.strobe_rate
            if d.auto_off_enabled is not None:
                dev['auto_off_enabled'] = d.auto_off_enabled
            if d.auto_off_ms is not None:
                dev['auto_off_ms'] = d.auto_off_ms
            if d.touch_sensitivity is not None:
                dev['touch_sensitivity'] = d.touch_sensitivity
            if d.sensor_threshold is not None:
                dev['sensor_threshold'] = d.sensor_threshold
            if d.touch_on_threshold is not None:
                dev['touch_on_threshold'] = d.touch_on_threshold
            if d.touch_off_threshold is not None:
                dev['touch_off_threshold'] = d.touch_off_threshold
            if d.use_ema is not None:
                dev['use_ema'] = d.use_ema
            if d.force_rearm is not None:
                dev['force_rearm'] = d.force_rearm
            if d.pwm_duty is not None:
                dev['pwm_duty'] = d.pwm_duty
            if d.angle is not None:
                dev['angle'] = d.angle
            if d.enabled is not None:
                dev['enabled'] = d.enabled
            data['devices'].append(dev)

        data['ip_triggers'] = []
        for trig in IpTrigger.query.order_by(IpTrigger.name).all():
            entry: Dict[str, Any] = {
                'id': trig.id,
                'name': trig.name,
                'label': trig.label,
                'ip_address': trig.ip_address,
                'device_id': trig.device_id,
                'online_action': deepcopy(trig.online_action) if trig.online_action else {},
                'offline_action': deepcopy(trig.offline_action) if trig.offline_action else {},
                'poll_interval_seconds': trig.poll_interval_seconds,
                'offline_grace_checks': trig.offline_grace_checks,
                'online_grace_checks': trig.online_grace_checks,
                'respect_schedule': trig.respect_schedule,
                'schedule': deepcopy(trig.schedule) if trig.schedule else [],
                'profile_actions': [
                    {
                        'profile_id': mapping.profile_id,
                        'profile_name': mapping.profile.name if mapping.profile else None,
                        'device_id': mapping.device_id,
                        'online_action': deepcopy(mapping.online_action) if mapping.online_action else {},
                        'offline_action': deepcopy(mapping.offline_action) if mapping.offline_action else {},
                    }
                    for mapping in (trig.profile_actions or [])
                ],
            }
            if trig.created_at is not None:
                entry['created_at'] = trig.created_at
            if trig.updated_at is not None:
                entry['updated_at'] = trig.updated_at
            data['ip_triggers'].append(entry)

        data['sequence_categories'] = SEQUENCE_CATEGORIES
        data['sequences'] = SEQUENCES
        data['sequence_groups'] = SEQUENCE_GROUPS
        _sanitize_types(data)
        return data

def _ensure_message_endpoint_column(engine) -> None:
    """Add ``message.endpoint_path`` if an older database is missing it."""

    try:
        inspector = sqlalchemy.inspect(engine)
    except Exception:  # pragma: no cover - defensive guard
        return

    if not inspector.has_table('message'):
        return

    columns = {col['name'] for col in inspector.get_columns('message')}
    if 'endpoint_path' in columns:
        return

    log.info('Adding missing message.endpoint_path column')
    try:
        with engine.begin() as conn:
            conn.execute(sqlalchemy.text('ALTER TABLE message ADD COLUMN endpoint_path VARCHAR(255)'))
            conn.execute(sqlalchemy.text("UPDATE message SET endpoint_path = '/messages/reels/' || slug"))
            conn.execute(
                sql_text(
                    'CREATE UNIQUE INDEX IF NOT EXISTS ix_message_endpoint_path ON message(endpoint_path)'
                )
            )
    except sqlalchemy.exc.OperationalError as exc:  # pragma: no cover - defensive
        log.warning('Failed to add message.endpoint_path column: %s', exc)


def _ensure_device_force_rearm_column(engine) -> None:
    """Add ``device.force_rearm`` if the database predates the column."""

    try:
        inspector = sqlalchemy.inspect(engine)
    except Exception:  # pragma: no cover - defensive guard
        return

    if not inspector.has_table('device'):
        return

    columns = {col['name'] for col in inspector.get_columns('device')}
    if 'force_rearm' in columns:
        return

    log.info('Adding missing device.force_rearm column')
    try:
        with engine.begin() as conn:
            conn.execute(sqlalchemy.text('ALTER TABLE device ADD COLUMN force_rearm BOOLEAN'))
    except sqlalchemy.exc.OperationalError as exc:  # pragma: no cover - defensive
        log.warning('Failed to add device.force_rearm column: %s', exc)




def _ensure_interface_mux_columns(engine) -> None:
    """Add ``interface.mux_interface`` and ``interface.mux_channel`` if missing."""

    try:
        inspector = sqlalchemy.inspect(engine)
    except Exception:  # pragma: no cover - defensive guard
        return

    if not inspector.has_table('interface'):
        return

    columns = {col['name'] for col in inspector.get_columns('interface')}
    try:
        with engine.begin() as conn:
            if 'mux_interface' not in columns:
                log.info('Adding missing interface.mux_interface column')
                conn.execute(sqlalchemy.text('ALTER TABLE interface ADD COLUMN mux_interface VARCHAR(50)'))
            if 'mux_channel' not in columns:
                log.info('Adding missing interface.mux_channel column')
                conn.execute(sqlalchemy.text('ALTER TABLE interface ADD COLUMN mux_channel INTEGER'))
    except sqlalchemy.exc.OperationalError as exc:  # pragma: no cover - defensive
        log.warning('Failed to add interface mux columns: %s', exc)

def init_db(app: Flask) -> None:
    """Create database tables and import config.json if empty."""
    with app.app_context():
        # Avoid race conditions when multiple workers start at once by
        # creating tables only if they do not already exist
        # SQLAlchemy 2.x removed Engine.has_table().
        # Use inspector.has_table() for version compatibility.
        inspector = sqlalchemy.inspect(db.engine)
        if not inspector.has_table('device') or not inspector.has_table('lock'):
            db.create_all()
        _ensure_message_endpoint_column(db.engine)
        _ensure_device_force_rearm_column(db.engine)
        _ensure_interface_mux_columns(db.engine)
        ensure_strobe_columns(db.engine)
        ensure_auto_off_columns(db.engine)
        ensure_ip_trigger_table(db.engine)
        ensure_profile_tables(db.engine)
        ensure_user_password_bootstrap_flag(db.engine)
        missing_categories = [
            name for name in PROTECTED_CATEGORIES
            if not Category.query.filter_by(name=name).first()
        ]
        if missing_categories:
            for name in missing_categories:
                db.session.add(Category(name=name))
            db.session.commit()
        if not Role.query.filter_by(name='admin').first():
            admin_role = Role(name='admin')
            db.session.add(admin_role)
            db.session.commit()
        else:
            admin_role = Role.query.filter_by(name='admin').first()
        if not User.query.filter_by(username='admin').first():
            admin_user = User(
                username='admin',
                password_hash='',
                password_bootstrap_complete=False,
            )
            admin_user.role = admin_role
            db.session.add(admin_user)
            db.session.commit()

        from homeauto.routes.messages.templates import init_message_templates
        init_message_templates()

        try:
            count = Interface.query.count()
        except sqlalchemy.exc.OperationalError:
            db.drop_all()
            db.create_all()
            count = 0
        cfg_path = Path(app.config['CFG_FILE'])
        if count == 0 and cfg_path.exists():
            raw = json.loads(cfg_path.read_text())
            _sanitize_types(raw)
            for name, iface in raw.get('interfaces', {}).items():
                t = iface.get('type')
                if isinstance(t, str):
                    if t.lower() == 'mcp':
                        iface['type'] = 'MCP23017'
                    elif t.lower() == 'gpio':
                        iface['type'] = 'GPIO'
                db.session.add(Interface(
                    name=name,
                    type=iface.get('type'),
                    bus=iface.get('bus'),
                    address=iface.get('address'),
                    mux_interface=iface.get('mux_interface'),
                    mux_channel=iface.get('mux_channel'),
                    serial_port=iface.get('serial_port'),
                    ip=iface.get('ip'),
                    token=iface.get('token'),
                ))
            for cname in raw.get('categories', []):
                if not Category.query.filter_by(name=cname).first():
                    db.session.add(Category(name=cname))
            for name in PROTECTED_CATEGORIES:
                if not Category.query.filter_by(name=name).first():
                    db.session.add(Category(name=name))
            with DB_WRITE_LOCK:
                attempts = 0
                ip_cfg = raw.get('ip_access', {})
                while True:
                    try:
                        for k, v in raw.get('settings', {}).items():
                            db.session.merge(Setting(key=k, value=str(v)))
                        db.session.merge(
                            Setting(
                                key='sequence_categories',
                                value=json.dumps(raw.get('sequence_categories', [])),
                            )
                        )
                        db.session.merge(
                            Setting(
                                key='sequences',
                                value=json.dumps(raw.get('sequences', [])),
                            )
                        )
                        db.session.merge(
                            Setting(
                                key='ip_allow',
                                value=json.dumps(ip_cfg.get('allow', [])),
                            )
                        )
                        db.session.merge(
                            Setting(
                                key='ip_block',
                                value=json.dumps(ip_cfg.get('block', [])),
                            )
                        )
                        db.session.commit()
                        break
                    except IntegrityError:
                        db.session.rollback()
                        attempts += 1
                        if attempts >= 3:
                            log.warning("init_db settings insert failed; giving up after %s attempts", attempts)
                            break
                        time.sleep(0.1)
            settings = raw.get('settings', {})
            ip_cfg = raw.get('ip_access', {})
            if {'ip_allow', 'ip_block'} & settings.keys() and (
                ip_cfg.get('allow') or ip_cfg.get('block')
            ):
                log.warning(
                    "ip_allow/ip_block found in both 'settings' and 'ip_access'; using 'ip_access' values"
                )
            legacy_allow = settings.get('ip_allow', [])
            legacy_block = settings.get('ip_block', [])
            for k, v in settings.items():
                if k in ('ip_allow', 'ip_block'):
                    continue
                db.session.add(Setting(key=k, value=str(v)))
            db.session.add(Setting(key='sequence_categories', value=json.dumps(raw.get('sequence_categories', []))))
            db.session.add(Setting(key='sequences', value=json.dumps(raw.get('sequences', []))))
            allow_vals = ip_cfg.get('allow', legacy_allow or [])
            block_vals = ip_cfg.get('block', legacy_block or [])
            db.session.add(Setting(key='ip_allow', value=json.dumps(allow_vals)))
            db.session.add(Setting(key='ip_block', value=json.dumps(block_vals)))
            db.session.commit()
            
            for dev in raw.get('devices', []):
                _coerce_device_types(dev)
                d_obj = Device(
                    interface_name=dev['interface'],
                    pin=dev['pin'],
                    name=dev['name'],
                    type=dev['type'],
                    group=dev.get('group'),
                    value=dev.get('value'),
                    timer=dev.get('timer'),
                    timer_on=dev.get('timer_on'),
                    timer_off=dev.get('timer_off'),
                    auto_off_enabled=dev.get('auto_off_enabled'),
                    auto_off_ms=dev.get('auto_off_ms'),
                    active_low=dev.get('active_low'),
                    schedule=dev.get('schedule'),
                    debounce=dev.get('debounce'),
                    short_triggers=dev.get('short_triggers'),
                    short_triggers_on=dev.get('short_triggers_on'),
                    short_triggers_off=dev.get('short_triggers_off'),
                    touch_sensitivity=dev.get('touch_sensitivity'),
                    sensor_threshold=dev.get('sensor_threshold'),
                    touch_on_threshold=dev.get('touch_on_threshold'),
                    touch_off_threshold=dev.get('touch_off_threshold'),
                    use_ema=dev.get('use_ema'),
                    force_rearm=dev.get('force_rearm'),
                    enabled=dev.get('enabled', True),
                )
                db.session.add(d_obj)
                
                for cname in dev.get('categories', []):
                    cat = Category.query.filter_by(name=cname).first()
                    if not cat:
                        cat = Category(name=cname)
                        db.session.add(cat)
                    d_obj.categories.append(cat)
            attempts = 0
            while True:
                try:
                    db.session.commit()
                    break
                except IntegrityError:
                    db.session.rollback()
                    attempts += 1
                    if attempts >= 3:
                        log.warning("init_db device insert failed; giving up after %s attempts", attempts)
                        break
                    time.sleep(0.1)

            # Ensure default admin user has write access to all devices.
            admin_user = User.query.filter_by(username='admin').first()
            if admin_user and not admin_user.device_permissions:
                for d in Device.query.all():
                    db.session.add(UserDeviceAccess(user_id=admin_user.id, device_id=d.id, can_write=True))
                db.session.commit()


def setup_pin(dev: Dict[str, Any]) -> None:
    iface = INTERFACES.get(dev['interface'])
    route_ctx: Dict[str, int | None] | None = None
    if not iface:
        log.warning('Skipping setup for missing interface %s', dev['interface'])
        return
    if iface['type'] in {'MCP23017', 'PCA9685'}:
        iface, route_ctx = _i2c_context_for_interface(dev['interface'])
    pin = dev['pin']
    log.debug('Setting up pin %s on interface %s type=%s', pin, dev['interface'], iface['type'])

    if iface['type'] == 'GPIO':
        if dev['type'] in ('i2c', 'servo', 'spi'):
            log.debug(
                'Skipping GPIO setup for bus pin %s (%s)',
                pin,
                dev['type'],
            )
            return
        direction = 'out' if dev['type'] == 'relay' else 'in'
        pull = (dev.get('pull') or 'up') if dev['type'] in ('sensor', 'touch') else None
        try:
            log.debug('Configuring GPIO pin %s direction %s', pin, direction)
            _export_gpio(pin, direction, pull)
            if dev['type'] == 'relay':
                val = int(dev.get('value') or 0)
                val = _logical_to_physical(val, dev)
                subprocess.run(
                    ['gpio', 'write', str(pin), str(val)],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                log.debug('Initial GPIO %s value %s', pin, val)
        except Exception as e:
            log.warning('GPIO setup fail: %s', e)
    elif iface['type'] == 'MCP23017':
        m = _get_mcp(route_ctx or {}, iface['address'])
        direction = 1 if dev['type'] != 'relay' else 0
        pull = (dev.get('pull') or 'up') if dev['type'] in ('sensor', 'touch') else None
        m.setup(pin, direction, pull)
        if dev['type'] == 'relay':
            val = int(dev.get('value') or 0)
            val = _logical_to_physical(val, dev)
            m.write(pin, val)
            log.debug('Initial MCP %s value %s', pin, val)
    elif iface['type'] == 'PCA9685':
        p = _get_pca(route_ctx or {}, iface['address'])
        p.setup(pin)
    elif iface['type'] == 'ESP32':
        mode = 'OUTPUT' if dev['type'] == 'relay' else 'INPUT'
        payload = {'action': 'setup', 'pin': pin, 'mode': mode, 'token': iface.get('token')}
        try:
            _esp32_rpc(iface, payload)
        except Exception as e:
            log.warning('ESP32 setup fail: %s', e)
    else:
        raise ValueError(f"Unknown interface type {iface['type']}")

    if dev.get('type') == 'relay':
        try:
            requested = int(dev.get('value', 0))
        except (TypeError, ValueError):  # pragma: no cover - defensive
            requested = 0
        if dev.get('strobe_enabled') and requested:
            _apply_strobe_runtime(dev, requested, force_write=True)
        else:
            _stop_strobe(dev)
            if requested:
                write_pin(dev, requested)
            else:
                PIN_STATE[(dev['interface'], dev['pin'])] = 0
    else:
        _stop_strobe(dev)

def setup_pins()->None:
    log.debug('Setting up %d pins', len(DEVICES))
    for d in DEVICES:
        setup_pin(d)
    log.debug('Pin setup complete')

# ── Pin I/O dispatchers ───────────────────────────────────────────────
I2C_CACHE_KEY = Tuple[int, int | None, int | None, int]
MCP_OBJS: Dict[I2C_CACHE_KEY, MCP] = {}
PCA_OBJS: Dict[I2C_CACHE_KEY, PCA9685] = {}
OLED_WIDTH = 128
OLED_HEIGHT = 64
OLED_PAGES = OLED_HEIGHT // 8

def _oled_dependencies_available() -> bool:
    return importlib.util.find_spec('PIL') is not None

def _oled_parse_address(addr: int | str) -> int:
    if isinstance(addr, str):
        addr = addr.strip()
        return int(addr, 16 if addr.lower().startswith('0x') else 10)
    return int(addr)

def _oled_rasterize_image(image: Any) -> bytes:
    buffer = bytearray()
    for page in range(OLED_PAGES):
        for x in range(OLED_WIDTH):
            byte = 0
            for bit in range(8):
                y_pos = page * 8 + bit
                if y_pos >= OLED_HEIGHT:
                    continue
                if image.getpixel((x, y_pos)):
                    byte |= 1 << bit
            buffer.append(byte)
    return bytes(buffer)


def _oled_measure_line_width(draw: Any, font: Any, text: str) -> int:
    bbox = draw.textbbox((0, 0), text, font=font)
    return max(0, bbox[2] - bbox[0])


def render_static_frame(message: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new('1', (OLED_WIDTH, OLED_HEIGHT))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    lines = [line for line in message.splitlines() if line.strip()] or [message]
    line_height = max(8, font.getbbox('A')[3] + 2)
    y = 0
    for line in lines:
        if y >= OLED_HEIGHT:
            break
        draw.text((0, y), line, font=font, fill=255)
        y += line_height
    return _oled_rasterize_image(image)


def render_scroll_frames(message: str, pause_frames: int = 8) -> List[bytes]:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new('1', (OLED_WIDTH, OLED_HEIGHT))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    text = (message or '').strip()
    if not text:
        return [render_static_frame('')]

    text_width = _oled_measure_line_width(draw, font, text)
    if text_width <= OLED_WIDTH:
        return [render_static_frame(text)]

    gap = 16
    frames: List[bytes] = []
    for offset in range(0, text_width + gap):
        frame_img = Image.new('1', (OLED_WIDTH, OLED_HEIGHT))
        frame_draw = ImageDraw.Draw(frame_img)
        frame_draw.text((-offset, 0), text, font=font, fill=255)
        frame_draw.text((text_width + gap - offset, 0), text, font=font, fill=255)
        frames.append(_oled_rasterize_image(frame_img))
    if pause_frames > 0 and frames:
        frames.extend([frames[0]] * pause_frames)
    return frames or [render_static_frame(text)]


def _oled_render_frames(message: str, profile: Mapping[str, Any] | None = None) -> List[bytes]:
    profile = profile or {}
    mode = str(profile.get('mode') or 'static').strip().lower()
    pause = float(profile.get('pause') or 0.75)
    pause_frames = max(0, int(pause / max(0.01, float(profile.get('speed') or 0.08))))
    if mode == 'scroll':
        return render_scroll_frames(message, pause_frames=pause_frames)
    return [render_static_frame(message)]


def _oled_write_payload(bus: Any, address: int, payload: bytes) -> None:
    bus.write_byte_data(address, 0x00, 0x21)
    bus.write_byte_data(address, 0x00, 0x00)
    bus.write_byte_data(address, 0x00, OLED_WIDTH - 1)
    bus.write_byte_data(address, 0x00, 0x22)
    bus.write_byte_data(address, 0x00, 0x00)
    bus.write_byte_data(address, 0x00, OLED_PAGES - 1)
    for i in range(0, len(payload), 16):
        bus.write_i2c_block_data(address, 0x40, list(payload[i:i + 16]))


def _oled_send_frame(route: Mapping[str, Any], addr: int | str, payload: bytes) -> None:
    address = _oled_parse_address(addr)

    def _send(bus: Any) -> None:
        init_cmds = [
            0xAE, 0xD5, 0x80, 0xA8, OLED_HEIGHT - 1,
            0xD3, 0x00, 0x40, 0x8D, 0x14,
            0x20, 0x00, 0xA1, 0xC8, 0xDA, 0x12,
            0x81, 0xCF, 0xD9, 0xF1, 0xDB, 0x40,
            0xA4, 0xA6, 0xAF,
        ]
        for cmd in init_cmds:
            bus.write_byte_data(address, 0x00, cmd)
        _oled_write_payload(bus, address, payload)

    I2C_TRANSPORT.with_device(route, _send)


OLED_FRAME_JOBS: Dict[str, Dict[str, Any]] = {}
OLED_FRAME_JOBS_LOCK = threading.RLock()
OLED_FRAME_WORKER_THREAD: threading.Thread | None = None
OLED_FRAME_WORKER_WAKE = threading.Event()


def _oled_send_message(route: Mapping[str, Any], addr: int | str, message: str, profile: Mapping[str, Any] | None = None) -> None:
    if not _oled_dependencies_available():
        log.warning('Pillow missing; skipping OLED update')
        return
    frames = _oled_render_frames(message, profile)
    if not frames:
        return
    _oled_send_frame(route, addr, frames[0])


def _ensure_oled_frame_worker() -> None:
    global OLED_FRAME_WORKER_THREAD
    if OLED_FRAME_WORKER_THREAD and OLED_FRAME_WORKER_THREAD.is_alive():
        return

    def _worker() -> None:
        while True:
            with OLED_FRAME_JOBS_LOCK:
                jobs = list(OLED_FRAME_JOBS.values())
            if not jobs:
                OLED_FRAME_WORKER_WAKE.wait(timeout=1.0)
                OLED_FRAME_WORKER_WAKE.clear()
                continue
            for job in jobs:
                frames = job.get('frames') or []
                if not frames:
                    continue
                idx = int(job.get('index', 0)) % len(frames)
                _oled_send_frame(job['route'], job['address'], frames[idx])
                next_idx = (idx + 1) % len(frames)
                if next_idx == 0 and len(frames) > 1 and int(job.get('loop', 1)) > 0:
                    job['loop'] = int(job['loop']) - 1
                    if int(job['loop']) <= 0:
                        with OLED_FRAME_JOBS_LOCK:
                            OLED_FRAME_JOBS.pop(str(job.get('id')), None)
                        continue
                job['index'] = next_idx
                if len(frames) == 1:
                    time.sleep(0.25)
                else:
                    time.sleep(max(0.01, float(job.get('speed', 0.08))))

    OLED_FRAME_WORKER_THREAD = threading.Thread(target=_worker, daemon=True, name='oled-frame-worker')
    OLED_FRAME_WORKER_THREAD.start()


def _oled_assign_frames_to_screen(profile: Mapping[str, Any], message: str) -> None:
    frames = _oled_render_frames(message, profile)
    loop = int(profile.get('loop', 1) or 1)
    if loop == 0:
        loop = 1
    with OLED_FRAME_JOBS_LOCK:
        job_id = str(profile.get('id') or uuid.uuid4().hex)
        OLED_FRAME_JOBS[job_id] = {
            'id': job_id,
            'route': normalize_i2c_route(profile),
            'address': profile['address'],
            'frames': frames,
            'index': 0,
            'speed': float(profile.get('speed') or 0.08),
            'loop': loop,
        }
    OLED_FRAME_WORKER_WAKE.set()
    _ensure_oled_frame_worker()

def _esp32_rpc(iface: Dict[str, Any], payload: Dict[str, Any]) -> Any:
    """Send a JSON request to an ESP32 interface."""
    from urllib import request as urlrequest
    from urllib import error as urlerror
    if not iface.get('ip'):
        log.warning('ESP32 RPC skipped; IP unknown')
        return None
    url = f"http://{iface['ip']}:8266/pin"
    data = json.dumps(payload).encode()
    req = urlrequest.Request(url, data=data, headers={'Content-Type': 'application/json'})
    try:
        with urlrequest.urlopen(req, timeout=2) as resp:
            body = resp.read()
            if body:
                try:
                    return json.loads(body.decode())
                except Exception:
                    return None
    except (urlerror.HTTPError, urlerror.URLError) as e:
        log.warning('ESP32 RPC failed for %s: %s', iface.get('ip'), e)
        iface['ip'] = None
        return None
    return None



def _i2c_route_for_interface(interface_name: str) -> Dict[str, int | None]:
    iface = INTERFACES[interface_name]
    return normalize_i2c_route(iface, interfaces=INTERFACES, interface_name=interface_name)


def _i2c_context_for_interface(interface_name: str) -> tuple[Dict[str, Any], Dict[str, int | None]]:
    iface = INTERFACES[interface_name]
    return iface, _i2c_route_for_interface(interface_name)


def _get_mcp(route: Mapping[str, Any], addr: int | str) -> MCP:
    """Return cached MCP object, accepting hex string addresses."""
    if isinstance(addr, str):
        addr = int(addr, 16)
    normalized = I2C_TRANSPORT.normalize_route(route)
    key = (normalized['bus'], normalized.get('mux_addr'), normalized.get('channel'), addr)
    if key not in MCP_OBJS:
        MCP_OBJS[key] = MCP(normalized, addr)
    return MCP_OBJS[key]

def _get_pca(route: Mapping[str, Any], addr: int | str) -> PCA9685:
    """Return cached PCA9685 object, accepting hex string addresses."""
    if isinstance(addr, str):
        addr = int(addr, 16)
    normalized = I2C_TRANSPORT.normalize_route(route)
    key = (normalized['bus'], normalized.get('mux_addr'), normalized.get('channel'), addr)
    if key not in PCA_OBJS:
        PCA_OBJS[key] = PCA9685(normalized, addr)
    return PCA_OBJS[key]

def _logical_to_physical(value: int, device: Dict[str, Any]) -> int:
    """Convert a logical state to the physical level for a device.

    Devices may be configured as ``active_low`` which inverts the expected
    relationship between logical and physical levels.  Using XOR keeps the
    mapping symmetrical with :func:`_physical_to_logical`.
    """

    return int(value) ^ int(device.get("active_low", False))


def _physical_to_logical(level: int, device: Dict[str, Any]) -> int:
    """Convert a physical pin level to the logical state for a device."""
    # Ensure downstream code only sees canonical 0/1 values.
    # Using XOR with ``active_low`` flips the level when needed.  Wrapping the
    # result in a boolean cast guards against scenarios where ``level`` might
    # be something other than 0/1 (e.g. noisy analog reads or stray values).
    return 1 if (int(level) ^ int(device.get("active_low", False))) else 0

setup_pins()

def read_pins(interface_name: str, pins: List[int]) -> Dict[int, Optional[int]]:
    """Return raw levels for ``pins`` on ``interface_name``.

    The returned dictionary maps each pin number to the unprocessed value
    reported by the interface. Interfaces that support bulk reads perform a
    single hardware transaction while others fall back to individual reads.
    Failed reads are represented by ``None``.
    """
    iface = INTERFACES[interface_name]
    route_ctx: Dict[str, int | None] | None = None
    if iface['type'] in {'MCP23017', 'PCA9685'}:
        iface, route_ctx = _i2c_context_for_interface(interface_name)
    sensor_log.debug(
        "Batch reading pins %s on %s (%s)", pins, interface_name, iface["type"]
    )
    vals: Dict[int, Optional[int]] = {}
    if iface["type"] == "GPIO":
        for p in pins:
            vals[p] = _gpio_get(interface_name, p)
    elif iface["type"] == "MCP23017":
        m = _get_mcp(route_ctx or {}, iface["address"])
        for p in pins:
            try:
                vals[p] = m.read(p)
            except Exception:
                sensor_log.exception(
                    "Failed MCP23017 read interface=%s pin=%s",
                    interface_name,
                    p,
                )
                vals[p] = 0
    elif iface["type"] == "PCA9685":
        for p in pins:
            vals[p] = PIN_STATE.get((interface_name, p), 0)
    elif iface["type"] == "ESP32":
        for p in pins:
            resp = _esp32_rpc(
                iface, {"action": "read", "pin": p, "token": iface.get("token")}
            )
            vals[p] = resp.get("value", 0) if isinstance(resp, dict) else 0
    else:
        for p in pins:
            dev = {"interface": interface_name, "pin": p}
            try:
                vals[p] = read_pin(dev)
            except Exception:
                vals[p] = None
    return vals

def read_pin(dev:Dict[str,Any])->int:
    iface=INTERFACES[dev['interface']]
    route_ctx: Dict[str, int | None] | None = None
    if iface['type'] in {'MCP23017', 'PCA9685'}:
        iface, route_ctx = _i2c_context_for_interface(dev['interface'])
    pin=dev['pin']
    sensor_log.debug('Reading pin %s on %s (%s)', pin, dev['interface'], iface['type'])
    try:
        if iface['type'] == 'GPIO':
            raw = _gpio_get(dev['interface'], pin)
        elif iface['type'] == 'MCP23017':
            m = _get_mcp(route_ctx or {}, iface['address'])
            raw = m.read(pin)
        elif iface['type'] == 'PCA9685':
            # Reading back is not supported; return last written value
            raw = PIN_STATE.get((dev['interface'], pin), 0)
        elif iface['type'] == 'ESP32':
            resp = _esp32_rpc(iface, {'action': 'read', 'pin': pin, 'token': iface.get('token')})
            raw = resp.get('value', 0) if isinstance(resp, dict) else 0
        else:
            raise ValueError(f"Unknown interface type {iface['type']}")
    except Exception:
        # Provide detailed context when a read fails to aid debugging
        sensor_log.exception(
            'Failed to read pin interface=%s type=%s pin=%s',
            dev['interface'],
            iface.get('type'),
            pin,
        )
        raise
    val = _physical_to_logical(raw, dev)
    sensor_log.debug('Read pin %s on %s raw %s -> %s', pin, iface['type'], raw, val)
    start = time.monotonic()
    sensor_log.debug('Waiting for CFG_LOCK in read_pin')
    with CFG_LOCK:
        waited = time.monotonic() - start
        sensor_log.debug('Acquired CFG_LOCK in read_pin after %.6f s', waited)
        PIN_STATE[(dev['interface'], pin)] = val
        sensor_log.debug('PIN_STATE[%s,%s]=%s', dev['interface'], pin, val)
    sensor_log.debug('Released CFG_LOCK in read_pin after %.6f s', time.monotonic() - start)
    return val

def read_dht22(dev: Dict[str, Any]) -> Dict[str, float] | None:
    """Read a DHT22 sensor and return temperature (F) and humidity."""
    iface = INTERFACES[dev['interface']]
    pin = dev['pin']
    temp_c = hum = None
    log.debug('Reading DHT22 on %s pin %s', iface['type'], pin)
    try:
        if iface['type'] == 'ESP32':
            resp = _esp32_rpc(iface, {'action': 'dht22', 'pin': pin, 'token': iface.get('token')})
            if isinstance(resp, dict):
                temp_c = resp.get('temperature')
                hum = resp.get('humidity')
        elif iface['type'] == 'GPIO':
            script = Path(__file__).parent / 'tools' / 'read_dht22.py'
            cp = subprocess.run([sys.executable, str(script), str(pin)], capture_output=True, text=True)
            if cp.returncode == 0 and ',' in cp.stdout:
                tc, hu = cp.stdout.strip().split(',', 1)
                temp_c = float(tc)
                hum = float(hu)
    except Exception as e:
        log.warning('DHT22 read fail: %s', e)
    if temp_c is None or hum is None:
        return None
    return {'temperature_f': temp_c * 9 / 5 + 32, 'humidity': hum}

def write_pin(dev:Dict[str,Any],val:int)->None:
    iface=INTERFACES[dev['interface']]
    route_ctx: Dict[str, int | None] | None = None
    if iface['type'] in {'MCP23017', 'PCA9685'}:
        iface, route_ctx = _i2c_context_for_interface(dev['interface'])
    pin=dev['pin']
    actual = _logical_to_physical(val, dev)
    log.debug(
        "    write_pin pin=%s logical=%s active_low=%s → actual=%s",
        dev["pin"], val, dev.get("active_low"), actual,
    )
    log.debug('Writing pin %s on %s', pin, iface['type'])
    if iface['type'] == 'GPIO':
        _gpio_set(dev['interface'], pin, actual)
    elif iface['type'] == 'MCP23017':
        m = _get_mcp(route_ctx or {}, iface['address'])
        m.write(pin, actual)
    elif iface['type'] == 'PCA9685':
        p = _get_pca(route_ctx or {}, iface['address'])
        if dev.get('angle') is not None:
            angle = dev.get('angle', 0) if val else 0
            p.write_angle(pin, angle)
        else:
            duty = dev.get('pwm_duty', 0) if val else 0
            p.write_duty(pin, duty)
    elif iface['type'] == 'ESP32':
        _esp32_rpc(iface, {'action': 'write', 'pin': pin, 'value': actual, 'token': iface.get('token')})
    else:
        raise ValueError(f"Unknown interface type {iface['type']}")
    with CFG_LOCK:
        PIN_STATE[(dev['interface'], pin)] = val
    log.debug('Wrote %s to pin %s on %s', val, pin, iface['type'])
    log.debug('PIN_STATE[%s,%s]=%s', dev['interface'], pin, val)

def init_pin_states() -> None:
    """Populate PIN_STATE with the current levels for all devices."""
    for d in DEVICES:
        if d['type'] != 'dht22':
            try:
                PIN_STATE[(d['interface'], d['pin'])] = read_pin(d)
            except Exception as e:
                log.warning('read_pin fail: %s', e)
                PIN_STATE[(d['interface'], d['pin'])] = 0

init_pin_states()

def force_pin_states() -> None:
    """Force pin modes and output levels to match configuration."""
    log.info('Forcing pin states to configured values')
    setup_pins()
    for d in DEVICES:
        if d.get('type') == 'relay':
            try:
                _apply_strobe_runtime(d, int(d.get('value', 0)), force_write=True)
            except Exception as e:
                log.warning('Force write failed for %s:%s: %s', d['interface'], d['pin'], e)
    init_pin_states()

def reset_extender_pins() -> None:
    """Reset all MCP23017 extender pins and reinitialize configuration."""
    log.info('Resetting MCP23017 extenders')
    for m in MCP_OBJS.values():
        bus = getattr(m, 'bus', None)
        if bus is not None:
            try:
                bus.close()
            except Exception as e:
                log.warning('MCP bus close fail: %s', e)

    for bus_num, bus in list(I2C_TRANSPORT._buses.items()):
        if bus is None:
            continue
        try:
            bus.close()
        except Exception as e:
            log.warning('I2C bus close fail (%s): %s', bus_num, e)

    MCP_OBJS.clear()
    I2C_TRANSPORT._buses.clear()
    I2C_TRANSPORT._mux_selected.clear()

    mcp_devices: Dict[str, List[Dict[str, Any]]] = {}
    for dev in DEVICES:
        iface_name = dev.get('interface')
        if not iface_name:
            continue
        iface_cfg = INTERFACES.get(iface_name)
        if iface_cfg and iface_cfg.get('type') == 'MCP23017':
            mcp_devices.setdefault(iface_name, []).append(dev)

    for iface_name, devices in mcp_devices.items():
        iface_cfg = INTERFACES.get(iface_name) or {}
        mux_iface_name = iface_cfg.get('mux_interface')
        mux_channel = iface_cfg.get('mux_channel')
        try:
            _, route_ctx = _i2c_context_for_interface(iface_name)
        except Exception as e:
            log.warning(
                'Failed resolving route context for MCP reset interface=%s mux_interface=%s mux_channel=%s: %s',
                iface_name,
                mux_iface_name,
                mux_channel,
                e,
            )
            continue

        log.info(
            'Resetting MCP interface=%s route=%s mux_interface=%s mux_channel=%s pins=%d',
            iface_name,
            route_ctx,
            mux_iface_name,
            mux_channel,
            len(devices),
        )

        if route_ctx.get('mux_addr') is not None and route_ctx.get('channel') is not None:
            bus_num = int(route_ctx['bus'])
            mux_addr = int(route_ctx['mux_addr'])
            I2C_TRANSPORT._mux_selected.pop((bus_num, mux_addr), None)
            try:
                bus = I2C_TRANSPORT._open_bus(bus_num)
                if bus is None or not I2C_TRANSPORT._select_mux(bus, route_ctx):
                    log.warning(
                        'Failed selecting mux before MCP reset interface=%s route=%s mux_interface=%s mux_channel=%s',
                        iface_name,
                        route_ctx,
                        mux_iface_name,
                        mux_channel,
                    )
                    continue
            except Exception as e:
                log.warning(
                    'Mux pre-select failed for MCP reset interface=%s route=%s mux_interface=%s mux_channel=%s: %s',
                    iface_name,
                    route_ctx,
                    mux_iface_name,
                    mux_channel,
                    e,
                )
                continue

        for dev in devices:
            try:
                m = _get_mcp(route_ctx, iface_cfg['address'])
                m.write(dev['pin'], 0)
            except Exception as e:
                log.warning(
                    'Failed resetting interface=%s pin=%s route=%s mux_interface=%s mux_channel=%s: %s',
                    iface_name,
                    dev.get('pin'),
                    route_ctx,
                    mux_iface_name,
                    mux_channel,
                    e,
                )
    setup_pins()

def add_timer(iface: str, pin: int, minutes: float, new_state: int, force: bool = False) -> None:
    """Schedule a timer for the given pin."""
    now = time.time()
    dur = float(minutes) * 60
    log.debug('Adding timer %s:%s duration=%s state=%s force=%s', iface, pin, dur, new_state, force)
    key = (iface, pin)
    with CFG_LOCK:
        TIMERS[key] = {
            'end': now + dur,
            'state': int(new_state),
            'start': now,
            'duration': dur,
            'force': bool(force),
        }
        if force:
            existing = LOCK_UNTIL.get(key)
            existing_until = existing.get('until', 0) if existing else 0
            until = max(existing_until, now + dur)
            source = existing.get('source') if existing and existing_until >= now + dur else 'timer'
            LOCK_UNTIL[key] = {'until': until, 'source': source}
            state.locks_dirty = True
    state.timers_dirty = True
    evt = {'event': 'timer', 'data': {f"{k[0]}:{k[1]}": v for k, v in TIMERS.items()}}
    scheduler.queue_event(evt)
    if force:
        _queue_lock_snapshot_event()
    if scheduler and has_app_context():
        scheduler.save_timers()
    log.debug('Timer added for %s:%s: %s seconds -> state %s force=%s (total %d timers)', iface, pin, dur, new_state, force, len(TIMERS))
    sched_log('timer added %s:%s end=%s state=%s force=%s', iface, pin, TIMERS[key]['end'], new_state, force)

def set_device_state(dev:Dict[str,Any], val:int, force:bool=False, actor:str='system') -> bool:
    """Set relay state and schedule auto timers if configured.

    Returns ``True`` when applied, or ``False`` when blocked by an active lock.
    """
    log.warning(
        '[TOGGLE ATTEMPT] %s (pin %s) <- %s, current PIN_STATE=%s actor=%s',
        dev.get('name', ''),
        dev['pin'],
        val,
        PIN_STATE.get((dev['interface'], dev['pin'])),
        actor,
    )
    log.debug(
        'set_device_state %s pin %s val %s force=%s actor=%s previous=%s',
        dev.get('name', ''),
        dev['pin'],
        val,
        force,
        actor,
        PIN_STATE.get((dev['interface'], dev['pin']))
    )
    if actor == 'scheduler':
        sched_log('set_device_state scheduled device=%s pin=%s val=%s force=%s', dev.get('name', ''), dev['pin'], val, force)
    log.debug('  set_device_state pin=%s logical=%s', dev['pin'], val)
    key = (dev['interface'], dev['pin'])
    lock_entry = LOCK_UNTIL.get(key)
    if isinstance(lock_entry, (int, float)):
        lock_until = float(lock_entry)
        lock_source = ''
    else:
        lock_until = lock_entry.get('until', 0) if lock_entry else 0
        lock_source = lock_entry.get('source') if lock_entry else ''
    now = time.time()
    if (
        lock_entry
        and now < lock_until
        and actor != 'scheduler'
        and (not force or lock_source == 'schedule')
    ):
        ignore_locks = get_ignore_locks() or os.getenv(
            'IGNORE_LOCKS', ''
        ).lower() in ('1', 'true', 'yes')
        if ignore_locks:
            log.warning('Ignoring lock for pin %s:%s', dev['interface'], dev['pin'])
        else:
            unlock_dt = datetime.fromtimestamp(lock_until, LOCAL_TZ)
            log.warning(
                'Trigger by %s for %s:%s ignored; locked until %s',
                actor,
                dev['interface'],
                dev['pin'],
                unlock_dt.isoformat(),
            )
            evt = {
                'event': 'lock_blocked',
                'data': {
                    'interface': dev['interface'],
                    'pin': dev['pin'],
                    'actor': actor,
                    'unlock': lock_until,
                },
            }
            scheduler.queue_event(evt)
            sched_log('blocked by persistent schedule for pin %s:%s', dev['interface'], dev['pin'])
            return False
    log.info('Setting device %s (pin %s) to %s by %s', dev.get('name', ''), dev['pin'], val, actor)
    if dev.get('type') == 'relay':
        log.warning('write_pin(%s, %s) called', dev['pin'], val)
    strobe_active = _apply_strobe_runtime(dev, val, force_write=True)
    if strobe_active:
        log.debug(
            'Device %s (pin %s) strobe-enabled at %s Hz',
            dev.get('name', ''),
            dev['pin'],
            dev.get('strobe_rate'),
        )
    else:
        log.debug('Device %s (pin %s) now %s', dev.get('name', ''), dev['pin'], val)
    DEVICE_STATE.labels(
        dev.get('name', f"{dev['interface']}:{dev['pin']}")
    ).set(int(val))
    DEVICE_STATE_CHANGES.inc()
    start = time.monotonic()
    log.debug('Waiting for CFG_LOCK in set_device_state')
    with CFG_LOCK:
        waited = time.monotonic() - start
        log.debug('Acquired CFG_LOCK in set_device_state after %.6f s', waited)
        dev['value'] = int(val)
        PIN_STATE[(dev['interface'], dev['pin'])] = val
        if dev.get('type') == 'relay':
            state.config_dirty = True
    log.debug('Released CFG_LOCK in set_device_state after %.6f s', time.monotonic() - start)
    evt = {'event': 'change', 'data': enrich_change_payload({'interface': dev['interface'], 'pin': dev['pin'], 'value': val})}
    scheduler.queue_event(evt)
    log.debug('Change event queued for pin %s value %s', dev['pin'], val)
    if dev.get('type') == 'relay' and not val:
        try:
            # Include actor context so sensor_worker can avoid rearming on
            # timer-expiry OFF transitions that would otherwise loop OFF/ON.
            state.sensor_rearm_queue.put_nowait((dev['interface'], dev['pin'], actor))
            sensor_log.debug(
                'Queued sensor rearm for %s:%s after unlock (actor=%s)',
                dev['interface'],
                dev['pin'],
                actor,
            )
        except Exception as e:  # pragma: no cover - defensive
            sensor_log.debug(
                'Failed queuing sensor rearm for %s:%s: %s',
                dev['interface'],
                dev['pin'],
                e,
            )
    if val and dev.get('auto_off_enabled') and dev.get('auto_off_ms') is not None:
        pulse_minutes = float(dev['auto_off_ms']) / 60000.0
        log.debug('Scheduling relay auto-off pulse for pin %s (%sms)', dev['pin'], dev.get('auto_off_ms'))
        add_timer(dev['interface'], dev['pin'], pulse_minutes, 0)
    elif val and dev.get('timer_off'):
        log.debug('Scheduling auto off timer for pin %s', dev['pin'])
        add_timer(dev['interface'], dev['pin'], dev['timer_off'], 0)
    elif not val and dev.get('timer_on'):
        log.debug('Scheduling auto on timer for pin %s', dev['pin'])
        add_timer(dev['interface'], dev['pin'], dev['timer_on'], 1)
    return True

def handle_intent(intent: Dict[str, Any]) -> None:
    """Execute an intent parsed from voice input."""
    name = str(intent.get('device', '')).lower()
    dev = next((d for d in DEVICES if d.get('name', '').lower() == name and d.get('type') == 'relay'), None)
    if not dev:
        log.info('Voice command device not found: %s', name)
        return
    if intent['action'] == 'toggle':
        state = intent.get('state')
        if state is None:
            val = 0 if dev.get('value', 0) else 1
        else:
            val = 1 if state == 'on' else 0
        set_device_state(dev, val, actor='voice')
    elif intent['action'] == 'timer':
        num = intent.get('num', 0)
        unit = intent.get('unit', '')
        minutes = num / 60 if unit.startswith('second') else num
        add_timer(dev['interface'], dev['pin'], minutes, 1)



def maintenance_check():
    if MAINTENANCE_MODE and request.endpoint not in {
        'maintenance', 'maintenance_retry',
        'import_route', 'import_default_route',
        'reset_db_route', 'create_db_route', 'force_pins_route',
        'list_backups_route', 'restore_backup_route',
        'static'}:
        return redirect(url_for('maintenance'))


def check_ip() -> None:
    g.request_id = uuid.uuid4().hex
    ip = request.remote_addr or ''
    if ip in IP_BLOCKLIST or (IP_ALLOWLIST and ip not in IP_ALLOWLIST):
        abort(403)
    if request.path in ('/timers', '/events'):
        log.debug('Request %s %s from %s id=%s', request.method, request.path, ip, g.request_id)
    else:
        log.info('Request %s %s from %s id=%s', request.method, request.path, ip, g.request_id)

def add_request_id(resp):
    rid = getattr(g, 'request_id', None)
    log.debug('Response %s %s -> %s id=%s', request.method, request.path, resp.status_code, rid)
    if rid:
        resp.headers['X-Request-ID'] = rid
    if (
        request.method == 'GET'
        and request.endpoint == 'static'
        and 200 <= resp.status_code < 400
    ):
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'
    if (
        request.method == 'GET'
        and 200 <= resp.status_code < 400
        and resp.content_type
        and (
            resp.content_type.startswith('text/html')
            or resp.content_type.startswith('application/json')
        )
    ):
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'
    if (
        request.method == 'GET'
        and 200 <= resp.status_code < 400
        and resp.content_type
        and resp.content_type.startswith('text/html')
    ):
        token = generate_csrf()
        if request.cookies.get('csrf_token') != token:
            resp.set_cookie(
                'csrf_token',
                token,
                secure=False,
                samesite='Strict',
                httponly=False,
            )
    return resp




def require_device_write_access(iface: str, pin: int) -> Device:
    """Ensure the current user may mutate the given device."""
    from flask import current_app

    if current_app.config.get("LOGIN_DISABLED"):
        return Device.query.filter_by(interface_name=iface, pin=pin).first()
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    dev = Device.query.filter_by(interface_name=iface, pin=pin).first()
    if not dev:
        abort(404)
    role = getattr(current_user, 'role', None)
    if role and role.name == 'admin':
        return dev
    perm = UserDeviceAccess.query.filter_by(
        user_id=current_user.id, device_id=dev.id, can_write=True
    ).first()
    if not perm:
        abort(403)
    sched = AccessSchedule.query.filter_by(
        user_id=current_user.id,
        device_id=dev.id,
        day=datetime.now(LOCAL_TZ).weekday(),
    ).first()
    if sched:
        now = datetime.now(LOCAL_TZ).time()
        if sched.start_time <= sched.end_time:
            if not (sched.start_time <= now <= sched.end_time):
                abort(403)
        else:  # overnight window
            if not (now >= sched.start_time or now <= sched.end_time):
                abort(403)
    return dev


@app.route('/manage_users')
@admin_required
def manage_users():
    users = User.query.all()
    return render_template('manage_users.html', users=users)


@app.route('/access_levels')
@admin_required
def manage_levels():
    levels = AccessLevel.query.all()
    return render_template('manage_levels.html', levels=levels)


@app.route('/access_level')
@admin_required
def manage_levels_legacy_redirect():
    return redirect(url_for('manage_levels'))


@app.route('/esp32_devices')
def esp32_devices_page():
    """Display all ESP32 interfaces and their status."""
    devices = []
    has_pending = False
    with CFG_LOCK:
        assignments = SETTINGS.get('esp32_schema_assignments')
        if not isinstance(assignments, dict):
            assignments = {}
        for name, cfg in INTERFACES.items():
            if cfg.get('type') == 'ESP32':
                ip = cfg.get('ip')
                serial_port = cfg.get('serial_port')
                pin_schema = cfg.get('pin_schema') if isinstance(cfg.get('pin_schema'), dict) else None
                pin_schema_board = pin_schema.get('board') if pin_schema else None
                board = cfg.get('board') or pin_schema_board
                schema_name = cfg.get('schema_name') or assignments.get(name)
                detected_board = cfg.get('detected_board')
                schema_source = cfg.get('schema_source')
                pending_registration = bool(cfg.get('token') and cfg.get('mac') and not ip)
                connection_status = cfg.get('connection_status')
                connection_detail = cfg.get('connection_detail')
                updated_ts = cfg.get('connection_updated_at')
                connection_updated_at = None
                if updated_ts:
                    try:
                        connection_updated_at = datetime.fromtimestamp(
                            float(updated_ts),
                            tz=timezone.utc,
                        ).astimezone(LOCAL_TZ).strftime('%Y-%m-%d %H:%M:%S %Z')
                    except Exception:
                        connection_updated_at = None

                if connection_status == 'registration_error':
                    status = 'Registration error'
                elif pending_registration:
                    status = 'Awaiting Wi-Fi'
                elif ip:
                    status = 'Online'
                elif serial_port:
                    status = 'USB mode'
                else:
                    status = 'Offline'

                has_pending = has_pending or pending_registration
                devices.append({
                    'name': name,
                    'ip': ip,
                    'serial_port': serial_port,
                    'board': board,
                    'schema_name': schema_name,
                    'schema_source': schema_source,
                    'detected_board': detected_board,
                    'online': bool(ip or serial_port),
                    'pending_registration': pending_registration,
                    'status': status,
                    'connection_status': connection_status,
                    'connection_detail': connection_detail,
                    'connection_updated_at': connection_updated_at,
                })
    return render_template(
        'esp32_list.html',
        devices=devices,
        has_pending_registration=has_pending,
        esp32_troubleshoot_url='docs/README.md#troubleshooting-setup-failures',
    )


@app.route('/api/monitor/ips', methods=['GET'])
def api_monitor_ips() -> Response:
    """Return JSON payload describing all monitor interfaces."""

    return jsonify(_ip_monitor_payload())


@app.route('/monitor/ips', methods=['GET'])
def monitor_ips() -> Response:
    """Display or stream interface/IP information for signage monitors."""

    if _ip_monitor_wants_sse():
        response = Response(
            stream_with_context(_ip_monitor_stream()),
            mimetype='text/event-stream',
        )
        response.headers['Cache-Control'] = 'no-cache, no-transform'
        response.headers['X-Accel-Buffering'] = 'no'
        return response

    payload = _ip_monitor_payload()
    if _ip_monitor_wants_json():
        return jsonify(payload)

    return render_template(
        'ip_monitor.html',
        ip_feed_url=url_for('monitor_ips'),
        ip_json_url=url_for('api_monitor_ips'),
        initial_payload=payload,
    )


@app.route('/monitor/ips/announce', methods=['POST'])
def monitor_ips_announce() -> Response:
    """Return playful announcement slide data for a monitor entry."""

    return _handle_monitor_announcement()


@app.route('/api/monitor/ips/arrival', methods=['POST'])
def monitor_ips_announce_arrival() -> Response:
    """Create an arrival slide scoped to the IP monitor."""

    return _handle_monitor_announcement('arrival')


@app.route('/api/monitor/ips/departure', methods=['POST'])
def monitor_ips_announce_departure() -> Response:
    """Create a departure slide scoped to the IP monitor."""

    return _handle_monitor_announcement('departure')

@app.route('/sequences-ui')
@login_required
def sequences_page():
    """Display configured sequences."""
    devices = sorted(
        [
            {
                'interface': d['interface'],
                'pin': d['pin'],
                'name': d.get('name', f"{d['interface']}:{d['pin']}")
            }
            for d in DEVICES
        ],
        key=lambda item: (item.get('name') or '').lower(),
    )
    sequences = sorted(SEQUENCES, key=lambda s: (s.get('name') or '').lower())
    categories = sorted(SEQUENCE_CATEGORIES, key=lambda c: c.lower())
    groups = sorted(SEQUENCE_GROUPS, key=lambda g: (g.get('name') or '').lower())
    return render_template(
        'sequences.html', sequences=sequences, devices=devices, categories=categories, groups=groups
    )


@app.route('/messages', methods=['GET'])
@login_required
def messages_page():
    """Display active message slides."""
    try:
        reels = SSE_UI_SERVICE.list_messages()
    except Exception:  # pragma: no cover - defensive guard
        reels = []

    assignment_lookup: Dict[Tuple[str, int], Dict[str, Any]] = {}
    for msg in reels:
        assignment = msg.get('assignment') or {}
        interface = assignment.get('interface')
        pin = assignment.get('pin')
        state_val = assignment.get('state')
        if interface is None or pin is None or state_val is None:
            continue
        key = (str(interface), int(pin))
        entry = assignment_lookup.setdefault(
            key,
            {
                'interface': str(interface),
                'pin': int(pin),
                'states': {},
                'endpoint_path': url_for(
                    'messages.message_by_pin_combined',
                    interface=str(interface),
                    pin=int(pin),
                ),
                'endpoint_url': url_for(
                    'messages.message_by_pin_combined',
                    interface=str(interface),
                    pin=int(pin),
                    _external=True,
                ),
            },
        )
        entry['states'][int(state_val)] = {
            'slug': msg.get('slug'),
            'endpoint': entry['endpoint_path'],
            'endpoint_url': entry['endpoint_url'],
            'state': int(state_val),
        }

    pin_assignments = sorted(
        assignment_lookup.values(),
        key=lambda item: (item['interface'], item['pin']),
    )

    devices = (
        Device.query.filter(
            Device.interface_name.isnot(None),
            Device.pin.isnot(None),
        )
        .order_by(Device.name.asc())
        .all()
    )
    available_pins = [
        {
            'interface': dev.interface_name,
            'pin': int(dev.pin),
            'label': f"{(dev.name or 'Unnamed device')} ({dev.interface_name} · Pin {dev.pin})",
        }
        for dev in devices
        if dev.enabled is not False
    ]
    available_pins.sort(key=lambda item: item['label'].lower())

    return render_template(
        'messages/list.html',
        reels=reels,
        pin_assignments=pin_assignments,
        available_pins=available_pins,
    )


def _sync_level_user_access(level: AccessLevel, device_ids: List[int], clear_level: bool = False) -> None:
    """Synchronize ``UserDeviceAccess`` for all users tied to an access level."""
    users = User.query.filter_by(access_level_id=level.id).all()
    for user in users:
        UserDeviceAccess.query.filter_by(user_id=user.id).delete()
        for pid in device_ids:
            db.session.add(UserDeviceAccess(user_id=user.id, device_id=pid, can_write=True))
        if clear_level:
            user.access_level = None


@app.route('/access_level/create', methods=['GET', 'POST'])
@admin_required
def create_level():
    form = AccessLevelForm()
    form.pins.choices = [(d.id, f"{d.name} ({d.pin})") for d in sorted(Device.query.all(), key=lambda d: d.name)]
    if form.validate_on_submit():
        level = AccessLevel(
            name=form.name.data,
            days=form.days.data if form.start.data and form.end.data else [],
            start_time=form.start.data if form.start.data else None,
            end_time=form.end.data if form.end.data else None,
        )
        db.session.add(level)
        db.session.commit()
        for pid in form.pins.data:
            db.session.execute(accesslevel_device.insert().values(accesslevel_id=level.id, device_id=pid))
        db.session.commit()
        return redirect(url_for('manage_levels'))
    elif request.method == 'POST':
        log_form_errors(form)
    return render_template('access_level_form.html', form=form)


@app.route('/access_level/<int:level_id>/edit', methods=['GET', 'POST'])
@admin_required
def edit_level(level_id):
    level = AccessLevel.query.get_or_404(level_id)
    form = AccessLevelForm(obj=level)
    form.pins.choices = [(d.id, f"{d.name} ({d.pin})") for d in sorted(Device.query.all(), key=lambda d: d.name)]
    if request.method == 'GET':
        form.pins.data = [d.id for d in level.devices]
        form.days.data = level.days or []
    if form.validate_on_submit():
        level.name = form.name.data
        level.days = form.days.data if form.start.data and form.end.data else []
        level.start_time = form.start.data if form.start.data else None
        level.end_time = form.end.data if form.end.data else None
        db.session.execute(accesslevel_device.delete().where(accesslevel_device.c.accesslevel_id == level.id))
        for pid in form.pins.data:
            db.session.execute(accesslevel_device.insert().values(accesslevel_id=level.id, device_id=pid))
        _sync_level_user_access(level, form.pins.data)
        db.session.commit()
        return redirect(url_for('manage_levels'))
    elif request.method == 'POST':
        log_form_errors(form)
    return render_template('access_level_form.html', form=form)


@app.route('/access_level/<int:level_id>/delete')
@admin_required
def delete_level(level_id):
    level = AccessLevel.query.get_or_404(level_id)
    _sync_level_user_access(level, [], clear_level=True)
    db.session.execute(accesslevel_device.delete().where(accesslevel_device.c.accesslevel_id == level.id))
    db.session.delete(level)
    db.session.commit()
    return redirect(url_for('manage_levels'))


@app.route('/user/create', methods=['GET', 'POST'])
@admin_required
def create_user():
    log.debug("create_user %s from %s", request.method, request.remote_addr or "unknown")
    log.debug("Initial request form: %s", request.form)
    form = UserForm()
    form.access_level.choices = [(0, 'None')] + [(l.id, l.name) for l in sorted(AccessLevel.query.all(), key=lambda l: l.name)]
    if form.validate_on_submit():
        log.debug("create_user form validated with data: %s", form.data)
        role = Role.query.filter_by(name='admin' if form.is_admin.data else 'user').first()
        if not role:
            role = Role(name='admin' if form.is_admin.data else 'user')
            db.session.add(role)
            db.session.commit()
        level = AccessLevel.query.get(form.access_level.data) if form.access_level.data else None
        if not form.is_admin.data and not level:
            abort(400, description='Access level required')
        user = User(
            username=form.username.data,
            password_hash=bcrypt.generate_password_hash(form.password.data).decode('utf-8') if form.password.data else '',
        )
        user.role = role
        user.access_level = level
        db.session.add(user)
        try:
            db.session.commit()
            log.debug("User %s created", user.username)
        except IntegrityError:
            log.warning("User creation failed - duplicate: %s", user.username)
            db.session.rollback()
            abort(400, description='User already exists')
        schedule_days: list[int] = []
        if role.name == 'admin':
            pins = [d.id for d in Device.query.all()]
        else:
            pins = [d.id for d in level.devices]
            if form.start.data and form.end.data and form.days.data:
                schedule_days = form.days.data
        for pid in pins:
            db.session.add(UserDeviceAccess(user_id=user.id, device_id=pid, can_write=True))
            for d in schedule_days:
                AccessSchedule.query.filter_by(user_id=user.id, device_id=pid, day=d).delete()
                db.session.add(AccessSchedule(user_id=user.id, device_id=pid, day=d, start_time=form.start.data, end_time=form.end.data))
        db.session.commit()
        log.debug("Finished creating user %s", user.username)
        return redirect(url_for('index'))
    else:
        if request.method == 'POST':
            log.debug("create_user form validation errors: %s", form.errors)
            log_form_errors(form)
    return render_template('user_form.html', form=form)


@app.route('/user/<int:user_id>/edit', methods=['GET', 'POST'])
@admin_required
def edit_user(user_id):
    user = User.query.get_or_404(user_id)
    form = UserForm(obj=user)
    form.access_level.choices = [(0, 'None')] + [(l.id, l.name) for l in sorted(AccessLevel.query.all(), key=lambda l: l.name)]
    if user.username == 'admin':
        form.is_admin.data = True
        form.access_level.choices = [(0, 'None')]
        if form.validate_on_submit():
            user.username = form.username.data
            if form.password.data:
                user.password_hash = bcrypt.generate_password_hash(form.password.data).decode('utf-8')
            role = Role.query.filter_by(name='admin').first()
            if not role:
                role = Role(name='admin')
                db.session.add(role)
                db.session.commit()
            user.role = role
            user.access_level = None
            UserDeviceAccess.query.filter_by(user_id=user.id).delete()
            for d in Device.query.all():
                db.session.add(UserDeviceAccess(user_id=user.id, device_id=d.id, can_write=True))
            AccessSchedule.query.filter_by(user_id=user.id).delete()
            db.session.commit()
            return redirect(url_for('manage_users'))
        elif request.method == 'POST':
            log_form_errors(form)
        form.access_level.data = 0
        return render_template('user_form.html', form=form)
    if form.validate_on_submit():
        user.username = form.username.data
        if form.password.data:
            user.password_hash = bcrypt.generate_password_hash(form.password.data).decode('utf-8')
        role_name = 'admin' if form.is_admin.data else 'user'
        role = Role.query.filter_by(name=role_name).first()
        if not role:
            role = Role(name=role_name)
            db.session.add(role)
            db.session.commit()
        user.role = role
        level = AccessLevel.query.get(form.access_level.data) if form.access_level.data else None
        if role_name != 'admin' and not level:
            abort(400, description='Access level required')
        user.access_level = level
        UserDeviceAccess.query.filter_by(user_id=user.id).delete()
        AccessSchedule.query.filter_by(user_id=user.id).delete()
        schedule_days: list[int] = []
        if role_name == 'admin':
            pins = [d.id for d in Device.query.all()]
        else:
            pins = [d.id for d in level.devices]
            if form.start.data and form.end.data and form.days.data:
                schedule_days = form.days.data
        for pid in pins:
            db.session.add(UserDeviceAccess(user_id=user.id, device_id=pid, can_write=True))
            for d in schedule_days:
                AccessSchedule.query.filter_by(user_id=user.id, device_id=pid, day=d).delete()
                db.session.add(AccessSchedule(user_id=user.id, device_id=pid, day=d, start_time=form.start.data, end_time=form.end.data))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            abort(400, description='User already exists')
        return redirect(url_for('manage_users'))
    elif request.method == 'POST':
        log_form_errors(form)
    form.is_admin.data = user.role.name == 'admin' if user.role else False
    form.access_level.data = user.access_level_id or 0
    if user.schedules:
        sched = user.schedules[0]
        form.days.data = [s.day for s in user.schedules]
        form.start.data = sched.start_time
        form.end.data = sched.end_time
    return render_template('user_form.html', form=form)


@app.route('/user/<int:user_id>/delete')
@admin_required
def delete_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.username == 'admin':
        abort(400)
    UserDeviceAccess.query.filter_by(user_id=user.id).delete()
    AccessSchedule.query.filter_by(user_id=user.id).delete()
    db.session.delete(user)
    db.session.commit()
    return redirect(url_for('manage_users'))

def _render_dashboard(*, fullscreen_device_modal: bool = False):
    audio_url = get_audio_base_url()
    return render_template(
        'index.html',
        year=datetime.now(LOCAL_TZ).year,
        setting_info=SETTING_INFO,
        audio_url=audio_url,
        strobe_min=STROBE_RATE_MIN,
        strobe_max=STROBE_RATE_MAX,
        fullscreen_device_modal=fullscreen_device_modal,
    )


@app.route('/')
@login_required
def index():
    return _render_dashboard(fullscreen_device_modal=False)


@app.route('/desktop')
@login_required
def desktop_dashboard():
    """Render the dashboard with a desktop-optimized full-screen device editor."""

    return _render_dashboard(fullscreen_device_modal=True)

@app.route('/healthz')
def healthz():
    with scheduler.event_lock:
        depth = scheduler.event_queue.qsize()
    return jsonify({
        # Use a monotonic clock for uptime calculations to avoid issues if the
        # system clock changes while the service is running.
        'uptime': time.monotonic() - START_TIME,
        'threads': len(threading.enumerate()),
        'queue_depth': depth,
    })

@app.route('/debug')
def debug_info():
    """Return internal state for debugging."""
    try:
        from homeauto.background import get_ip_trigger_presence_snapshot  # type: ignore
    except Exception:
        presence = []
    else:
        presence = get_ip_trigger_presence_snapshot()

    with CFG_LOCK:
        with scheduler.event_lock:
            depth = scheduler.event_queue.qsize()
        return jsonify({
            'interfaces': INTERFACES,
            'devices': DEVICES,
            'pin_state': PIN_STATE,
            'timers': TIMERS,
            'queue_depth': depth,
            'ip_trigger_presence': presence,
        })

@app.route('/maintenance')
def maintenance():
    return render_template('maintenance.html', error=MAINTENANCE_ERROR)

@app.route('/maintenance/retry', methods=['POST'])
def maintenance_retry():
    try:
        load_cfg(app)
        scheduler.load_timers()
        state.timers_dirty = False
    except Exception as e:
        enable_maintenance_mode(str(e))
        return jsonify({'ok': False, 'error': MAINTENANCE_ERROR})
    else:
        globals()['MAINTENANCE_MODE'] = False
        return jsonify({'ok': True})

@app.errorhandler(Exception)
def handle_err(e):
    """Return JSON errors and preserve HTTP status for HTTPExceptions."""
    if isinstance(e, HTTPException):
        return jsonify(error=e.description, type=e.__class__.__name__), e.code
    log.exception('Unhandled request %s:', getattr(g, 'request_id', 'n/a'))
    # Also print the traceback to help diagnose failures when logs are
    # inaccessible.
    traceback.print_exc()
    return jsonify(error=str(e), type=e.__class__.__name__), 500

@app.route('/state', endpoint='state')
def state_route():
    vals = {}
    quality = {}
    for d in DEVICES:
        key = f"{d['interface']}:{d['pin']}"
        try:
            vals[key] = read_pin(d)
            quality[key] = 'ok'
        except Exception as e:
            log.warning('read_pin fail: %s', e)
            vals[key] = 0
            quality[key] = 'fallback'
    # Preserve the original key->value shape and append additive quality
    # metadata for clients that support freshness handling.
    vals['__quality'] = quality
    return jsonify(vals)


@app.route('/dht22/<iface>/<int:pin>')
def dht22_read(iface: str, pin: int):
    """Return temperature (F) and humidity for a DHT22 sensor."""
    dev = next((d for d in DEVICES if d['interface'] == iface and d['pin'] == pin and d['type'] == 'dht22'), None)
    if not dev:
        abort(404)
    try:
        vals = read_dht22(dev)
    except Exception as e:
        log.warning('read_dht22 fail: %s', e)
        vals = None
    if not vals:
        abort(500)
    with CFG_LOCK:
        DHT22_STATE[(iface, pin)] = vals
    return jsonify(vals)

@app.route('/config')
@login_required
def config():
    devices = []
    if current_user.role and current_user.role.name == 'admin':
        for d in DEVICES:
            copy = d.copy()
            copy['can_write'] = True
            copy.pop('schedule_objs', None)
            devices.append(copy)
        interfaces = INTERFACES
    else:
        perms = {p.device_id: p for p in current_user.device_permissions}
        for d in DEVICES:
            obj = Device.query.filter_by(interface_name=d['interface'], pin=d['pin']).first()
            perm = perms.get(obj.id) if obj else None
            if perm and perm.can_read:
                copy = d.copy()
                can_write = False
                if perm.can_write:
                    schedules = AccessSchedule.query.filter_by(
                        user_id=current_user.id, device_id=obj.id
                    ).all()
                    if schedules:
                        now = datetime.now(LOCAL_TZ)
                        ct = now.time()
                        wd = now.weekday()
                        for s in schedules:
                            if s.day != wd:
                                continue
                            if s.start_time <= s.end_time:
                                if s.start_time <= ct < s.end_time:
                                    can_write = True
                                    break
                            else:  # overnight window
                                if ct >= s.start_time or ct < s.end_time:
                                    can_write = True
                                    break
                    else:
                        can_write = True
                copy['can_write'] = can_write
                copy.pop('schedule_objs', None)
                devices.append(copy)
        iface_names = {d['interface'] for d in devices}
        interfaces = {n: i for n, i in INTERFACES.items() if n in iface_names}
    return jsonify({
        'interfaces': interfaces,
        'devices': devices,
        'categories': CATEGORIES,
        'cooldown_groups': _list_cooldown_groups(),
        'settings': SETTINGS,
        'ip_access': {'allow': list(IP_ALLOWLIST), 'block': list(IP_BLOCKLIST)},
        'sequences': SEQUENCES,
    })

@app.route('/api/settings', methods=['GET', 'PUT'])
@login_required
def settings_route():
    if request.method == 'GET':
        return jsonify({'settings': SETTINGS, 'setting_info': SETTING_INFO})
    data = request.get_json(silent=True) or {}
    if not (current_user.role and current_user.role.name == 'admin'):
        abort(403)
    with CFG_LOCK:
        float_keys = [
            'touch_debounce', 'sensor_debounce',
            'touch_sensitivity', 'touch_alpha',
            'sensor_alpha', 'sensor_threshold',
            'touch_on_threshold', 'touch_off_threshold',
            'poll_interval',
        ]
        updates = {}
        for key in float_keys:
            if key in data:
                try:
                    val = float(data[key])
                except (TypeError, ValueError):
                    continue
                if key in ('touch_alpha', 'sensor_alpha') and not 0 <= val <= 1:
                    continue
                if val < 0:
                    continue
                updates[key] = val

        if 'touch_on_threshold' in updates or 'touch_off_threshold' in updates:
            prospective_on = updates.get('touch_on_threshold', SETTINGS.get('touch_on_threshold'))
            prospective_off = updates.get('touch_off_threshold', SETTINGS.get('touch_off_threshold'))
            if prospective_off >= prospective_on:
                return jsonify({'error': 'touch_off_threshold must be lower than touch_on_threshold'}), 400
            if prospective_off < 0.2:
                return jsonify({'error': 'touch_off_threshold must be at least 0.2'}), 400

        SETTINGS.update(updates)

        if 'show_intro' in data:
            SETTINGS['show_intro'] = bool(data['show_intro'])
        if 'force_pins' in data:
            SETTINGS['force_pins'] = bool(data['force_pins'])
        if 'ignore_locks' in data:
            SETTINGS['ignore_locks'] = bool(data['ignore_locks'])
            app.config['IGNORE_LOCKS'] = SETTINGS['ignore_locks']
            get_ignore_locks()
        if 'asr_engine' in data:
            if data['asr_engine'] in ('vosk', 'whisper'):
                SETTINGS['asr_engine'] = data['asr_engine']
        if 'timezone' in data:
            try:
                tz = ZoneInfo(str(data['timezone']))
                globals()['LOCAL_TZ'] = tz
                SETTINGS['timezone'] = data['timezone']
                _build_schedule_heap()
            except Exception:
                log.warning('Invalid timezone %s', data['timezone'])
        if 'machine' in data:
            SETTINGS['machine'] = str(data['machine'])
    state.config_dirty = True
    return jsonify(ok=True)


@app.route('/i2c-screens', methods=['GET', 'POST'])
@login_required
def i2c_screens_route():
    if request.method == 'GET':
        return jsonify({'screens': _normalize_i2c_screens(SETTINGS.get('i2c_screens'))})

    if not (current_user.role and current_user.role.name == 'admin'):
        abort(403)
    data = request.get_json(silent=True) or {}
    normalized = _normalize_i2c_screen_profile(data)
    if not normalized:
        abort(400, description='Invalid screen profile')
    if normalized['interface'] not in INTERFACES:
        abort(400, description='Unknown interface')

    with CFG_LOCK:
        screens = _normalize_i2c_screens(SETTINGS.get('i2c_screens'))
        if any(screen.get('id') == normalized['id'] for screen in screens):
            abort(409, description='Screen id already exists')
        screens.append(normalized)
        SETTINGS['i2c_screens'] = screens
        _assign_i2c_screen_category(normalized)
        _ensure_protected_categories()
        state.config_dirty = True
    return jsonify({'ok': True, 'screen': normalized}), 201


@app.route('/i2c-screens/<screen_id>', methods=['GET', 'PUT', 'DELETE'])
@login_required
def i2c_screen_detail_route(screen_id: str):
    with CFG_LOCK:
        screens = _normalize_i2c_screens(SETTINGS.get('i2c_screens'))
    idx = next((i for i, item in enumerate(screens) if item.get('id') == screen_id), None)
    if idx is None:
        abort(404)

    if request.method == 'GET':
        return jsonify({'screen': screens[idx]})

    if not (current_user.role and current_user.role.name == 'admin'):
        abort(403)

    if request.method == 'DELETE':
        removed = screens.pop(idx)
        with CFG_LOCK:
            SETTINGS['i2c_screens'] = screens
            _ensure_protected_categories()
            state.config_dirty = True
        return jsonify({'ok': True, 'deleted': removed})

    data = request.get_json(silent=True) or {}
    updated = _normalize_i2c_screen_profile(data, fallback_id=screen_id)
    if not updated:
        abort(400, description='Invalid screen profile')
    updated['id'] = screen_id
    if updated['interface'] not in INTERFACES:
        abort(400, description='Unknown interface')
    screens[idx] = updated
    with CFG_LOCK:
        SETTINGS['i2c_screens'] = screens
        _assign_i2c_screen_category(updated)
        _ensure_protected_categories()
        state.config_dirty = True
    return jsonify({'ok': True, 'screen': updated})


@app.route('/screen-message', methods=['POST'])
@login_required
def screen_message_route():
    """Compatibility wrapper for single-screen OLED updates."""

    if not (current_user.role and current_user.role.name == 'admin'):
        abort(403)

    data = request.get_json(silent=True) or {}
    profile = _normalize_i2c_screen_profile(
        {
            'id': data.get('id') or 'default-screen',
            'name': data.get('name') or 'Default Screen',
            'interface': data.get('interface'),
            'bus': data.get('bus', SETTINGS.get('screen_i2c_bus', 1)),
            'address': data.get('address', SETTINGS.get('screen_i2c_address', '0x3C')),
            'sda': data.get('sda', SETTINGS.get('screen_sda_pin')),
            'scl': data.get('scl', SETTINGS.get('screen_scl_pin')),
            'slug': data.get('slug', SETTINGS.get('screen_message_slug', 'screen-display')),
            'message_text': data.get('message', ''),
            'render_mode': data.get('render_mode', 'text'),
            'mode': data.get('mode', 'static'),
            'speed': data.get('speed', 0.08),
            'pause': data.get('pause', 0.75),
            'loop': data.get('loop', data.get('repeat', 1)),
        },
        fallback_id='default-screen',
    )
    if not profile:
        abort(400, description='Invalid screen profile')
    if profile['interface'] not in INTERFACES:
        abort(400, description='Unknown interface')

    message_text = profile.get('message_text', '').strip()
    if not message_text:
        abort(400, description='Message text is required')

    slug = profile['slug']
    slides = [{'text': line.strip()} for line in message_text.splitlines() if line.strip()] or [{'text': message_text}]
    assignment = None
    if profile.get('sda') is not None and profile.get('scl') is not None:
        assignment = {'interface': profile['interface'], 'pin': profile.get('sda'), 'state': 2}
    try:
        msg = SSE_UI_SERVICE.upsert_message(slug, slides=slides, assignment=assignment)
    except AssignmentConflictError as exc:
        abort(409, description=str(exc))
    except ValueError as exc:
        abort(400, description=str(exc))

    with CFG_LOCK:
        screens = _normalize_i2c_screens(SETTINGS.get('i2c_screens'))
        existing_idx = next((i for i, screen in enumerate(screens) if screen.get('id') == profile['id']), None)
        if existing_idx is None:
            screens.append(profile)
        else:
            screens[existing_idx] = profile
        SETTINGS['i2c_screens'] = screens
        _assign_i2c_screen_category(profile)
        _ensure_protected_categories()
        SETTINGS['screen_i2c_bus'] = profile['bus']
        SETTINGS['screen_i2c_address'] = profile['address']
        SETTINGS['screen_message_slug'] = profile['slug']
        SETTINGS['screen_message_text'] = profile['message_text']
        SETTINGS['screen_interface'] = profile['interface']
        SETTINGS['screen_sda_pin'] = profile.get('sda')
        SETTINGS['screen_scl_pin'] = profile.get('scl')
        state.config_dirty = True

    iface_cfg = INTERFACES.get(profile['interface'], {})
    if str(iface_cfg.get('type') or '').upper() != 'ESP32':
        _oled_assign_frames_to_screen(profile, message_text)

    return jsonify({'ok': True, 'reel': msg, 'screen': profile})

@app.route('/ipaccess', methods=['GET', 'PUT'])
@login_required
def ip_access_route():
    if request.method == 'GET':
        return jsonify({'allow': list(IP_ALLOWLIST), 'block': list(IP_BLOCKLIST)})
    data = request.get_json(silent=True) or {}
    if not (current_user.role and current_user.role.name == 'admin'):
        abort(403)
    with CFG_LOCK:
        if 'allow' in data and isinstance(data['allow'], list):
            IP_ALLOWLIST.clear()
            IP_ALLOWLIST.update(map(str, data['allow']))
        if 'block' in data and isinstance(data['block'], list):
            IP_BLOCKLIST.clear()
            IP_BLOCKLIST.update(map(str, data['block']))
    state.config_dirty = True
    return jsonify(ok=True)


@app.route('/timezones')
def list_timezones():
    """Return list of available timezone names."""
    from zoneinfo import available_timezones
    return jsonify(sorted(available_timezones()))

@app.route('/import', methods=['POST'])
def import_route():
    app.logger.debug('Import route called. Files: %s', list(request.files.keys()))
    file = request.files.get('file')
    if file:
        app.logger.debug('Importing from uploaded file: %s', file.filename)
        try:
            data = json.load(file)
        except Exception:
            app.logger.exception('Failed to parse uploaded JSON')
            abort(400, description='Invalid JSON')
    else:
        data = request.get_json(silent=True)
        app.logger.debug('Import JSON payload: %s', data)
    if not data:
        app.logger.debug('Import request missing data')
        abort(400)
    try:
        import_config(data)
    except ValidationError as e:
        app.logger.debug('Import validation error: %s', e)
        abort(400, description=str(e))
    state.config_dirty = True
    try:
        if not save_cfg():
            app.logger.error('Failed to persist configuration after import')
            abort(500, description='Failed to save configuration')
    except Exception as e:
        app.logger.error('Failed to persist configuration after import: %s', e)
        abort(500, description=str(e))
    return jsonify(ok=True)

@app.route('/export')
def export_route():
    """Download current configuration as JSON."""
    data = export_config()

    def _export_json_default(obj: Any) -> str:
        if isinstance(obj, (datetime, date, dt_time)):
            return obj.isoformat()
        return str(obj)

    resp = make_response(json.dumps(data, indent=2, default=_export_json_default))
    resp.headers['Content-Type'] = 'application/json'
    resp.headers['Content-Disposition'] = 'attachment; filename=homeauto_backup.json'
    return resp

@app.route('/import_default', methods=['POST'])
def import_default_route():
    """Rebuild database from config.json and load it."""
    cfg_path = Path(app.config['CFG_FILE'])
    if not cfg_path.exists():
        abort(404, description='config.json missing')
    with app.app_context():
        db.drop_all()
        db.create_all()
    try:
        raw = cfg_path.read_text(encoding='utf-8')
        data = json.loads(raw)
        import_config(data)
        try:
            if not save_cfg():
                abort(500, description='Failed to save configuration')
        except Exception as e:
            abort(500, description=str(e))
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as e:
        abort(400, description=str(e))
    return jsonify(ok=True)

@app.route('/reset-db', methods=['POST'])
def reset_db_route():
    """Rebuild database from backup JSON."""
    backup_cfg = Path(app.config['BACKUP_CFG_FILE'])
    if not backup_cfg.exists():
        abort(404, description='backup missing')
    with app.app_context():
        db.drop_all()
        db.create_all()
    try:
        raw = backup_cfg.read_text(encoding='utf-8')
        data = json.loads(raw)
        import_config(data)
        try:
            if not save_cfg():
                abort(500, description='Failed to save configuration')
        except Exception as e:
            abort(500, description=str(e))
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as e:
        abort(400, description=str(e))
    return jsonify(ok=True)


@app.route('/backups')
def list_backups_route():
    if not MAINTENANCE_MODE:
        if not (current_user.is_authenticated and current_user.role and current_user.role.name == 'admin'):
            abort(403)
    backup_dir = Path(app.config['BACKUP_DIR'])
    files = sorted(p.name for p in backup_dir.glob('*.json'))
    return jsonify(files)


@app.route('/backups/restore', methods=['POST'])
def restore_backup_route():
    if not MAINTENANCE_MODE:
        if not (current_user.is_authenticated and current_user.role and current_user.role.name == 'admin'):
            abort(403)
    data = request.get_json(silent=True) or {}
    name = str(data.get('name', ''))
    if not name or '/' in name or '..' in name:
        abort(400)
    backup_dir = Path(app.config['BACKUP_DIR'])
    path = backup_dir / name
    if not path.exists() or not path.is_file():
        abort(404)
    try:
        raw = path.read_text(encoding='utf-8')
        cfg = json.loads(raw)
        import_config(cfg)
        save_cfg()
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as e:
        abort(400, description=str(e))
    return jsonify(ok=True)

@app.route('/create-db', methods=['POST'])
def create_db_route():
    """Create missing database tables and default records."""
    with app.app_context():
        Path(app.config['DB_PATH']).parent.mkdir(parents=True, exist_ok=True)
        db.create_all()
        for name in PROTECTED_CATEGORIES:
            if not Category.query.filter_by(name=name).first():
                db.session.add(Category(name=name))
        admin_role = Role.query.filter_by(name='admin').first()
        if not admin_role:
            admin_role = Role(name='admin')
            db.session.add(admin_role)
        admin_user = User.query.filter_by(username='admin').first()
        if not admin_user:
            admin_user = User(
                username='admin',
                password_hash='',
                password_bootstrap_complete=False,
            )
            admin_user.role = admin_role
            db.session.add(admin_user)
        db.session.commit()
        if Interface.query.count() == 0:
            cfg_path = Path(app.config['CFG_FILE'])
            if cfg_path.exists():
                try:
                    data = json.loads(cfg_path.read_text())
                    import_config(data)
                    save_cfg()
                except Exception:
                    pass
    return jsonify(ok=True)

def _select_gpio_interface(existing: Optional[List[str]] | None = None) -> str:
    """Return the preferred GPIO interface name."""

    if existing is None:
        existing = [
            name for name, iface in INTERFACES.items()
            if (iface or {}).get('type') == 'GPIO'
        ]
    if existing:
        return sorted(existing)[0]
    base_name = 'gpio0'
    iface = INTERFACES.get(base_name)
    if iface and iface.get('type') != 'GPIO':
        idx = 0
        while True:
            candidate = f'gpio{idx}'
            if candidate not in INTERFACES:
                return candidate
            idx += 1
    return base_name


def _coerce_gpio_pin(value: Any) -> Optional[int]:
    """Best-effort conversion of setting values to GPIO pin numbers."""

    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        val = value.strip()
        if not val:
            return None
        if val.lower().startswith('gpio'):
            val = val[4:]
        try:
            return int(val, 0)
        except (TypeError, ValueError):
            return None
    return None


def _display_settings_info() -> Dict[str, Any]:
    """Extract display-related pin metadata from ``SETTINGS``."""

    info: Dict[str, Any] = {}
    for key, value in SETTINGS.items():
        if not isinstance(key, str):
            continue
        lower = key.lower()
        if not any(token in lower for token in ('display', 'oled')):
            continue
        if 'interface' in lower:
            info['interface'] = str(value).strip()
        elif 'sda' in lower:
            pin = _coerce_gpio_pin(value)
            if pin is not None:
                info['sda'] = pin
        elif 'scl' in lower:
            pin = _coerce_gpio_pin(value)
            if pin is not None:
                info['scl'] = pin
        elif 'bus' in lower:
            try:
                info['bus'] = int(value)
            except (TypeError, ValueError):
                try:
                    info['bus'] = int(str(value).strip(), 0)
                except (TypeError, ValueError):
                    continue
        elif 'addr' in lower:
            info['address'] = str(value).strip() if value is not None else value
    return info


def _collect_gpio_reservations(
    gpio_iface: str,
    *,
    include_devices: bool = False,
) -> Tuple[Set[int], List[Dict[str, Any]], Dict[str, Any]]:
    """Return reserved pins, preserved devices, and iface metadata for GPIO."""

    reserved_pins: Set[int] = set()
    preserved_devices: List[Dict[str, Any]] = []
    iface_meta: Dict[str, Any] = {}

    for dev in DEVICES:
        if dev.get('interface') != gpio_iface:
            continue
        if dev.get('type') != 'i2c':
            continue
        pin = _coerce_gpio_pin(dev.get('pin'))
        if pin is not None:
            reserved_pins.add(pin)
        for extra in dev.get('pins') or []:
            if isinstance(extra, dict):
                extra_pin = _coerce_gpio_pin(extra.get('pin'))
            else:
                extra_pin = _coerce_gpio_pin(extra)
            if extra_pin is not None:
                reserved_pins.add(extra_pin)
        if include_devices:
            preserved_devices.append(dev)
        for key in ('bus', 'address'):
            val = dev.get(key)
            if val is not None and key not in iface_meta:
                iface_meta[key] = val

    display_cfg = _display_settings_info()
    if display_cfg:
        target_iface = display_cfg.get('interface')
        applies_here = not target_iface or target_iface == gpio_iface
        if applies_here:
            sda_pin = display_cfg.get('sda')
            scl_pin = display_cfg.get('scl')

            reserve_display_pins = False
            if isinstance(sda_pin, int) and isinstance(scl_pin, int):
                for dev in DEVICES:
                    if dev.get('interface') != gpio_iface or dev.get('type') != 'i2c':
                        continue
                    if _coerce_gpio_pin(dev.get('pin')) != sda_pin:
                        continue
                    for extra in dev.get('pins') or []:
                        extra_pin = (
                            extra.get('pin') if isinstance(extra, dict) else extra
                        )
                        if _coerce_gpio_pin(extra_pin) == scl_pin:
                            reserve_display_pins = True
                            break
                    if reserve_display_pins:
                        break

            if reserve_display_pins:
                for key in ('sda', 'scl'):
                    val = display_cfg.get(key)
                    if isinstance(val, int):
                        reserved_pins.add(val)

            for key in ('bus', 'address'):
                val = display_cfg.get(key)
                if val is not None and key not in iface_meta:
                    iface_meta[key] = val

    return reserved_pins, preserved_devices if include_devices else [], iface_meta


@app.route('/autosetup', methods=['POST'])
def auto_setup_route():
    """Auto-detect GPIO pins and merge them into the current configuration."""
    data = request.get_json(silent=True) or {}
    password = data.get('password')
    ok, pwfail = ensure_gpio(password=password)
    if not ok:
        if pwfail:
            return jsonify({'error': 'password_required'}), 401
        abort(500, description='gpio command unavailable')
    try:
        output = subprocess.check_output(['gpio', 'readall'], text=True)
    except Exception as e:
        abort(500, description=str(e))
    pin_info = _normalize_pin_info_map(parse_gpio_readall(output))
    detected_caps = detect_pin_capabilities(pin_info)
    safe_modes = {'IN', 'OUT'}
    force = bool(SETTINGS.get('force_pins'))

    with CFG_LOCK:
        log.debug('Interfaces snapshot before autosetup: %s', INTERFACES)
        existing_gpio = [
            name for name, iface in INTERFACES.items() if (iface or {}).get('type') == 'GPIO'
        ]
        log.debug('Existing GPIO interfaces before autosetup: %s', existing_gpio)
        non_gpio_interfaces = {
            name: iface for name, iface in INTERFACES.items()
            if (iface or {}).get('type') != 'GPIO'
        }
        if existing_gpio:
            gpio_iface = sorted(existing_gpio)[0]
        else:
            gpio_iface = _select_gpio_interface()
        log.debug('Using GPIO interface %s for autosetup', gpio_iface)
        reserved_pins, preserved_devices, iface_meta = _collect_gpio_reservations(
            gpio_iface, include_devices=True
        )
        pins = sorted(
            p for p, meta in pin_info.items()
            if (
                force
                or str(meta.get('mode') or '').upper() in safe_modes
            )
            and p not in reserved_pins
        )

        iface_cfg = dict(INTERFACES.get(gpio_iface, {}))
        iface_cfg['type'] = 'GPIO'
        for key, val in iface_meta.items():
            if val is not None:
                iface_cfg[key] = val
        INTERFACES[gpio_iface] = iface_cfg

        for name in list(INTERFACES.keys()):
            if name != gpio_iface and INTERFACES[name].get('type') == 'GPIO':
                del INTERFACES[name]

        INTERFACES.update(non_gpio_interfaces)

        gpio_targets = set(existing_gpio)
        gpio_targets.add(gpio_iface)
        preserved_ids = {id(dev) for dev in preserved_devices}
        retained: List[Dict[str, Any]] = []
        for dev in DEVICES:
            if dev.get('interface') in gpio_targets:
                if id(dev) in preserved_ids:
                    continue
                continue
            retained.append(dev)
        DEVICES[:] = retained

        for pin in pins:
            DEVICES.append({
                'interface': gpio_iface,
                'pin': pin,
                'name': f'GPIO {pin}',
                'type': 'relay',
                'group': 'Ungrouped',
                'value': 0,
                'schedule': [],
                'short_triggers': [],
                'categories': [],
                'enabled': True,
            })

        if preserved_devices:
            DEVICES.extend(preserved_devices)

        SETTINGS['gpio_pin_modes'] = pin_info
        SETTINGS['gpio_pin_auto_caps'] = detected_caps
        state.config_dirty = True

    setup_pins()
    _build_schedule_heap()
    try:
        if not save_cfg():
            abort(500, description='Failed to save configuration')
    except Exception as e:
        abort(500, description=str(e))
    return jsonify({'ok': True, 'pins': len(pins), 'board': detect_board()})

@app.route('/reset-extenders', methods=['POST'])
@login_required
def reset_extenders_route():
    """Reset MCP23017 extenders and reinitialize pins."""
    if not (current_user.role and current_user.role.name == 'admin'):
        abort(403)
    try:
        reset_extender_pins()
    except Exception as e:
        log.exception('Reset extenders failed: %s', e)
        abort(500, description=str(e))
    return jsonify(ok=True)

@app.route('/force-pins', methods=['POST'])
@login_required
def force_pins_route():
    """Force GPIO modes and states to match the configuration."""
    if not (current_user.role and current_user.role.name == 'admin'):
        abort(403)
    try:
        force_pin_states()
    except Exception as e:
        log.exception('Force pins failed: %s', e)
        abort(500, description=str(e))
    return jsonify(ok=True)

@app.post('/generate_ssl_cert')
def generate_ssl_cert():
    try:
        subprocess.check_call(['bash', './generate_ssl.sh'])
    except subprocess.CalledProcessError as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

    def delayed_restart():
        time.sleep(1)
        os._exit(0)

    threading.Thread(target=delayed_restart, daemon=True).start()
    return jsonify({'status': 'success',
                    'message': 'New certificate issued. Server will restart…'})


def _normalize_schema_entry(value: Any) -> Dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    schema = value.get('schema', {})
    if isinstance(schema, str):
        try:
            schema = json.loads(schema)
        except Exception:
            return None
    if not isinstance(schema, dict):
        return None
    _sanitize_types(schema)
    entry = {
        'schema': schema,
        'board': value.get('board') or schema.get('board'),
        'label': value.get('label') or value.get('name'),
        'description': value.get('description') or '',
    }
    return entry


def _load_saved_schema_library() -> Dict[str, Dict[str, Any]]:
    library = SETTINGS.get('esp32_schema_library')
    if not isinstance(library, dict):
        library = {}
    cleaned: Dict[str, Dict[str, Any]] = {}
    for name, entry in library.items():
        normalized = _normalize_schema_entry(entry)
        if normalized:
            cleaned[name] = normalized
    SETTINGS['esp32_schema_library'] = cleaned
    return cleaned


def _saved_schema_entries() -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for name, entry in _load_saved_schema_library().items():
        entries.append(
            {
                'name': name,
                'schema': entry['schema'],
                'board': entry.get('board'),
                'label': entry.get('label') or name,
                'description': entry.get('description') or '',
                'source': 'saved',
            }
        )
    return entries


def _builtin_schema_entries() -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    schema_dir = Path(__file__).resolve().parent.parent / 'esp32' / 'schemas'
    for path in sorted(schema_dir.glob('*.json')):
        try:
            data = load_schema(path.stem)
        except Exception:
            continue
        entries.append(
            {
                'name': path.stem,
                'schema': data,
                'board': data.get('board'),
                'label': data.get('board') or path.stem,
                'description': 'Built-in board schema',
                'source': 'built-in',
            }
        )
    return entries


def _schema_entry_by_name(name: str) -> Dict[str, Any] | None:
    for entry in _builtin_schema_entries() + _saved_schema_entries():
        if entry.get('name') == name:
            return entry
    return None


def _apply_schema_assignments() -> None:
    assignments = SETTINGS.get('esp32_schema_assignments')
    if not isinstance(assignments, dict):
        assignments = {}
        SETTINGS['esp32_schema_assignments'] = assignments
    for iface_name, key in assignments.items():
        if iface_name not in INTERFACES:
            continue
        entry = _schema_entry_by_name(key)
        if not entry:
            continue
        INTERFACES[iface_name]['pin_schema'] = entry.get('schema')
        if entry.get('board'):
            INTERFACES[iface_name].setdefault('board', entry['board'])


def _resolve_force_claim(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _serialize_firmware_preflight_error(exc: FirmwarePreflightError) -> Dict[str, str]:
    payload = {
        "ok": False,
        "error": "firmware_preflight",
        "error_code": exc.error_code,
        "details": exc.details,
    }
    if exc.suggested_action:
        payload["suggested_action"] = exc.suggested_action
    return payload


def _serialize_flash_error(exc: Exception) -> Dict[str, str]:
    from homeauto.esp32.flash import classify_flash_error

    message = str(exc)
    hint = None
    lowered = message.lower()
    if "no response" in lowered or "timed out" in lowered:
        hint = (
            "Confirm the ESP32 is powered, in provisioning mode, and the correct "
            "serial port is selected."
        )
    elif "bootloader" in lowered:
        hint = "Hold the BOOT button or check GPIO0 to keep the ESP32 out of the bootloader."
    elif "pin schema" in lowered:
        hint = "Verify the selected schema matches the board firmware."
    error_code, suggested_action = classify_flash_error(message)
    payload = {"ok": False, "message": message}
    if hint:
        payload["hint"] = hint
    if error_code:
        payload["error_code"] = error_code
    if suggested_action:
        payload["suggested_action"] = suggested_action
    return payload


def _resolve_flash_serial_port(data: Dict[str, Any], esp_config) -> str:
    from homeauto.esp32.flash import list_serial_ports

    port = data.get('serial_port') or None
    env_port = esp_config.serial_port
    try:
        ports = list_serial_ports()
    except RuntimeError as e:
        abort(500, description=str(e))

    if not port and env_port and env_port.lower() != 'auto':
        port = env_port

    if not port:
        if not ports:
            abort(400, description='No serial ports found')
        if len(ports) > 1:
            abort(400, description='Multiple serial ports found; specify serial_port')
        port = ports[0]
    elif port not in ports:
        abort(400, description='Invalid serial port')
    return port


def _esp32_serial_guard(resolve_context, *, reset_pulse: bool = False):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            context = resolve_context()
            if context:
                ports = context.get('ports') or []
                audit = context.get('audit', True)
                force_claim = context.get('force_claim', False)
                if ports and audit:
                    try:
                        for port in ports:
                            audit_serial_port(port, force_claim=force_claim)
                            if reset_pulse:
                                reset_serial_port(port)
                    except FirmwarePreflightError as exc:
                        return jsonify(_serialize_firmware_preflight_error(exc)), 500
                    except Exception as exc:
                        abort(500, description=str(exc))
            return func(*args, **kwargs)
        return wrapper
    return decorator


def _resolve_flash_serial_context() -> Dict[str, Any]:
    data = request.get_json(silent=True) or {}
    if not data.get('name'):
        return {}
    esp_config = load_esp_config()
    port = _resolve_flash_serial_port(data, esp_config)
    force_claim = _resolve_force_claim(data.get('force_claim'))
    g.esp32_serial_port = port
    g.esp32_force_claim = force_claim
    return {"ports": [port], "force_claim": force_claim}


def _resolve_ports_serial_context() -> Dict[str, Any]:
    from homeauto.esp32.flash import list_serial_ports

    try:
        ports = list_serial_ports()
    except RuntimeError as e:
        g.esp32_ports = []
        g.esp32_ports_error = str(e)
        return {"ports": [], "audit": False}
    g.esp32_ports = ports
    return {"ports": ports, "audit": False}


def _resolve_schema_serial_context() -> Dict[str, Any] | None:
    data = request.get_json(silent=True) or {}
    name = data.get('name')
    if not name:
        return None
    iface = INTERFACES.get(name)
    if not iface or iface.get('type') != 'ESP32':
        return None
    serial_port = iface.get('serial_port')
    if not serial_port:
        return None
    return {"ports": [serial_port]}


# ── ESP32 provisioning ─────────────────────────────────────────────────
@app.route('/api/esp32/flash', methods=['POST'])
@_esp32_serial_guard(_resolve_flash_serial_context, reset_pulse=True)
def flash_esp32_route():
    data = request.get_json(silent=True) or {}
    name = data.get('name')
    schema_name = data.get('schema_name')
    schema_source = _normalize_schema_source(data.get('schema_source'))
    if isinstance(schema_name, str):
        schema_name = schema_name.strip() or None
    else:
        schema_name = None
    esp_config = load_esp_config()
    port = g.get('esp32_serial_port')
    if not name:
        abort(400)
    ssid = data.get('ssid', '')
    password = data.get('password', '')
    force_claim = g.get('esp32_force_claim')
    if force_claim is None:
        force_claim = _resolve_force_claim(data.get('force_claim'))
    host_override = data.get('host_url') or esp_config.public_url
    pin_schema = data.get('pin_schema')
    if isinstance(pin_schema, (dict, list)):
        _sanitize_types(pin_schema)
    if not port:
        port = _resolve_flash_serial_port(data, esp_config)
    auto_schema = None
    board_name = None
    detected_board = None
    if not pin_schema:
        try:
            auto_schema = detect_board_schema(port)
            board_name = auto_schema.get('board') if isinstance(auto_schema, dict) else None
            detected_board = board_name or None
        except Exception as e:
            log.warning('Board detection failed: %s', e)
    if not pin_schema:
        pin_schema = auto_schema
        if not schema_source and detected_board:
            schema_source = 'auto-detected'
    if pin_schema and not schema_source:
        schema_source = 'schema library' if schema_name else 'manual'
    token = uuid.uuid4().hex
    with CFG_LOCK:
        INTERFACES[name] = {
            'type': 'ESP32',
            'serial_port': port,
            'ip': None,
            'token': token,
            'mac': None,
            'detected_board': detected_board,
            'schema_source': schema_source,
            'schema_name': schema_name,
            'connection_status': 'awaiting_registration',
            'connection_detail': 'Provisioned over USB; waiting for Wi-Fi registration callback.',
            'connection_updated_at': time.time(),
        }
        if board_name:
            INTERFACES[name]['board'] = board_name
            assignments = SETTINGS.get('esp32_schema_assignments')
            if not isinstance(assignments, dict):
                assignments = {}
            assignments[name] = board_name
            SETTINGS['esp32_schema_assignments'] = assignments
    if host_override:
        parsed = urlsplit(host_override)
        if not parsed.scheme or not parsed.netloc:
            abort(400, description='Invalid host_url; must include scheme and host')
        host_url = host_override.rstrip('/')
    else:
        host_url = request.url_root.rstrip('/')
    try:
        try:
            mac = flash_and_provision(
                port,
                ssid,
                password,
                name,
                token,
                host_url,
                pin_schema,
                force_claim=force_claim,
            )
        except TypeError as exc:
            # Backward-compatible fallback for tests/extensions that still
            # provide the legacy flash_and_provision signature.
            if 'force_claim' not in str(exc):
                raise
            mac = flash_and_provision(
                port,
                ssid,
                password,
                name,
                token,
                host_url,
                pin_schema,
            )
    except FirmwarePreflightError as exc:
        return jsonify(_serialize_firmware_preflight_error(exc)), 500
    except Exception as e:
        return jsonify(_serialize_flash_error(e)), 500
    normalized_mac = _normalize_mac(mac)
    if not normalized_mac:
        log.warning('ESP32 provisioning did not return a valid MAC address for %s', name)
    with CFG_LOCK:
        INTERFACES[name]['mac'] = normalized_mac
        INTERFACES[name]['pin_schema'] = pin_schema
        if isinstance(pin_schema, dict) and pin_schema.get('board'):
            INTERFACES[name]['board'] = pin_schema.get('board')
        if detected_board:
            INTERFACES[name]['detected_board'] = detected_board
        if schema_source:
            INTERFACES[name]['schema_source'] = schema_source
        if schema_name:
            INTERFACES[name]['schema_name'] = schema_name
    state.config_dirty = True
    diagnostics_url = url_for('esp32_diagnostics')
    return jsonify({
        'ok': True,
        'token': token,
        'host_url': host_url,
        'diagnostics_url': diagnostics_url,
    }), 202


@app.route('/api/esp32/recover', methods=['POST'])
@_esp32_serial_guard(_resolve_flash_serial_context, reset_pulse=True)
def esp32_recover_route():
    data = request.get_json(silent=True) or {}
    port = g.get('esp32_serial_port')
    if not port:
        esp_config = load_esp_config()
        port = _resolve_flash_serial_port(data, esp_config)
    force_claim = g.get('esp32_force_claim')
    if force_claim is None:
        force_claim = _resolve_force_claim(data.get('force_claim'))
    try:
        result = recover_and_flash_factory(port, force_claim=force_claim)
    except FirmwarePreflightError as exc:
        return jsonify(_serialize_firmware_preflight_error(exc)), 500
    except Exception as exc:
        return jsonify(_serialize_flash_error(exc)), 500
    return jsonify({
        'ok': True,
        'message': 'Factory restore completed.',
        'diagnostics_url': url_for('esp32_diagnostics'),
        **result,
    })


@app.route('/api/esp32/firmware/upload', methods=['POST'])
def esp32_firmware_upload():
    slot = (request.form.get('slot') or '').strip().lower()
    upload = request.files.get('file')
    if not slot or upload is None:
        abort(400, description='slot and file are required')

    allowed = {item[0]: item[2] for item in esp32_firmware_utils.RECOVER_FLASH_LAYOUT}
    if slot not in allowed:
        abort(400, description='Invalid firmware slot')
    if not upload.filename:
        abort(400, description='Missing firmware filename')

    directory = esp32_firmware_utils.firmware_directory()
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / allowed[slot]
    upload.save(dest)
    if dest.stat().st_size < 4096:
        abort(400, description='Firmware image looks too small')

    return jsonify({'ok': True, 'slot': slot, 'path': str(dest)})


@app.route('/api/esp32/firmware/status')
def esp32_firmware_status():
    from homeauto.esp32.flash import firmware_status
    return jsonify(firmware_status())


@app.route('/api/esp32/diagnostics')
def esp32_diagnostics():
    return jsonify(get_flash_diagnostics())


@app.route('/api/esp32/register', methods=['POST'])
def esp32_register():
    data = request.get_json(silent=True) or {}
    name = data.get('name')
    token = data.get('token')
    ip = data.get('ip')
    mac_input = data.get('mac')
    mac = _normalize_mac(mac_input)
    token_prefix = None
    if token:
        token_prefix = token[:6] + ('...' if len(token) > 6 else '')
    if not name or not token or not ip:
        log.warning(
            "ESP32 registration failed: missing required fields name=%s ip=%s mac=%s token_prefix=%s "
            "token_mismatch=%s mac_mismatch=%s",
            name,
            ip,
            mac_input,
            token_prefix,
            False,
            False,
        )
        with CFG_LOCK:
            _mark_esp32_connection_status(
                name,
                status='registration_error',
                detail='Registration payload missing required fields (name/token/ip).',
            )
        abort(400)
    stored = INTERFACES.get(name)

    def _find_interface_by_token_mac(tok: str, mac_value: str | None) -> tuple[str, Dict[str, Any]] | tuple[None, None]:
        """Resolve an ESP32 interface when firmware name does not match.

        Some provisioning flows can leave a stale NAME on the device while token
        and MAC are still correct. In that case, try to recover by uniquely
        matching token+MAC (or token only when no MAC is provisioned).
        """

        matches: list[tuple[str, Dict[str, Any]]] = []
        for iface_name, iface in INTERFACES.items():
            if iface.get('type') != 'ESP32':
                continue
            if iface.get('token') != tok:
                continue
            iface_raw_mac = iface.get('mac')
            iface_mac = _normalize_mac(iface_raw_mac)
            if mac_value:
                if iface_mac and iface_mac == mac_value:
                    matches.append((iface_name, iface))
                elif not iface_mac and not iface_raw_mac:
                    matches.append((iface_name, iface))
            elif not iface_mac and not iface_raw_mac:
                matches.append((iface_name, iface))
        if len(matches) == 1:
            return matches[0]
        return None, None

    stored_raw_mac = stored.get('mac') if stored else None
    stored_mac = _normalize_mac(stored_raw_mac) if stored else None
    mac_matches = False
    if not mac_input:
        if stored_mac or stored_raw_mac:
            log.warning(
                'ESP32 registration rejected due to missing MAC (name=%r ip=%r)',
                name,
                ip,
            )
            with CFG_LOCK:
                _mark_esp32_connection_status(
                    name,
                    status='registration_error',
                    detail='Registration rejected because MAC address is required but missing.',
                )
            abort(400, description='Missing MAC address')
        log.warning(
            'ESP32 registration proceeding without MAC address (name=%r ip=%r)',
            name,
            ip,
        )
    if mac and stored_mac:
        mac_matches = stored_mac == mac
    elif stored_raw_mac and mac_input:
        mac_matches = stored_raw_mac.strip().lower() == mac_input.strip().lower()
    token_mismatch = stored is not None and stored.get('token') != token

    if stored is None or token_mismatch:
        resolved_name, resolved_iface = _find_interface_by_token_mac(token, mac)
        if resolved_iface is not None:
            log.warning(
                'ESP32 registration recovered from name/token mismatch: requested_name=%s resolved_name=%s ip=%s mac=%s',
                name,
                resolved_name,
                ip,
                mac_input,
            )
            name = resolved_name
            stored = resolved_iface
            stored_raw_mac = stored.get('mac')
            stored_mac = _normalize_mac(stored_raw_mac)
            token_mismatch = stored.get('token') != token
            if mac and stored_mac:
                mac_matches = stored_mac == mac
            elif stored_raw_mac and mac_input:
                mac_matches = stored_raw_mac.strip().lower() == mac_input.strip().lower()

    if stored is None or token_mismatch:
        log.warning(
            "ESP32 registration failed: interface lookup/token mismatch name=%s ip=%s mac=%s "
            "token_prefix=%s token_mismatch=%s mac_mismatch=%s interface_found=%s",
            name,
            ip,
            mac_input,
            token_prefix,
            token_mismatch,
            False,
            stored is not None,
        )
        with CFG_LOCK:
            _mark_esp32_connection_status(
                name,
                status='registration_error',
                detail='Registration rejected because name/token did not match a pending device.',
            )
        abort(404)
    if stored_raw_mac and not mac_matches:
        log.warning(
            "ESP32 registration failed: MAC mismatch name=%s ip=%s mac=%s token_prefix=%s "
            "token_mismatch=%s mac_mismatch=%s stored_mac=%s",
            name,
            ip,
            mac_input,
            token_prefix,
            False,
            True,
            stored_raw_mac,
        )
        with CFG_LOCK:
            _mark_esp32_connection_status(
                name,
                status='registration_error',
                detail='Registration rejected because MAC did not match provisioned device.',
            )
        abort(404)
    with CFG_LOCK:
        INTERFACES[name]['ip'] = ip
        INTERFACES[name]['mac'] = mac or mac_input
        _mark_esp32_connection_status(
            name,
            status='online',
            detail='Registered from Wi-Fi firmware and accepted by HomeAuto.',
        )
        evt = {'event': 'device_online', 'data': {'name': name, 'ip': ip}}
        scheduler.queue_event(evt)
    state.config_dirty = True
    _run_esp32_registration_sequence(name)

    response: Dict[str, Any] = {'ok': True}
    mqtt_bootstrap = _build_esp32_mqtt_bootstrap(name)
    if mqtt_bootstrap:
        response['mqtt'] = mqtt_bootstrap
    return jsonify(response)


def _build_esp32_mqtt_bootstrap(device_id: str) -> Optional[Dict[str, Any]]:
    """Return optional MQTT bootstrap data for firmware registration responses."""

    raw_bootstrap = SETTINGS.get('esp32_mqtt_bootstrap')
    bootstrap = raw_bootstrap if isinstance(raw_bootstrap, MappingABC) else {}
    host = (bootstrap.get('host') or '').strip()
    if not host:
        return None

    tls = bool(bootstrap.get('tls'))
    port = bootstrap.get('port')
    if port in (None, ''):
        port = 8883 if tls else 1883

    token_reference = bootstrap.get('token_ref')
    if token_reference in (None, ''):
        token_reference = 'interface.token'

    qos_defaults = bootstrap.get('qos_defaults')
    if not isinstance(qos_defaults, MappingABC):
        qos_defaults = {'telemetry': 0, 'state': 1, 'commands': 1}

    topic_base = build_topic_base(device_id, bootstrap.get('topic_base'))
    mqtt_payload: Dict[str, Any] = {
        'host': host,
        'port': port,
        'tls': tls,
        'client_id': (bootstrap.get('client_id') or device_id),
        'username': bootstrap.get('username') or device_id,
        'token_ref': token_reference,
        'topic_base': topic_base,
        'topics': build_device_topics(device_id, topic_base),
        'acl': build_device_acl(device_id, topic_base),
        'keepalive_s': bootstrap.get('keepalive_s', 60),
        'qos_defaults': dict(qos_defaults),
    }
    password_ref = bootstrap.get('password_ref')
    if password_ref not in (None, ''):
        mqtt_payload['password_ref'] = password_ref
    return mqtt_payload


def _run_esp32_registration_sequence(name: str) -> None:
    """Replay pin setup and state to a freshly registered ESP32."""

    iface = INTERFACES.get(name)
    if not iface or iface.get('type') != 'ESP32':
        return
    devices = [d for d in DEVICES if d.get('interface') == name]
    for dev in devices:
        try:
            setup_pin(dev)
        except Exception as e:  # pragma: no cover - defensive
            log.warning('ESP32 setup after registration failed: %s', e)
        try:
            _esp32_rpc(
                iface,
                {'action': 'state', 'pin': dev.get('pin'), 'token': iface.get('token')},
            )
        except Exception as e:  # pragma: no cover - defensive
            log.warning('ESP32 state sync after registration failed: %s', e)




@app.route('/api/esp32/command', methods=['POST'])
def esp32_command():
    data = request.get_json(silent=True) or {}
    device_id = data.get('device_id')
    cmd = data.get('cmd')
    params = data.get('params')
    timeout_s = data.get('timeout_s')
    retries = data.get('retries')
    if not isinstance(device_id, str) or not device_id.strip():
        abort(400, description='device_id is required')
    try:
        result = publish_esp32_command(
            device_id=device_id.strip(),
            cmd=cmd,
            params=params,
            timeout_s=timeout_s,
            retries=retries,
        )
    except CommandValidationError as exc:
        abort(400, description=str(exc))
    except CommandTimeoutError as exc:
        return jsonify({'ok': False, 'error': str(exc), 'status': 'timeout'}), 504
    return jsonify({'ok': True, **result})


@app.route('/api/esp32/cmd_ack', methods=['POST'])
def esp32_command_ack():
    data = request.get_json(silent=True) or {}
    device_id = data.get('device_id')
    payload = data.get('payload')
    if not isinstance(device_id, str) or not device_id.strip():
        abort(400, description='device_id is required')
    if payload is None:
        payload = json.dumps(data)
    elif isinstance(payload, dict):
        payload = json.dumps(payload)
    elif not isinstance(payload, str):
        abort(400, description='payload must be an object or JSON string')

    accepted = record_esp32_command_ack(device_id=device_id.strip(), payload=payload)
    if not accepted:
        return jsonify({'ok': False, 'error': 'invalid_or_unmatched_ack_payload'}), 400
    return jsonify({'ok': True})

@app.route('/api/esp32/ports')
@_esp32_serial_guard(_resolve_ports_serial_context)
def esp32_ports():
    """List available serial ports."""
    ports = g.get('esp32_ports')
    if ports is not None:
        error = g.get('esp32_ports_error')
        if error:
            return jsonify({"ports": ports, "error": error}), 500
        return jsonify(ports)
    from homeauto.esp32.flash import list_serial_ports
    try:
        return jsonify(list_serial_ports())
    except RuntimeError as e:
        return jsonify({"ports": [], "error": str(e)}), 500


@app.route('/api/gpio/pins')
def gpio_pin_map():
    """Return GPIO pin capability map and detected modes."""
    pin_info = _normalize_pin_info_map(SETTINGS.get('gpio_pin_modes'))
    auto_caps = _normalize_auto_caps_map(SETTINGS.get('gpio_pin_auto_caps'))
    if not pin_info and not MOCK_GPIO:
        ok, _ = ensure_gpio(password=None)
        if ok:
            try:
                output = subprocess.check_output(['gpio', 'readall'], text=True)
                pin_info = _normalize_pin_info_map(parse_gpio_readall(output))
                SETTINGS['gpio_pin_modes'] = pin_info
                detected_caps = detect_pin_capabilities(pin_info)
                SETTINGS['gpio_pin_auto_caps'] = detected_caps
                auto_caps = _normalize_auto_caps_map(detected_caps)
            except Exception as e:
                log.warning('gpio readall failed: %s', e)
                pin_info = {}
                auto_caps = {}
        else:
            pin_info = {}
            auto_caps = {}
    safe_modes = {'IN', 'OUT', 'OFF'}
    force = bool(SETTINGS.get('force_pins'))
    gpio_iface = _select_gpio_interface()
    reserved_pins, _, _ = _collect_gpio_reservations(gpio_iface)
    data = {}
    all_pins = sorted(set(GPIO_PIN_CAPS.keys()) | set(auto_caps.keys()))
    for pin in all_pins:
        caps = set(GPIO_PIN_CAPS.get(pin, set()))
        dyn_caps = auto_caps.get(pin)
        if dyn_caps:
            caps.update(dyn_caps)
        meta = pin_info.get(pin, {})
        meta_map = meta if isinstance(meta, MappingABC) else None
        mode = meta_map.get('mode') if meta_map is not None else meta
        reserved = pin in reserved_pins
        display_caps = _expanded_pin_caps(caps)
        mode_upper = (mode or '').upper()
        alt_mode = mode_upper.startswith('ALT') if mode else False
        mode_safe = force or mode_upper in safe_modes or alt_mode or mode is None
        name: Optional[str] = None
        aliases: List[str] = []
        description: Optional[str] = None
        if meta_map:
            raw_name = meta_map.get('name')
            alt_name = meta_map.get('alt')
            if raw_name not in (None, ''):
                name = str(raw_name).strip()
            alias_source = meta_map.get('aliases')
            if isinstance(alias_source, (list, tuple, set)):
                aliases = [str(alias).strip() for alias in alias_source if str(alias).strip()]
            elif alias_source not in (None, ''):
                aliases = [str(alias_source).strip()]
            if alt_name not in (None, ''):
                alt_clean = str(alt_name).strip()
                if not name:
                    name = alt_clean
                elif alt_clean and alt_clean != name:
                    aliases.append(alt_clean)
            raw_desc = meta_map.get('description')
            if raw_desc not in (None, ''):
                description = str(raw_desc).strip()
        seen_aliases: Set[str] = set()
        cleaned_aliases: List[str] = []
        for alias in aliases:
            if not alias or alias == name or alias in seen_aliases:
                continue
            seen_aliases.add(alias)
            cleaned_aliases.append(alias)
        data[str(pin)] = {
            'caps': sorted(display_caps),
            'mode': mode,
            'usable': mode_safe and not reserved,
            'reserved': reserved,
        }
        if name:
            data[str(pin)]['name'] = name
        if cleaned_aliases:
            data[str(pin)]['aliases'] = cleaned_aliases
        if description:
            data[str(pin)]['description'] = description
    return jsonify(data)


@app.route('/api/mcp23017/pins')
def mcp_pin_map():
    """Return MCP23017 pin capability map."""
    return jsonify({k: sorted(_expanded_pin_caps(v)) for k, v in MCP_PIN_CAPS.items()})


@app.route('/api/esp32/pins')
def esp32_pin_map():
    """Return ESP32 pin capability map."""
    return jsonify(ESP32_PIN_MAP)


@app.route('/api/esp32/schemas')
def esp32_schemas():
    """List built-in and saved ESP32 schemas along with assignments."""
    entries = _builtin_schema_entries() + _saved_schema_entries()
    assignments = SETTINGS.get('esp32_schema_assignments')
    if not isinstance(assignments, dict):
        assignments = {}
    return jsonify({'schemas': entries, 'assignments': assignments})


@app.route('/api/esp32/schemas/upload', methods=['POST'])
def upload_esp32_schema():
    """Persist an uploaded ESP32 schema for reuse."""
    if 'file' not in request.files:
        abort(400, description='Schema file missing')
    file = request.files['file']
    raw = file.read()
    try:
        schema = json.loads(raw)
    except Exception:
        abort(400, description='Invalid JSON schema file')
    if not isinstance(schema, dict):
        abort(400, description='Schema must be a JSON object')
    _sanitize_types(schema)
    name = (request.form.get('name') or Path(file.filename).stem).strip()
    label = (request.form.get('label') or name).strip()
    description = (request.form.get('description') or '').strip()
    board = (request.form.get('board') or schema.get('board') or '').strip() or None
    if not name:
        abort(400, description='Schema name required')
    entry = {
        'name': name,
        'label': label,
        'description': description,
        'board': board,
        'schema': schema,
    }
    with CFG_LOCK:
        library = _load_saved_schema_library()
        library[name] = entry
        SETTINGS['esp32_schema_library'] = library
        state.config_dirty = True
    saved_entry = _schema_entry_by_name(name)
    return (
        jsonify({'ok': True, 'schema': saved_entry or entry}),
        201,
    )


@app.route('/api/esp32/schema', methods=['POST'])
@_esp32_serial_guard(_resolve_schema_serial_context, reset_pulse=True)
def esp32_pin_schema():
    """Transmit a pin schema to a registered ESP32."""
    data = request.get_json(silent=True) or {}
    name = data.get('name')
    pin_schema = data.get('pin_schema')
    schema_name = data.get('schema_name')
    schema_source = _normalize_schema_source(data.get('schema_source'))
    if isinstance(schema_name, str):
        schema_name = schema_name.strip() or None
    else:
        schema_name = None
    if not name or pin_schema is None:
        abort(400)
    if isinstance(pin_schema, (dict, list)):
        _sanitize_types(pin_schema)
    iface = INTERFACES.get(name)
    if not iface or iface.get('type') != 'ESP32':
        abort(404)
    line_str = f'PINSCHEMA:{json.dumps(pin_schema)}\n'
    line = line_str.encode()
    try:
        if iface.get('serial_port'):
            try:  # optional dependency
                import serial  # type: ignore
            except Exception as e:  # pragma: no cover - optional dependency
                raise RuntimeError('PySerial required') from e
            with serial.Serial(iface['serial_port'], 115200, timeout=2) as ser:
                ser.write(line)
                ser.flush()
                resp = ser.readline()
                reply = resp.strip()
        else:
            ip = iface.get('ip')
            if not ip:
                abort(400, description='IP unknown')
            conn = http.client.HTTPConnection(ip, 8266, timeout=2)
            conn.request('POST', '/schema', body=line_str, headers={'Content-Type': 'text/plain'})
            response = conn.getresponse()
            body = response.read().decode().strip()
            conn.close()
            if response.status != 200:
                raise RuntimeError(f'Unexpected response ({response.status})')
            reply = body.encode()
        if reply != b'OK':
            detail = reply.decode(errors='ignore') or 'no response received from device'
            raise RuntimeError(f'PIN schema not accepted ({detail})')
    except Exception as e:
        log.warning('Sending pin schema failed for %s: %s', name, e)
        abort(500, description=str(e))
    with CFG_LOCK:
        if name in INTERFACES:
            INTERFACES[name]['pin_schema'] = pin_schema
            if isinstance(pin_schema, dict) and pin_schema.get('board'):
                INTERFACES[name]['board'] = pin_schema.get('board')
            if not schema_source:
                schema_source = 'schema library' if schema_name else 'manual'
            if schema_name:
                assignments = SETTINGS.get('esp32_schema_assignments')
                if not isinstance(assignments, dict):
                    assignments = {}
                assignments[name] = schema_name
                SETTINGS['esp32_schema_assignments'] = assignments
                INTERFACES[name]['schema_name'] = schema_name
            if schema_source:
                INTERFACES[name]['schema_source'] = schema_source
        state.config_dirty = True
    return jsonify(ok=True)


def validate_esp32_pin(pin: int, device_type: str) -> None:
    """Ensure the given ``pin`` supports ``device_type`` on ESP32."""
    caps = ESP32_PIN_MAP.get(pin)
    if caps is None:
        abort(400, description='Unknown pin')
    caps_upper = {cap.upper() for cap in caps}
    if pin not in USABLE_PINS:
        abort(400, description=f'GPIO{pin} is not usable')
    if device_type in ('relay', 'dht22', 'rfid', 'servo', 'motor_board'):
        if 'INPUT_ONLY' in caps_upper:
            abort(400, description=f'GPIO{pin} does not support output')
    if device_type == 'touch':
        if 'TOUCH' not in caps:
            abort(400, description=f'GPIO{pin} does not support touch')
    elif device_type == 'analog':
        if 'ADC' not in caps:
            abort(400, description=f'GPIO{pin} does not support analog')
    elif device_type in ('i2c', 'servo', 'motor_board'):
        if 'INPUT_ONLY' in caps_upper:
            abort(400, description=f'GPIO{pin} cannot drive I2C signals')
    elif device_type == 'spi':
        if not _has_cap_family(caps, 'SPI'):
            abort(400, description=f'GPIO{pin} does not support SPI')

GPIO_PIN_CAPS: Dict[int, set[str]] = {
    i: {'IN', 'OUT'} for i in range(0, 28)
}
GPIO_PIN_CAPS[8].add('I2C_SDA')
GPIO_PIN_CAPS[9].add('I2C_SCL')
GPIO_PIN_CAPS[12].add('SPI_MOSI')
GPIO_PIN_CAPS[13].add('SPI_MISO')
GPIO_PIN_CAPS[14].add('SPI_SCK')


def validate_gpio_pin(pin: int, device_type: str) -> None:
    """Ensure the given ``pin`` supports ``device_type`` on native GPIO."""
    caps = GPIO_PIN_CAPS.get(pin)
    if caps is None:
        abort(400, description='Unknown pin')
    machine = str(SETTINGS.get('machine', '') or '').lower()
    if device_type == 'dht22' and machine == 'orangepi':
        abort(400, description='DHT22 sensors are not supported on Orange Pi hardware')
    if device_type in ('relay', 'dht22', 'rfid'):
        if 'OUT' not in caps:
            abort(400, description=f'GPIO{pin} does not support output')
    elif device_type == 'sensor':
        if 'IN' not in caps:
            abort(400, description=f'GPIO{pin} does not support input')
    elif device_type == 'analog':
        if 'ADC' not in caps:
            abort(400, description=f'GPIO{pin} does not support analog')
    elif device_type in ('i2c', 'servo'):
        if machine == 'orangepi' and device_type == 'i2c':
            return
        if not _has_cap_family(caps, 'I2C'):
            abort(400, description=f'GPIO{pin} does not support I2C')
    elif device_type == 'spi':
        if not _has_cap_family(caps, 'SPI'):
            abort(400, description=f'GPIO{pin} does not support SPI')


MCP_PIN_CAPS: Dict[int, set[str]] = {i: {'IN', 'OUT'} for i in range(16)}


def validate_mcp_pin(pin: int, device_type: str) -> None:
    """Ensure the given ``pin`` supports ``device_type`` on MCP23017."""
    caps = MCP_PIN_CAPS.get(pin)
    if caps is None:
        abort(400, description='Unknown pin')
    if device_type not in ('relay', 'sensor', 'touch'):
        abort(400, description=f'MCP23017 does not support {device_type}')
    if device_type == 'relay' and 'OUT' not in caps:
        abort(400, description=f'MCP pin {pin} does not support output')
    if device_type in ('sensor', 'touch') and 'IN' not in caps:
        abort(400, description=f'MCP pin {pin} does not support input')


def _validate_bus_pins(
    device_type: str,
    primary: int,
    pins: list,
    iface_type: str,
    interface_name: str | None = None,
    current_device: dict | None = None,
) -> None:
    """Validate multi-pin requirements for bus-based device types."""
    if device_type in ('i2c', 'servo'):
        if len(pins) != 1 or pins[0].get('label') != 'scl':
            abort(400, description='I2C requires SDA and SCL pins')
        if iface_type == 'ESP32':
            sda_caps = {cap.upper() for cap in ESP32_PIN_MAP.get(primary, [])}
            scl_caps = {cap.upper() for cap in ESP32_PIN_MAP.get(pins[0]['pin'], [])}
            if 'INPUT_ONLY' in sda_caps or 'INPUT_ONLY' in scl_caps:
                abort(400, description='Invalid I2C pin selection')
    elif device_type == 'spi':
        labels = {p.get('label') for p in pins}
        if len(pins) != 2 or labels != {'miso', 'sck'}:
            abort(400, description='SPI requires MOSI, MISO, and SCK pins')
        if iface_type == 'ESP32':
            mosi_caps = ESP32_PIN_MAP.get(primary, [])
            miso_pin = next(p for p in pins if p.get('label') == 'miso')['pin']
            sck_pin = next(p for p in pins if p.get('label') == 'sck')['pin']
            miso_caps = ESP32_PIN_MAP.get(miso_pin, [])
            sck_caps = ESP32_PIN_MAP.get(sck_pin, [])
            if (
                not _caps_include_role(mosi_caps, 'SPI_MOSI')
                or not _caps_include_role(miso_caps, 'SPI_MISO')
                or not (
                    _caps_include_role(sck_caps, 'SPI_SCK')
                    or _caps_include_role(sck_caps, 'SPI_CLK')
                )
            ):
                abort(400, description='Invalid SPI pin selection')
    elif device_type == 'motor_board':
        if iface_type != 'ESP32':
            abort(400, description='Motor board requires ESP32 interface')
        labels = {p.get('label') for p in pins}
        if 'scl' not in labels:
            abort(400, description='I2C requires SDA and SCL pins')
        motor_pins = [p for p in pins if p.get('label') == 'motor']
        if not motor_pins:
            abort(400, description='Select at least one motor channel')
        invalid_labels = labels.difference({'scl', 'motor'})
        if invalid_labels:
            abort(400, description='Motor board pins must map SCL and motor channels only')
        sda_caps = {cap.upper() for cap in ESP32_PIN_MAP.get(primary, [])}
        scl_pin = next(p['pin'] for p in pins if p.get('label') == 'scl')
        scl_caps = {cap.upper() for cap in ESP32_PIN_MAP.get(scl_pin, [])}
        if 'INPUT_ONLY' in sda_caps or 'INPUT_ONLY' in scl_caps:
            abort(400, description='Invalid I2C pin selection')
        if interface_name:
            existing_bus = next(
                (
                    (d['pin'], next((p['pin'] for p in d.get('pins', []) if isinstance(p, dict) and p.get('label') == 'scl'), None))
                    for d in DEVICES
                    if d.get('type') == 'motor_board'
                    and d.get('interface') == interface_name
                    and d is not current_device
                ),
                None,
            )
            if existing_bus:
                existing_sda, existing_scl = existing_bus
                if existing_scl is None or existing_sda is None:
                    abort(400, description='Existing motor board is missing I2C pins')
                if existing_sda != primary or existing_scl != scl_pin:
                    abort(400, description='Motor board devices must share the same SDA/SCL pins')

# ── ASR endpoint ─────────────────────────────────────────────────────

@app.route('/api/asr', methods=['POST'])
@login_required
def asr_route():
    """Accept audio data and return transcribed text."""
    if 'file' not in request.files:
        abort(400)
    data = request.files['file'].read()
    engine = SETTINGS.get('asr_engine', 'vosk')
    try:
        recognizer = ASR(engine)
        text = recognizer.transcribe(data)
    except Exception as e:
        log.exception('ASR failure: %s', e)
        abort(500, description='ASR error')
    ASR_REQUESTS.inc()
    evt = {'event': 'asr', 'data': {'text': text}}
    scheduler.queue_event(evt)
    intent = parse_intent(text)
    if intent:
        handle_intent(intent)
    return jsonify({'text': text})

# Manage categories
@app.route('/categories')
def list_categories():
    return jsonify(CATEGORIES)

@app.route('/categories/stats')
def category_stats():
    stats = []
    for cname in CATEGORIES:
        relays = [
            d for d in DEVICES
            if d.get('type') == 'relay' and cname in d.get('categories', [])
        ]
        relay_on = sum(1 for d in relays if int(d.get('value', 0)) == 1)
        relay_total = len(relays)
        relay_off = relay_total - relay_on
        touches = [
            d
            for d in DEVICES
            if d.get('type') in ('sensor', 'touch')
            and cname in d.get('categories', [])
        ]
        touch_on = sum(1 for d in touches if d.get('enabled', True))
        touch_total = len(touches)
        touch_off = touch_total - touch_on
        stats.append(
            {
                'name': cname,
                'relay': {
                    'total': relay_total,
                    'on': relay_on,
                    'off': relay_off,
                },
                'touch': {
                    'total': touch_total,
                    'on': touch_on,
                    'off': touch_off,
                },
            }
        )
    return jsonify(stats)

@app.route('/category', methods=['POST'])
def add_category():
    data = request.get_json(silent=True) or {}
    name = str(data.get('name', '')).strip()
    if not name:
        abort(400)
    if name not in CATEGORIES:
        with CFG_LOCK:
            CATEGORIES.append(name)
        state.config_dirty = True
    return jsonify(ok=True)

@app.route('/category/<name>', methods=['PUT'])
def rename_category(name: str):
    if name in PROTECTED_CATEGORIES:
        abort(400)
    if name not in CATEGORIES:
        abort(404)
    data = request.get_json(silent=True) or {}
    new_name = str(data.get('name', '')).strip()
    if not new_name or new_name in CATEGORIES or new_name in PROTECTED_CATEGORIES:
        abort(400)
    with CFG_LOCK:
        idx = CATEGORIES.index(name)
        CATEGORIES[idx] = new_name
        for dev in DEVICES:
            if 'categories' in dev:
                dev['categories'] = sorted(
                    new_name if c == name else c for c in dev['categories']
                )
        with app.app_context():
            cat = Category.query.filter_by(name=name).first()
            if cat:
                cat.name = new_name
                db.session.commit()
    state.config_dirty = True
    return jsonify(ok=True)

@app.route('/category/<name>', methods=['DELETE'])
def delete_category(name: str):
    if name in PROTECTED_CATEGORIES:
        abort(400)
    if name not in CATEGORIES:
        abort(404)
    with CFG_LOCK:
        CATEGORIES.remove(name)
        for dev in DEVICES:
            if 'categories' in dev and name in dev['categories']:
                dev['categories'].remove(name)
                dev['categories'] = sorted(dev['categories'])
    state.config_dirty = True
    return jsonify(ok=True)

# Set all devices in a category to on/off or enable/disable sensors
@app.route('/category/<name>/set', methods=['POST'])
def set_category(name: str):
    if name not in CATEGORIES:
        abort(404)
    data = request.get_json(silent=True) or {}
    try:
        val = int(data.get('value'))
    except (TypeError, ValueError):
        abort(400)
    if val not in (0, 1):
        abort(400)
    include_sensors = data.get('include_sensors', True)
    count = 0
    for dev in DEVICES:
        if name in dev.get('categories', []):
            if dev['type'] == 'relay':
                set_device_state(dev, val, actor=f'category:{name}')
                count += 1
            elif include_sensors:
                with CFG_LOCK:
                    dev['enabled'] = bool(val)
                    state.config_dirty = True
                evt = {
                    'event': 'change',
                    'data': enrich_change_payload({
                        'interface': dev['interface'],
                        'pin': dev['pin'],
                        'value': val,
                        'enabled': bool(dev.get('enabled', True)),
                    }),
                }
                scheduler.queue_event(evt)
                count += 1
    return jsonify(ok=True, updated=count)

# Disable all touch sensors
@app.route('/touch_sensors/off', methods=['POST'])
@login_required
@admin_required
def disable_touch_sensors():
    """Globally disable all sensors."""
    count = 0
    for dev in DEVICES:
        if dev['type'] in ('sensor', 'touch'):
            with CFG_LOCK:
                dev['enabled'] = False
                state.config_dirty = True
            evt = {
                'event': 'change',
                'data': enrich_change_payload({
                    'interface': dev['interface'],
                    'pin': dev['pin'],
                    'value': 0,
                    'enabled': False,
                }),
            }
            scheduler.queue_event(evt)
            count += 1
    log.debug('Disabled %d touch sensors', count)
    return jsonify(ok=True, updated=count)

# Enable all touch sensors
@app.route('/touch_sensors/on', methods=['POST'])
def enable_touch_sensors():
    """Globally enable all sensors."""
    count = 0
    for dev in DEVICES:
        if dev['type'] in ('sensor', 'touch'):
            with CFG_LOCK:
                dev['enabled'] = True
                state.config_dirty = True
                current_value = PIN_STATE.get(
                    (dev['interface'], dev['pin']),
                    dev.get('value', 0),
                )
            evt = {
                'event': 'change',
                'data': enrich_change_payload({
                    'interface': dev['interface'],
                    'pin': dev['pin'],
                    'value': current_value,
                    'enabled': True,
                }),
            }
            scheduler.queue_event(evt)
            count += 1
    log.debug('Enabled %d touch sensors', count)
    return jsonify(ok=True, updated=count)

# Turn on all relays
@app.route('/relays/on', methods=['POST'])
@login_required
@admin_required
def turn_on_relays():
    from homeauto.devices import turn_on_relays as _turn_on_relays

    return _turn_on_relays()

# Turn off all relays
@app.route('/relays/off', methods=['POST'])
@login_required
@admin_required
def turn_off_relays():
    from homeauto.devices import turn_off_relays as _turn_off_relays

    return _turn_off_relays()


# Clear all relay locks
@app.route('/relays/clear-locks', methods=['POST'])
@login_required
@admin_required
def clear_relay_locks():
    from homeauto.devices import clear_relay_locks as _clear_relay_locks

    return _clear_relay_locks()

# Disable touch sensors in a specific category
@app.route('/category/<name>/touch_off', methods=['POST'])
@login_required
@admin_required
def disable_touch_category(name: str):
    if name not in CATEGORIES:
        abort(404)
    count = 0
    for dev in DEVICES:
        if name in dev.get('categories', []) and dev['type'] in ('sensor', 'touch'):
            with CFG_LOCK:
                dev['enabled'] = False
                state.config_dirty = True
            evt = {
                'event': 'change',
                'data': enrich_change_payload({
                    'interface': dev['interface'],
                    'pin': dev['pin'],
                    'value': 0,
                    'enabled': False,
                }),
            }
            scheduler.queue_event(evt)
            count += 1
    return jsonify(ok=True, updated=count)

# Enable touch sensors in a specific category
@app.route('/category/<name>/touch_on', methods=['POST'])
def enable_touch_category(name: str):
    if name not in CATEGORIES:
        abort(404)
    count = 0
    for dev in DEVICES:
        if name in dev.get('categories', []) and dev['type'] in ('sensor', 'touch'):
            with CFG_LOCK:
                dev['enabled'] = True
                state.config_dirty = True
                current_value = PIN_STATE.get(
                    (dev['interface'], dev['pin']),
                    dev.get('value', 0),
                )
            evt = {
                'event': 'change',
                'data': enrich_change_payload({
                    'interface': dev['interface'],
                    'pin': dev['pin'],
                    'value': current_value,
                    'enabled': True,
                }),
            }
            scheduler.queue_event(evt)
            count += 1
    return jsonify(ok=True, updated=count)



@app.route('/category/<name>/strobe', methods=['POST'])
@login_required
@admin_required
def strobe_category(name: str):
    """Enable strobe mode across all relays in a category."""
    if name not in CATEGORIES:
        abort(404)
    data = request.get_json(silent=True) or {}
    if 'rate' not in data:
        abort(400, description='rate is required')
    try:
        rate = float(data.get('rate'))
    except (TypeError, ValueError):
        abort(400, description='rate must be a number')
    if not _strobe_rate_valid(rate):
        abort(400, description=f'rate must be between {STROBE_RATE_MIN} and {STROBE_RATE_MAX}')
    count = 0
    for dev in DEVICES:
        if dev.get('type') != 'relay' or name not in dev.get('categories', []):
            continue
        with CFG_LOCK:
            dev['strobe_enabled'] = True
            dev['strobe_rate'] = rate
            state.config_dirty = True
        set_device_state(dev, 1, actor=f'category:{name}:strobe')
        count += 1
    return jsonify(ok=True, updated=count, rate=rate)


@app.route('/category/<name>/strobe_off', methods=['POST'])
@login_required
@admin_required
def strobe_off_category(name: str):
    """Disable strobe mode across all relays in a category."""
    if name not in CATEGORIES:
        abort(404)
    count = 0
    for dev in DEVICES:
        if dev.get('type') != 'relay' or name not in dev.get('categories', []):
            continue
        with CFG_LOCK:
            dev['strobe_enabled'] = False
            state.config_dirty = True
        _stop_strobe(dev)
        count += 1
    return jsonify(ok=True, updated=count)

# ── Sequence categories and sequences ───────────────────────────────────

@app.route('/sequence_categories')
def list_sequence_categories():
    return jsonify(SEQUENCE_CATEGORIES)


@app.route('/sequence_category', methods=['POST'])
def add_sequence_category():
    data = request.get_json(silent=True) or {}
    name = str(data.get('name', '')).strip()
    if not name:
        abort(400)
    if name not in SEQUENCE_CATEGORIES:
        with CFG_LOCK:
            SEQUENCE_CATEGORIES.append(name)
            state.config_dirty = True
    return jsonify(ok=True)


@app.route('/sequences')
def list_sequences():
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for seq in SEQUENCES:
        cat = seq.get('category', '')
        grouped.setdefault(cat, []).append(seq)
    grouped['groups'] = SEQUENCE_GROUPS
    return jsonify(grouped)


@app.route('/sequence', methods=['POST'])
def add_sequence():
    data = request.get_json(silent=True) or {}
    name = str(data.get('name', '')).strip()
    category = str(data.get('category', '')).strip()
    moves = data.get('moves', [])
    groups = data.get('groups', [])
    if not name or not category or not isinstance(moves, list) or not isinstance(groups, list):
        abort(400)

    def _validate_group_payload(group_entries: List[Any]) -> None:
        for group in group_entries:
            if not isinstance(group, MappingABC):
                abort(400, description='Invalid group payload')
            group_name = str(group.get('name', '')).strip()
            group_moves = group.get('moves')
            if not group_name:
                abort(400, description='Group name cannot be empty')
            if not isinstance(group_moves, list):
                abort(400, description='Group moves must be a list')

    _validate_group_payload(groups)

    name_key = name.casefold()
    if any(str(seq.get('name', '')).strip().casefold() == name_key for seq in SEQUENCES):
        abort(409, description='Sequence name already exists')

    with CFG_LOCK:
        SEQUENCES.append({'name': name, 'category': category, 'moves': moves})
        for g in groups:
            if not any(existing.get('name') == g.get('name') for existing in SEQUENCE_GROUPS):
                SEQUENCE_GROUPS.append(g)
        if category not in SEQUENCE_CATEGORIES:
            SEQUENCE_CATEGORIES.append(category)
        state.config_dirty = True
        import homeauto as ha
        ha.SEQUENCES = SEQUENCES
        ha.SEQUENCE_CATEGORIES = SEQUENCE_CATEGORIES
        ha.SEQUENCE_GROUPS = SEQUENCE_GROUPS
    return jsonify(ok=True)


@app.route('/sequence/<name>', methods=['PUT'])
def edit_sequence(name: str):
    data = request.get_json(silent=True) or {}
    new_name = str(data.get('name', '')).strip()
    category = str(data.get('category', '')).strip()
    moves = data.get('moves', [])
    groups = data.get('groups', [])
    if not new_name or not category or not isinstance(moves, list) or not isinstance(groups, list):
        abort(400)

    def _validate_group_payload(group_entries: List[Any]) -> None:
        for group in group_entries:
            if not isinstance(group, MappingABC):
                abort(400, description='Invalid group payload')
            group_name = str(group.get('name', '')).strip()
            group_moves = group.get('moves')
            if not group_name:
                abort(400, description='Group name cannot be empty')
            if not isinstance(group_moves, list):
                abort(400, description='Group moves must be a list')

    _validate_group_payload(groups)

    target_name_key = new_name.casefold()
    with CFG_LOCK:
        seq = next((s for s in SEQUENCES if s.get('name') == name), None)
        if not seq:
            abort(404)
        if any(
            str(existing.get('name', '')).strip().casefold() == target_name_key
            and existing is not seq
            for existing in SEQUENCES
        ):
            abort(409, description='Sequence name already exists')
        seq.update({'name': new_name, 'category': category, 'moves': moves})
        for g in groups:
            if not any(existing.get('name') == g.get('name') for existing in SEQUENCE_GROUPS):
                SEQUENCE_GROUPS.append(g)
        if category not in SEQUENCE_CATEGORIES:
            SEQUENCE_CATEGORIES.append(category)
        used = {s['category'] for s in SEQUENCES}
        SEQUENCE_CATEGORIES[:] = [c for c in SEQUENCE_CATEGORIES if c in used]
        state.config_dirty = True
        import homeauto as ha
        ha.SEQUENCES = SEQUENCES
        ha.SEQUENCE_CATEGORIES = SEQUENCE_CATEGORIES
        ha.SEQUENCE_GROUPS = SEQUENCE_GROUPS
    return jsonify(ok=True)


@app.route('/sequence/<name>', methods=['DELETE'])
def delete_sequence(name: str):
    with CFG_LOCK:
        idx = next((i for i, s in enumerate(SEQUENCES) if s.get('name') == name), None)
        if idx is None:
            abort(404)
        SEQUENCES.pop(idx)
        used = {s['category'] for s in SEQUENCES}
        SEQUENCE_CATEGORIES[:] = [c for c in SEQUENCE_CATEGORIES if c in used]
        state.config_dirty = True
        import homeauto as ha
        ha.SEQUENCES = SEQUENCES
        ha.SEQUENCE_CATEGORIES = SEQUENCE_CATEGORIES
    return jsonify(ok=True)


@app.route('/sequence/<name>/run', methods=['POST'])
def run_sequence_route(name: str):
    seq = next((s for s in SEQUENCES if s.get('name') == name), None)
    if not seq:
        abort(404)
    threading.Thread(target=run_sequence, args=(seq,), daemon=True).start()
    return jsonify(ok=True)


# Manage hardware interfaces
@app.route('/interface/<name>', methods=['PUT'])
def add_interface(name: str):
    """Add or update a hardware interface."""
    data = request.get_json(silent=True) or {}
    _sanitize_types(data)
    if 'type' not in data:
        abort(400)
    mux_channel = data.get('mux_channel')
    if mux_channel is not None and not (isinstance(mux_channel, int) and 0 <= mux_channel <= 7):
        abort(400, description='Invalid mux_channel; expected integer in range 0-7')

    new_iface = name not in INTERFACES
    with CFG_LOCK:
        mux_interface = data.get('mux_interface')
        if mux_interface is not None:
            if mux_interface == name:
                abort(400, description='mux_interface cannot reference itself')
            parent = INTERFACES.get(mux_interface)
            if parent is None or parent.get('type') != 'TCA9548A':
                abort(400, description='Unknown mux_interface')

        iface = INTERFACES.get(name, {})
        iface.update({k: data[k] for k in ['type', 'bus', 'address', 'mux_interface', 'mux_channel', 'serial_port', 'ip', 'token'] if k in data})
        INTERFACES[name] = iface
        if new_iface:
            if iface.get('type') == 'MCP23017':
                for pin in range(16):
                    if any(d['interface'] == name and d['pin'] == pin for d in DEVICES):
                        continue
                    dev = {
                        'interface': name,
                        'pin': pin,
                        'name': f'{name} {pin}',
                        'type': 'relay',
                        'group': 'Ungrouped',
                        'value': 0,
                        'schedule': [],
                        'short_triggers': [],
                        'short_triggers_on': [],
                        'short_triggers_off': [],
                        'categories': [DEFAULT_CATEGORY],
                        'enabled': True,
                    }
                    _coerce_device_types(dev)
                    DEVICES.append(dev)
                    setup_pin(dev)
            elif iface.get('type') == 'ESP32':
                for pin, caps in ESP32_PIN_MAP.items():
                    if pin not in USABLE_PINS:
                        continue
                    if any(d['interface'] == name and d['pin'] == pin for d in DEVICES):
                        continue
                    dev = {
                        'interface': name,
                        'pin': pin,
                        'name': f'{name} {pin}',
                        'type': 'relay' if 'INPUT_ONLY' not in caps else 'sensor',
                        'group': 'Ungrouped',
                        'value': 0,
                        'schedule': [],
                        'short_triggers': [],
                        'short_triggers_on': [],
                        'short_triggers_off': [],
                        'categories': [DEFAULT_CATEGORY],
                        'enabled': True,
                    }
                    _coerce_device_types(dev)
                    if dev.get('type') == 'sensor':
                        dev['force_rearm'] = False
                    DEVICES.append(dev)
                    setup_pin(dev)
    state.config_dirty = True
    return jsonify(ok=True)

@app.route('/interface/<name>', methods=['DELETE'])
def delete_interface(name: str):
    """Delete an interface and any devices using it."""
    if name not in INTERFACES:
        abort(404)
    removed = [d for d in DEVICES if d['interface'] == name]
    if removed:
        log.warning('Removing %d pins with interface %s', len(removed), name)
    with CFG_LOCK:
        DEVICES[:] = [d for d in DEVICES if d['interface'] != name]
        INTERFACES.pop(name)
    state.config_dirty = True
    return jsonify(ok=True, removed=[d['pin'] for d in removed])

# New endpoint to add a device
@app.route('/device', methods=['POST'])
def add_device():
    """Add a new device/pin on an existing interface."""
    data = request.get_json(silent=True) or {}
    log.debug('add_device from %s: %s', request.remote_addr, data)
    if 'schedules' in data and 'schedule' not in data:
        data['schedule'] = data.pop('schedules')
    _sanitize_types(data)
    required = {'interface', 'pin', 'type', 'name'}
    if not required.issubset(data):
        abort(400)
    name = str(data.get('name', '')).strip()
    iface = data['interface']
    try:
        pin = int(data['pin'])
    except Exception:
        abort(400)
    typ = str(data.get('type'))
    if not name:
        abort(400)
    if iface not in INTERFACES:
        abort(400, description='Unknown interface')
    if typ not in (
        'relay', 'sensor', 'touch', 'dht22', 'rfid', 'i2c', 'spi', 'servo', 'motor_board'
    ):
        abort(400)
    strobe_enabled, strobe_rate = _normalize_strobe_settings(typ, data)
    auto_off_enabled, auto_off_ms = _normalize_auto_off_settings(typ, data)
    used = {(d['interface'], d['pin']) for d in DEVICES}
    for d in DEVICES:
        for p in d.get('pins', []):
            pnum = p['pin'] if isinstance(p, dict) else p
            used.add((d['interface'], pnum))
    if (iface, pin) in used:
        abort(400, description='Pin already exists')
    extra_pins = data.get('pins') or []
    seen_extra: set[int] = set()
    for p in extra_pins:
        pnum = p['pin'] if isinstance(p, dict) else p
        if pnum in seen_extra or (iface, pnum) in used or pnum == pin:
            abort(400, description='Pin already exists')
        seen_extra.add(pnum)
    tmp = {'pins': extra_pins}
    _coerce_device_types(tmp)
    extra_pins = tmp.get('pins') or []
    iface_type = INTERFACES[iface]['type']
    if typ == 'rfid' and iface_type != 'ESP32':
        abort(400, description='RFID requires ESP32 interface')
    _validate_bus_pins(typ, pin, extra_pins, iface_type, iface)
    if iface_type == 'ESP32':
        validate_esp32_pin(pin, typ)
        for pnum in seen_extra:
            validate_esp32_pin(pnum, typ)
    elif iface_type == 'GPIO':
        validate_gpio_pin(pin, typ)
        for pnum in seen_extra:
            validate_gpio_pin(pnum, typ)
    elif iface_type == 'MCP23017':
        validate_mcp_pin(pin, typ)
        for pnum in seen_extra:
            validate_mcp_pin(pnum, typ)
    _validate_device_short_trigger_fields(data)
    cooldown_group = _canonicalize_cooldown_group(data.get('cooldown_group'))
    if typ not in ('sensor', 'touch'):
        cooldown_group = None
    dev = {
        'interface': iface,
        'pin': pin,
        'type': typ,
        'name': name,
        'group': data.get('group'),
        'cooldown_group': cooldown_group,
        'value': int(data.get('value', 0)),
        'timer': data.get('timer'),
        'timer_on': data.get('timer_on'),
        'timer_off': data.get('timer_off'),
        'debounce': data.get('debounce'),
        'active_low': bool(data.get('active_low', False)),
        'schedule': data.get('schedule') or [],
        'short_triggers': data.get('short_triggers') or [],
        'short_triggers_on': data.get('short_triggers_on') or [],
        'short_triggers_off': data.get('short_triggers_off') or [],
        'strobe_enabled': strobe_enabled,
        'strobe_rate': strobe_rate,
        'auto_off_enabled': auto_off_enabled,
        'auto_off_ms': auto_off_ms,
        'categories': data.get('categories') or [],
        'touch_sensitivity': data.get('touch_sensitivity'),
        'sensor_threshold': data.get('sensor_threshold'),
        'touch_on_threshold': data.get('touch_on_threshold'),
        'touch_off_threshold': data.get('touch_off_threshold'),
        'use_ema': data.get('use_ema'),
        'force_rearm': bool(data.get('force_rearm')) if typ in ('sensor', 'touch') else False,
        'enabled': data.get('enabled', True),
        'pins': extra_pins,
    }
    _coerce_device_types(dev)
    _validate_device_short_trigger_fields(dev, coerced=True)
    if 'schedule' in data:
        update_device(dev, data)
    else:
        _parse_device_schedule(dev)
        _build_schedule_heap()
    if dev.get('type') == 'relay':
        dev.pop('short_triggers', None)
        dev.pop('short_triggers_on', None)
        dev.pop('short_triggers_off', None)
        dev.pop('touch_sensitivity', None)
        dev.pop('sensor_threshold', None)
        dev.pop('touch_on_threshold', None)
        dev.pop('touch_off_threshold', None)
        dev.pop('use_ema', None)
        dev.pop('debounce', None)
        dev.pop('force_rearm', None)
    else:
        dev.pop('strobe_enabled', None)
        dev.pop('strobe_rate', None)
        dev.pop('auto_off_enabled', None)
        dev.pop('auto_off_ms', None)
        if dev.get('type') not in ('sensor', 'touch'):
            dev.pop('force_rearm', None)
    if 'categories' in dev:
        dev['categories'] = sorted(dev['categories'])
    if dev['type'] == 'relay' and not dev.get('categories'):
        dev['categories'] = [DEFAULT_CATEGORY]
    with CFG_LOCK:
        DEVICES.append(dev)
        for c in dev.get('categories', []):
            if c not in CATEGORIES:
                CATEGORIES.append(c)
    setup_pin(dev)
    state.config_dirty = True
    _build_schedule_heap()
    resp = dev.copy()
    resp.pop('schedule_objs', None)
    return jsonify(resp), 201

# Delete an existing device
@app.route('/device/<iface>/<int:pin>', methods=['DELETE'])
def delete_device(iface: str, pin: int):
    dev = next((d for d in DEVICES if d['pin'] == pin and d['interface']==iface), None)
    if not dev:
        abort(404)
    log.debug('delete_device %s:%s from %s', iface, pin, request.remote_addr)
    _stop_strobe(dev)
    with CFG_LOCK:
        DEVICES.remove(dev)
    state.config_dirty = True
    return jsonify(ok=True)

@app.route('/device/<iface>/<int:pin>', methods=['PUT'])
def update_device_route(iface: str, pin: int):
    """Update device settings and persist them."""
    dev = next((d for d in DEVICES if d['pin'] == pin and d['interface']==iface), None)
    if not dev:
        abort(404)
    data = request.get_json(silent=True) or {}
    log.debug('update_device %s:%s from %s: %s', iface, pin, request.remote_addr, data)
    if 'schedules' in data and 'schedule' not in data:
        data['schedule'] = data.pop('schedules')
    has_iface = 'interface' in data
    if not has_iface:
        data['interface'] = dev['interface']
    _validate_device_short_trigger_fields(data)
    _coerce_device_types(data)
    if 'cooldown_group' in data:
        data['cooldown_group'] = _canonicalize_cooldown_group(data.get('cooldown_group'))
    _validate_device_short_trigger_fields(data, coerced=True)
    if not has_iface:
        data.pop('interface', None)
    if data.get('type', dev['type']) == 'relay' and not data.get('categories') and not dev.get('categories'):
        data['categories'] = [DEFAULT_CATEGORY]
    allowed = [
        'name',
        'type',
        'group',
        'cooldown_group',
        'categories',
        'timer',
        'timer_on',
        'timer_off',
        'auto_off_ms',
        'schedule',
        'debounce',
        'active_low',
        'interface',
        'pin',
        'pins',
    ]
    new_type_guess = data.get('type', dev['type'])
    strobe_enabled, strobe_rate = _normalize_strobe_settings(new_type_guess, data, dev)
    auto_off_enabled, auto_off_ms = _normalize_auto_off_settings(new_type_guess, data, dev)
    if new_type_guess != 'relay':
        allowed += [
            'short_triggers',
            'short_triggers_on',
            'short_triggers_off',
            'touch_sensitivity',
            'sensor_threshold',
            'touch_on_threshold',
            'touch_off_threshold',
            'use_ema',
        ]
    if new_type_guess in ('sensor', 'touch'):
        allowed.append('force_rearm')
    with CFG_LOCK:
        new_pin = int(data.get('pin', dev['pin']))
        new_iface = data.get('interface', dev['interface'])
        if new_iface not in INTERFACES:
            abort(400, description='Unknown interface')
        new_pins = data.get('pins', dev.get('pins') or [])
        pin_nums = [p['pin'] if isinstance(p, dict) else p for p in new_pins]
        if len(set(pin_nums)) != len(pin_nums):
            abort(400, description='Pin already exists')
        used = {(d['interface'], d['pin']) for d in DEVICES if d is not dev}
        for d in DEVICES:
            if d is dev:
                continue
            for p in d.get('pins', []):
                pnum = p['pin'] if isinstance(p, dict) else p
                used.add((d['interface'], pnum))
        if (new_iface, new_pin) in used:
            abort(400, description='Pin already exists')
        for pnum in pin_nums:
            if (new_iface, pnum) in used or pnum == new_pin:
                abort(400, description='Pin already exists')
        iface_type = INTERFACES[new_iface]['type']
        new_type = data.get('type', dev['type'])
        _validate_bus_pins(new_type, new_pin, new_pins, iface_type, new_iface, dev)
        if iface_type == 'ESP32':
            validate_esp32_pin(new_pin, new_type)
            for pnum in pin_nums:
                validate_esp32_pin(pnum, new_type)
        elif iface_type == 'GPIO':
            validate_gpio_pin(new_pin, new_type)
            for pnum in pin_nums:
                validate_gpio_pin(pnum, new_type)
        elif iface_type == 'MCP23017':
            validate_mcp_pin(new_pin, new_type)
            for pnum in pin_nums:
                validate_mcp_pin(pnum, new_type)
        if new_type not in ('sensor', 'touch'):
            data['cooldown_group'] = None
            data.pop('force_rearm', None)
        old_pin = dev['pin']
        old_iface = dev['interface']
        for key in allowed:
            if key in data:
                dev[key] = data[key]
        if new_pin != old_pin or new_iface != old_iface:
            PIN_STATE[(new_iface, new_pin)] = PIN_STATE.pop((old_iface, old_pin), 0)
            old_key = (old_iface, old_pin)
            new_key = (new_iface, new_pin)
            if old_key in TIMERS:
                TIMERS[new_key] = TIMERS.pop(old_key)
                state.timers_dirty = True
    if new_type_guess == 'relay':
        dev['strobe_enabled'] = strobe_enabled
        dev['strobe_rate'] = strobe_rate
        dev['auto_off_enabled'] = auto_off_enabled
        dev['auto_off_ms'] = auto_off_ms
    else:
        dev.pop('strobe_enabled', None)
        dev.pop('strobe_rate', None)
        dev.pop('auto_off_enabled', None)
        dev.pop('auto_off_ms', None)
    _coerce_device_types(dev)
    _validate_device_short_trigger_fields(dev, coerced=True)
    if 'schedule' in data:
        update_device(dev, data)
    else:
        _parse_device_schedule(dev)
        _build_schedule_heap()
    if 'categories' in dev:
        dev['categories'] = sorted(dev['categories'])
    with CFG_LOCK:
        for c in dev.get('categories', []):
            if c not in CATEGORIES:
                CATEGORIES.append(c)
    if dev.get('type') == 'relay':
        dev.pop('short_triggers', None)
        dev.pop('short_triggers_on', None)
        dev.pop('short_triggers_off', None)
        dev.pop('touch_sensitivity', None)
        dev.pop('sensor_threshold', None)
        dev.pop('touch_on_threshold', None)
        dev.pop('touch_off_threshold', None)
        dev.pop('use_ema', None)
        dev.pop('debounce', None)
        dev.pop('force_rearm', None)
    elif dev.get('type') not in ('sensor', 'touch'):
        dev.pop('force_rearm', None)
    setup_pin(dev)
    state.config_dirty = True
    return jsonify(ok=True)


@app.route('/set/<iface>/<int:pin>', methods=['POST'])
@login_required
def set_pin(iface: str, pin: int):
    """Set the state of a device or enable/disable non-relays."""
    dev = next(
        (
            d
            for d in DEVICES
            if str(d.get("pin")) == str(pin)
            and d.get("interface", "").lower() == iface.lower()
        ),
        None,
    )
    if not dev:
        abort(404)
    # Normalise interface and pin for downstream access checks and logging
    iface = dev["interface"]
    pin = int(dev["pin"])
    require_device_write_access(iface, pin)
    log.warning("Received SET for %s:%s with body %s", iface, pin, request.get_data(as_text=True))
    val = request.get_json(silent=True)
    log.debug(
        "► /set %s  body=%s  active_low=%s",
        f"{iface}:{pin}",
        val,
        next(
            (
                d.get("active_low")
                for d in DEVICES
                if str(d.get("pin")) == str(pin) and d.get("interface") == iface
            ),
            None,
        ),
    )
    log.debug("set_pin %s:%s from %s: %s", iface, pin, request.remote_addr, val)
    if not isinstance(val, dict) or "value" not in val:
        log.warning("Invalid payload for /set %s:%s: %s", iface, pin, val)
        abort(400)
    try:
        value = int(val["value"])
    except (TypeError, ValueError):
        log.warning("Invalid payload for /set %s:%s: %s", iface, pin, val)
        abort(400)
    if value not in (0, 1):
        log.warning("Invalid payload for /set %s:%s: %s", iface, pin, val)
        abort(400)
    if dev["type"] == "relay":
        applied = set_device_state(dev, value, actor=request.remote_addr or "unknown")
        if not applied:
            lock_entry = LOCK_UNTIL.get((dev['interface'], dev['pin']))
            if isinstance(lock_entry, dict):
                unlock = lock_entry.get('until')
                source = lock_entry.get('source') or 'schedule'
            else:
                unlock = lock_entry
                source = 'schedule'
            return jsonify(
                ok=False,
                error='locked',
                message='Device is currently locked by schedule',
                source=source,
                unlock=unlock,
            ), 423
    else:
        with CFG_LOCK:
            dev["enabled"] = bool(value)
            state.config_dirty = True
            current_value = PIN_STATE.get(
                (dev["interface"], dev["pin"]),
                dev.get("value", 0),
            )
        evt_data = {"interface": iface, "pin": pin, "value": current_value}
        evt_data["enabled"] = bool(dev.get("enabled", True))
        evt = {"event": "change", "data": enrich_change_payload(evt_data)}
        scheduler.queue_event(evt)
        if not save_cfg():
            abort(500)
    return jsonify(ok=True)

@app.route('/timer/<iface>/<int:pin>', methods=['POST'])
@login_required
def set_timer(iface:str, pin:int):
    dev=next((d for d in DEVICES if d['pin']==pin and d['interface']==iface and d['type']=='relay'),None)
    if not dev:
        abort(404)
    require_device_write_access(iface, pin)
    data=request.get_json(silent=True) or {}
    log.debug('set_timer %s:%s from %s: %s', iface, pin, request.remote_addr, data)
    minutes=data.get('minutes'); state=data.get('state')
    if not isinstance(minutes,(int,float)) or minutes<=0 or state not in (0,1):
        log.warning('Invalid payload for /timer %s: %s', pin, data)
        abort(400)
    add_timer(dev['interface'], pin, float(minutes), int(state))
    log.info('Timer set for %s:%s by %s: %s minutes -> state %s', iface, pin, request.remote_addr or 'unknown', minutes, state)
    return jsonify(ok=True)

@app.route('/timers')
def list_timers():
    """Return currently scheduled timers."""
    with CFG_LOCK:
        snapshot = {
            f"{iface}:{pin}": {
                'end': t.get('end'),
                'state': t.get('state'),
                'start': t.get('start'),
                'duration': t.get('duration'),
            }
            for (iface, pin), t in TIMERS.items()
        }
    return jsonify(snapshot)


@app.route('/locks')
def list_locks():
    """Return currently active relay locks."""
    return jsonify(_lock_snapshot_payload())


def _lock_snapshot_payload() -> Dict[str, Dict[str, Any]]:
    """Return active lock payload as ``{"iface:pin": {until, source}}``."""

    now = time.time()

    def to_payload(entry: Any) -> Dict[str, Any] | None:
        if isinstance(entry, dict):
            until = entry.get('until')
            source = entry.get('source')
        elif isinstance(entry, (int, float)):
            until = entry
            source = 'schedule'
        else:
            return None
        if not isinstance(until, (int, float)) or until <= now:
            return None
        return {'until': until, 'source': source or 'schedule'}

    with CFG_LOCK:
        return {
            f"{iface}:{pin}": payload
            for (iface, pin), entry in LOCK_UNTIL.items()
            if (payload := to_payload(entry)) is not None
        }

def _queue_lock_snapshot_event() -> None:
    """Broadcast current active locks to SSE listeners."""

    if scheduler is None:
        return
    scheduler.queue_event({'event': 'lock', 'data': _lock_snapshot_payload()})


@app.route('/timer/<iface>/<int:pin>', methods=['DELETE'])
def cancel_timer(iface:str, pin:int):
    """Cancel an active timer."""
    key_variants = [
        (iface, pin),
        (iface, str(pin)),
        (iface.lower(), pin),
        (iface.lower(), str(pin)),
    ]
    log.debug('cancel_timer %s:%s from %s', iface, pin, request.remote_addr)
    removed = False
    with CFG_LOCK:
        for key in key_variants:
            if key in TIMERS:
                TIMERS.pop(key, None)
                removed = True
                break
        if removed:
            snapshot = {f"{k[0]}:{k[1]}": v for k, v in TIMERS.items()}
            state.timers_dirty = True
    if not removed:
        abort(404)
    evt = {'event': 'timer', 'data': snapshot}
    scheduler.queue_event(evt)
    if scheduler and has_app_context():
        scheduler.save_timers()
    log.info('Timer canceled for %s:%s by %s', iface, pin, request.remote_addr or 'unknown')
    return jsonify(ok=True)


@app.route('/lock/<iface>/<int:pin>', methods=['DELETE'])
def cancel_lock(iface: str, pin: int):
    """Cancel an active lock."""
    key = (iface, pin)
    removed = None
    with CFG_LOCK:
        removed = LOCK_UNTIL.pop(key, None)
        if removed is not None:
            state.locks_dirty = True
    if removed is None:
        abort(404)
    save_locks()
    _queue_lock_snapshot_event()
    log.info('Lock canceled for %s:%s by %s', iface, pin, request.remote_addr or 'unknown')
    return jsonify(ok=True)

@app.route('/events')
def events():
    """Sync workers block per-connection; gevent greenlets let hundreds
    of EventSource clients share one worker."""

    def stream():
        ip = request.remote_addr or 'unknown'
        with scheduler.event_lock:
            depth = scheduler.event_queue.qsize()
        log.debug('sse client connected from %s (queue size %s)', ip, depth)
        listener_queue = scheduler.register_listener()
        snap = []
        for d in DEVICES:
            if d['type'] == 'dht22':
                entry = {
                    'pin': d['pin'],
                    'interface': d['interface'],
                    'temperature_f': DHT22_STATE.get((d['interface'], d['pin']), {}).get('temperature_f'),
                    'humidity': DHT22_STATE.get((d['interface'], d['pin']), {}).get('humidity'),
                }
                entry = enrich_change_payload(entry, advance_seq=False)
            else:
                read_failed = False
                try:
                    val = read_pin(d)
                except Exception as e:
                    log.warning('read_pin fail: %s', e)
                    val = 0
                    read_failed = True
                entry = {
                    'pin': d['pin'],
                    'interface': d['interface'],
                    'value': val,
                }
                if d.get('type') != 'relay':
                    entry['enabled'] = bool(d.get('enabled', True))
                quality = 'fallback' if read_failed else 'ok'
                entry = enrich_change_payload(entry, quality=quality, advance_seq=False)
            snap.append(entry)
        timers_snapshot = {f"{k[0]}:{k[1]}": v for k, v in TIMERS.items()}
        initial_payload = (
            f"event: snapshot\ndata: {json.dumps(snap)}\n\n"
            f"event: timer\ndata: {json.dumps(timers_snapshot)}\n\n"
            f"event: lock\ndata: {json.dumps(_lock_snapshot_payload())}\n\n"
        )
        yield initial_payload
        # Use monotonic clock so heartbeat timing isn't affected by system time
        # adjustments.
        hb = time.monotonic()
        try:
            while not EXIT_EVENT.is_set():
                try:
                    evt = listener_queue.get(timeout=0.1)
                    yield f"event: {evt['event']}\ndata: {json.dumps(evt['data'])}\n\n"
                    hb = time.monotonic()
                except queue.Empty:
                    now = time.monotonic()
                    if now - hb >= SSE_HEARTBEAT_SECONDS:
                        yield ":\n\n"
                        yield "event: heartbeat\ndata: {}\n\n"
                        hb = now
        except GeneratorExit:
            log.debug('sse client disconnected from %s', ip)
            raise
        except ConnectionResetError:
            log.debug('sse connection reset from %s', ip)
        except Exception:
            log.debug('sse stream crashed for %s', ip)
        finally:
            scheduler.unregister_listener(listener_queue)

    return Response(
        stream_with_context(stream()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

def run_sequence(seq: Dict[str, Any]) -> None:
    """Execute a generic sequence of moves."""
    def _run_step(step: Any) -> None:
        if not isinstance(step, MappingABC):
            return
        if 'parallel' in step:
            parallel_steps = step.get('parallel')
            if not isinstance(parallel_steps, list):
                return
            threads = []
            for parallel_step in parallel_steps:
                worker = threading.Thread(target=_run_step, args=(parallel_step,), daemon=True)
                threads.append(worker)
                worker.start()
            for worker in threads:
                worker.join()
            return
        if 'group' in step:
            try:
                grp = step['group']
                if isinstance(grp, str):
                    grp_obj = next((g for g in SEQUENCE_GROUPS if g.get('name') == grp), None)
                    if grp_obj:
                        run_sequence(grp_obj)
                else:
                    run_sequence(grp)
            except Exception:
                pass
            return
        if 'sleep' in step:
            try:
                time.sleep(float(step['sleep']))
            except Exception:
                return
            return
        iface = step.get('interface')
        pin = step.get('pin')
        if iface is None or pin is None:
            return
        value = step.get('value', 0)
        dev = next((d for d in DEVICES if d['interface'] == iface and d['pin'] == pin), None)
        if not dev:
            return
        if dev['type'] == 'relay':
            set_device_state(dev, int(value), actor='sequence')
        elif dev['type'] in ('sensor', 'touch'):
            with CFG_LOCK:
                dev['enabled'] = bool(value)
                state.config_dirty = True
                current_value = PIN_STATE.get((iface, pin), dev.get('value', 0))
            evt = {
                'event': 'change',
                'data': enrich_change_payload({
                    'interface': iface,
                    'pin': pin,
                    'value': current_value,
                    'enabled': bool(dev.get('enabled', True)),
                }),
            }
            scheduler.queue_event(evt)

    sequence_moves = seq.get('moves', [])
    if not isinstance(sequence_moves, list):
        return

    run_parallel = bool(seq.get('parallel'))
    if run_parallel:
        threads = []
        for step in sequence_moves:
            worker = threading.Thread(target=_run_step, args=(step,), daemon=True)
            threads.append(worker)
            worker.start()
        for worker in threads:
            worker.join()
        return

    for step in sequence_moves:
        _run_step(step)

# ── Flask application factory ─────────────────────────────────────────


def create_app(config_class: type | None = None) -> Flask:
    """Return a configured :class:`~flask.Flask` application."""

    if app.config.get('_homeauto_initialized'):
        return app

    if config_class is None:
        env = os.getenv('HOMEAUTO_ENV', 'development').lower()
        mapping = {
            'development': DevelopmentConfig,
            'testing': TestingConfig,
            'production': ProductionConfig,
        }
        config_class = mapping.get(env, DevelopmentConfig)
    cfg_obj = load_config(config_class)
    app.config.from_mapping(cfg_obj.as_dict())
    _ensure_required_flask_config(app)
    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0
    app.jinja_env.globals['asset_version'] = ASSET_VERSION

    bcrypt.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'
    csrf.init_app(app)
    db.init_app(app)
    init_db(app)

    state.scheduler = SchedulerService(lambda: db.session, Timer)
    state.scheduler.timers = TIMERS
    global scheduler
    scheduler = state.scheduler

    try:
        load_cfg(app)
        with app.app_context():
            state.scheduler.load_timers()
        state.timers_dirty = False
        load_locks(app)
    except Exception as e:  # pragma: no cover - defensive
        enable_maintenance_mode(str(e))
        log.exception("Failed to load configuration")

    from homeauto.routes.system import bp as system_bp
    from homeauto.routes.messages import bp as messages_bp
    from homeauto.routes.ip_triggers import bp as ip_triggers_bp
    from homeauto.routes.settings import bp as settings_bp
    from homeauto.background import ensure_workers

    app.before_request(maintenance_check)
    app.before_request(check_ip)
    app.after_request(add_request_id)
    app.register_blueprint(system_bp)
    app.register_blueprint(messages_bp)
    app.register_blueprint(ip_triggers_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(auth_bp)

    # Start background workers after the application has fully initialized
    ensure_workers()
    app.config['_homeauto_initialized'] = True
    return app

# ── Diagnostics ─────────────────────────────────────────────────────

@app.route('/diag/workers')
def worker_status_route():
    """Expose liveness information for background workers."""
    from homeauto.workers import manager as worker_manager
    return jsonify(worker_manager.statuses())

# ── Shutdown & CLI utilities ─────────────────────────────────────────
from .cli import selftest, print_service, next_fires_cli, main

@app.route('/selftest')
def selftest_route():
    """Run hardware self-test and return results."""
    results = selftest()
    return jsonify({'results': results})


def shutdown_handler(signum, frame):
    log.info("Shutdown signal received")
    EXIT_EVENT.set()
    from homeauto.workers import manager as worker_manager
    worker_manager.stop(timeout=5)
    save_cfg()
    with app.app_context():
        scheduler.save_timers()
    state.timers_dirty = False
    save_locks()

signal.signal(signal.SIGINT, shutdown_handler)
signal.signal(signal.SIGTERM, shutdown_handler)

from .cli import main as main  # Re-export CLI entrypoint for external callers.


if __name__ == '__main__':
    main()
