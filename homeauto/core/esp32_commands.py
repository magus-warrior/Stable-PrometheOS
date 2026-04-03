from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Mapping, MutableMapping, Optional

from homeauto.core.mqtt_topics import build_device_topics
from homeauto.core.message_envelope import EnvelopeValidationError, parse_envelope_payload

COMMAND_SCHEMA_VERSION = 1
log = logging.getLogger(__name__)


class CommandValidationError(ValueError):
    """Raised when a command payload cannot be built from user input."""


class CommandTimeoutError(TimeoutError):
    """Raised when an ESP32 command does not receive an ack in time."""


@dataclass
class PendingCommand:
    correlation_id: str
    device_id: str
    payload: Dict[str, Any]
    status: str = 'pending'
    attempts: int = 0
    response: Optional[Dict[str, Any]] = None
    created_monotonic: float = field(default_factory=time.monotonic)
    updated_monotonic: float = field(default_factory=time.monotonic)
    condition: threading.Condition = field(default_factory=threading.Condition)


class ESP32CommandDispatcher:
    """Publish deterministic ESP32 commands and await correlation-based acks."""

    def __init__(self, publisher: Callable[..., None], *, default_timeout_s: float = 2.0, default_retries: int = 1) -> None:
        self._publisher = publisher
        self._default_timeout_s = float(default_timeout_s)
        self._default_retries = int(default_retries)
        self._pending: MutableMapping[str, PendingCommand] = {}
        self._lock = threading.Lock()

    def send_command(
        self,
        device_id: str,
        *,
        cmd: str,
        params: Optional[Mapping[str, Any]] = None,
        timeout_s: Optional[float] = None,
        retries: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not isinstance(cmd, str) or not cmd.strip():
            raise CommandValidationError('cmd must be a non-empty string')
        if params is None:
            params = {}
        if not isinstance(params, Mapping):
            raise CommandValidationError('params must be an object')

        timeout_value = self._default_timeout_s if timeout_s is None else float(timeout_s)
        retries_value = self._default_retries if retries is None else int(retries)
        if timeout_value <= 0:
            raise CommandValidationError('timeout_s must be > 0')
        if retries_value < 0:
            raise CommandValidationError('retries must be >= 0')

        correlation_id = uuid.uuid4().hex
        payload: Dict[str, Any] = {
            'schema_version': COMMAND_SCHEMA_VERSION,
            'correlation_id': correlation_id,
            'cmd': cmd.strip(),
            'params': dict(params),
            'ts': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
        }

        pending = PendingCommand(correlation_id=correlation_id, device_id=device_id, payload=payload)
        with self._lock:
            self._pending[correlation_id] = pending

        topic = build_device_topics(device_id)['cmd']
        ack_topic = build_device_topics(device_id)['cmd_ack']

        max_attempts = retries_value + 1
        for _ in range(max_attempts):
            pending.attempts += 1
            self._publisher(topic=topic, payload=json.dumps(payload), qos=1)
            with pending.condition:
                pending.condition.wait(timeout=timeout_value)
                if pending.status == 'acknowledged' and pending.response is not None:
                    response = dict(pending.response)
                    response['attempts'] = pending.attempts
                    response['ack_topic'] = ack_topic
                    return response

        pending.status = 'timeout'
        pending.updated_monotonic = time.monotonic()
        raise CommandTimeoutError(f'command {correlation_id} timed out after {pending.attempts} attempts')

    def handle_ack(self, *, device_id: str, payload: str | bytes) -> bool:
        try:
            envelope = parse_envelope_payload(payload, expected_type='cmd_ack')
        except EnvelopeValidationError as exc:
            log.warning('esp32_cmd_ack_rejected reason=%s device_id=%s', exc, device_id)
            return False

        if envelope.device_id != device_id:
            log.warning('esp32_cmd_ack_rejected reason=device_mismatch expected=%s got=%s', device_id, envelope.device_id)
            return False

        correlation_id = envelope.data.get('correlation_id')
        if not isinstance(correlation_id, str) or not correlation_id:
            log.warning('esp32_cmd_ack_rejected reason=missing_correlation_id device_id=%s msg_id=%s', device_id, envelope.msg_id)
            return False

        with self._lock:
            pending = self._pending.get(correlation_id)
        if pending is None or pending.device_id != device_id:
            return False

        with pending.condition:
            pending.status = 'acknowledged'
            pending.updated_monotonic = time.monotonic()
            pending.response = {
                'status': 'acknowledged',
                'device_id': device_id,
                'correlation_id': correlation_id,
                'result': envelope.to_dict(),
            }
            pending.condition.notify_all()
        return True

    def get_status(self, correlation_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            pending = self._pending.get(correlation_id)
        if pending is None:
            return None
        age_seconds = max(0.0, time.monotonic() - pending.created_monotonic)
        response = pending.response if pending.response is not None else None
        return {
            'correlation_id': pending.correlation_id,
            'device_id': pending.device_id,
            'status': pending.status,
            'attempts': pending.attempts,
            'age_s': round(age_seconds, 3),
            'response': response,
        }
