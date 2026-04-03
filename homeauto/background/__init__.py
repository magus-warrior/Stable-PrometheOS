"""Background worker threads and helpers."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import queue
import subprocess
from copy import deepcopy
from datetime import datetime, timedelta, time as dt_time, timezone
from typing import Dict, Tuple, Any, Optional

import requests

# Import all core globals/functions used by workers.
from homeauto.core import *  # noqa: F401,F403
import homeauto.core as core
import homeauto
from homeauto.core.short_trigger import parse_short_trigger
from homeauto.core.state import state


# ---------------------------------------------------------------------------
# IP trigger worker cache state
# ---------------------------------------------------------------------------

_ip_trigger_reload = threading.Event()
_ip_trigger_reload.set()

# Track the most recent trigger timestamps keyed by (trigger_id, is_online)
_ip_trigger_last_trigger: Dict[Tuple[int, bool], float] = {}
_ip_trigger_last_any: Dict[int, float] = {}

# Guard access to the timestamp mapping which may be inspected during tests.
_ip_trigger_lock = threading.Lock()

# Cache of trigger definitions grouped by IP address. Each entry holds the
# trigger metadata, associated device reference and normalized actions.
_ip_trigger_cache: Dict[str, list[Dict[str, Any]]] = {}

# Track live presence information for each configured IP trigger. These entries
# feed the interface dashboard that displays friendly arrival/departure updates.
_ip_trigger_presence: Dict[int, Dict[str, Any]] = {}
_ip_trigger_presence_lock = threading.Lock()
_ip_trigger_presence_history: Dict[int, list[Dict[str, Any]]] = {}

# Cache ping availability to avoid spamming the logs when the binary is
# missing. ``None`` means unknown, ``True`` available, ``False`` unavailable.
_ping_available: Optional[bool] = None

DEFAULT_IP_TRIGGER_POLL_INTERVAL = 5.0
MIN_IP_TRIGGER_POLL_INTERVAL = 0.5
DEFAULT_IP_TRIGGER_GRACE = 1


# Worker thread registration/management is handled by ``homeauto.workers``.
from homeauto.workers import manager as worker_manager


# ---------------------------------------------------------------------------
# Event handling helper
# ---------------------------------------------------------------------------
def handle_event(evt: Dict[str, Any]) -> None:
    """Dispatch an event from ``EVENT_QUEUE`` to the scheduler."""
    core.scheduler.queue_event(evt)


def normalize_raw(dev: Dict[str, Any], raw: Any) -> float:
    """Scale raw sensor readings to the 0-1 range.

    If a device or its interface specifies ``max_raw`` the reading is divided
    by that value before being clamped.  Unexpected or invalid values yield 0.
    """
    iface = homeauto.INTERFACES.get(dev.get("interface"), {})
    max_raw = dev.get("max_raw") or iface.get("max_raw")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if max_raw:
        try:
            scale = float(max_raw)
            if scale > 0:
                value /= scale
        except (TypeError, ValueError):
            pass
    return max(0.0, min(value, 1.0))


# ---------------------------------------------------------------------------
# Audio playback helper
# ---------------------------------------------------------------------------
def _play_audio(path: str, interrupt: bool) -> None:
    """Send ``path`` to the audio service.

    When ``interrupt`` is true the ``/interrupt`` endpoint is used. Otherwise
    ``/clip`` is attempted with a ``/play`` fallback for compatibility. Any
    failures are logged.
    """

    audio_url = core.get_audio_base_url()
    endpoints = ["/interrupt"] if interrupt else ["/clip", "/play"]
    for endpoint in endpoints:
        try:
            resp = requests.post(
                f"{audio_url}{endpoint}",
                json={"path": path},
                timeout=2,
            )
            resp.raise_for_status()
            break
        except Exception:
            if endpoint == endpoints[-1]:
                sensor_log.exception("audio request failed for %s", path)


# ---------------------------------------------------------------------------
# IP trigger helpers
# ---------------------------------------------------------------------------

def _coerce_float(value: Any) -> Optional[float]:
    """Return ``value`` as ``float`` when possible, otherwise ``None``."""

    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _coerce_bool(value: Any, default: bool = False) -> bool:
    """Return ``value`` as ``bool`` while accepting common string inputs."""

    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _extract_hold_minutes(action: Dict[str, Any]) -> float:
    """Return the hold duration expressed in minutes."""

    second_keys = ("hold_seconds", "hold_secs", "hold_sec")
    minute_keys = ("hold_minutes", "hold_mins", "hold_min", "hold")
    for key in second_keys:
        val = _coerce_float(action.get(key))
        if val is not None:
            return max(0.0, val / 60.0)
    for key in minute_keys:
        val = _coerce_float(action.get(key))
        if val is not None:
            return max(0.0, val)
    return 0.0


def _extract_cooldown_seconds(action: Dict[str, Any]) -> float:
    """Return the cooldown duration expressed in seconds."""

    second_keys = ("cooldown_seconds", "cooldown_secs", "cooldown")
    minute_keys = ("cooldown_minutes", "cooldown_mins", "cooldown_min")
    for key in second_keys:
        val = _coerce_float(action.get(key))
        if val is not None:
            return max(0.0, val)
    for key in minute_keys:
        val = _coerce_float(action.get(key))
        if val is not None:
            return max(0.0, val * 60.0)
    return 0.0


def _normalize_ip_action(action: Any) -> Optional[Dict[str, Any]]:
    """Return a normalized action mapping or ``None`` if invalid."""

    if not isinstance(action, dict):
        return None

    raw_state = action.get("state")
    state_val: Optional[int] = None
    if raw_state is not None:
        try:
            state_val = 1 if int(raw_state) else 0
        except (TypeError, ValueError):
            state_val = None

    sequence_raw = action.get("sequence")
    sequence_name: Optional[str] = None
    if sequence_raw not in (None, ""):
        sequence_name = str(sequence_raw).strip()
        if not sequence_name:
            sequence_name = None

    if state_val is None and sequence_name is None:
        return None

    hold_minutes = _extract_hold_minutes(action)
    cooldown_seconds = _extract_cooldown_seconds(action)
    restore_state = action.get("restore_state")
    if restore_state is not None:
        try:
            restore_state = 1 if int(restore_state) else 0
        except (TypeError, ValueError):
            restore_state = None

    clip = action.get("audio_clip") or action.get("clip")
    clip_path = str(clip).strip() if isinstance(clip, str) else clip
    if isinstance(clip_path, str) and not clip_path:
        clip_path = None

    normalized: Dict[str, Any] = {
        "force": _coerce_bool(action.get("force")),
        "actor": str(action.get("actor") or "ip_trigger"),
        "hold_minutes": hold_minutes,
        "hold_force": _coerce_bool(
            action.get("hold_force"), default=_coerce_bool(action.get("force"))
        ),
        "restore_state": restore_state,
        "cooldown_seconds": cooldown_seconds,
        "audio_clip": clip_path,
        "interrupt": _coerce_bool(action.get("interrupt")),
    }
    if state_val is not None:
        normalized["state"] = state_val
    if sequence_name:
        normalized["sequence"] = sequence_name
    return normalized



def _parse_profile_windows_named(raw: Any) -> dict[str, list[dict[str, str]]]:
    if raw in (None, ""):
        return {}
    parsed = raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except Exception:
            return {}
    if not isinstance(parsed, list):
        return {}
    result: dict[str, list[dict[str, str]]] = {}
    for item in parsed:
        if not isinstance(item, dict):
            continue
        name = str(item.get("profile") or "").strip()
        windows = item.get("windows")
        if not name or not isinstance(windows, list):
            continue
        cleaned: list[dict[str, str]] = []
        for window in windows:
            if not isinstance(window, dict):
                continue
            start = str(window.get("start") or "").strip()
            end = str(window.get("end") or "").strip()
            try:
                datetime.strptime(start, "%H:%M")
                datetime.strptime(end, "%H:%M")
            except Exception:
                continue
            if start == end:
                continue
            cleaned.append({"start": start, "end": end})
        if cleaned:
            result[name.casefold()] = cleaned
    return result


def _time_in_window(window: Dict[str, str], minute_of_day: int) -> bool:
    sh, sm = map(int, str(window.get("start") or "00:00").split(":", 1))
    eh, em = map(int, str(window.get("end") or "00:00").split(":", 1))
    start_min = (sh * 60) + sm
    end_min = (eh * 60) + em
    if end_min > start_min:
        return start_min <= minute_of_day < end_min
    return minute_of_day >= start_min or minute_of_day < end_min


def _active_profiles_by_window(now: datetime) -> dict[str, list[dict[str, str]]]:
    with CFG_LOCK:
        windows_named_raw = homeauto.SETTINGS.get("ip_trigger_profile_windows_named")
    windows_by_profile = _parse_profile_windows_named(windows_named_raw)
    if not windows_by_profile:
        return {}
    minute_of_day = (now.hour * 60) + now.minute
    active: dict[str, list[dict[str, str]]] = {}
    for profile_key, windows in windows_by_profile.items():
        matches = [window for window in windows if _time_in_window(window, minute_of_day)]
        if matches:
            active[profile_key] = matches
    return active


def _resolve_active_profile_name() -> Optional[str]:
    """Return normalized active profile name from settings, if configured."""

    with CFG_LOCK:
        raw = (
            homeauto.SETTINGS.get("active_profile")
            or homeauto.SETTINGS.get("ip_trigger_active_profile")
            or homeauto.SETTINGS.get("profile")
        )
        override = homeauto.SETTINGS.get("ip_trigger_profile_override")
        override_until = homeauto.SETTINGS.get("ip_trigger_profile_override_until")
    if raw in (None, ""):
        text = None
    else:
        text = str(raw).strip() or None

    override_text = str(override).strip() if override not in (None, "") else ""
    if override_text:
        if isinstance(override_until, str) and override_until.strip():
            try:
                until = datetime.fromisoformat(override_until.replace("Z", "+00:00"))
                if until.tzinfo is None:
                    until = until.replace(tzinfo=timezone.utc)
                if until > datetime.now(timezone.utc):
                    text = override_text
            except Exception:
                text = override_text
        else:
            text = override_text

    enabled_profiles = homeauto.SETTINGS.get("ip_trigger_enabled_profiles")
    enabled: set[str] = set()
    if isinstance(enabled_profiles, (list, tuple, set)) and enabled_profiles:
        enabled = {str(name).strip().casefold() for name in enabled_profiles if str(name).strip()}

    now_local = datetime.now(homeauto.LOCAL_TZ)
    active_by_window = _active_profiles_by_window(now_local)
    if active_by_window:
        # Strict mode: multiple active windows are a conflict and no profile is resolved.
        if len(active_by_window) > 1:
            details = []
            for key, windows in sorted(active_by_window.items()):
                rendered = ", ".join(f"{w.get('start')}-{w.get('end')}" for w in windows)
                details.append(f"{key} [{rendered}]")
            sensor_log.warning(
                "Strict profile window conflict at %s: %s",
                now_local.isoformat(),
                "; ".join(details),
            )
            return None
        only_profile_key = next(iter(active_by_window))
        if text:
            if text.casefold() != only_profile_key:
                return None
        else:
            text = only_profile_key

    if not text:
        return None

    if enabled and text.casefold() not in enabled:
        return None
    return text


def _resolve_profile_bound_action(entry: Dict[str, Any], is_online: bool) -> Optional[Dict[str, Any]]:
    """Return action mapped to currently active profile, when present."""

    profile_name = _resolve_active_profile_name()
    mappings = entry.get("profile_actions") or []
    if not profile_name or not mappings:
        return None

    profile_key = profile_name.casefold()
    for mapping in mappings:
        mapped_name = str(mapping.get("profile_name") or "").strip()
        if mapped_name.casefold() != profile_key:
            continue
        action = _normalize_ip_action(mapping.get("online_action") if is_online else mapping.get("offline_action"))
        if action is None:
            return None
        mapped_device_id = mapping.get("device_id")
        if mapped_device_id not in (None, ""):
            action["_profile_device_id"] = mapped_device_id
        action["_profile_name"] = mapped_name
        return action
    return None


def _build_ip_trigger_cache() -> Dict[str, list[Dict[str, Any]]]:
    """Return grouped trigger entries keyed by IP address."""

    with CFG_LOCK:
        triggers = list(homeauto.IP_TRIGGERS)
        devices = list(homeauto.DEVICES)
        master_schedule_enabled = bool(
            homeauto.SETTINGS.get("ip_trigger_master_schedule_enabled", False)
        )
        master_schedule_raw = homeauto.SETTINGS.get("ip_trigger_master_schedule") or []
    master_schedule: list[Any]
    if isinstance(master_schedule_raw, str):
        try:
            master_schedule = json.loads(master_schedule_raw)
        except Exception:
            master_schedule = []
    elif isinstance(master_schedule_raw, list):
        master_schedule = deepcopy(master_schedule_raw)
    else:
        master_schedule = []

    device_map: Dict[int, Dict[str, Any]] = {}
    for dev in devices:
        dev_id = dev.get("id") or dev.get("device_id") or dev.get("db_id")
        if dev_id is None:
            continue
        try:
            device_map[int(dev_id)] = dev
        except (TypeError, ValueError):
            continue

    grouped: Dict[str, list[Dict[str, Any]]] = {}
    for trig in triggers:
        ip_addr = str(trig.get("ip_address") or "").strip()
        trig_id = trig.get("id")
        dev_id = trig.get("device_id")
        if not _coerce_bool(trig.get("enabled"), default=True):
            continue
        if not ip_addr or trig_id is None or dev_id is None:
            continue
        try:
            dev_id_int = int(dev_id)
        except (TypeError, ValueError):
            continue
        device = device_map.get(dev_id_int)
        if device is None:
            log.warning(
                "IP trigger %r references unknown device id %s", trig.get("name"), dev_id
            )
            continue
        online_action = _normalize_ip_action(trig.get("online_action"))
        offline_action = _normalize_ip_action(trig.get("offline_action"))
        if online_action is None and offline_action is None:
            continue
        poll_interval = _coerce_float(trig.get("poll_interval_seconds"))
        if poll_interval is None:
            poll_interval = _coerce_float(homeauto.SETTINGS.get("ip_trigger_interval"))
        if poll_interval is None:
            poll_interval = DEFAULT_IP_TRIGGER_POLL_INTERVAL
        poll_interval = max(MIN_IP_TRIGGER_POLL_INTERVAL, float(poll_interval))

        offline_raw = trig.get("offline_grace_checks")
        try:
            offline_grace = int(offline_raw)
        except (TypeError, ValueError):
            offline_grace = DEFAULT_IP_TRIGGER_GRACE
        offline_grace = max(1, offline_grace)

        online_raw = trig.get("online_grace_checks")
        if online_raw in (None, ""):
            online_grace = offline_grace
        else:
            try:
                online_grace = int(online_raw)
            except (TypeError, ValueError):
                online_grace = offline_grace
            online_grace = max(1, online_grace)

        respect_schedule = _coerce_bool(
            trig.get("respect_schedule"), default=True
        )

        raw_schedule = trig.get("schedule") or []
        schedule_list: list[Any]
        if isinstance(raw_schedule, list):
            schedule_list = deepcopy(raw_schedule)
        elif isinstance(raw_schedule, str):
            schedule_list = [raw_schedule]
        else:
            schedule_list = []

        schedule_objs: list[Dict[str, Any]] = []
        if schedule_list:
            pseudo = {"schedule": deepcopy(schedule_list)}
            try:
                homeauto._parse_device_schedule(pseudo)
                schedule_objs = list(pseudo.get("schedule_objs", []))
            except Exception:
                log.warning(
                    "Failed to parse schedule for IP trigger %r", trig.get("name")
                )

        master_schedule_objs: list[Dict[str, Any]] = []
        if master_schedule_enabled and master_schedule:
            pseudo_master = {"schedule": deepcopy(master_schedule)}
            try:
                homeauto._parse_device_schedule(pseudo_master)
                master_schedule_objs = list(pseudo_master.get("schedule_objs", []))
            except Exception:
                log.warning("Failed to parse master IP trigger schedule")

        rearm_seconds = _coerce_float(trig.get("rearm_seconds"))
        if rearm_seconds is None:
            rearm_seconds = 0.0

        raw_profile_actions = trig.get("profile_actions") or []
        profile_actions: list[Dict[str, Any]] = []
        if isinstance(raw_profile_actions, list):
            for mapping in raw_profile_actions:
                if not isinstance(mapping, dict):
                    continue
                prof_name = str(mapping.get("profile_name") or "").strip()
                if not prof_name:
                    continue
                profile_actions.append({
                    "profile_id": mapping.get("profile_id"),
                    "profile_name": prof_name,
                    "device_id": mapping.get("device_id"),
                    "online_action": deepcopy(mapping.get("online_action") or {}),
                    "offline_action": deepcopy(mapping.get("offline_action") or {}),
                })

        entry = {
            "id": int(trig_id),
            "name": trig.get("name"),
            "label": trig.get("label"),
            "ip_address": ip_addr,
            "device": device,
            "actions": {True: online_action, False: offline_action},
            "profile_actions": profile_actions,
            "poll_interval": poll_interval,
            "offline_grace": offline_grace,
            "online_grace": online_grace,
            "rearm_seconds": max(0.0, float(rearm_seconds)),
            "respect_schedule": respect_schedule,
            "schedule": schedule_list,
            "schedule_objs": schedule_objs,
            "master_schedule_enabled": bool(master_schedule_enabled),
            "master_schedule": deepcopy(master_schedule),
            "master_schedule_objs": master_schedule_objs,
        }
        grouped.setdefault(ip_addr, []).append(entry)
        _prime_ip_trigger_presence(entry)
    return grouped


def _prime_ip_trigger_presence(entry: Dict[str, Any]) -> None:
    """Ensure a presence record exists for ``entry`` using static metadata."""

    trig_id = entry.get("id")
    if trig_id is None:
        return
    try:
        trig_id = int(trig_id)
    except (TypeError, ValueError):
        return

    with _ip_trigger_presence_lock:
        state = _ip_trigger_presence.setdefault(trig_id, {"id": trig_id})
        state["id"] = trig_id
        state["name"] = entry.get("name") or state.get("name") or ""
        state["label"] = entry.get("label") or state.get("label") or ""
        state["ip_address"] = entry.get("ip_address") or state.get("ip_address") or ""
        _ip_trigger_presence_history.setdefault(trig_id, [])


def _record_ip_trigger_presence_history(trig_id: int, considered: Optional[bool], now_ts: float) -> None:
    if considered not in (True, False):
        return

    cutoff = now_ts - 86400
    with _ip_trigger_presence_lock:
        history = _ip_trigger_presence_history.setdefault(trig_id, [])
        history[:] = [row for row in history if row.get("ts", 0) >= cutoff]
        if history:
            last = history[-1]
            if bool(last.get("online")) == bool(considered) and now_ts - float(last.get("ts", 0)) < 900:
                return
        history.append({"ts": now_ts, "online": bool(considered)})


def _sync_ip_trigger_presence(entry: Dict[str, Any], considered: Optional[bool], now_ts: float) -> None:
    """Update live presence metadata for ``entry`` based on poll results."""

    trig_id = entry.get("id")
    if trig_id is None:
        return
    try:
        trig_id = int(trig_id)
    except (TypeError, ValueError):
        return

    with _ip_trigger_presence_lock:
        state = _ip_trigger_presence.setdefault(trig_id, {"id": trig_id})
        state["id"] = trig_id
        state["name"] = entry.get("name") or state.get("name") or ""
        state["label"] = entry.get("label") or state.get("label") or ""
        state["ip_address"] = entry.get("ip_address") or state.get("ip_address") or ""
        state["last_seen"] = now_ts
        if considered in (True, False):
            previous = state.get("online")
            if previous is None or bool(previous) != bool(considered):
                state["last_change"] = now_ts
            state["online"] = bool(considered)
    _record_ip_trigger_presence_history(trig_id, considered, now_ts)


def _record_ip_trigger_decision(entry: Dict[str, Any], decision: Dict[str, Any], now_ts: float) -> None:
    """Persist last precedence decision metadata for observability endpoints."""

    trig_id = entry.get("id")
    if trig_id is None:
        return
    try:
        trig_id = int(trig_id)
    except (TypeError, ValueError):
        return

    with _ip_trigger_presence_lock:
        state = _ip_trigger_presence.setdefault(trig_id, {"id": trig_id})
        state["last_decision"] = {
            "event_online": bool(decision.get("event_online")),
            "executed": bool(decision.get("executed")),
            "reason_code": decision.get("reason_code"),
            "reason": decision.get("reason"),
            "at": _ts_to_iso(now_ts),
            "action": decision.get("action"),
        }


def _prune_ip_trigger_presence(valid_ids: set[int]) -> None:
    """Remove presence rows for triggers that no longer exist."""

    with _ip_trigger_presence_lock:
        for trig_id in list(_ip_trigger_presence):
            if trig_id not in valid_ids:
                _ip_trigger_presence.pop(trig_id, None)
                _ip_trigger_presence_history.pop(trig_id, None)


def _ts_to_iso(value: Optional[float]) -> Optional[str]:
    if value in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(float(value), timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def get_ip_trigger_presence_snapshot() -> list[Dict[str, Any]]:
    """Return a serialized snapshot of trigger presence rows."""

    with _ip_trigger_presence_lock:
        rows = [
            {
                "id": data.get("id"),
                "name": data.get("name") or "",
                "label": data.get("label") or "",
                "ip_address": data.get("ip_address") or "",
                "display_name": (data.get("label") or data.get("name") or data.get("ip_address") or "").strip() or None,
                "online": data.get("online"),
                "last_seen": _ts_to_iso(data.get("last_seen")),
                "last_change": _ts_to_iso(data.get("last_change")),
                "last_decision": deepcopy(data.get("last_decision") or {}),
            }
            for data in _ip_trigger_presence.values()
        ]

    def _sort_key(row: Dict[str, Any]) -> tuple[Any, str]:
        status = row.get("online")
        if status is True:
            weight = 0
        elif status is False:
            weight = 1
        else:
            weight = 2
        label = (row.get("label") or row.get("name") or row.get("ip_address") or "").casefold()
        return (weight, label)

    rows.sort(key=_sort_key)
    return rows


def get_ip_trigger_presence_history(trigger_id: int, window_hours: int = 24) -> Dict[str, Any]:
    """Return recent presence samples and coarse predictions for a trigger."""

    cutoff = time.time() - max(1, window_hours) * 3600
    with _ip_trigger_presence_lock:
        rows = list(_ip_trigger_presence_history.get(trigger_id, []))
        current = deepcopy(_ip_trigger_presence.get(trigger_id, {}))
    events = [
        {"ts": row.get("ts"), "online": bool(row.get("online"))}
        for row in rows
        if row.get("ts", 0) >= cutoff
    ]

    hourly_online = [0] * 24
    hourly_offline = [0] * 24
    for row in events:
        try:
            dt = datetime.fromtimestamp(float(row["ts"]))
            hour = dt.hour
        except Exception:
            continue
        if row.get("online"):
            hourly_online[hour] += 1
        else:
            hourly_offline[hour] += 1

    likely_online = []
    likely_offline = []
    for hour in range(24):
        total = hourly_online[hour] + hourly_offline[hour]
        if total == 0:
            continue
        ratio = hourly_online[hour] / total
        if ratio >= 0.6:
            likely_online.append(hour)
        elif ratio <= 0.4:
            likely_offline.append(hour)

    return {
        "events": [
            {"ts": _ts_to_iso(event.get("ts")), "online": bool(event.get("online"))}
            for event in events
        ],
        "hourly_online": hourly_online,
        "hourly_offline": hourly_offline,
        "likely_online_hours": likely_online,
        "likely_offline_hours": likely_offline,
        "last_decision": current.get("last_decision") or {},
    }


def _profile_activation_schedule_allows_trigger(
    entry: Dict[str, Any], now_ts: float
) -> bool:
    """Return ``True`` when the trigger/profile activation schedule is active.

    This check only answers whether the trigger profile is currently active.
    Device/relay schedules are evaluated later by ``set_device_state`` unless a
    force flag explicitly bypasses that gate.
    """

    activation_schedule_objs = entry.get("schedule_objs") or []
    activation_schedule_entries = entry.get("schedule") or []
    if not activation_schedule_objs:
        return not activation_schedule_entries

    try:
        now_dt = datetime.fromtimestamp(now_ts, homeauto.LOCAL_TZ)
    except Exception:
        now_dt = datetime.now(homeauto.LOCAL_TZ)

    latest_time: datetime | None = None
    latest_state: Optional[int] = None

    for sched in activation_schedule_objs:
        rule = sched.get("rule")
        if rule is None:
            continue
        try:
            occurrence = rule.before(now_dt, inc=True)
        except Exception:
            continue
        if occurrence is None or occurrence > now_dt:
            continue

        if sched.get("persist"):
            end_dt: datetime | None = None
            until_txt = sched.get("until")
            if isinstance(until_txt, str) and until_txt:
                try:
                    hour, minute = map(int, until_txt.split(":", 1))
                    end_dt = datetime.combine(
                        occurrence.date(),
                        dt_time(hour=hour, minute=minute, tzinfo=homeauto.LOCAL_TZ),
                    )
                    if end_dt <= occurrence:
                        end_dt += timedelta(days=1)
                except Exception:
                    end_dt = None
            if end_dt is None:
                try:
                    end_dt = rule.after(occurrence, inc=False)
                except Exception:
                    end_dt = None
            if end_dt is not None and now_dt >= end_dt:
                continue

        if latest_time is None or occurrence > latest_time:
            latest_time = occurrence
            try:
                latest_state = int(sched.get("state", 0))
            except Exception:
                latest_state = 0

    if latest_state is None:
        return False
    return latest_state == 1


def _device_schedule_gate_blocks(
    device: Dict[str, Any], *, force_flag: bool, actor: str, now_ts: float
) -> bool:
    """Return ``True`` when the relay/device schedule lock blocks execution."""

    key = (device.get("interface"), device.get("pin"))
    lock_entry = LOCK_UNTIL.get(key)
    if not lock_entry:
        return False
    if isinstance(lock_entry, (int, float)):
        lock_until = float(lock_entry)
        lock_source = ""
    else:
        lock_until = float(lock_entry.get("until", 0) or 0)
        lock_source = str(lock_entry.get("source") or "")
    if now_ts >= lock_until:
        return False
    if actor == "scheduler":
        return False
    if force_flag and lock_source != "schedule":
        return False
    ignore_locks = get_ignore_locks() or os.getenv("IGNORE_LOCKS", "").lower() in (
        "1",
        "true",
        "yes",
    )
    return not ignore_locks


def _evaluate_ip_trigger_precedence(
    entry: Dict[str, Any], is_online: bool, now_ts: float
) -> Dict[str, Any]:
    """Resolve canonical IP trigger precedence and return execution metadata.

    Precedence order for each event:
    1) trigger profile activation schedule, 2) profile-bound event action,
    3) master schedule policy, 4) relay/device schedule gate,
    5) explicit force/override rules, 6) execute-or-skip reason metadata.
    """

    decision: Dict[str, Any] = {
        "event_online": bool(is_online),
        "executed": False,
        "reason_code": "unknown",
        "reason": "no decision",
        "action": None,
        "force": False,
        "hold_force": False,
    }

    if entry.get("schedule") and not _profile_activation_schedule_allows_trigger(
        entry, now_ts
    ):
        decision.update(
            {
                "reason_code": "profile_schedule_inactive",
                "reason": "Profile activation schedule is inactive",
            }
        )
        return decision

    action = _resolve_profile_bound_action(entry, is_online)
    if action:
        decision["profile_action_used"] = True
    else:
        action = entry.get("actions", {}).get(is_online)
        decision["profile_action_used"] = False
    if not action:
        decision.update(
            {
                "reason_code": "no_action_for_event",
                "reason": "No mapped online/offline action for event",
            }
        )
        return decision
    decision["action"] = deepcopy(action)

    if entry.get("master_schedule_enabled") and entry.get("master_schedule"):
        if not _profile_activation_schedule_allows_trigger(
            {
                "schedule": entry.get("master_schedule"),
                "schedule_objs": entry.get("master_schedule_objs", []),
            },
            now_ts,
        ):
            decision.update(
                {
                    "reason_code": "master_schedule_inactive",
                    "reason": "Master schedule policy blocked trigger",
                }
            )
            return decision

    respect_schedule = bool(entry.get("respect_schedule", True))
    force_flag = bool(action.get("force"))
    hold_force_flag = bool(action.get("hold_force"))
    if respect_schedule:
        force_flag = False
        hold_force_flag = False

    decision["force"] = force_flag
    decision["hold_force"] = hold_force_flag

    if _device_schedule_gate_blocks(
        entry.get("device", {}),
        force_flag=force_flag,
        actor=str(action.get("actor") or "ip_trigger"),
        now_ts=now_ts,
    ):
        decision.update(
            {
                "reason_code": "device_schedule_gate_blocked",
                "reason": "Relay/device schedule gate overrode trigger intent",
            }
        )
        return decision

    decision.update(
        {
            "executed": True,
            "reason_code": "execute",
            "reason": "Trigger action passed precedence checks",
        }
    )
    return decision


def _schedule_allows_trigger(entry: Dict[str, Any], now_ts: float) -> bool:
    """Backward-compatible alias for trigger activation schedule checks."""

    return _profile_activation_schedule_allows_trigger(entry, now_ts)


def _ping_ip(address: str, timeout: float) -> bool:
    """Return ``True`` when ``address`` responds to ICMP ping."""

    global _ping_available

    if _ping_available is False:
        return False

    cmd: list[str]
    if sys.platform.startswith("win"):
        cmd = ["ping", "-n", "1", "-w", str(int(timeout * 1000)), address]
    else:
        # ``-W`` expects seconds on Linux while macOS uses milliseconds. Clamp to
        # a minimum of 1 second to ensure compatibility.
        wait_arg = str(max(1, int(round(timeout))))
        cmd = ["ping", "-c", "1", "-W", wait_arg, address]
    try:
        completed = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=max(timeout + 0.5, 1.0),
            check=False,
        )
        _ping_available = True
        return completed.returncode == 0
    except FileNotFoundError:
        if _ping_available is not False:
            log.warning("ping command not available; treating %s as offline", address)
        _ping_available = False
    except subprocess.TimeoutExpired:
        _ping_available = True
    except Exception:
        log.exception("ping failed for %s", address)
        _ping_available = True
    return False


def _handle_ip_trigger(entry: Dict[str, Any], is_online: bool, now: float) -> None:
    """Execute the configured action for ``entry`` based on ``is_online``."""

    decision = _evaluate_ip_trigger_precedence(entry, is_online, now)
    _record_ip_trigger_decision(entry, decision, now)
    log.info(
        "IP trigger decision id=%s name=%r payload=%s",
        entry.get("id"),
        entry.get("name"),
        json.dumps(decision, sort_keys=True, default=str),
    )
    if not decision.get("executed"):
        return
    action = decision.get("action") or {}

    trig_id = entry["id"]
    cooldown = max(0.0, float(action.get("cooldown_seconds") or 0))
    rearm_seconds = max(0.0, float(entry.get("rearm_seconds") or 0))
    key = (trig_id, is_online)
    with _ip_trigger_lock:
        last_any = _ip_trigger_last_any.get(trig_id)
        last = _ip_trigger_last_trigger.get(key)
        if rearm_seconds and last_any is not None and now - last_any < rearm_seconds:
            log.debug(
                "Skipping IP trigger %r due to rearm delay (%.2fs remaining)",
                entry.get("name") or trig_id,
                rearm_seconds - (now - last_any),
            )
            return
        if last is not None and cooldown and now - last < cooldown:
            log.debug(
                "Skipping IP trigger %s due to cooldown (%.2fs remaining)",
                entry.get("name") or trig_id,
                cooldown - (now - last),
            )
            return

    performed = False
    device = entry["device"]
    profile_device_id = action.get("_profile_device_id")
    if profile_device_id not in (None, ""):
        try:
            profile_device_id = int(profile_device_id)
        except (TypeError, ValueError):
            profile_device_id = None
        if profile_device_id is not None:
            for dev in homeauto.DEVICES:
                dev_id = dev.get("id") or dev.get("device_id") or dev.get("db_id")
                try:
                    dev_id = int(dev_id)
                except (TypeError, ValueError):
                    continue
                if dev_id == profile_device_id:
                    device = dev
                    break
    desired_state = action.get("state")
    if desired_state is not None:
        prev_state = int(device.get("value", 0))
        force_flag = bool(decision.get("force"))
        hold_force_flag = bool(decision.get("hold_force"))
        set_device_state(
            device,
            int(desired_state),
            force=force_flag,
            actor=str(action.get("actor") or "ip_trigger"),
        )

        clip = action.get("audio_clip")
        if clip:
            _play_audio(str(clip), bool(action.get("interrupt")))

        hold_minutes = action.get("hold_minutes") or 0
        if hold_minutes:
            try:
                hold_minutes = float(hold_minutes)
            except (TypeError, ValueError):
                hold_minutes = 0
        if hold_minutes:
            restore_state = action.get("restore_state")
            if restore_state is None:
                restore_state = prev_state
            try:
                restore_state = int(restore_state)
            except (TypeError, ValueError):
                restore_state = prev_state
            add_timer(
                device["interface"],
                device["pin"],
                float(hold_minutes),
                int(restore_state),
                force=hold_force_flag,
            )
        performed = True

    sequence_name = action.get("sequence")
    if sequence_name:
        seq = next(
            (s for s in homeauto.SEQUENCES if s.get("name") == sequence_name),
            None,
        )
        if seq is None:
            log.warning(
                "IP trigger %r references unknown sequence %r",
                entry.get("name") or trig_id,
                sequence_name,
            )
        else:
            threading.Thread(
                target=run_sequence, args=(seq,), daemon=True
            ).start()
            performed = True

    if not performed:
        return

    with _ip_trigger_lock:
        _ip_trigger_last_trigger[key] = now
        _ip_trigger_last_any[trig_id] = now


def request_ip_trigger_reload() -> None:
    """Signal the IP trigger worker to rebuild its caches."""

    _ip_trigger_reload.set()


def ip_trigger_worker() -> None:
    """Monitor configured IP triggers and toggle devices on state change."""

    log.info("IP trigger worker started")
    exit_event = state.exit_event
    trigger_state: Dict[int, Dict[str, Any]] = {}

    global _ip_trigger_cache

    while not exit_event.is_set():
        if _ip_trigger_reload.is_set():
            try:
                cache = _build_ip_trigger_cache()
            except Exception:
                log.exception("Failed rebuilding IP trigger cache")
                cache = {}
            _ip_trigger_cache = cache
            _ip_trigger_reload.clear()
            now_mono = time.monotonic()
            valid_ids = {
                entry["id"]
                for entries in _ip_trigger_cache.values()
                for entry in entries
            }
            new_state: Dict[int, Dict[str, Any]] = {}
            for entries in _ip_trigger_cache.values():
                for entry in entries:
                    tid = entry["id"]
                    previous = trigger_state.get(tid, {})
                    new_state[tid] = {
                        "next_poll": now_mono,
                        "considered": previous.get("considered"),
                        "failures": previous.get("failures", 0),
                        "successes": previous.get("successes", 0),
                    }
            trigger_state = new_state
            cleaned_ids: set[int] = set()
            for tid in valid_ids:
                try:
                    cleaned_ids.add(int(tid))
                except (TypeError, ValueError):
                    continue
            _prune_ip_trigger_presence(cleaned_ids)
            with _ip_trigger_lock:
                for key in list(_ip_trigger_last_trigger):
                    if key[0] not in valid_ids:
                        del _ip_trigger_last_trigger[key]
                for tid in list(_ip_trigger_last_any):
                    if tid not in valid_ids:
                        _ip_trigger_last_any.pop(tid, None)

        if not _ip_trigger_cache:
            exit_event.wait(1.0)
            continue

        try:
            timeout = float(SETTINGS.get("ip_trigger_timeout", 1.0))
        except (TypeError, ValueError):  # pragma: no cover - defensive
            timeout = 1.0
        timeout = max(0.2, timeout)

        now_mono = time.monotonic()
        due_by_ip: Dict[str, list[Dict[str, Any]]] = {}
        next_poll_target: Optional[float] = None
        for ip_addr, entries in list(_ip_trigger_cache.items()):
            for entry in list(entries):
                runtime = trigger_state.setdefault(
                    entry["id"],
                    {
                        "next_poll": now_mono,
                        "considered": None,
                        "failures": 0,
                        "successes": 0,
                    },
                )
                next_poll = runtime.get("next_poll", now_mono)
                if next_poll <= now_mono:
                    due_by_ip.setdefault(ip_addr, []).append(entry)
                else:
                    if next_poll_target is None or next_poll < next_poll_target:
                        next_poll_target = next_poll

        if not due_by_ip:
            if next_poll_target is None:
                exit_event.wait(0.5)
            else:
                wait_time = next_poll_target - now_mono
                if wait_time <= 0:
                    wait_time = 0.0
                elif wait_time < 0.05:
                    wait_time = 0.05
                exit_event.wait(wait_time)
            continue

        for ip_addr, entries in due_by_ip.items():
            online = _ping_ip(ip_addr, timeout)
            poll_base = time.monotonic()
            now = time.time()
            for entry in list(entries):
                runtime = trigger_state.setdefault(
                    entry["id"],
                    {
                        "next_poll": poll_base,
                        "considered": None,
                        "failures": 0,
                        "successes": 0,
                    },
                )
                poll_interval = float(entry.get("poll_interval", DEFAULT_IP_TRIGGER_POLL_INTERVAL))
                poll_interval = max(MIN_IP_TRIGGER_POLL_INTERVAL, poll_interval)
                runtime["next_poll"] = poll_base + poll_interval

                considered = runtime.get("considered")
                if online:
                    runtime["successes"] = min(
                        runtime.get("successes", 0) + 1, entry.get("online_grace", DEFAULT_IP_TRIGGER_GRACE)
                    )
                    runtime["failures"] = 0
                    threshold = entry.get("online_grace", DEFAULT_IP_TRIGGER_GRACE)
                    if runtime["successes"] >= threshold:
                        if considered is not True:
                            if considered is not None:
                                try:
                                    _handle_ip_trigger(entry, True, now)
                                except Exception:
                                    log.exception(
                                        "IP trigger %r handling failed", entry.get("name") or entry.get("id")
                                    )
                            runtime["considered"] = True
                        else:
                            runtime["considered"] = True
                else:
                    runtime["failures"] = min(
                        runtime.get("failures", 0) + 1, entry.get("offline_grace", DEFAULT_IP_TRIGGER_GRACE)
                    )
                    runtime["successes"] = 0
                    threshold = entry.get("offline_grace", DEFAULT_IP_TRIGGER_GRACE)
                    if runtime["failures"] >= threshold:
                        if considered is not False:
                            if considered is not None:
                                try:
                                    _handle_ip_trigger(entry, False, now)
                                except Exception:
                                    log.exception(
                                        "IP trigger %r handling failed", entry.get("name") or entry.get("id")
                                    )
                            runtime["considered"] = False
                        else:
                            runtime["considered"] = False

                _sync_ip_trigger_presence(entry, runtime.get("considered"), now)

        next_due: Optional[float] = None
        for state_entry in trigger_state.values():
            next_poll = state_entry.get("next_poll")
            if next_poll is None:
                continue
            if next_due is None or next_poll < next_due:
                next_due = next_poll
        now_after = time.monotonic()
        if next_due is None:
            exit_event.wait(0.5)
        else:
            wait_time = next_due - now_after
            if wait_time <= 0:
                wait_time = 0.0
            elif wait_time < 0.05:
                wait_time = 0.05
            exit_event.wait(wait_time)


# Weight for the exponential moving average used when smoothing touch input.
# A value lower than 1 adds filtering to reduce spurious toggles from noisy
# sensors.  The default value can be overridden via SETTINGS['touch_alpha'].

# Debounce periods when a device does not specify one.
# Touch sensors use ``SETTINGS['touch_debounce']`` while generic sensors use
# ``SETTINGS['sensor_debounce']``. These values can be adjusted at runtime.


def sensor_worker():
    """Poll sensors via per-interface threads and emit change events."""
    exit_event = state.exit_event
    sensor_log.debug(
        "Sensor worker starting with %d sensor devices",
        len([d for d in homeauto.DEVICES if d["type"] in ("sensor", "touch")]),
    )

    results: "queue.Queue[tuple[list[Dict[str, Any]], Dict[int, Any]]]" = queue.Queue()
    error_events: "queue.Queue[Dict[str, Any]]" = queue.Queue()

    def flush_error_events() -> None:
        while True:
            try:
                evt = error_events.get_nowait()
            except queue.Empty:
                return
            homeauto.scheduler.queue_event(evt)

    def poll_interface_once(iface_name: str) -> None:
        """Poll ``iface_name`` once and push raw readings into ``results``."""
        devs = [
            d
            for d in homeauto.DEVICES
            if d["type"] in ("sensor", "touch")
            and d.get("enabled", True)
            and d["interface"] == iface_name
        ]
        if not devs:
            return

        pins = [dev["pin"] for dev in devs]
        try:
            raw_map = read_pins(iface_name, pins)
        except Exception:
            for dev in devs:
                sensor_label = dev.get("name") or f"{dev['interface']}/{dev['pin']}"
                sensor_log.exception("sensor read failed for %s", sensor_label)
                try:
                    from homeauto.metrics import SENSOR_READ_FAILURES

                    SENSOR_READ_FAILURES.labels(sensor=sensor_label).inc()
                except Exception:
                    pass
                error_events.put(
                    {
                        "event": "error",
                        "data": {
                            "interface": dev["interface"],
                            "pin": dev["pin"],
                        },
                    }
                )
            return

        results.put((devs, raw_map))

    def poll_interface(iface_name: str) -> None:
        """Poll ``iface_name`` and push raw readings into ``results``."""
        while not exit_event.is_set():
            poll_interface_once(iface_name)
            try:
                poll_interval = float(SETTINGS.get("poll_interval", 0.1))
            except (TypeError, ValueError):  # pragma: no cover - defensive
                poll_interval = 0.1
            time.sleep(poll_interval)

    interfaces = {
        d["interface"]
        for d in homeauto.DEVICES
        if d["type"] in ("sensor", "touch") and d.get("enabled", True)
    }
    for iface in interfaces:
        threading.Thread(
            target=poll_interface,
            args=(iface,),
            daemon=True,
            name=f"SensorPoller-{iface}",
        ).start()

    stable: Dict[Tuple[str, int], int] = {}
    last_raw: Dict[Tuple[str, int], int] = {}
    changed_at: Dict[Tuple[str, int], float] = {}
    avg: Dict[Tuple[str, int], float] = {}
    init_done: Dict[Tuple[str, int], bool] = {}
    cooldown: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    group_activity: Dict[Tuple[str, str], float] = {}
    pending_rearm: set[Tuple[str, int]] = set()
    rearm_sources: Dict[Tuple[str, int], Tuple[str, int]] = {}
    deferred_rearm: Dict[Tuple[str, int], Tuple[str, int, float]] = {}

    def perform_rearm(
        dev: Dict[str, Any],
        key: Tuple[str, int],
        label: str,
        now: float,
        source_iface: str,
        source_pin: int,
    ) -> None:
        """Reset cached state so ``dev`` can trigger again after unlock."""

        changed_at[key] = now
        stable[key] = 0
        last_raw[key] = 0
        sensor_log.info(
            "Rearming sensor %s because relay %s:%s toggled off",
            label,
            source_iface,
            source_pin,
        )
        rearm_sources.pop(key, None)
        deferred_rearm.pop(key, None)

    def should_force_rearm(dev: Dict[str, Any]) -> bool:
        """Return True when ``dev`` requires a forced rearm reset."""

        if dev.get("type") == "touch":
            return True
        return bool(dev.get("force_rearm"))

    def cooldown_state_key(base_key: Tuple[str, ...], state: int) -> Tuple[Any, ...]:
        return base_key + ('state', int(state))

    def clear_cooldown_entries(base_key: Tuple[str, ...]) -> None:
        cooldown.pop(cooldown_state_key(base_key, 0), None)
        cooldown.pop(cooldown_state_key(base_key, 1), None)

    def cooldown_key_for(dev: Dict[str, Any]) -> Tuple[str, ...]:
        group = dev.get("cooldown_group")
        if isinstance(group, str) and group:
            return ("group", group)
        return ("pin", dev["interface"], dev["pin"])

    def group_activity_key_for(dev: Dict[str, Any]) -> Optional[Tuple[str, str]]:
        """Return the shared activity key for grouped sensors/touches."""

        group = dev.get("cooldown_group")
        if isinstance(group, str) and group:
            return ("group", group)
        return None

    def mark_group_activity(dev: Dict[str, Any], now: float) -> None:
        """Record a grouped sensor transition timestamp when applicable."""

        group_key = group_activity_key_for(dev)
        if group_key is not None:
            group_activity[group_key] = now

    def iter_group_sources(dev: Dict[str, Any]) -> list[Dict[str, Any]]:
        """Return enabled sensors/touches that share ``dev``'s cooldown group."""

        group = dev.get("cooldown_group")
        if not (isinstance(group, str) and group):
            return []

        sources: list[Dict[str, Any]] = []
        seen_ids: set[int] = set()
        for candidate in homeauto.DEVICES:
            if candidate.get("type") not in ("sensor", "touch"):
                continue
            if not candidate.get("enabled", True):
                continue
            if candidate.get("cooldown_group") != group:
                continue
            cand_id = id(candidate)
            if cand_id in seen_ids:
                continue
            seen_ids.add(cand_id)
            sources.append(candidate)
        if dev not in sources and dev.get("enabled", True):
            sources.append(dev)
        return sources

    def trigger_field_for(dev: Dict[str, Any], state: int) -> str:
        if dev.get('type') == 'sensor':
            return 'short_triggers_on' if state else 'short_triggers_off'
        return 'short_triggers'

    def iter_member_triggers(member: Dict[str, Any], field: str) -> list:
        items = member.get(field)
        if items:
            return list(items)
        if field != 'short_triggers':
            if member.get('type') == 'sensor' and field == 'short_triggers_off':
                return []
            fallback = member.get('short_triggers') or []
            return list(fallback)
        return []

    def build_trigger_lists(dev: Dict[str, Any], field: str) -> Tuple[list, list]:
        """Return trigger tuples and sequence names for ``dev``'s group."""

        sources = iter_group_sources(dev) or [dev]

        triggers = []
        sequences = []
        seen_triggers = set()
        seen_sequences = set()
        for member in sources:
            for item in iter_member_triggers(member, field):
                if isinstance(item, str) and item.startswith("seq:"):
                    name = item.split(":", 1)[1]
                    if name and name not in seen_sequences:
                        sequences.append(name)
                        seen_sequences.add(name)
                    continue
                parsed = parse_short_trigger(item, member.get("interface"))
                if parsed is not None and parsed not in seen_triggers:
                    triggers.append(parsed)
                    seen_triggers.add(parsed)
        return triggers, sequences

    def fire_triggers(
        dev: Dict[str, Any], cooldown_key: Tuple[str, ...], trg_list: list, seq_list: list, now: float
    ) -> float:
        """Execute stored short triggers and sequences.

        Returns the updated cooldown end time based on any timers that were
        scheduled.
        """
        end = cooldown.get(cooldown_key, {}).get("end", 0)
        for name in seq_list:
            seq = next((s for s in homeauto.SEQUENCES if s.get("name") == name), None)
            if seq is not None:
                threading.Thread(target=run_sequence, args=(seq,), daemon=True).start()
        for (
            trg_iface,
            trg_pin,
            trg_action,
            trg_timer,
            trg_force,
            trg_clip,
            trg_interrupt,
        ) in trg_list:
            trg = next(
                (
                    d
                    for d in homeauto.DEVICES
                    if d["type"] == "relay"
                    and d["interface"] == trg_iface
                    and d["pin"] == trg_pin
                ),
                None,
            )
            if trg is None:
                continue
            force_flag = bool(trg_force)
            lock = homeauto.LOCK_UNTIL.get((trg_iface, trg_pin))
            lock_until = 0.0
            lock_source = ""
            if isinstance(lock, dict):
                try:
                    lock_until = float(lock.get("until") or 0.0)
                except (TypeError, ValueError):
                    lock_until = 0.0
                lock_source = str(lock.get("source") or "")
            elif lock is not None:
                try:
                    lock_until = float(lock)
                except (TypeError, ValueError):
                    lock_until = 0.0

            if dev["type"] == "touch" and not force_flag:
                # Touch inputs should only bypass non-schedule locks once any
                # transient lock has expired; otherwise they can create ON loops.
                if lock_source != "schedule" and now >= lock_until:
                    force_flag = True
            if trg_action != "toggle":
                desired_state = 1 if trg_action == "on" else 0
                current_state = int(trg.get("value", 0))
                if (
                    trg_timer is not None
                    and current_state == desired_state
                    and not should_force_rearm(dev)
                ):
                    timer_minutes = trg_timer
                    if (
                        trg_action == "on"
                        and trg.get("auto_off_enabled")
                        and trg.get("auto_off_ms") is not None
                    ):
                        timer_minutes = float(trg.get("auto_off_ms")) / 60000.0
                    add_timer(
                        trg_iface,
                        trg_pin,
                        timer_minutes,
                        0 if trg_action == "on" else 1,
                        force=trg_force,
                    )
                    end = max(end, now + timer_minutes * 60)
                    if trg_clip:
                        _play_audio(trg_clip, trg_interrupt)
                    continue
                if current_state == desired_state:
                    # Avoid redundant writes when the relay is already at the
                    # desired state. For force-rearm sensors we still allow
                    # repeated ON execution after rearm, but OFF should be
                    # idempotent to prevent noisy/off-state spam.
                    if desired_state == 0 or not should_force_rearm(dev):
                        if trg_clip:
                            _play_audio(trg_clip, trg_interrupt)
                        continue
            if trg_action == "toggle":
                set_device_state(
                    trg,
                    not trg.get("value", 0),
                    force=force_flag,
                    actor="sensor_worker",
                )
            else:
                set_device_state(
                    trg,
                    trg_action == "on",
                    force=force_flag,
                    actor="sensor_worker",
                )
                if trg_timer is not None:
                    # Relay auto-off pulses are authoritative for ON transitions,
                    # regardless of where the ON originated.
                    auto_off_pulse = (
                        trg_action == "on"
                        and trg.get("auto_off_enabled")
                        and trg.get("auto_off_ms") is not None
                    )
                    if auto_off_pulse:
                        timer_minutes = float(trg.get("auto_off_ms")) / 60000.0
                    else:
                        timer_minutes = trg_timer
                        add_timer(
                            trg_iface,
                            trg_pin,
                            timer_minutes,
                            0 if trg_action == "on" else 1,
                            force=trg_force,
                        )
                    end = max(end, now + timer_minutes * 60)
            if trg_clip:
                _play_audio(trg_clip, trg_interrupt)
        return end

    def process_rearm_requests() -> None:
        """Drain rearm requests queued by relay state changes."""

        drained: set[Tuple[str, int, Optional[str]]] = set()
        while True:
            try:
                item = state.sensor_rearm_queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, (tuple, list)):
                if len(item) >= 3:
                    drained.add((item[0], item[1], str(item[2]) if item[2] is not None else None))
                elif len(item) >= 2:
                    drained.add((item[0], item[1], None))

        if not drained:
            return
        for trg_iface, trg_pin, source_actor in drained:
            if source_actor == "timer_worker":
                sensor_log.debug(
                    "Skipping rearm request for relay %s:%s from timer_worker",
                    trg_iface,
                    trg_pin,
                )
                continue
            for candidate in homeauto.DEVICES:
                if candidate.get("type") not in ("sensor", "touch"):
                    continue
                if not candidate.get("enabled", True):
                    continue
                if not should_force_rearm(candidate):
                    continue
                trigger_sources = [candidate.get("short_triggers") or []]
                if candidate.get("type") == "sensor":
                    trigger_sources.append(candidate.get("short_triggers_on") or [])
                    trigger_sources.append(candidate.get("short_triggers_off") or [])
                should_mark = False
                for trigger_list in trigger_sources:
                    for item in trigger_list:
                        if isinstance(item, str) and item.startswith("seq:"):
                            continue
                        parsed = parse_short_trigger(item, candidate.get("interface"))
                        if parsed is None:
                            continue
                        if parsed[0] == trg_iface and parsed[1] == trg_pin:
                            should_mark = True
                            break
                    if should_mark:
                        break
                if not should_mark:
                    continue
                for source in iter_group_sources(candidate) or [candidate]:
                    if not source.get("enabled", True):
                        continue
                    if not should_force_rearm(source):
                        continue
                    key = (source["interface"], source["pin"])
                    pending_rearm.add(key)
                    rearm_sources[key] = (trg_iface, trg_pin)
                    sensor_log.debug(
                        "Queued rearm for %s:%s due to relay %s:%s",
                        key[0],
                        key[1],
                        trg_iface,
                        trg_pin,
                    )

    while not exit_event.is_set():
        flush_error_events()
        exit_event.wait(0)
        poll_interval = float(SETTINGS.get("poll_interval", 0.1))
        timeout = poll_interval if poll_interval > 0 else 0.1
        timeout = max(timeout, 0.1)
        try:
            devs, raw_map = results.get(timeout=timeout)
        except queue.Empty:
            flush_error_events()
            continue
        now = time.time()
        process_rearm_requests()
        touch_alpha = SETTINGS.get("touch_alpha", 0.3)
        sensor_alpha = SETTINGS.get("sensor_alpha", touch_alpha)

        for d in devs:
            process_rearm_requests()
            pin = d["pin"]
            key = (d["interface"], pin)
            cool_key = cooldown_key_for(d)
            val = raw_map.get(pin)
            sensor_label = d.get("name") or f"{d['interface']}/{pin}"
            if val is None:
                if not d.get("failed"):
                    sensor_log.warning("sensor read failed for %s", sensor_label)
                    d["failed"] = True
                    data = {
                        "interface": d["interface"],
                        "pin": pin,
                        "value": None,
                        "failed": True,
                    }
                    if d.get("type") != "relay":
                        data["enabled"] = bool(d.get("enabled", True))
                    evt = {
                        "event": "change",
                        "data": core.enrich_change_payload(data, quality="read_failed"),
                    }
                    core.scheduler.queue_event(evt)
                for store in (stable, last_raw, changed_at, avg, init_done):
                    store.pop(key, None)
                clear_cooldown_entries(cool_key)
                continue
            if d.pop("failed", None):
                sensor_log.info("sensor recovered for %s", sensor_label)
            if d.get("active_low"):
                val = core._physical_to_logical(val, d)
            raw = normalize_raw(d, val)
            sensor_label = d.get("name") or f"{d['interface']}/{pin}"
            threshold = None
            on_thresh = None
            off_thresh = None
            is_touch = d["type"] == "touch" or any(
                k in d
                for k in (
                    "touch_on_threshold",
                    "touch_off_threshold",
                    "touch_sensitivity",
                )
            )
            if is_touch:
                raw_on = d.get("touch_on_threshold")
                raw_off = d.get("touch_off_threshold")
                if raw_on is None or raw_off is None:
                    raw_sens = d.get("touch_sensitivity")
                    if raw_sens is None and d["type"] == "touch":
                        raw_sens = SETTINGS.get("touch_sensitivity", 0.2)
                    if raw_sens is not None:
                        raw_on = raw_on if raw_on is not None else raw_sens
                        raw_off = raw_off if raw_off is not None else raw_sens
                if raw_on is None:
                    raw_on = SETTINGS.get("touch_on_threshold", 0.6)
                if raw_off is None:
                    raw_off = SETTINGS.get("touch_off_threshold", 0.4)
                try:
                    on_thresh = float(raw_on)
                except (TypeError, ValueError):
                    sensor_log.warning(
                        "Invalid touch_on_threshold %r for %s; using default",
                        raw_on,
                        sensor_label,
                    )
                    try:
                        on_thresh = float(SETTINGS.get("touch_on_threshold", 0.6))
                    except (TypeError, ValueError):
                        on_thresh = 0.6
                try:
                    off_thresh = float(raw_off)
                except (TypeError, ValueError):
                    sensor_log.warning(
                        "Invalid touch_off_threshold %r for %s; using default",
                        raw_off,
                        sensor_label,
                    )
                    try:
                        off_thresh = float(SETTINGS.get("touch_off_threshold", 0.4))
                    except (TypeError, ValueError):
                        off_thresh = 0.4
                avg[key] = avg.get(key, raw) * (1 - touch_alpha) + raw * touch_alpha
                prev = last_raw.get(key, 0)
                if prev:
                    cur_raw = int(avg[key] >= off_thresh)
                else:
                    cur_raw = int(avg[key] >= on_thresh)
                if prev and cur_raw == 0:
                    # After a touch release, reset the EMA to the current raw
                    # reading so the next press isn't delayed by a lingering
                    # high average.
                    avg[key] = raw
            else:
                raw_thresh = d.get("sensor_threshold")
                if raw_thresh is None and d["type"] == "sensor":
                    raw_thresh = SETTINGS.get("sensor_threshold", 0.1)
                if raw_thresh is not None:
                    try:
                        threshold = float(raw_thresh)
                    except (TypeError, ValueError):
                        sensor_log.warning(
                            "Invalid sensor_threshold %r for %s; using default",
                            raw_thresh,
                            sensor_label,
                        )
                        try:
                            threshold = float(SETTINGS.get("sensor_threshold", 0.1))
                        except (TypeError, ValueError):
                            threshold = 0.1
                if d["type"] == "sensor" and d.get("use_ema"):
                    avg[key] = (
                        avg.get(key, raw) * (1 - sensor_alpha) + raw * sensor_alpha
                    )
                else:
                    avg[key] = raw
                if threshold is not None:
                    cur_raw = int(avg[key] >= threshold)
                else:
                    cur_raw = int(bool(avg[key]))

            state_key = cooldown_state_key(cool_key, cur_raw)
            cool = cooldown.get(state_key)
            if cool:
                end = cool.get("end")
                if end and now >= end:
                    cooldown.pop(state_key, None)
                    cool = None
                elif not end:
                    cooldown.pop(state_key, None)
                    cool = None

            if cool:
                prev_raw = last_raw.get(key)
                if cool_key and cool_key[0] != "group" and cur_raw and prev_raw != cur_raw:
                    cool["last"] = now
                if cool_key and cool_key[0] == "group":
                    last_activity = group_activity.get(cool_key)
                    if prev_raw != cur_raw:
                        # Treat the current member transition as immediate group
                        # activity so non-leading members can retrigger before
                        # the shared cooldown expires.
                        last_activity = now
                else:
                    last_activity = cool.get("last")
                end = cool.get("end")
                interval = float(SETTINGS.get("cooldown_retrigger_interval", 0))
                cooldown_window = float(
                    SETTINGS.get("cooldown_retrigger_window", 60)
                )
                interval_recent = (
                    last_activity is not None
                    and now - last_activity <= cooldown_window
                )
                if (
                    end
                    and now < end
                    and cooldown_window > 0
                    and end - cooldown_window > 0
                    and (last_activity is None or last_activity < end - cooldown_window)
                ):
                    continue
                if (
                    interval
                    and now - cool.get("last_trigger", 0) >= interval
                    and interval_recent
                ):
                    new_end = fire_triggers(
                        d, cool_key, cool.get("triggers", []), cool.get("seq", []), now
                    )
                    cool["end"] = new_end
                    cool["last_trigger"] = now
                    changed_at[key] = now
                    continue
                if (
                    end
                    and now < end
                    and now >= end - cooldown_window
                    and last_activity is not None
                ):
                    new_end = fire_triggers(
                        d, cool_key, cool.get("triggers", []), cool.get("seq", []), now
                    )
                    cool["end"] = new_end
                    cool["last_trigger"] = now
                    changed_at[key] = now
                    continue
                if end and now < end:
                    continue
                cooldown.pop(state_key, None)

            if not init_done.get(key):
                last_raw[key] = cur_raw
                changed_at[key] = now
                stable[key] = cur_raw
                init_done[key] = True
                with CFG_LOCK:
                    PIN_STATE[(d["interface"], pin)] = cur_raw
                data = {
                    "interface": d["interface"],
                    "pin": pin,
                    "value": cur_raw,
                }
                if d.get("type") != "relay":
                    data["enabled"] = bool(d.get("enabled", True))
                evt = {
                    "event": "change",
                    "data": core.enrich_change_payload(data),
                }
                core.scheduler.queue_event(evt)
            else:
                if cur_raw != last_raw.get(key):
                    last_raw[key] = cur_raw
                    changed_at[key] = now

            raw_db = d.get("debounce")
            setting_key = "sensor_debounce" if d["type"] == "sensor" else "touch_debounce"
            default_db = 1.0 if d["type"] == "sensor" else 0.5
            if raw_db in (None, ""):
                raw_db = SETTINGS.get(setting_key, default_db)
            try:
                debounce = float(raw_db)
            except (TypeError, ValueError):
                try:
                    debounce = float(SETTINGS.get(setting_key, default_db))
                except (TypeError, ValueError):
                    debounce = default_db

            if key in pending_rearm:
                pending_rearm.discard(key)
                source_iface, source_pin = rearm_sources.get(key, ("?", -1))
                if should_force_rearm(d) and init_done.get(key):
                    if cur_raw == 1:
                        deferred_rearm[key] = (source_iface, source_pin, now)
                        sensor_log.info(
                            "Deferring rearm for %s until release (relay %s:%s)",
                            sensor_label,
                            source_iface,
                            source_pin,
                        )
                    else:
                        perform_rearm(
                            d,
                            key,
                            sensor_label,
                            now,
                            source_iface,
                            source_pin,
                        )
                else:
                    sensor_log.debug(
                        "Ignored rearm for %s (initialized=%s value=%s)",
                        sensor_label,
                        bool(init_done.get(key)),
                        cur_raw,
                    )
                    rearm_sources.pop(key, None)
                    deferred_rearm.pop(key, None)

            if key in deferred_rearm and init_done.get(key):
                source_iface, source_pin, requested_at = deferred_rearm.get(
                    key,
                    ("?", -1, now),
                )
                if d.get("type") == "touch":
                    should_rearm = cur_raw == 0
                else:
                    should_rearm = cur_raw == 0 or (now - requested_at) >= debounce
                if should_rearm:
                    perform_rearm(
                        d,
                        key,
                        sensor_label,
                        requested_at,
                        source_iface,
                        source_pin,
                    )

            elapsed = now - changed_at.get(key, 0)
            triggered = False
            if elapsed >= debounce and stable.get(key) != cur_raw:
                triggered = True
                stable[key] = cur_raw
                mark_group_activity(d, now)
                with CFG_LOCK:
                    PIN_STATE[(d["interface"], pin)] = cur_raw
                sensor_log.info(
                    "Sensor pin %s %s", pin, "pressed" if cur_raw else "released"
                )
                data = {"interface": d["interface"], "pin": pin, "value": cur_raw}
                if d.get("type") != "relay":
                    data["enabled"] = bool(d.get("enabled", True))
                evt = {
                    "event": "change",
                    "data": core.enrich_change_payload(data),
                }
                core.scheduler.queue_event(evt)

                trg_list: list = []
                seq_triggers: list = []
                if d.get("type") == "sensor" or cur_raw == 1:
                    field_name = trigger_field_for(d, cur_raw)
                    trg_list, seq_triggers = build_trigger_lists(d, field_name)
                    if trg_list or seq_triggers:
                        has_timer = any(t[3] is not None for t in trg_list)
                        end = fire_triggers(d, cool_key, trg_list, seq_triggers, now)
                        if has_timer:
                            cooldown[state_key] = {
                                "end": end,
                                "triggers": trg_list,
                                "seq": seq_triggers,
                                "last": now,
                                "last_trigger": now,
                            }

            sensor_label = d.get("name") or f"{d['interface']}/{pin}"
            sensor_log.debug(
                "sensor poll %s raw=%s ema=%.2f thresholds=%s debounce_elapsed=%.2f debounce=%.2f triggered=%s",
                sensor_label,
                raw,
                avg.get(key, 0.0),
                f"{on_thresh}/{off_thresh}" if is_touch else threshold,
                elapsed,
                debounce,
                triggered,
            )
            try:
                from homeauto.metrics import (
                    TOUCH_RAW_READING,
                    TOUCH_FILTERED_READING,
                    TOUCH_DEBOUNCE_ELAPSED,
                    TOUCH_TRIGGER_DECISION,
                )

                TOUCH_RAW_READING.labels(sensor=sensor_label).set(raw)
                TOUCH_FILTERED_READING.labels(sensor=sensor_label).set(
                    avg.get(key, 0.0)
                )
                TOUCH_DEBOUNCE_ELAPSED.labels(sensor=sensor_label).set(elapsed)
                TOUCH_TRIGGER_DECISION.labels(sensor=sensor_label).set(
                    1 if triggered else 0
                )
            except Exception:
                pass
        exit_event.wait(0)

    for iface in interfaces:
        poll_interface_once(iface)
    flush_error_events()


