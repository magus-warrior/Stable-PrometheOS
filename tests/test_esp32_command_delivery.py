import json

import pytest

from homeauto.core.esp32_commands import (
    CommandTimeoutError,
    CommandValidationError,
    ESP32CommandDispatcher,
)


def test_esp32_command_success_round_trip():
    published = []
    dispatcher = None

    def fake_publish(*, topic, payload, qos):
        published.append((topic, payload, qos))
        decoded = json.loads(payload)
        ack = {
            'v': 1,
            'ts': '2026-01-01T02:03:04Z',
            'device_id': 'esp-a',
            'msg_id': 'ack-1',
            'type': 'cmd_ack',
            'data': {
                'schema_version': 1,
                'correlation_id': decoded['correlation_id'],
                'ok': True,
                'result': {'applied': True},
            },
        }
        dispatcher.handle_ack(device_id='esp-a', payload=json.dumps(ack))

    dispatcher = ESP32CommandDispatcher(fake_publish, default_timeout_s=0.05, default_retries=0)

    result = dispatcher.send_command('esp-a', cmd='write', params={'pin': 5, 'value': 1})

    assert result['status'] == 'acknowledged'
    assert result['attempts'] == 1
    assert result['result']['data']['ok'] is True
    assert published[0][0] == 'devices/esp-a/cmd'
    assert published[0][2] == 1


def test_esp32_command_timeout_retries():
    published = []

    def fake_publish(*, topic, payload, qos):
        published.append((topic, payload, qos))

    dispatcher = ESP32CommandDispatcher(fake_publish, default_timeout_s=0.01, default_retries=2)

    with pytest.raises(CommandTimeoutError):
        dispatcher.send_command('esp-timeout', cmd='read', params={'pin': 1})

    assert len(published) == 3
    assert all(item[2] == 1 for item in published)


def test_esp32_command_rejects_malformed_payload():
    dispatcher = ESP32CommandDispatcher(lambda **kwargs: None, default_timeout_s=0.05, default_retries=0)

    with pytest.raises(CommandValidationError):
        dispatcher.send_command('esp-bad', cmd=' ', params={'pin': 1})

    with pytest.raises(CommandValidationError):
        dispatcher.send_command('esp-bad', cmd='write', params='not-an-object')


def test_esp32_command_ack_validation_rejects_invalid_and_logs(caplog):
    dispatcher = ESP32CommandDispatcher(lambda **kwargs: None, default_timeout_s=0.05, default_retries=0)

    accepted = dispatcher.handle_ack(device_id='esp-a', payload='{"v":1}')

    assert accepted is False
    assert 'esp32_cmd_ack_rejected' in caplog.text
