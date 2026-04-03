"""Shared MQTT topic contract and state-presence semantics for ESP32/HomeAuto."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Mapping, MutableMapping, Optional

from homeauto.core.message_envelope import build_envelope, parse_envelope_payload

DEFAULT_TOPIC_BASE_TEMPLATE = 'devices/{device_id}'

TOPIC_SUFFIXES: Dict[str, str] = {
    'telemetry': 'telemetry',
    'state': 'state',
    'cmd': 'cmd',
    'cmd_ack': 'cmd_ack',
    'config': 'config',
}

ALLOWED_PUBLISH_TOPICS = ('telemetry', 'state', 'cmd_ack')
ALLOWED_SUBSCRIBE_TOPICS = ('cmd', 'config')
ALLOWED_DEVICE_STATES = ('online', 'offline')


def build_topic_base(device_id: str, base_template: str | None = None) -> str:
    """Resolve the MQTT topic base for a device.

    ``base_template`` can include ``{device_id}`` and defaults to
    ``devices/{device_id}``.
    """

    template = (base_template or DEFAULT_TOPIC_BASE_TEMPLATE).strip().strip('/')
    if not template:
        template = DEFAULT_TOPIC_BASE_TEMPLATE
    return template.format(device_id=device_id)


def build_device_topics(device_id: str, topic_base: str | None = None) -> Dict[str, str]:
    """Build canonical MQTT topics for one device from a resolved topic base."""

    base = build_topic_base(device_id, topic_base)
    return {key: f'{base}/{suffix}' for key, suffix in TOPIC_SUFFIXES.items()}


def build_device_acl(device_id: str, topic_base: str | None = None) -> Dict[str, object]:
    """Build per-device ACL entries tied to a single device topic namespace."""

    topics = build_device_topics(device_id, topic_base)
    return {
        'principal': device_id,
        'publish': [topics[key] for key in ALLOWED_PUBLISH_TOPICS],
        'subscribe': [topics[key] for key in ALLOWED_SUBSCRIBE_TOPICS],
    }


def is_topic_allowed(
    acl: Mapping[str, object],
    *,
    action: str,
    topic: str,
) -> bool:
    """Check whether a topic is allowed for ``publish`` or ``subscribe``."""

    allowed: Iterable[str] = acl.get(action) if isinstance(acl.get(action), list) else ()
    return topic in allowed


def build_device_state_payload(
    *,
    device_id: str,
    state: str,
    firmware_version: Optional[str] = None,
    ts: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Build canonical retained payload for ``{topic_base}/state``."""

    if state not in ALLOWED_DEVICE_STATES:
        raise ValueError(f'invalid state: {state!r}')
    point_in_time = ts or datetime.now(timezone.utc)
    data: Dict[str, Any] = {'state': state}
    if firmware_version:
        data['firmware_version'] = firmware_version
    return build_envelope(
        message_type='state',
        device_id=device_id,
        data=data,
        ts=point_in_time.isoformat().replace('+00:00', 'Z'),
    )


def consume_retained_presence_message(
    cache: MutableMapping[str, Dict[str, Any]],
    *,
    topic: str,
    payload: str | bytes,
    retained: bool,
) -> Optional[Dict[str, Any]]:
    """Update in-memory presence cache from a retained ``devices/+/state`` message.

    Presence consumers must treat retained state as source-of-truth; non-retained
    messages are ignored for presence.
    """

    if not retained:
        return None
    if isinstance(payload, bytes):
        payload = payload.decode('utf-8', errors='replace')
    envelope = parse_envelope_payload(payload, expected_type='state')
    state = envelope.data.get('state')
    device_id = envelope.device_id
    if state not in ALLOWED_DEVICE_STATES:
        raise ValueError(f'invalid state value: {state!r}')
    entry = {
        'topic': topic,
        'device_id': device_id,
        'state': state,
        'online': state == 'online',
        'ts': envelope.ts,
        'msg_id': envelope.msg_id,
        'firmware_version': envelope.data.get('firmware_version'),
        'retained': True,
    }
    cache[device_id] = entry
    return entry
