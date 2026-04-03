import pytest
import homeauto


def test_rfid_device_schema():
    cfg = {
        'interfaces': {'esp1': {'type': 'ESP32'}},
        'devices': [
            {'interface': 'esp1', 'pin': 1, 'pins': [1, 2, 3], 'type': 'rfid', 'name': 'rf'}
        ]
    }
    homeauto._val.validate(cfg)


def test_rfid_requires_esp32_interface():
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'pins': [1, 2, 3], 'type': 'rfid', 'name': 'rf'}
        ]
    }
    with pytest.raises(homeauto.ValidationError):
        homeauto._val.validate(cfg)
