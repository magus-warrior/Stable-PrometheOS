import homeauto
import homeauto.core as core


def _client():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    core.INTERFACES.clear()
    core.DEVICES.clear()
    core.CATEGORIES[:] = [homeauto.DEFAULT_CATEGORY]
    return homeauto.app.test_client()


def test_schema_exposes_mux_fields_and_tca_type():
    iface_schema = core.SCHEMA['properties']['interfaces']['patternProperties']['^[a-zA-Z0-9_]+$']['properties']
    assert 'TCA9548A' in iface_schema['type']['enum']
    assert iface_schema['mux_interface']['type'] == ['string', 'null']
    assert iface_schema['mux_channel']['minimum'] == 0
    assert iface_schema['mux_channel']['maximum'] == 7


def test_add_interface_persists_mux_fields_for_valid_parent():
    client = _client()
    core.INTERFACES['mux0'] = {'type': 'TCA9548A', 'bus': 1, 'address': '0x70'}

    res = client.put(
        '/interface/exp0',
        json={
            'type': 'MCP23017',
            'mux_interface': 'mux0',
            'mux_channel': 3,
            'bus': 1,
            'address': '0x20',
        },
    )
    assert res.status_code == 200
    assert core.INTERFACES['exp0']['mux_interface'] == 'mux0'
    assert core.INTERFACES['exp0']['mux_channel'] == 3


def test_add_interface_rejects_invalid_mux_channel_bounds():
    client = _client()
    core.INTERFACES['mux0'] = {'type': 'TCA9548A'}

    res = client.put(
        '/interface/exp0',
        json={'type': 'MCP23017', 'mux_interface': 'mux0', 'mux_channel': 8},
    )
    assert res.status_code == 400
    assert 'Invalid mux_channel' in res.get_data(as_text=True)


def test_add_interface_rejects_unknown_mux_interface():
    client = _client()

    res = client.put(
        '/interface/exp0',
        json={'type': 'MCP23017', 'mux_interface': 'missing_mux', 'mux_channel': 1},
    )
    assert res.status_code == 400
    assert 'Unknown mux_interface' in res.get_data(as_text=True)
