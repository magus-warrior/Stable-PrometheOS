from datetime import datetime, timezone

import pytest

from homeauto.core.mqtt_topics import (
    ALLOWED_DEVICE_STATES,
    build_device_state_payload,
    consume_retained_presence_message,
)


def test_build_device_state_payload_online_shape():
    ts = datetime(2026, 1, 1, 2, 3, 4, tzinfo=timezone.utc)
    payload = build_device_state_payload(
        device_id='esp-1',
        state='online',
        firmware_version='1.2.3',
        ts=ts,
    )

    assert payload['v'] == 1
    assert payload['ts'] == '2026-01-01T02:03:04Z'
    assert payload['device_id'] == 'esp-1'
    assert isinstance(payload['msg_id'], str) and payload['msg_id']
    assert payload['type'] == 'state'
    assert payload['data'] == {
        'state': 'online',
        'firmware_version': '1.2.3',
    }


def test_build_device_state_payload_rejects_unknown_states():
    with pytest.raises(ValueError):
        build_device_state_payload(device_id='esp-1', state='unknown')


@pytest.mark.parametrize('state', ALLOWED_DEVICE_STATES)
def test_consume_retained_presence_message_updates_cache(state):
    cache = {}
    entry = consume_retained_presence_message(
        cache,
        topic='devices/esp-1/state',
        payload=(
            '{"v":1,"device_id":"esp-1","msg_id":"msg-1","type":"state",'
            f'"ts":"2026-01-01T02:03:04Z","data":{{"state":"{state}"}}}}'
        ),
        retained=True,
    )

    assert entry is not None
    assert cache['esp-1']['state'] == state
    assert cache['esp-1']['online'] is (state == 'online')
    assert cache['esp-1']['retained'] is True
    assert cache['esp-1']['msg_id'] == 'msg-1'


def test_consume_retained_presence_message_ignores_non_retained_payloads():
    cache = {}

    result = consume_retained_presence_message(
        cache,
        topic='devices/esp-1/state',
        payload='{"device_id":"esp-1","state":"online"}',
        retained=False,
    )

    assert result is None
    assert cache == {}