def status_worker():
    exit_event = state.exit_event
    while not exit_event.is_set():
        if EVENT_QUEUE.empty():
            exit_event.wait(0.05)
            continue
        events = []
        while not EVENT_QUEUE.empty():
            events.append(EVENT_QUEUE.get())
        for evt in events:
            sched_log("event: %s", evt)
            handle_event(evt)


def strobe_worker():
    """Background worker toggling active strobe outputs."""

    log.info("Strobe worker started")
    exit_event = state.exit_event
    while not exit_event.is_set():
        entries = sorted(homeauto.list_strobe_entries(), key=lambda item: item[1])
        if not entries:
            exit_event.wait(0.2)
            continue
        now = time.monotonic()
        wait = 0.2
        for key, next_toggle, interval in entries:
            if now >= next_toggle:
                result = homeauto.toggle_strobe_entry(key)
                if result is not None:
                    wait = min(wait, max(0.01, float(result)))
            else:
                wait = min(wait, max(0.01, next_toggle - now))
        exit_event.wait(max(0.01, wait))


def timer_worker():
    log.info("Timer worker started")
    exit_event = state.exit_event
    while not exit_event.is_set():
        if not TIMERS:
            exit_event.wait(0.5)
            continue
        now = time.time()
        for (iface, pin), data in list(TIMERS.items()):
            current = TIMERS.get((iface, pin))
            # Skip if the timer was replaced after taking the snapshot or if it
            # has not yet expired. This avoids momentary state flips when a
            # trigger re-arms just before the previous timer completes.
            if current is not data or now < data["end"]:
                continue
            dev = next(
                (
                    d
                    for d in homeauto.DEVICES
                    if d.get("type") == "relay"
                    and d.get("interface") == iface
                    and str(d.get("pin")) == str(pin)
                ),
                None,
            )
            if dev is not None:
                if data.get("force"):
                    core.LOCK_UNTIL.pop((iface, pin), None)
                    set_device_state(
                        dev, data["state"], force=True, actor="timer_worker"
                    )
                else:
                    set_device_state(dev, data["state"], actor="timer_worker")
            TIMERS.pop((iface, pin), None)
            state.timers_dirty = True
            snapshot = {f"{k[0]}:{k[1]}": v for k, v in TIMERS.items()}
            core.scheduler.queue_event({"event": "timer", "data": snapshot})
        exit_event.wait(0.25)


