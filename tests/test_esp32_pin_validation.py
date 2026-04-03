import homeauto


import homeauto
import homeauto.core as core


def _client():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    core.INTERFACES.clear()
    core.DEVICES.clear()
    core.CATEGORIES[:] = [homeauto.DEFAULT_CATEGORY]
    return homeauto.app.test_client()


def test_add_device_rejects_unusable_pin():
    client = _client()
    core.INTERFACES['esp'] = {'type': 'ESP32'}
    res = client.post('/device', json={'interface': 'esp', 'pin': 1, 'type': 'relay', 'name': 'r'})
    assert res.status_code == 400
    assert not any(d['pin'] == 1 for d in core.DEVICES)


def test_add_device_rejects_input_only_pin_for_relay():
    client = _client()
    core.INTERFACES['esp'] = {'type': 'ESP32'}
    res = client.post('/device', json={'interface': 'esp', 'pin': 34, 'type': 'relay', 'name': 'r'})
    assert res.status_code == 400
    assert not any(d['pin'] == 34 for d in core.DEVICES)


def test_add_device_rejects_input_only_pin_for_servo():
    client = _client()
    core.INTERFACES['esp'] = {'type': 'ESP32'}
    res = client.post(
        '/device',
        json={
            'interface': 'esp',
            'pin': 34,
            'type': 'servo',
            'pins': [{'pin': 22, 'label': 'scl'}],
            'name': 's',
        },
    )
    assert res.status_code == 400
    assert not any(d['pin'] == 34 for d in core.DEVICES)


def test_add_device_rejects_input_only_motor_pin():
    client = _client()
    core.INTERFACES['esp'] = {'type': 'ESP32'}
    res = client.post(
        '/device',
        json={
            'interface': 'esp',
            'pin': 21,
            'type': 'motor_board',
            'pins': [
                {'pin': 22, 'label': 'scl'},
                {'pin': 34, 'label': 'motor'},
            ],
            'name': 'm',
        },
    )
    assert res.status_code == 400
    assert not any(d['type'] == 'motor_board' for d in core.DEVICES)


def test_update_device_rejects_invalid_pin():
    client = _client()
    core.INTERFACES['esp'] = {'type': 'ESP32'}
    res = client.post('/device', json={'interface': 'esp', 'pin': 2, 'type': 'relay', 'name': 'r'})
    assert res.status_code == 201
    res = client.put('/device/esp/2', json={'pin': 1})
    assert res.status_code == 400
    assert core.DEVICES[0]['pin'] == 2


def test_add_device_rejects_unknown_pin():
    client = _client()
    core.INTERFACES['esp'] = {'type': 'ESP32'}
    res = client.post(
        '/device',
        json={'interface': 'esp', 'pin': 6, 'type': 'relay', 'name': 'r'},
    )
    assert res.status_code == 400
    assert not any(d['pin'] == 6 for d in core.DEVICES)


def test_add_device_rejects_non_touch_pin_for_touch():
    client = _client()
    core.INTERFACES['esp'] = {'type': 'ESP32'}
    res = client.post(
        '/device',
        json={'interface': 'esp', 'pin': 5, 'type': 'touch', 'name': 't'},
    )
    assert res.status_code == 400
    assert not any(d['pin'] == 5 for d in core.DEVICES)
