"""Views powering the IP trigger management interface and API."""

from __future__ import annotations

import ipaddress
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from copy import deepcopy
from collections.abc import Iterable, Mapping
from typing import Any, Dict, List

from flask import Response, jsonify, render_template, request
from flask_login import login_required
from werkzeug.exceptions import BadRequest, NotFound

import homeauto
from homeauto.core import _fmt_schedule, _human_to_rrule, _split_schedule
from homeauto.extensions import db
from homeauto.models import Device, IpTrigger, IpTriggerProfileAction, Profile, Setting
from homeauto.routes.auth import admin_required
from homeauto.background import (
    get_ip_trigger_presence_history,
    get_ip_trigger_presence_snapshot,
    request_ip_trigger_reload,
)

from . import bp

SUPPORTED_DEVICE_TYPES = {
    "relay",
    "motor",
    "switch",
    "light",
    "outlet",
    "pump",
    "touch",
}

PING_TIMEOUT_DEFAULT = 1.0
PING_TIMEOUT_MAX = 10.0

POLL_INTERVAL_DEFAULT = 5.0
POLL_INTERVAL_MIN = 0.5
GRACE_DEFAULT = 1
GRACE_MIN = 1

ActionDict = Dict[str, Any]


def _serialize_profile(profile: Profile) -> Dict[str, Any]:
    return {
        "id": profile.id,
        "name": profile.name,
        "label": profile.label,
    }


def _setting_by_key(key: str) -> Setting | None:
    return Setting.query.filter_by(key=key).first()


def _read_enabled_profile_ids() -> set[int]:
    profiles = Profile.query.order_by(Profile.id).all()
    if not profiles:
        return set()
    setting = _setting_by_key("ip_trigger_enabled_profile_ids")
    if setting is None or not setting.value:
        return {profile.id for profile in profiles}
    try:
        parsed = json.loads(setting.value)
    except Exception:
        return {profile.id for profile in profiles}
    if not isinstance(parsed, list):
        return {profile.id for profile in profiles}
    valid_ids = {profile.id for profile in profiles}
    enabled = {int(item) for item in parsed if str(item).isdigit() and int(item) in valid_ids}
    return enabled or valid_ids


def _write_enabled_profile_ids(ids: set[int]) -> None:
    setting = _setting_by_key("ip_trigger_enabled_profile_ids")
    serialized = json.dumps(sorted(ids))
    if setting is None:
        setting = Setting(key="ip_trigger_enabled_profile_ids", value=serialized)
        db.session.add(setting)
    else:
        setting.value = serialized


def _sync_enabled_profiles_setting() -> None:
    enabled_ids = _read_enabled_profile_ids()
    names = [
        profile.name
        for profile in Profile.query.order_by(Profile.name).all()
        if profile.id in enabled_ids
    ]
    homeauto.SETTINGS["ip_trigger_enabled_profiles"] = names


def _parse_profile_windows(raw: Any) -> list[dict[str, str]]:
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise BadRequest("windows must be a list")
    windows: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise BadRequest("Each window must be an object with start/end")
        start = _clean_string(item.get("start"), max_length=5)
        end = _clean_string(item.get("end"), max_length=5)
        if not start or not end:
            raise BadRequest("Each window requires start and end in HH:MM format")
        try:
            datetime.strptime(start, "%H:%M")
            datetime.strptime(end, "%H:%M")
        except ValueError:
            raise BadRequest("Window times must use HH:MM (24h) format") from None
        if start == end:
            raise BadRequest("Window start and end cannot be the same")
        key = (start, end)
        if key in seen:
            continue
        seen.add(key)
        windows.append({"start": start, "end": end})
    return windows


def _to_window_ranges(window: Mapping[str, Any]) -> list[tuple[int, int]]:
    start = str(window.get("start") or "").strip()
    end = str(window.get("end") or "").strip()
    sh, sm = map(int, start.split(":", 1))
    eh, em = map(int, end.split(":", 1))
    start_min = (sh * 60) + sm
    end_min = (eh * 60) + em
    if end_min > start_min:
        return [(start_min, end_min)]
    return [(start_min, 24 * 60), (0, end_min)]


