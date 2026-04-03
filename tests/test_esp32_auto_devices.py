import homeauto
import homeauto.core as core
from homeauto.esp32.pins import ESP32_PIN_MAP, USABLE_PINS
from unittest.mock import patch


def _client():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    core.INTERFACES.clear()
    core.DEVICES.clear()
    core.CATEGORIES[:] = [homeauto.DEFAULT_CATEGORY]
    return homeauto.app.test_client()


def test_adding_esp32_interface_creates_devices_for_all_pins():
    client = _client()
    with patch('homeauto.core._esp32_rpc'):
        res = client.put('/interface/esp0', json={'type': 'ESP32'})
    assert res.status_code == 200
    usable = {p: m for p, m in ESP32_PIN_MAP.items() if p in USABLE_PINS}
    assert len(core.DEVICES) == len(usable)
    pins = {d['pin'] for d in core.DEVICES}
    assert pins == set(usable.keys())
    for dev in core.DEVICES:
        caps = ESP32_PIN_MAP[dev['pin']]
        expected = 'relay' if 'INPUT_ONLY' not in caps else 'sensor'
        assert dev['type'] == expected


def test_auto_devices_skip_forbidden_pins():
    client = _client()
    mock_map = {2: ['PWM'], 6: ['PWM']}
    with (
        patch('homeauto.core._esp32_rpc'),
        patch('homeauto.core.ESP32_PIN_MAP', mock_map),
        patch('homeauto.core.USABLE_PINS', [2]),
    ):
        res = client.put('/interface/espX', json={'type': 'ESP32'})
    assert res.status_code == 200
    assert {d['pin'] for d in core.DEVICES} == {2}
