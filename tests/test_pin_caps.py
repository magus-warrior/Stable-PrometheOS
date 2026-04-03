import homeauto
import homeauto.core


def setup_module():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False


def test_gpio_pin_map_and_validation():
    client = homeauto.app.test_client()
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
    homeauto.INTERFACES.clear()
    homeauto.DEVICES.clear()
    homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}
    homeauto.MOCK_GPIO = True
    res = client.get('/api/gpio/pins')
    data = res.get_json()
    assert '8' in data and 'I2C_SDA' in data['8']['caps']
    homeauto.SETTINGS['gpio_pin_modes'] = {
        2: {'mode': 'OUT', 'name': 'SDA0', 'aliases': ['GPIO2'], 'description': 'Primary I2C data'},
        3: {'mode': 'ALT0', 'name': 'SCL0'},
        4: {'mode': 'PWM'},
    }
    homeauto.SETTINGS['gpio_pin_auto_caps'] = {}
    res = client.get('/api/gpio/pins')
    data = res.get_json()
    assert data['2']['usable']
    assert data['3']['usable']
    assert not data['4']['usable']
    assert data['2']['name'] == 'SDA0'
    assert data['2']['aliases'] == ['GPIO2']
    assert data['2']['description'] == 'Primary I2C data'
    assert homeauto.save_cfg()
    homeauto.INTERFACES.clear()
    homeauto.DEVICES.clear()
    homeauto.CATEGORIES.clear()
    homeauto.SETTINGS.clear()
    homeauto.SETTINGS.update({k: v['default'] for k, v in homeauto.SETTING_INFO.items()})
    homeauto.MOCK_GPIO = True
    homeauto.load_cfg(homeauto.app)
    res = client.get('/api/gpio/pins')
    data = res.get_json()
    assert data['2']['usable']
    assert data['3']['usable']
    homeauto.SETTINGS['force_pins'] = True
    res = client.get('/api/gpio/pins')
    refreshed = res.get_json()
    assert refreshed['3']['usable']
    assert refreshed['4']['usable']
    homeauto.SETTINGS['force_pins'] = False
    homeauto.SETTINGS['gpio_pin_modes'] = {}
    homeauto.SETTINGS['gpio_pin_auto_caps'] = {}
    # Remove OUT capability and ensure relay rejected
    original = homeauto.core.GPIO_PIN_CAPS[2].copy()
    homeauto.core.GPIO_PIN_CAPS[2] = {'IN'}
    try:
        res = client.post('/device', json={'interface': 'gpio0', 'pin': 2, 'type': 'relay', 'name': 'r'})
        assert res.status_code == 400
    finally:
        homeauto.core.GPIO_PIN_CAPS[2] = original


def test_display_settings_without_device_do_not_reserve():
    client = homeauto.app.test_client()
    prev_mock = homeauto.MOCK_GPIO
    try:
        homeauto.INTERFACES.clear()
        homeauto.DEVICES.clear()
        homeauto.MOCK_GPIO = True
        homeauto.SETTINGS.clear()
        homeauto.SETTINGS.update({k: v['default'] for k, v in homeauto.SETTING_INFO.items()})
        homeauto.SETTINGS['gpio_pin_modes'] = {
            2: {'mode': 'OUT'},
            3: {'mode': 'OUT'},
        }
        homeauto.SETTINGS['gpio_pin_auto_caps'] = {}
        homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}
        homeauto.SETTINGS['screen_interface'] = 'gpio0'
        homeauto.SETTINGS['screen_sda_pin'] = 8
        homeauto.SETTINGS['screen_scl_pin'] = 9

        res = client.get('/api/gpio/pins')
        data = res.get_json()
        assert data['8']['usable']
        assert data['9']['usable']
    finally:
        homeauto.MOCK_GPIO = prev_mock
        homeauto.INTERFACES.clear()
        homeauto.DEVICES.clear()


def test_display_settings_with_device_still_reserve():
    client = homeauto.app.test_client()
    prev_mock = homeauto.MOCK_GPIO
    try:
        homeauto.INTERFACES.clear()
        homeauto.DEVICES.clear()
        homeauto.MOCK_GPIO = True
        homeauto.SETTINGS.clear()
        homeauto.SETTINGS.update({k: v['default'] for k, v in homeauto.SETTING_INFO.items()})
        homeauto.SETTINGS['gpio_pin_modes'] = {
            2: {'mode': 'OUT'},
            3: {'mode': 'OUT'},
        }
        homeauto.SETTINGS['gpio_pin_auto_caps'] = {}
        homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}
        homeauto.SETTINGS['screen_interface'] = 'gpio0'
        homeauto.SETTINGS['screen_sda_pin'] = 8
        homeauto.SETTINGS['screen_scl_pin'] = 9
        homeauto.DEVICES.append({
            'interface': 'gpio0',
            'pin': 8,
            'type': 'i2c',
            'name': 'Bus',
            'pins': [{'pin': 9, 'label': 'scl'}],
        })

        res = client.get('/api/gpio/pins')
        data = res.get_json()
        assert not data['8']['usable']
        assert not data['9']['usable']
    finally:
        homeauto.MOCK_GPIO = prev_mock
        homeauto.INTERFACES.clear()
        homeauto.DEVICES.clear()


def test_mcp_pin_map_and_validation():
    client = homeauto.app.test_client()
    homeauto.INTERFACES.clear()
    homeauto.DEVICES.clear()
    homeauto.INTERFACES['mcp0'] = {'type': 'MCP23017', 'bus': 1, 'address': 0x20}
    res = client.get('/api/mcp23017/pins')
    data = res.get_json()
    assert set(data.keys()) == {str(i) for i in range(16)}
    res = client.post('/device', json={'interface': 'mcp0', 'pin': 0, 'type': 'rfid', 'name': 'r'})
    assert res.status_code == 400


def test_gpio_pin_map_defaults_to_usable_when_modes_unknown(monkeypatch):
    client = homeauto.app.test_client()
    prev_mock = homeauto.MOCK_GPIO
    try:
        homeauto.INTERFACES.clear()
        homeauto.DEVICES.clear()
        homeauto.MOCK_GPIO = False
        homeauto.SETTINGS.clear()
        homeauto.SETTINGS.update({k: v['default'] for k, v in homeauto.SETTING_INFO.items()})
        homeauto.SETTINGS.pop('gpio_pin_modes', None)
        homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}

        monkeypatch.setattr(homeauto.core, 'ensure_gpio', lambda password=None: (False, False))

        res = client.get('/api/gpio/pins')
        data = res.get_json()
        assert data['2']['usable']
    finally:
        homeauto.MOCK_GPIO = prev_mock
        homeauto.INTERFACES.clear()
        homeauto.DEVICES.clear()
