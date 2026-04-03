import homeauto.core as core


def test_sensor_pin_respects_pull(monkeypatch):
    core.INTERFACES.clear()
    core.INTERFACES['gpio0'] = {'type': 'GPIO'}
    core.MOCK_GPIO = True

    captured = {}

    def fake_export(pin, direction, pull=None):
        captured['direction'] = direction
        captured['pull'] = pull

    monkeypatch.setattr(core, '_export_gpio', fake_export)
    dev = {'interface': 'gpio0', 'pin': 6, 'type': 'sensor', 'name': 's1', 'pull': 'down'}
    core.setup_pin(dev)
    assert captured['direction'] == 'in'
    assert captured['pull'] == 'down'


def test_sensor_default_pull_up_mcp(monkeypatch):
    core.INTERFACES.clear()
    core.INTERFACES['mcp0'] = {'type': 'MCP23017', 'bus': 1, 'address': 0x20}

    captured = {}

    class DummyMCP:
        def setup(self, pin, direction, pull=None):
            captured['direction'] = direction
            captured['pull'] = pull

    monkeypatch.setattr(core, '_get_mcp', lambda bus, addr: DummyMCP())
    dev = {'interface': 'mcp0', 'pin': 2, 'type': 'sensor', 'name': 's2'}
    core.setup_pin(dev)
    assert captured['direction'] == 1
    assert captured['pull'] == 'up'


def test_sensor_pull_none_mcp_defaults_up(monkeypatch):
    core.INTERFACES.clear()
    core.INTERFACES['mcp0'] = {'type': 'MCP23017', 'bus': 1, 'address': 0x20}

    captured = {}

    class DummyMCP:
        def setup(self, pin, direction, pull=None):
            captured['direction'] = direction
            captured['pull'] = pull

    monkeypatch.setattr(core, '_get_mcp', lambda bus, addr: DummyMCP())
    dev = {'interface': 'mcp0', 'pin': 3, 'type': 'sensor', 'name': 's3', 'pull': None}
    core.setup_pin(dev)
    assert captured['direction'] == 1
    assert captured['pull'] == 'up'