def scheduler_worker():
    sched_log("worker started")
    exit_event = state.exit_event
    while not exit_event.is_set():
        now = datetime.now(LOCAL_TZ)
        with CFG_LOCK:
            if not SCHEDULE_HEAP:
                core.DEVICES = homeauto.DEVICES
                core._build_schedule_heap()
            if not SCHEDULE_HEAP:
                wait = None
            else:
                next_run, _, _, _ = SCHEDULE_HEAP[0]
                wait = (next_run - now).total_seconds()
                if wait <= 0:
                    next_run, _, dev, entry = heapq.heappop(SCHEDULE_HEAP)
                    core.write_pin = homeauto.write_pin
                    set_device_state(dev, entry["state"], force=True, actor="scheduler")
                    core.apply_schedule_persist_lock(dev, entry, next_run)
                    next_time = entry["rule"].after(next_run, inc=False)
                    if next_time:
                        heapq.heappush(
                            SCHEDULE_HEAP, (next_time, core.SCHED_COUNTER, dev, entry)
                        )
                        core.SCHED_COUNTER += 1
                    continue
        if wait is None:
            exit_event.wait(1)
        else:
            exit_event.wait(min(wait, 1))


def periodic_save_worker():
    exit_event = state.exit_event
    while not exit_event.is_set():
        now = time.time()
        if (
            state.config_dirty
            and now - core._last_config_save_time > PERIODIC_SAVE_INTERVAL
        ):
            if save_cfg():
                core._last_config_save_time = now
                state.last_config_save_time = now
        if (
            state.timers_dirty
            and now - core._last_timers_save_time > PERIODIC_SAVE_INTERVAL
        ):
            with app.app_context():
                core.scheduler.save_timers()
            state.timers_dirty = False
            core._last_timers_save_time = now
            state.last_timers_save_time = now
        if core.LOCKS_DIRTY and now - core._last_locks_save_time > PERIODIC_SAVE_INTERVAL:
            save_locks()
            core.LOCKS_DIRTY = False
            core._last_locks_save_time = now
            state.last_locks_save_time = now
        exit_event.wait(5)


