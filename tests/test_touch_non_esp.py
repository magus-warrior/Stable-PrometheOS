import homeauto
import homeauto.core as core


def _client():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    core.INTERFACES.clear()
    core.DEVICES.clear()
    core.CATEGORIES[:] = [homeauto.DEFAULT_CATEGORY]
    return homeauto.app.test_client()


def test_add_touch_device_on_gpio():
    client = _client()
    core.INTERFACES['gpio0'] = {'type': 'GPIO'}
    res = client.post('/device', json={'interface': 'gpio0', 'pin': 4, 'type': 'touch', 'name': 't'})
    assert res.status_code == 201
    assert any(d['interface'] == 'gpio0' and d['pin'] == 4 and d['type'] == 'touch' for d in core.DEVICES)


def test_add_touch_device_on_mcp():
    client = _client()
    core.INTERFACES['mcp0'] = {'type': 'MCP23017', 'bus': 1, 'address': '0x20'}
    core.smbus2 = None
    res = client.post('/device', json={'interface': 'mcp0', 'pin': 1, 'type': 'touch', 'name': 't'})
    assert res.status_code == 201
    assert any(d['interface'] == 'mcp0' and d['pin'] == 1 and d['type'] == 'touch' for d in core.DEVICES)
