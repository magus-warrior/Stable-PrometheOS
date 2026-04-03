from copy import deepcopy
import subprocess

import homeauto


def test_autosetup_preserves_i2c_display(monkeypatch):
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False

    sample_modes = {
        8: {'mode': 'IN', 'name': 'SDA0', 'aliases': ['GPIO2']},
        9: {'mode': 'IN', 'name': 'SCL0'},
        4: {'mode': 'OUT'},
        5: {'mode': 'OUT'},
    }

    monkeypatch.setattr(homeauto, 'ensure_gpio', lambda password=None: (True, False))
    monkeypatch.setattr(subprocess, 'check_output', lambda *args, **kwargs: 'unused')
    monkeypatch.setattr(homeauto, 'parse_gpio_readall', lambda output: sample_modes)
    monkeypatch.setattr(homeauto, 'save_cfg', lambda: True)

    prev_mock = homeauto.MOCK_GPIO
    prev_devices = deepcopy(homeauto.DEVICES)
    prev_interfaces = deepcopy(homeauto.INTERFACES)
    prev_settings = deepcopy(homeauto.SETTINGS)
    prev_config_dirty = homeauto.state.config_dirty
    try:
        homeauto.MOCK_GPIO = True
        homeauto.INTERFACES.clear()
        homeauto.DEVICES.clear()
        homeauto.SETTINGS.clear()
        homeauto.SETTINGS.update({k: v['default'] for k, v in homeauto.SETTING_INFO.items()})

        homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}
        display = {
            'interface': 'gpio0',
            'pin': 8,
            'type': 'i2c',
            'name': 'OLED display',
            'group': 'Displays',
            'pins': [{'pin': 9, 'label': 'scl'}],
            'bus': 1,
            'address': '0x3c',
            'value': 0,
            'schedule': [],
            'short_triggers': [],
            'categories': [],
            'enabled': True,
        }
        homeauto.DEVICES.extend([
            display,
            {
                'interface': 'gpio0',
                'pin': 4,
                'type': 'relay',
                'name': 'Legacy relay',
                'group': 'Ungrouped',
                'value': 1,
                'schedule': [],
                'short_triggers': [],
                'categories': [],
                'enabled': True,
            },
        ])

        with homeauto.app.test_client() as client:
            resp = client.post('/autosetup', json={})

        assert resp.status_code == 200
        data = resp.get_json()
        assert data['pins'] == 2

        relays = sorted(
            d['pin']
            for d in homeauto.DEVICES
            if d['interface'] == 'gpio0' and d['type'] == 'relay'
        )
        assert relays == [4, 5]

        displays = [
            d for d in homeauto.DEVICES
            if d['interface'] == 'gpio0' and d['type'] == 'i2c'
        ]
        assert len(displays) == 1
        preserved = displays[0]
        assert preserved is display
        assert preserved['pin'] == 8
        assert preserved.get('pins') == [{'pin': 9, 'label': 'scl'}]

        iface = homeauto.INTERFACES['gpio0']
        assert iface.get('bus') == 1
        assert iface.get('address') == '0x3c'
        with homeauto.app.test_client() as client:
            pin_resp = client.get('/api/gpio/pins')
        assert pin_resp.status_code == 200
        payload = pin_resp.get_json()
        assert payload['8']['name'] == 'SDA0'
        assert payload['8']['aliases'] == ['GPIO2']
    finally:
        homeauto.MOCK_GPIO = prev_mock
        homeauto.INTERFACES.clear()
        homeauto.INTERFACES.update(prev_interfaces)
        homeauto.DEVICES.clear()
        homeauto.DEVICES.extend(prev_devices)
        homeauto.SETTINGS.clear()
        homeauto.SETTINGS.update(prev_settings)
        homeauto.state.config_dirty = prev_config_dirty