def _next_backup_time(now: datetime | None = None) -> datetime:
    if now is None:
        now = datetime.now(LOCAL_TZ)
    t = datetime.combine(now.date(), dt_time(hour=2, tzinfo=LOCAL_TZ))
    if now >= t:
        t += timedelta(days=1)
    return t


def perform_backup(now: datetime | None = None, flask_app: Flask | None = None) -> Path:
    """Write a timestamped backup and update ``config.json``."""
    if now is None:
        now = datetime.now(LOCAL_TZ)
    if flask_app is None:
        flask_app = app
    backup_dir = Path(flask_app.config["BACKUP_DIR"])
    backup_dir.mkdir(exist_ok=True)
    cfg = homeauto.export_config()
    fname = f"backup_{now.strftime('%Y%m%d_%H%M%S')}.json"
    data = json.dumps(cfg, indent=2)
    backup_path = backup_dir / fname
    backup_path.write_text(data)
    Path(flask_app.config["CFG_FILE"]).write_text(data)
    log.info("Backup saved to %s", backup_path)
    return backup_path


def backup_worker():
    log.info("Backup worker started")
    exit_event = state.exit_event
    next_run = _next_backup_time()
    while not exit_event.is_set():
        now = datetime.now(LOCAL_TZ)
        if now >= next_run:
            try:
                perform_backup(now)
            except Exception as e:
                log.exception("Backup failed: %s", e)
            next_run = _next_backup_time(now + timedelta(days=1))
        exit_event.wait(60)


