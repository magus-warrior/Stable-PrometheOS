import homeauto

def _client():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.INTERFACES.clear()
    homeauto.DEVICES.clear()
    homeauto.CATEGORIES[:] = [homeauto.DEFAULT_CATEGORY]
    homeauto.SETTINGS['machine'] = 'raspberrypi'
    homeauto.SETTINGS['gpio_pin_modes'] = {}
    homeauto.SETTINGS['gpio_pin_auto_caps'] = {}
    return homeauto.app.test_client()


def test_i2c_requires_pair():
    client = _client()
    homeauto.INTERFACES['esp'] = {'type': 'ESP32'}
    # Missing SCL pin
    res = client.post('/device', json={
        'interface': 'esp',
        'pin': 21,
        'type': 'i2c',
        'name': 'bus'
    })
    assert res.status_code == 400
    # Proper SDA/SCL pairing
    res2 = client.post('/device', json={
        'interface': 'esp',
        'pin': 21,
        'type': 'i2c',
        'name': 'bus',
        'pins': [{'pin': 22, 'label': 'scl'}]
    })
    assert res2.status_code == 201


def test_esp32_i2c_allows_flexible_pins():
    client = _client()
    homeauto.INTERFACES['esp'] = {'type': 'ESP32'}
    res = client.post('/device', json={
        'interface': 'esp',
        'pin': 25,
        'type': 'i2c',
        'name': 'flex bus',
        'pins': [{'pin': 26, 'label': 'scl'}],
    })
    assert res.status_code == 201


def test_esp32_i2c_rejects_input_only():
    client = _client()
    homeauto.INTERFACES['esp'] = {'type': 'ESP32'}
    res = client.post('/device', json={
        'interface': 'esp',
        'pin': 34,
        'type': 'i2c',
        'name': 'invalid bus',
        'pins': [{'pin': 26, 'label': 'scl'}],
    })
    assert res.status_code == 400
    res2 = client.post('/device', json={
        'interface': 'esp',
        'pin': 26,
        'type': 'i2c',
        'name': 'invalid scl',
        'pins': [{'pin': 34, 'label': 'scl'}],
    })
    assert res2.status_code == 400


def test_motor_board_requires_i2c_and_channels():
    client = _client()
    homeauto.INTERFACES['esp'] = {'type': 'ESP32'}

    missing_scl = client.post('/device', json={
        'interface': 'esp',
        'pin': 21,
        'type': 'motor_board',
        'name': 'motor hub',
    })
    assert missing_scl.status_code == 400

    missing_channels = client.post('/device', json={
        'interface': 'esp',
        'pin': 21,
        'type': 'motor_board',
        'name': 'motor hub',
        'pins': [{'pin': 22, 'label': 'scl'}],
    })
    assert missing_channels.status_code == 400

    valid = client.post('/device', json={
        'interface': 'esp',
        'pin': 21,
        'type': 'motor_board',
        'name': 'motor hub',
        'pins': [
            {'pin': 22, 'label': 'scl'},
            {'pin': 23, 'label': 'motor'},
        ],
    })
    assert valid.status_code == 201

    unlabeled_channel = client.post('/device', json={
        'interface': 'esp',
        'pin': 25,
        'type': 'motor_board',
        'name': 'motor hub 2',
        'pins': [
            {'pin': 26, 'label': 'scl'},
            {'pin': 27},
        ],
    })
    assert unlabeled_channel.status_code == 400


def test_spi_requires_triple():
    client = _client()
    homeauto.INTERFACES['esp'] = {'type': 'ESP32'}
    # Missing SCK pin
    res = client.post('/device', json={
        'interface': 'esp',
        'pin': 23,
        'type': 'spi',
        'name': 'bus',
        'pins': [{'pin': 19, 'label': 'miso'}]
    })
    assert res.status_code == 400
    # Proper MOSI/MISO/SCK selection
    res2 = client.post('/device', json={
        'interface': 'esp',
        'pin': 23,
        'type': 'spi',
        'name': 'bus',
        'pins': [
            {'pin': 19, 'label': 'miso'},
            {'pin': 18, 'label': 'sck'}
        ]
    })
    assert res2.status_code == 201


def test_motor_board_requires_esp32():
    client = _client()
    homeauto.INTERFACES['gpio'] = {'type': 'GPIO'}
    res = client.post('/device', json={
        'interface': 'gpio',
        'pin': 8,
        'type': 'motor_board',
        'name': 'motor hub',
        'pins': [
            {'pin': 9, 'label': 'scl'},
            {'pin': 10, 'label': 'motor'},
        ],
    })
    assert res.status_code == 400


def test_motor_board_reuses_existing_bus():
    client = _client()
    homeauto.INTERFACES['esp'] = {'type': 'ESP32'}

    first = client.post('/device', json={
        'interface': 'esp',
        'pin': 21,
        'type': 'motor_board',
        'name': 'motor hub',
        'pins': [
            {'pin': 22, 'label': 'scl'},
            {'pin': 23, 'label': 'motor'},
        ],
    })
    assert first.status_code == 201

    second = client.post('/device', json={
        'interface': 'esp',
        'pin': 25,
        'type': 'motor_board',
        'name': 'motor hub 2',
        'pins': [
            {'pin': 26, 'label': 'scl'},
            {'pin': 27, 'label': 'motor'},
        ],
    })
    assert second.status_code == 400
    assert 'SDA/SCL' in second.get_data(as_text=True)


