from homeauto import (
    parse_gpio_readall,
    detect_pin_capabilities,
    app,
    SETTINGS,
    DEVICES,
)
import homeauto
import subprocess


def test_parse_gpio_readall_leading_spaces():
    sample = (
        "  |   2 |   8 | P3 | ALT0 | 0 | 3 || 5 | 0 | ALT0 | P5 | 9 | 3 |\n"
        "  |   4 |  10 | P7 | ALT0 | 0 | 7 || 8 | 0 | ALT0 | P8 | 11 | 4 |\n"
    )
    result = parse_gpio_readall(sample)
    assert result == {
        8: {'mode': 'ALT0', 'name': 'P3'},
        9: {'mode': 'ALT0', 'name': 'P5'},
        10: {'mode': 'ALT0', 'name': 'P7'},
        11: {'mode': 'ALT0', 'name': 'P8'},
    }


def test_parse_gpio_readall_trailing_spaces():
    sample = (
        "|   1 |   0 | VCC | OFF | 0 | 0 || 3 | 1 | OFF | P6 | 2 | 1 |   \n"
        "|   2 |   8 | P3 | IN   | 0 | 3 || 5 | 0 | ALT0 | P5 | 9 | 3 |   \n"
    )
    result = parse_gpio_readall(sample)
    assert result[0]['mode'] == 'OFF'
    assert result[0]['name'] == 'VCC'
    assert result[2]['mode'] == 'OFF'
    assert result[8]['mode'] == 'IN'
    assert result[9]['mode'] == 'ALT0'


def test_auto_setup_route_filters_modes(monkeypatch):
    sample = (
        "|   1 |   0 | VCC   | OFF  | 0 | 0 || 3 | 1 | IN   | P6    | 2 | 1 |\n"
        "|   2 |   8 | SDA.1 | IN   | 0 | 3 || 5 | 0 | ALT0 | SCL.1 | 9 | 3 |\n"
        "|   4 |  10 | MOSI0 | OUT  | 0 | 7 || 8 | 0 | OUT  | MISO0 | 11 | 4 |\n"
    )
    monkeypatch.setattr(homeauto, 'ensure_gpio', lambda password=None: (True, False))
    monkeypatch.setattr(subprocess, 'check_output', lambda cmd, text=True: sample)
    monkeypatch.setattr(homeauto, 'save_cfg', lambda: True)
    prev_mock = homeauto.MOCK_GPIO
    prev_force = SETTINGS.get('force_pins')
    try:
        homeauto.MOCK_GPIO = True
        homeauto.INTERFACES.clear()
        DEVICES.clear()
        homeauto.INTERFACES.update({
            'gpio1': {'type': 'GPIO', 'note': 'keep me'},
            'esp0': {'type': 'ESP32', 'ip': '1.2.3.4'},
        })
        DEVICES.append({
            'interface': 'esp0',
            'pin': 99,
            'name': 'Existing',
            'type': 'relay',
            'group': 'Extras',
            'value': 1,
            'schedule': [],
            'short_triggers': [],
            'categories': [],
            'enabled': True,
        })
        SETTINGS['force_pins'] = False
        with app.test_client() as client:
            resp = client.post('/autosetup', json={})
        assert resp.status_code == 200
        assert resp.get_json()['pins'] == 4
        assert sorted(d['pin'] for d in DEVICES if d['interface'] == 'gpio1') == [2, 8, 10, 11]
        assert any(d['interface'] == 'esp0' for d in DEVICES)
        assert sum(1 for i in homeauto.INTERFACES.values() if i.get('type') == 'GPIO') == 1
        assert homeauto.INTERFACES['gpio1'].get('note') == 'keep me'
        assert SETTINGS['gpio_pin_modes'][9]['mode'] == 'ALT0'
        assert SETTINGS['gpio_pin_modes'][8]['name'] == 'SDA.1'
        assert 'I2C_SDA' in SETTINGS['gpio_pin_auto_caps'][8]
        assert 'SPI_MISO' in SETTINGS['gpio_pin_auto_caps'][11]
        SETTINGS['force_pins'] = True
        with app.test_client() as client:
            resp = client.post('/autosetup', json={})
        assert resp.get_json()['pins'] == 6
    finally:
        SETTINGS['force_pins'] = prev_force
        homeauto.MOCK_GPIO = prev_mock


def test_detect_pin_capabilities_captures_uart_tags():
    sample = "|  14 |  15 | TXD0 | ALT5 | 0 | 8 || 10 | 1 | ALT5 | RXD0 | 16 | 14 |\n"
    meta = parse_gpio_readall(sample)
    caps = detect_pin_capabilities(meta)
    assert 'UART_TX' in caps[15]
    assert 'UART_RX' in caps[16]

