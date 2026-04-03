import pytest
import json

from homeauto.core.message_envelope import (
    EnvelopeValidationError,
    build_envelope,
    parse_envelope_payload,
)


def test_build_and_parse_v1_envelope_round_trip():
    payload = build_envelope(
        message_type='telemetry',
        device_id='esp-1',
        data={'temperature_c': 21.2},
        msg_id='abc123',
        ts='2026-01-01T00:00:00Z',
    )

    parsed = parse_envelope_payload(json.dumps(payload), expected_type='telemetry')

    assert parsed.v == 1
    assert parsed.device_id == 'esp-1'
    assert parsed.msg_id == 'abc123'
    assert parsed.data['temperature_c'] == 21.2


def test_parse_envelope_rejects_unknown_versions_by_default():
    with pytest.raises(EnvelopeValidationError):
        parse_envelope_payload(
            '{"v":2,"ts":"2026-01-01T00:00:00Z","device_id":"esp-1","msg_id":"x","type":"state","data":{"state":"online"}}'
        )


def test_parse_envelope_accepts_future_version_when_parser_registered():
    def parse_v2(_payload):
        return parse_envelope_payload(
            '{"v":1,"ts":"2026-01-01T00:00:00Z","device_id":"esp-2","msg_id":"m2","type":"state","data":{"state":"online"}}'
        )

    parsed = parse_envelope_payload(
        '{"v":2,"ts":"2026-01-01T00:00:00Z","device_id":"esp-2","msg_id":"m2","type":"state","data":{"state":"online"}}',
        parsers={2: parse_v2},
    )

    assert parsed.device_id == 'esp-2'
