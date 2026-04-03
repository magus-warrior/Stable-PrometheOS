import homeauto.core as core


def _fake_mcp(read_value=1):
    class FakeMCP:
        def __init__(self):
            self.setup_calls = []
            self.read_calls = []
            self.write_calls = []

        def setup(self, pin, direction, pull=None):
            self.setup_calls.append((pin, direction, pull))

        def read(self, pin):
            self.read_calls.append(pin)
            return read_value

        def write(self, pin, value):
            self.write_calls.append((pin, value))

    return FakeMCP()


def test_interface_validation_rejects_non_mux_parent_and_self_reference():
    core.app.testing = True
    core.app.config['WTF_CSRF_ENABLED'] = False
    core.INTERFACES.clear()
    core.DEVICES.clear()
    core.CATEGORIES[:] = [core.DEFAULT_CATEGORY]

    with core.app.test_client() as client:
        core.INTERFACES['gpio0'] = {'type': 'GPIO'}
        res_parent = client.put(
            '/interface/exp0',
            json={'type': 'MCP23017', 'mux_interface': 'gpio0', 'mux_channel': 1},
        )
        assert res_parent.status_code == 400
        assert 'Unknown mux_interface' in res_parent.get_data(as_text=True)

        core.INTERFACES['mux0'] = {'type': 'TCA9548A', 'bus': 1, 'address': '0x70'}
        res_self = client.put(
            '/interface/mux0',
            json={'type': 'TCA9548A', 'mux_interface': 'mux0', 'mux_channel': 0},
        )
        assert res_self.status_code == 400
        assert 'cannot reference itself' in res_self.get_data(as_text=True)

        res_low = client.put(
            '/interface/exp1',
            json={'type': 'MCP23017', 'mux_interface': 'mux0', 'mux_channel': -1},
        )
        assert res_low.status_code == 400
        assert 'Invalid mux_channel' in res_low.get_data(as_text=True)


def test_get_mcp_and_get_pca_cache_separates_same_address_by_mux_channel(monkeypatch):
    created_mcp = []
    created_pca = []

    class FakeMCP:
        def __init__(self, route, addr):
            created_mcp.append((dict(route), addr, id(self)))

    class FakePCA:
        def __init__(self, route, addr):
            created_pca.append((dict(route), addr, id(self)))

    monkeypatch.setattr(core, 'MCP', FakeMCP)
    monkeypatch.setattr(core, 'PCA9685', FakePCA)
    core.MCP_OBJS.clear()
    core.PCA_OBJS.clear()

    route0 = {'bus': 1, 'mux_addr': 0x70, 'channel': 0}
    route1 = {'bus': 1, 'mux_addr': 0x70, 'channel': 1}

    m0a = core._get_mcp(route0, '0x20')
    m0b = core._get_mcp(route0, 0x20)
    m1 = core._get_mcp(route1, 0x20)

    p0a = core._get_pca(route0, '0x40')
    p0b = core._get_pca(route0, 0x40)
    p1 = core._get_pca(route1, 0x40)

    assert m0a is m0b
    assert m0a is not m1
    assert p0a is p0b
    assert p0a is not p1
    assert len(created_mcp) == 2
    assert len(created_pca) == 2
    assert set(core.MCP_OBJS.keys()) == {
        (1, 0x70, 0, 0x20),
        (1, 0x70, 1, 0x20),
    }
    assert set(core.PCA_OBJS.keys()) == {
        (1, 0x70, 0, 0x40),
        (1, 0x70, 1, 0x40),
    }


def test_setup_read_write_pin_use_mux_routed_mcp(monkeypatch):
    core.INTERFACES.clear()
    core.INTERFACES.update(
        {
            'mux0': {'type': 'TCA9548A', 'bus': 1, 'address': '0x70'},
            'exp0': {
                'type': 'MCP23017',
                'address': '0x20',
                'mux_interface': 'mux0',
                'mux_channel': 2,
            },
        }
    )
    core.PIN_STATE.clear()

    fake = _fake_mcp(read_value=1)
    captured_routes = []

    def fake_get_mcp(route, addr):
        captured_routes.append((dict(route), addr))
        return fake

    monkeypatch.setattr(core, '_get_mcp', fake_get_mcp)

    relay = {'interface': 'exp0', 'pin': 3, 'type': 'relay', 'value': 1}
    sensor = {'interface': 'exp0', 'pin': 4, 'type': 'sensor', 'pull': 'up'}

    core.setup_pin(relay)
    core.setup_pin(sensor)
    read_val = core.read_pin({'interface': 'exp0', 'pin': 4, 'type': 'sensor'})
    core.write_pin({'interface': 'exp0', 'pin': 3, 'type': 'relay'}, 0)

    assert read_val == 1
    assert fake.setup_calls == [(3, 0, None), (4, 1, 'up')]
    assert fake.read_calls == [4]
    assert fake.write_calls == [(3, 1), (3, 1), (3, 0)]
    assert captured_routes
    for route, addr in captured_routes:
        assert route == {'bus': 1, 'mux_addr': 0x70, 'channel': 2}
        assert addr == '0x20'