def ensure_workers() -> None:
    """Start background workers when running under a WSGI server."""
    start_workers()


def start_workers() -> None:
    """Start background worker threads once."""
    if worker_manager.started:
        return

    app_obj = getattr(homeauto, "app", None)
    testing = getattr(app_obj, "testing", False)
    if not testing:
        worker_manager.register(sensor_worker, "SensorWorker")
        worker_manager.register(ip_trigger_worker, "IpTriggerWorker")
    worker_manager.register(status_worker, "StatusWorker")
    worker_manager.register(strobe_worker, "StrobeWorker")
    worker_manager.register(timer_worker, "TimerWorker")
    worker_manager.register(scheduler_worker, "SchedulerWorker")
    worker_manager.register(periodic_save_worker, "SaveWorker")
    worker_manager.register(backup_worker, "BackupWorker")
    worker_manager.start()
    log.info("Threads running: %s", [t.name for t in threading.enumerate()])


__all__ = [
    "ip_trigger_worker",
    "sensor_worker",
    "status_worker",
    "strobe_worker",
    "timer_worker",
    "scheduler_worker",
    "periodic_save_worker",
    "backup_worker",
    "ensure_workers",
    "start_workers",
    "perform_backup",
    "request_ip_trigger_reload",
    "get_ip_trigger_presence_snapshot",
    "get_ip_trigger_presence_history",
]
