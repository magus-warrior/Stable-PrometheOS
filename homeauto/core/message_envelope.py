from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Mapping

SCHEMA_V1 = 1
SUPPORTED_SCHEMA_VERSIONS = (SCHEMA_V1,)
ENVELOPE_TYPES = ('telemetry', 'state', 'cmd_ack')


class EnvelopeValidationError(ValueError):
    """Raised when an MQTT message envelope is malformed or unsupported."""


@dataclass(frozen=True)
class EnvelopeMessage:
    v: int
    ts: str
    device_id: str
    msg_id: str
    type: str
    data: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            'v': self.v,
            'ts': self.ts,
            'device_id': self.device_id,
            'msg_id': self.msg_id,
            'type': self.type,
            'data': dict(self.data),
        }


def build_envelope(
    *,
    message_type: str,
    device_id: str,
    data: Mapping[str, Any],
    msg_id: str | None = None,
    ts: str | None = None,
    version: int = SCHEMA_V1,
) -> Dict[str, Any]:
    if message_type not in ENVELOPE_TYPES:
        raise EnvelopeValidationError(f'unsupported envelope type: {message_type!r}')
    if not isinstance(device_id, str) or not device_id.strip():
        raise EnvelopeValidationError('device_id must be a non-empty string')
    if not isinstance(data, Mapping):
        raise EnvelopeValidationError('data must be an object')
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        raise EnvelopeValidationError(f'unsupported schema version: {version!r}')
    msg_id_value = msg_id or uuid.uuid4().hex
    ts_value = ts or datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    message = EnvelopeMessage(
        v=version,
        ts=ts_value,
        device_id=device_id.strip(),
        msg_id=msg_id_value,
        type=message_type,
        data=dict(data),
    )
    return message.to_dict()


def parse_envelope_payload(
    payload: str | bytes,
    *,
    expected_type: str | None = None,
    parsers: Mapping[int, Callable[[Mapping[str, Any]], EnvelopeMessage]] | None = None,
) -> EnvelopeMessage:
    if isinstance(payload, bytes):
        payload = payload.decode('utf-8', errors='replace')
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise EnvelopeValidationError('payload must be valid JSON') from exc
    if not isinstance(parsed, Mapping):
        raise EnvelopeValidationError('payload must be a JSON object')

    version = parsed.get('v')
    if not isinstance(version, int):
        raise EnvelopeValidationError('payload missing integer v')

    parser_registry = dict(parsers or {SCHEMA_V1: _parse_v1_envelope})
    parser = parser_registry.get(version)
    if parser is None:
        raise EnvelopeValidationError(
            f'unsupported envelope schema version {version}; register a parser for v{version} during migration'
        )

    envelope = parser(parsed)
    if expected_type is not None and envelope.type != expected_type:
        raise EnvelopeValidationError(f'expected type={expected_type!r}, got {envelope.type!r}')
    return envelope


def _parse_v1_envelope(payload: Mapping[str, Any]) -> EnvelopeMessage:
    ts = payload.get('ts')
    device_id = payload.get('device_id')
    msg_id = payload.get('msg_id')
    message_type = payload.get('type')
    data = payload.get('data')

    if not isinstance(ts, str) or not ts:
        raise EnvelopeValidationError('payload missing ts')
    if not isinstance(device_id, str) or not device_id.strip():
        raise EnvelopeValidationError('payload missing device_id')
    if not isinstance(msg_id, str) or not msg_id:
        raise EnvelopeValidationError('payload missing msg_id')
    if message_type not in ENVELOPE_TYPES:
        raise EnvelopeValidationError(f'payload has unsupported type: {message_type!r}')
    if not isinstance(data, Mapping):
        raise EnvelopeValidationError('payload missing object data')

    return EnvelopeMessage(
        v=SCHEMA_V1,
        ts=ts,
        device_id=device_id.strip(),
        msg_id=msg_id,
        type=message_type,
        data=dict(data),
    )