def test_orangepi_rejects_dht22():
    client = _client()
    homeauto.INTERFACES['gpio'] = {'type': 'GPIO'}
    previous = homeauto.SETTINGS.get('machine')
    try:
        homeauto.SETTINGS['machine'] = 'orangepi'
        res = client.post('/device', json={
            'interface': 'gpio',
            'pin': 4,
            'type': 'dht22',
            'name': 'Humidity'
        })
        assert res.status_code == 400
        assert 'Orange Pi' in res.get_data(as_text=True)
    finally:
        if previous is None:
            homeauto.SETTINGS.pop('machine', None)
        else:
            homeauto.SETTINGS['machine'] = previous


def test_gpio_bus_requires_capabilities():
    client = _client()
    homeauto.INTERFACES['gpio'] = {'type': 'GPIO'}
    backup = {pin: set(caps) for pin, caps in homeauto.GPIO_PIN_CAPS.items()}
    try:
        homeauto.GPIO_PIN_CAPS[8].discard('I2C_SDA')
        homeauto.GPIO_PIN_CAPS[9].discard('I2C_SCL')
        res = client.post('/device', json={
            'interface': 'gpio',
            'pin': 8,
            'type': 'i2c',
            'name': 'Bus',
            'pins': [{'pin': 9, 'label': 'scl'}]
        })
        assert res.status_code == 400
        homeauto.GPIO_PIN_CAPS[8].add('I2C_SDA')
        homeauto.GPIO_PIN_CAPS[9].add('I2C_SCL')
        homeauto.GPIO_PIN_CAPS[12].discard('SPI_MOSI')
        homeauto.GPIO_PIN_CAPS[13].discard('SPI_MISO')
        homeauto.GPIO_PIN_CAPS[14].discard('SPI_SCK')
        res2 = client.post('/device', json={
            'interface': 'gpio',
            'pin': 12,
            'type': 'spi',
            'name': 'Bus',
            'pins': [
                {'pin': 13, 'label': 'miso'},
                {'pin': 14, 'label': 'sck'}
            ]
        })
        assert res2.status_code == 400
    finally:
        for pin, caps in backup.items():
            homeauto.GPIO_PIN_CAPS[pin] = set(caps)


def test_gpio_prefixed_i2c_caps_allowed():
    client = _client()
    homeauto.INTERFACES['gpio'] = {'type': 'GPIO'}
    backup = {pin: set(caps) for pin, caps in homeauto.GPIO_PIN_CAPS.items()}
    try:
        homeauto.GPIO_PIN_CAPS[8] = {'IN', 'OUT', 'I2C0_SDA', 'I2C1_SDA'}
        homeauto.GPIO_PIN_CAPS[9] = {'IN', 'OUT', 'I2C0_SCL'}
        res = client.post('/device', json={
            'interface': 'gpio',
            'pin': 8,
            'type': 'i2c',
            'name': 'Bus',
            'pins': [{'pin': 9, 'label': 'scl'}]
        })
        assert res.status_code == 201
    finally:
        for pin, caps in backup.items():
            homeauto.GPIO_PIN_CAPS[pin] = set(caps)


def test_orangepi_gpio_i2c_allows_flexible_pins():
    client = _client()
    homeauto.INTERFACES['gpio'] = {'type': 'GPIO'}
    previous = homeauto.SETTINGS.get('machine')
    try:
        homeauto.SETTINGS['machine'] = 'orangepi'
        res = client.post('/device', json={
            'interface': 'gpio',
            'pin': 4,
            'type': 'i2c',
            'name': 'flex bus',
            'pins': [{'pin': 5, 'label': 'scl'}],
        })
        assert res.status_code == 201
    finally:
        if previous is None:
            homeauto.SETTINGS.pop('machine', None)
        else:
            homeauto.SETTINGS['machine'] = previous


def test_gpio_pin_map_includes_auto_detected_caps():
    client = _client()
    homeauto.INTERFACES['gpio'] = {'type': 'GPIO'}
    homeauto.SETTINGS['gpio_pin_modes'] = {
        14: {'mode': 'ALT5', 'name': 'TXD0'},
        15: {'mode': 'ALT5', 'name': 'RXD0'},
    }
    homeauto.SETTINGS['gpio_pin_auto_caps'] = {
        14: ['UART_TX'],
        15: ['UART_RX'],
    }

    res = client.get('/api/gpio/pins')
    data = res.get_json()
    assert 'UART_TX' in data['14']['caps']
    assert 'UART_RX' in data['15']['caps']
    assert 'IN' in data['14']['caps']  # static capabilities remain


def test_setup_pin_skips_gpio_bus_modes(monkeypatch):
    homeauto.INTERFACES['gpio'] = {'type': 'GPIO'}
    calls = []

    def fake_export(pin, direction, pull=None):
        calls.append((pin, direction, pull))

    monkeypatch.setattr(homeauto, '_export_gpio', fake_export)

    def fake_run(*_args, **_kwargs):
        class Result:
            returncode = 0
        return Result()

    monkeypatch.setattr(homeauto.subprocess, 'run', fake_run)

    try:
        homeauto.setup_pin({'interface': 'gpio', 'pin': 8, 'type': 'i2c', 'name': 'i2c bus'})
        homeauto.setup_pin({'interface': 'gpio', 'pin': 12, 'type': 'spi', 'name': 'spi bus'})
        assert calls == []

        homeauto.setup_pin({'interface': 'gpio', 'pin': 4, 'type': 'sensor', 'name': 'sensor', 'pull': 'up'})
        assert calls and calls[-1][0] == 4
    finally:
        homeauto.INTERFACES.pop('gpio', None)