def _windows_overlap(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    for ls, le in _to_window_ranges(left):
        for rs, re in _to_window_ranges(right):
            if max(ls, rs) < min(le, re):
                return True
    return False


def _read_profile_windows_by_id() -> dict[int, list[dict[str, str]]]:
    setting = _setting_by_key("ip_trigger_profile_windows")
    if setting is None or not setting.value:
        return {}
    try:
        parsed = json.loads(setting.value)
    except Exception:
        return {}
    if not isinstance(parsed, Mapping):
        return {}
    result: dict[int, list[dict[str, str]]] = {}
    for raw_profile_id, raw_windows in parsed.items():
        try:
            profile_id = int(raw_profile_id)
        except (TypeError, ValueError):
            continue
        try:
            result[profile_id] = _parse_profile_windows(raw_windows)
        except BadRequest:
            continue
    return result


def _write_profile_windows_by_id(value: Mapping[int, list[dict[str, str]]]) -> None:
    compact = {str(key): windows for key, windows in value.items() if windows}
    serialized = json.dumps(compact)
    setting = _setting_by_key("ip_trigger_profile_windows")
    if setting is None:
        setting = Setting(key="ip_trigger_profile_windows", value=serialized)
        db.session.add(setting)
    else:
        setting.value = serialized

    profiles_by_id = {profile.id: profile.name for profile in Profile.query.order_by(Profile.id).all()}
    named = [
        {"profile": profiles_by_id.get(profile_id), "windows": deepcopy(windows)}
        for profile_id, windows in value.items()
        if windows and profiles_by_id.get(profile_id)
    ]
    named_setting = _setting_by_key("ip_trigger_profile_windows_named")
    named_json = json.dumps(named)
    if named_setting is None:
        named_setting = Setting(key="ip_trigger_profile_windows_named", value=named_json)
        db.session.add(named_setting)
    else:
        named_setting.value = named_json

    homeauto.SETTINGS["ip_trigger_profile_windows"] = compact
    homeauto.SETTINGS["ip_trigger_profile_windows_named"] = named


def _validate_profile_windows_conflicts(
    candidate_profile: Profile,
    candidate_windows: list[dict[str, str]],
    windows_by_id: Mapping[int, list[dict[str, str]]],
) -> None:
    if not candidate_windows:
        return
    all_profiles = {profile.id: profile for profile in Profile.query.order_by(Profile.name).all()}
    all_profiles[candidate_profile.id] = candidate_profile
    for other_profile_id, other_windows in windows_by_id.items():
        if other_profile_id == candidate_profile.id:
            continue
        other_profile = all_profiles.get(other_profile_id)
        if other_profile is None:
            continue
        for left in candidate_windows:
            for right in other_windows:
                if _windows_overlap(left, right):
                    raise BadRequest(
                        "Strict schedule conflict: "
                        f"{candidate_profile.name} ({left['start']}-{left['end']}) overlaps "
                        f"{other_profile.name} ({right['start']}-{right['end']})."
                    )


def _get_profile_state() -> Dict[str, Any]:
    profiles = Profile.query.order_by(Profile.name).all()
    enabled_ids = _read_enabled_profile_ids()
    active_raw = homeauto.SETTINGS.get("ip_trigger_active_profile") or homeauto.SETTINGS.get("active_profile")
    override_raw = homeauto.SETTINGS.get("ip_trigger_profile_override")
    override_until = homeauto.SETTINGS.get("ip_trigger_profile_override_until")
    now = datetime.now(timezone.utc)

    active_name = str(active_raw).strip() if active_raw else ""
    override_name = str(override_raw).strip() if override_raw else ""
    expires_at_iso = None
    override_active = False
    if override_name:
        if isinstance(override_until, str) and override_until.strip():
            try:
                until = datetime.fromisoformat(override_until.replace("Z", "+00:00"))
                if until.tzinfo is None:
                    until = until.replace(tzinfo=timezone.utc)
                if until > now:
                    override_active = True
                    expires_at_iso = until.astimezone(timezone.utc).isoformat()
            except Exception:
                override_active = True
        else:
            override_active = True

    effective = override_name if override_active else active_name
    profile_payload = []
    windows_by_id = _read_profile_windows_by_id()
    for profile in profiles:
        enabled = profile.id in enabled_ids
        profile_payload.append(
            {
                **_serialize_profile(profile),
                "enabled": enabled,
                "windows": windows_by_id.get(profile.id, []),
                "active": bool(effective and profile.name.casefold() == effective.casefold()),
            }
        )

    return {
        "profiles": profile_payload,
        "active_profile": active_name or None,
        "effective_profile": effective or None,
        "override": {
            "profile": override_name or None,
            "active": override_active,
            "expires_at": expires_at_iso,
        },
    }


def _serialize_profile_mapping(mapping: IpTriggerProfileAction) -> Dict[str, Any]:
    profile = mapping.profile
    device = mapping.device
    return {
        "id": mapping.id,
        "profile_id": mapping.profile_id,
        "profile": _serialize_profile(profile) if profile else None,
        "device_id": mapping.device_id,
        "device": {
            "id": device.id,
            "name": device.name,
            "type": device.type,
            "interface": device.interface_name,
            "pin": device.pin,
        } if device else None,
        "online_action": deepcopy(mapping.online_action or {}),
        "offline_action": deepcopy(mapping.offline_action or {}),
    }


def _serialize_trigger(trigger: IpTrigger) -> Dict[str, Any]:
    """Return a JSON-serialisable representation of ``trigger``."""

    device = trigger.device or Device.query.get(trigger.device_id)
    device_payload: Dict[str, Any] | None = None
    if device is not None:
        device_payload = {
            "id": device.id,
            "name": device.name,
            "type": device.type,
            "interface": device.interface_name,
            "pin": device.pin,
        }

    profile_mappings = sorted(
        trigger.profile_actions or [], key=lambda item: (item.profile.name if item.profile else "")
    )

    return {
        "id": trigger.id,
        "name": trigger.name,
        "label": trigger.label,
        "ip_address": trigger.ip_address,
        "device_id": trigger.device_id,
        "device": device_payload,
        "online_action": deepcopy(trigger.online_action or {}),
        "offline_action": deepcopy(trigger.offline_action or {}),
        "profile_actions": [_serialize_profile_mapping(item) for item in profile_mappings],
        "rearm_seconds": trigger.rearm_seconds,
        "enabled": trigger.enabled,
        "poll_interval_seconds": trigger.poll_interval_seconds,
        "offline_grace_checks": trigger.offline_grace_checks,
        "online_grace_checks": trigger.online_grace_checks,
        "respect_schedule": trigger.respect_schedule,
        "schedule": deepcopy(trigger.schedule or []),
        "created_at": trigger.created_at.isoformat() if trigger.created_at else None,
        "updated_at": trigger.updated_at.isoformat() if trigger.updated_at else None,
    }


def _clean_string(value: Any, *, max_length: int | None = None) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if max_length is not None and len(cleaned) > max_length:
        raise BadRequest(f"Value exceeds maximum length of {max_length} characters")
    return cleaned


def _validate_device(device_id: Any) -> Device:
    try:
        device_int = int(device_id)
    except (TypeError, ValueError):
        raise BadRequest("device_id must be an integer") from None

    device = Device.query.get(device_int)
    if device is None:
        raise BadRequest("Referenced device does not exist")

    dev_type = (device.type or "").lower()
    if dev_type not in SUPPORTED_DEVICE_TYPES:
        raise BadRequest(
            f"Device type '{device.type}' is not supported for IP triggers"
        )
    return device


def _coerce_bool(value: Any, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return bool(default)


def _normalize_action(payload: Any) -> ActionDict:
    if not isinstance(payload, dict):
        return {}

    result: ActionDict = {}

    raw_state = payload.get("state")
    if raw_state not in (None, ""):
        if isinstance(raw_state, str):
            lowered = raw_state.strip().lower()
            if lowered in {"on", "online", "1"}:
                raw_state = 1
            elif lowered in {"off", "offline", "0"}:
                raw_state = 0
        try:
            state_val = int(raw_state)
        except (TypeError, ValueError):
            raise BadRequest("Action state must be 0 or 1") from None
        if state_val not in (0, 1):
            raise BadRequest("Action state must be 0 or 1")
        result["state"] = state_val

    if "force" in payload:
        result["force"] = _coerce_bool(payload.get("force"))
    if "hold_force" in payload:
        result["hold_force"] = _coerce_bool(payload.get("hold_force"))
    if "interrupt" in payload:
        result["interrupt"] = _coerce_bool(payload.get("interrupt"))

    cooldown_raw = payload.get("cooldown_seconds") or payload.get("cooldown")
    if cooldown_raw not in (None, ""):
        try:
            cooldown_val = float(cooldown_raw)
        except (TypeError, ValueError):
            raise BadRequest("Cooldown must be a number of seconds") from None
        if cooldown_val < 0:
            raise BadRequest("Cooldown must be zero or greater")
        result["cooldown_seconds"] = cooldown_val

    hold_raw = (
        payload.get("hold_minutes")
        or payload.get("timer_minutes")
        or payload.get("timer_duration")
    )
    if hold_raw not in (None, ""):
        try:
            hold_val = float(hold_raw)
        except (TypeError, ValueError):
            raise BadRequest("Timer duration must be a number of minutes") from None
        if hold_val < 0:
            raise BadRequest("Timer duration must be zero or greater")
        result["hold_minutes"] = hold_val

    restore_raw = payload.get("restore_state")
    if restore_raw not in (None, ""):
        try:
            restore_val = int(restore_raw)
        except (TypeError, ValueError):
            raise BadRequest("Restore state must be 0 or 1") from None
        if restore_val not in (0, 1):
            raise BadRequest("Restore state must be 0 or 1")
        result["restore_state"] = restore_val

    actor = _clean_string(payload.get("actor"), max_length=64)
    if actor:
        result["actor"] = actor

    clip = _clean_string(payload.get("audio_clip"))
    if clip:
        result["audio_clip"] = clip

    sequence_name = _clean_string(payload.get("sequence"), max_length=120)
    if sequence_name:
        result["sequence"] = sequence_name

    # If no state was provided, treat the entire action as disabled.
    if "state" not in result and "sequence" not in result:
        return {}

    return result


def _normalize_profile_activation_schedule_entries(raw: Any) -> List[str]:
    """Return canonical profile-activation schedule strings parsed from ``raw``."""

    if raw in (None, ""):
        return []

    entries: list[Any]
    if isinstance(raw, str):
        entries = [line.strip() for line in raw.splitlines()]
    elif isinstance(raw, Mapping):
        entries = [raw]
    elif isinstance(raw, Iterable):
        entries = list(raw)
    else:
        raise BadRequest("Schedule must be provided as a list or newline-delimited text")

    normalized: list[str] = []
    seen: set[str] = set()

    for entry in entries:
        if isinstance(entry, str):
            text = entry.strip()
            if not text:
                continue
            if not text.upper().startswith("RRULE"):
                try:
                    text = _human_to_rrule(text)
                except Exception as exc:
                    raise BadRequest(f"Invalid schedule entry: {exc}") from None
            try:
                rrule_part, action_part = _split_schedule(text)
            except Exception as exc:
                raise BadRequest(f"Invalid schedule entry: {exc}") from None
            state_token = action_part.split(";", 1)[0].split("|", 1)[0].strip().upper()
            if state_token not in {"ON", "OFF"}:
                raise BadRequest("Schedule actions must be ON or OFF")
            persist = False
            persist_until: str | None = None
            modifiers = re.split(r"[;|]", action_part)[1:]
            for mod in modifiers:
                cleaned = mod.strip()
                if not cleaned:
                    continue
                upper = cleaned.upper()
                if upper == "PERSIST":
                    persist = True
                elif upper.startswith("PERSIST="):
                    persist = True
                    persist_until = cleaned.split("=", 1)[1].strip()
                else:
                    raise BadRequest(f"Unknown schedule modifier: {cleaned}")
            schedule_dict: Dict[str, Any] = {
                "rrule": rrule_part if rrule_part.upper().startswith("RRULE") else f"RRULE:{rrule_part}",
                "state": 1 if state_token == "ON" else 0,
            }
            if persist:
                schedule_dict["persist"] = True
            if persist_until:
                schedule_dict["until"] = persist_until
            formatted = _fmt_schedule(schedule_dict)
        elif isinstance(entry, dict):
            try:
                formatted = _fmt_schedule(entry)
            except Exception as exc:
                raise BadRequest(f"Invalid schedule entry: {exc}") from None
        else:
            raise BadRequest("Schedule entries must be strings or objects")

        key = formatted.strip()
        if not key:
            continue
        if key not in seen:
            seen.add(key)
            normalized.append(key)

    return normalized




def _normalize_schedule_entries(raw: Any) -> List[str]:
    """Backward-compatible alias for schedule normalization helper."""

    return _normalize_profile_activation_schedule_entries(raw)


def _sync_triggers_cache() -> None:
    """Refresh the in-memory trigger cache used by the background worker."""

    with homeauto.CFG_LOCK:
        homeauto.IP_TRIGGERS.clear()
        for trig in IpTrigger.query.order_by(IpTrigger.name).all():
                homeauto.IP_TRIGGERS.append(
                    {
                        "id": trig.id,
                        "name": trig.name,
                        "label": trig.label,
                        "ip_address": trig.ip_address,
                        "device_id": trig.device_id,
                        "online_action": deepcopy(trig.online_action or {}),
                        "offline_action": deepcopy(trig.offline_action or {}),
                        "profile_actions": [
                            {
                                "profile_id": mapping.profile_id,
                                "profile_name": mapping.profile.name if mapping.profile else None,
                                "device_id": mapping.device_id,
                                "online_action": deepcopy(mapping.online_action or {}),
                                "offline_action": deepcopy(mapping.offline_action or {}),
                            }
                            for mapping in (trig.profile_actions or [])
                        ],
                        "enabled": trig.enabled,
                        "poll_interval_seconds": trig.poll_interval_seconds,
                        "offline_grace_checks": trig.offline_grace_checks,
                        "online_grace_checks": trig.online_grace_checks,
                        "respect_schedule": trig.respect_schedule,
                        "schedule": deepcopy(trig.schedule or []),
                        "created_at": trig.created_at,
                        "updated_at": trig.updated_at,
                    }
                )


def _parse_payload(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise BadRequest("Request JSON payload is required")

    name = _clean_string(data.get("name"), max_length=80)
    if not name:
        raise BadRequest("Name is required")

    label = _clean_string(data.get("label"), max_length=120)

    ip_raw = data.get("ip_address")
    ip_text = _clean_string(ip_raw, max_length=45)
    if not ip_text:
        raise BadRequest("IP address is required")
    try:
        ip_obj = ipaddress.ip_address(ip_text)
    except ValueError as exc:  # pragma: no cover - defensive guard
        raise BadRequest("Invalid IP address") from exc
    ip_address = ip_obj.compressed

    device = _validate_device(data.get("device_id"))

    online_action = _normalize_action(data.get("online_action") or {})
    offline_action = _normalize_action(data.get("offline_action") or {})

    if not online_action and not offline_action:
        raise BadRequest("At least one action must be configured")

    enabled = _coerce_bool(data.get("enabled", True), default=True)

    rearm_raw = data.get("rearm_seconds")
    if rearm_raw in (None, ""):
        rearm_seconds = 0.0
    else:
        try:
            rearm_seconds = float(rearm_raw)
        except (TypeError, ValueError):
            raise BadRequest("Rearm delay must be a number of seconds") from None
        if rearm_seconds < 0:
            raise BadRequest("Rearm delay must be zero or greater")

    poll_raw = data.get("poll_interval_seconds")
    if poll_raw in (None, ""):
        poll_interval = POLL_INTERVAL_DEFAULT
    else:
        try:
            poll_interval = float(poll_raw)
        except (TypeError, ValueError):
            raise BadRequest("Poll interval must be a number of seconds") from None
        if poll_interval < POLL_INTERVAL_MIN:
            raise BadRequest(
                f"Poll interval must be at least {POLL_INTERVAL_MIN} seconds"
            )

    offline_raw = data.get("offline_grace_checks")
    if offline_raw in (None, ""):
        offline_grace = GRACE_DEFAULT
    else:
        try:
            offline_grace = int(offline_raw)
        except (TypeError, ValueError):
            raise BadRequest("Offline grace checks must be an integer") from None
        if offline_grace < GRACE_MIN:
            raise BadRequest(
                f"Offline grace checks must be at least {GRACE_MIN}"
            )

    online_raw = data.get("online_grace_checks")
    if online_raw in (None, ""):
        online_grace: int | None = None
    else:
        try:
            online_grace = int(online_raw)
        except (TypeError, ValueError):
            raise BadRequest("Online grace checks must be an integer") from None
        if online_grace < GRACE_MIN:
            raise BadRequest(
                f"Online grace checks must be at least {GRACE_MIN}"
            )

    respect_schedule = _coerce_bool(
        data.get("respect_schedule") if "respect_schedule" in data else True
    )
    # Trigger schedule controls profile activation (whether this trigger can run).
    # Device/relay schedules are checked later, and ``force`` / ``hold_force``
    # explicitly bypass that later device schedule gate where supported.
    profile_activation_schedule_entries = (
        _normalize_profile_activation_schedule_entries(data.get("schedule"))
    )

    profile_ids_raw = data.get("profile_ids")
    profile_ids: list[int] = []
    if profile_ids_raw not in (None, ""):
        if not isinstance(profile_ids_raw, list):
            raise BadRequest("profile_ids must be a list of ids")
        seen: set[int] = set()
        for raw_profile_id in profile_ids_raw:
            try:
                profile_id = int(raw_profile_id)
            except (TypeError, ValueError):
                raise BadRequest("profile_ids entries must be integers") from None
            if profile_id in seen:
                continue
            if Profile.query.get(profile_id) is None:
                raise BadRequest(f"Profile {profile_id} does not exist")
            seen.add(profile_id)
            profile_ids.append(profile_id)

    profile_actions_payload = data.get("profile_actions")
    profile_actions: list[dict[str, Any]] = []
    if profile_actions_payload not in (None, ""):
        if not isinstance(profile_actions_payload, list):
            raise BadRequest("profile_actions must be a list")
        seen_profiles: set[int] = set()
        for item in profile_actions_payload:
            if not isinstance(item, dict):
                raise BadRequest("Each profile action mapping must be an object")
            try:
                profile_id = int(item.get("profile_id"))
            except (TypeError, ValueError):
                raise BadRequest("profile_action.profile_id must be an integer") from None
            if profile_id in seen_profiles:
                raise BadRequest("Duplicate profile mapping in profile_actions")
            profile = Profile.query.get(profile_id)
            if profile is None:
                raise BadRequest(f"Profile {profile_id} does not exist")
            device_ref = item.get("device_id")
            if device_ref in (None, ""):
                mapping_device = device
            else:
                mapping_device = _validate_device(device_ref)
            online_mapping = _normalize_action(item.get("online_action") or {})
            offline_mapping = _normalize_action(item.get("offline_action") or {})
            if not online_mapping and not offline_mapping:
                raise BadRequest("Each profile mapping needs at least one action")
            profile_actions.append({
                "profile_id": profile.id,
                "device_id": mapping_device.id if mapping_device else None,
                "online_action": online_mapping,
                "offline_action": offline_mapping,
            })
            seen_profiles.add(profile.id)

    return {
        "name": name,
        "label": label,
        "ip_address": ip_address,
        "device": device,
        "online_action": online_action,
        "offline_action": offline_action,
        "enabled": enabled,
        "rearm_seconds": rearm_seconds,
        "poll_interval_seconds": poll_interval,
        "offline_grace_checks": offline_grace,
        "online_grace_checks": online_grace,
        "respect_schedule": respect_schedule,
        "schedule": profile_activation_schedule_entries,
        "profile_ids": profile_ids,
        "profile_actions": profile_actions,
    }


def _ping_address(address: str, timeout: float) -> bool:
    """Return ``True`` if ``address`` responds to a single ICMP echo."""

    if sys.platform.startswith("win"):
        cmd = ["ping", "-n", "1", "-w", str(int(timeout * 1000)), address]
    else:
        wait_arg = str(max(1, int(round(timeout))))
        cmd = ["ping", "-c", "1", "-W", wait_arg, address]

    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=max(timeout + 0.5, 1.0),
        )
        return result.returncode == 0
    except FileNotFoundError:
        raise BadRequest("ping command is not available on the server") from None
    except subprocess.TimeoutExpired:
        return False
    except Exception as exc:  # pragma: no cover - defensive guard
        raise BadRequest(f"Ping failed: {exc}") from exc


def _devices_for_form() -> Iterable[Dict[str, Any]]:
    devices = Device.query.order_by(Device.name).all()
    payload: list[Dict[str, Any]] = []
    for device in devices:
        dev_type = (device.type or "").lower()
        if dev_type not in SUPPORTED_DEVICE_TYPES:
            continue
        payload.append(
            {
                "id": device.id,
                "name": device.name,
                "type": device.type,
                "interface": device.interface_name,
                "pin": device.pin,
            }
        )
    payload.sort(key=lambda item: (item.get("name") or "").lower())
    return payload


def _sequences_for_form() -> Iterable[str]:
    names: set[str] = set()
    for entry in homeauto.SEQUENCES:
        raw_name = entry.get("name")
        if not isinstance(raw_name, str):
            continue
        cleaned = raw_name.strip()
        if not cleaned or cleaned in names:
            continue
        names.add(cleaned)
    return sorted(names, key=str.casefold)


@bp.route("/ip-triggers", methods=["GET"])
@login_required
@admin_required
def ip_triggers_page() -> Response:
    """Render the IP trigger management interface."""

    return render_template(
        "ip_triggers/list.html",
        devices=list(_devices_for_form()),
        sequences=list(_sequences_for_form()),
        supported_types=sorted(SUPPORTED_DEVICE_TYPES),
        profiles=[_serialize_profile(profile) for profile in Profile.query.order_by(Profile.name).all()],
    )


@bp.route("/api/ip-triggers", methods=["GET"])
@login_required
@admin_required
def list_ip_triggers() -> Response:
    triggers = IpTrigger.query.order_by(IpTrigger.name).all()
    presence_rows = get_ip_trigger_presence_snapshot()
    presence_by_id = {
        int(row.get("id")): row
        for row in presence_rows
        if row.get("id") not in (None, "")
    }
    payload = []
    for trigger in triggers:
        item = _serialize_trigger(trigger)
        item["presence"] = presence_by_id.get(trigger.id)
        payload.append(item)
    return jsonify(payload)




@bp.route("/api/ip-triggers/profiles", methods=["GET"])
@login_required
@admin_required
def list_profiles() -> Response:
    return jsonify(_get_profile_state())


@bp.route("/api/ip-triggers/profiles", methods=["POST"])
@login_required
@admin_required
def create_profile() -> Response:
    payload = request.get_json(silent=True) or {}
    name = _clean_string(payload.get("name"), max_length=80)
    if not name:
        return jsonify({"error": "name is required"}), 400
    label = _clean_string(payload.get("label"), max_length=120) or name
    existing = Profile.query.filter(db.func.lower(Profile.name) == name.casefold()).first()
    if existing is not None:
        return jsonify({"error": "Profile name already exists"}), 400
    windows = _parse_profile_windows(payload.get("windows"))
    profile = Profile(name=name, label=label)
    db.session.add(profile)
    db.session.flush()
    windows_by_id = _read_profile_windows_by_id()
    _validate_profile_windows_conflicts(profile, windows, windows_by_id)
    if windows:
        windows_by_id[profile.id] = windows
    enabled_ids = _read_enabled_profile_ids()
    enabled_ids.add(profile.id)
    _write_enabled_profile_ids(enabled_ids)
    _write_profile_windows_by_id(windows_by_id)
    db.session.commit()
    _sync_enabled_profiles_setting()
    request_ip_trigger_reload()
    return jsonify(_get_profile_state()), 201


@bp.route("/api/ip-triggers/profiles/<int:profile_id>", methods=["PUT"])
@login_required
@admin_required
def update_profile(profile_id: int) -> Response:
    profile = Profile.query.get(profile_id)
    if profile is None:
        raise NotFound("Profile not found")
    payload = request.get_json(silent=True) or {}
    name = _clean_string(payload.get("name"), max_length=80)
    if name:
        existing = Profile.query.filter(db.func.lower(Profile.name) == name.casefold()).first()
        if existing is not None and existing.id != profile.id:
            return jsonify({"error": "Profile name already exists"}), 400
        profile.name = name
    label = _clean_string(payload.get("label"), max_length=120)
    if label:
        profile.label = label
    windows_by_id = _read_profile_windows_by_id()
    if "windows" in payload:
        windows = _parse_profile_windows(payload.get("windows"))
        _validate_profile_windows_conflicts(profile, windows, windows_by_id)
        if windows:
            windows_by_id[profile.id] = windows
        else:
            windows_by_id.pop(profile.id, None)
        _write_profile_windows_by_id(windows_by_id)
    db.session.commit()
    request_ip_trigger_reload()
    return jsonify(_get_profile_state())


@bp.route("/api/ip-triggers/profiles/<int:profile_id>", methods=["DELETE"])
@login_required
@admin_required
def delete_profile(profile_id: int) -> Response:
    profile = Profile.query.get(profile_id)
    if profile is None:
        raise NotFound("Profile not found")

    total_profiles = Profile.query.count()
    if total_profiles <= 1:
        return jsonify({"error": "Cannot delete the last profile"}), 400

    enabled_ids = _read_enabled_profile_ids()
    if profile_id in enabled_ids and len(enabled_ids) <= 1:
        return jsonify({"error": "At least one enabled profile is required"}), 400

    enabled_ids.discard(profile_id)
    _write_enabled_profile_ids(enabled_ids)
    windows_by_id = _read_profile_windows_by_id()
    if profile_id in windows_by_id:
        windows_by_id.pop(profile_id, None)
        _write_profile_windows_by_id(windows_by_id)
    db.session.delete(profile)
    db.session.commit()
    _sync_enabled_profiles_setting()
    request_ip_trigger_reload()
    return jsonify(_get_profile_state())


@bp.route("/api/ip-triggers/profiles/<int:profile_id>/enabled", methods=["POST"])
@login_required
@admin_required
def toggle_profile_enabled(profile_id: int) -> Response:
    profile = Profile.query.get(profile_id)
    if profile is None:
        raise NotFound("Profile not found")
    payload = request.get_json(silent=True) or {}
    enabled = _coerce_bool(payload.get("enabled"), default=True)

    profile_ids = {p.id for p in Profile.query.with_entities(Profile.id).all()}
    enabled_ids = _read_enabled_profile_ids() & profile_ids

    if enabled:
        enabled_ids.add(profile.id)
    else:
        if profile.id in enabled_ids and len(enabled_ids) <= 1:
            return jsonify({"error": "At least one enabled profile is required"}), 400
        enabled_ids.discard(profile.id)
        if not enabled_ids and profile_ids:
            return jsonify({"error": "At least one enabled profile is required"}), 400

    _write_enabled_profile_ids(enabled_ids)
    db.session.commit()
    _sync_enabled_profiles_setting()
    request_ip_trigger_reload()
    return jsonify(_get_profile_state())


@bp.route("/api/ip-triggers/profile-selection", methods=["GET"])
@login_required
@admin_required
def get_profile_selection() -> Response:
    return jsonify(_get_profile_state())


def _parse_override_until(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise BadRequest("override_until must be an ISO-8601 datetime string")
    text = value.strip()
    if not text:
        return None
    try:
        until = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        raise BadRequest("override_until must be an ISO-8601 datetime string") from None
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    until_utc = until.astimezone(timezone.utc)
    if until_utc <= now:
        raise BadRequest("override_until must be in the future")
    return until_utc.isoformat()


@bp.route("/api/ip-triggers/profile-selection", methods=["POST"])
@login_required
@admin_required
def set_profile_selection() -> Response:
    payload = request.get_json(silent=True) or {}
    clear_override = _coerce_bool(payload.get("clear_override"), default=False)
    profile_name = _clean_string(payload.get("profile"), max_length=80)
    if not profile_name and not clear_override:
        return jsonify({"error": "profile is required"}), 400

    profile: Profile | None = None
    if profile_name:
        profile = Profile.query.filter(db.func.lower(Profile.name) == profile_name.casefold()).first()
        if profile is None:
            return jsonify({"error": "Profile does not exist"}), 400

        enabled_ids = _read_enabled_profile_ids()
        if profile.id not in enabled_ids:
            return jsonify({"error": "Profile is disabled and cannot be selected"}), 400
    elif clear_override:
        current = _clean_string(homeauto.SETTINGS.get("ip_trigger_active_profile"), max_length=80)
        if current:
            profile = Profile.query.filter(db.func.lower(Profile.name) == current.casefold()).first()
        if profile is None:
            profile = Profile.query.order_by(Profile.name).first()
        if profile is None:
            return jsonify({"error": "No profiles are defined"}), 400

    override = _coerce_bool(payload.get("override"), default=False)

    until_iso: str | None = None
    try:
        until_iso = _parse_override_until(payload.get("override_until"))
    except BadRequest as exc:
        return jsonify({"error": exc.description}), 400

    active_setting = _setting_by_key("ip_trigger_active_profile")
    if active_setting is None:
        active_setting = Setting(key="ip_trigger_active_profile", value=profile.name)
        db.session.add(active_setting)
    else:
        active_setting.value = profile.name
    homeauto.SETTINGS["ip_trigger_active_profile"] = profile.name

    if clear_override:
        for key in ("ip_trigger_profile_override", "ip_trigger_profile_override_until"):
            setting = _setting_by_key(key)
            if setting is not None:
                db.session.delete(setting)
            homeauto.SETTINGS.pop(key, None)
    elif override:
        override_setting = _setting_by_key("ip_trigger_profile_override")
        if override_setting is None:
            override_setting = Setting(key="ip_trigger_profile_override", value=profile.name)
            db.session.add(override_setting)
        else:
            override_setting.value = profile.name
        homeauto.SETTINGS["ip_trigger_profile_override"] = profile.name

        until_setting = _setting_by_key("ip_trigger_profile_override_until")
        if until_iso:
            if until_setting is None:
                until_setting = Setting(key="ip_trigger_profile_override_until", value=until_iso)
                db.session.add(until_setting)
            else:
                until_setting.value = until_iso
            homeauto.SETTINGS["ip_trigger_profile_override_until"] = until_iso
        elif until_setting is not None:
            db.session.delete(until_setting)
            homeauto.SETTINGS.pop("ip_trigger_profile_override_until", None)
    else:
        for key in ("ip_trigger_profile_override", "ip_trigger_profile_override_until"):
            setting = _setting_by_key(key)
            if setting is not None:
                db.session.delete(setting)
            homeauto.SETTINGS.pop(key, None)

    db.session.commit()
    request_ip_trigger_reload()
    return jsonify(_get_profile_state())


@bp.route("/api/ip-triggers/settings", methods=["GET"])
@login_required
@admin_required
def get_ip_trigger_settings() -> Response:
    return jsonify(
        {
            "master_schedule_enabled": bool(
                homeauto.SETTINGS.get("ip_trigger_master_schedule_enabled", False)
            ),
            "master_schedule": homeauto.SETTINGS.get("ip_trigger_master_schedule")
            or [],
        }
    )


@bp.route("/api/ip-triggers/settings", methods=["PUT"])
@login_required
@admin_required
def update_ip_trigger_settings() -> Response:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Request JSON payload is required"}), 400

    enabled = _coerce_bool(
        payload.get("master_schedule_enabled"), default=False
    )
    profile_activation_schedule_entries = (
        _normalize_profile_activation_schedule_entries(payload.get("master_schedule"))
    )

    # Persist to settings table
    enabled_setting = Setting.query.filter_by(
        key="ip_trigger_master_schedule_enabled"
    ).first()
    if enabled_setting is None:
        enabled_setting = Setting(
            key="ip_trigger_master_schedule_enabled", value=str(enabled)
        )
        db.session.add(enabled_setting)
    else:
        enabled_setting.value = str(enabled)

    schedule_setting = Setting.query.filter_by(
        key="ip_trigger_master_schedule"
    ).first()
    if schedule_setting is None:
        schedule_setting = Setting(
            key="ip_trigger_master_schedule",
            value=json.dumps(profile_activation_schedule_entries),
        )
        db.session.add(schedule_setting)
    else:
        schedule_setting.value = json.dumps(profile_activation_schedule_entries)

    db.session.commit()
    homeauto.SETTINGS["ip_trigger_master_schedule_enabled"] = enabled
    homeauto.SETTINGS["ip_trigger_master_schedule"] = profile_activation_schedule_entries
    request_ip_trigger_reload()

    return jsonify(
        {
            "master_schedule_enabled": enabled,
            "master_schedule": profile_activation_schedule_entries,
        }
    )


@bp.route("/api/ip-triggers/<int:trigger_id>/presence", methods=["GET"])
@login_required
@admin_required
def ip_trigger_presence(trigger_id: int) -> Response:
    trigger = IpTrigger.query.get(trigger_id)
    if trigger is None:
        raise NotFound("Trigger not found")

    return jsonify(
        {
            "trigger": _serialize_trigger(trigger),
            "presence": get_ip_trigger_presence_history(trigger_id),
        }
    )


@bp.route("/api/ip-triggers", methods=["POST"])
@login_required
@admin_required
def create_ip_trigger() -> Response:
    payload = request.get_json(silent=True)
    try:
        parsed = _parse_payload(payload)
    except BadRequest as exc:
        return jsonify({"error": exc.description}), 400

    trigger = IpTrigger(
        name=parsed["name"],
        label=parsed["label"],
        ip_address=parsed["ip_address"],
        device=parsed["device"],
        online_action=parsed["online_action"],
        offline_action=parsed["offline_action"],
        enabled=parsed["enabled"],
        rearm_seconds=parsed["rearm_seconds"],
        poll_interval_seconds=parsed["poll_interval_seconds"],
        offline_grace_checks=parsed["offline_grace_checks"],
        online_grace_checks=parsed["online_grace_checks"],
        respect_schedule=parsed["respect_schedule"],
        schedule=parsed["schedule"],
    )
    db.session.add(trigger)
    db.session.flush()

    for mapping in parsed["profile_actions"]:
        db.session.add(
            IpTriggerProfileAction(
                trigger_id=trigger.id,
                profile_id=mapping["profile_id"],
                device_id=mapping["device_id"],
                online_action=mapping["online_action"],
                offline_action=mapping["offline_action"],
            )
        )

    db.session.commit()
    db.session.refresh(trigger)

    _sync_triggers_cache()
    homeauto.notify_ip_triggers_updated()

    return jsonify(_serialize_trigger(trigger)), 201


@bp.route("/api/ip-triggers/<int:trigger_id>", methods=["PUT"])
@login_required
@admin_required
def update_ip_trigger(trigger_id: int) -> Response:
    payload = request.get_json(silent=True)
    trigger = IpTrigger.query.get(trigger_id)
    if trigger is None:
        raise NotFound("Trigger not found")

    try:
        parsed = _parse_payload(payload)
    except BadRequest as exc:
        return jsonify({"error": exc.description}), 400

    trigger.name = parsed["name"]
    trigger.label = parsed["label"]
    trigger.ip_address = parsed["ip_address"]
    trigger.device = parsed["device"]
    trigger.online_action = parsed["online_action"]
    trigger.offline_action = parsed["offline_action"]
    trigger.enabled = parsed["enabled"]
    trigger.rearm_seconds = parsed["rearm_seconds"]
    trigger.poll_interval_seconds = parsed["poll_interval_seconds"]
    trigger.offline_grace_checks = parsed["offline_grace_checks"]
    trigger.online_grace_checks = parsed["online_grace_checks"]
    trigger.respect_schedule = parsed["respect_schedule"]
    trigger.schedule = parsed["schedule"]

    trigger.profile_actions.clear()
    db.session.flush()
    for mapping in parsed["profile_actions"]:
        trigger.profile_actions.append(
            IpTriggerProfileAction(
                profile_id=mapping["profile_id"],
                device_id=mapping["device_id"],
                online_action=mapping["online_action"],
                offline_action=mapping["offline_action"],
            )
        )

    db.session.commit()
    db.session.refresh(trigger)

    _sync_triggers_cache()
    homeauto.notify_ip_triggers_updated()

    return jsonify(_serialize_trigger(trigger))


@bp.route("/api/ip-triggers/<int:trigger_id>/enabled", methods=["POST"])
@login_required
@admin_required
def toggle_ip_trigger(trigger_id: int) -> Response:
    payload = request.get_json(silent=True) or {}
    trigger = IpTrigger.query.get(trigger_id)
    if trigger is None:
        raise NotFound("Trigger not found")

    enabled = _coerce_bool(payload.get("enabled"), default=trigger.enabled)
    trigger.enabled = enabled
    db.session.commit()
    db.session.refresh(trigger)

    _sync_triggers_cache()
    homeauto.notify_ip_triggers_updated()

    return jsonify(_serialize_trigger(trigger))


@bp.route("/api/ip-triggers/bulk-enabled", methods=["POST"])
@login_required
@admin_required
def bulk_toggle_ip_triggers() -> Response:
    payload = request.get_json(silent=True) or {}
    enabled = _coerce_bool(payload.get("enabled"), default=False)
    updated = 0

    for trigger in IpTrigger.query.all():
        if trigger.enabled == enabled:
            continue
        trigger.enabled = enabled
        updated += 1

    if updated:
        db.session.commit()
        _sync_triggers_cache()
        homeauto.notify_ip_triggers_updated()

    return jsonify({"updated": updated, "enabled": enabled})


@bp.route("/api/ip-triggers/<int:trigger_id>", methods=["DELETE"])
@login_required
@admin_required
def delete_ip_trigger(trigger_id: int) -> Response:
    trigger = IpTrigger.query.get(trigger_id)
    if trigger is None:
        raise NotFound("Trigger not found")

    db.session.delete(trigger)
    db.session.commit()

    _sync_triggers_cache()
    homeauto.notify_ip_triggers_updated()

    return jsonify({"status": "deleted", "id": trigger_id})


@bp.route("/api/ip-triggers/test", methods=["POST"])
@login_required
@admin_required
def test_ip_trigger() -> Response:
    payload = request.get_json(silent=True) or {}
    try:
        ip_text = _clean_string(payload.get("ip_address"), max_length=45)
    except BadRequest as exc:
        return jsonify({"error": exc.description}), 400
    if not ip_text:
        return jsonify({"error": "IP address is required"}), 400

    try:
        ip_obj = ipaddress.ip_address(ip_text)
    except ValueError:
        return jsonify({"error": "Invalid IP address"}), 400

    timeout_raw = payload.get("timeout")
    timeout = PING_TIMEOUT_DEFAULT
    if timeout_raw not in (None, ""):
        try:
            timeout = float(timeout_raw)
        except (TypeError, ValueError):
            return jsonify({"error": "Timeout must be numeric"}), 400
        timeout = max(0.5, min(timeout, PING_TIMEOUT_MAX))

    try:
        online = _ping_address(ip_obj.exploded, timeout)
    except BadRequest as exc:
        return jsonify({"error": exc.description}), 400

    return jsonify({
        "ip_address": ip_obj.compressed,
        "online": bool(online),
        "timeout": timeout,
    })


__all__ = [
    "ip_triggers_page",
    "list_ip_triggers",
    "list_profiles",
    "create_profile",
    "update_profile",
    "delete_profile",
    "toggle_profile_enabled",
    "get_profile_selection",
    "set_profile_selection",
    "ip_trigger_presence",
    "create_ip_trigger",
    "update_ip_trigger",
    "toggle_ip_trigger",
    "bulk_toggle_ip_triggers",
    "delete_ip_trigger",
    "test_ip_trigger",
]
