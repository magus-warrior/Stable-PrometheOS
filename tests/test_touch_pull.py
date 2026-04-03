import homeauto.core as core


def test_touch_pin_respects_pull(monkeypatch):
    core.INTERFACES.clear()
    core.INTERFACES['gpio0'] = {'type': 'GPIO'}
    core.MOCK_GPIO = True

    captured = {}

    def fake_export(pin, direction, pull=None):
        captured['direction'] = direction
        captured['pull'] = pull

    monkeypatch.setattr(core, '_export_gpio', fake_export)
    dev = {'interface': 'gpio0', 'pin': 5, 'type': 'touch', 'name': 't1', 'pull': 'down'}
    core.setup_pin(dev)
    assert captured['direction'] == 'in'
    assert captured['pull'] == 'down'


def test_touch_pull_none_defaults_up(monkeypatch):
    core.INTERFACES.clear()
    core.INTERFACES['gpio0'] = {'type': 'GPIO'}
    core.MOCK_GPIO = True

    captured = {}

    def fake_export(pin, direction, pull=None):
        captured['direction'] = direction
        captured['pull'] = pull

    monkeypatch.setattr(core, '_export_gpio', fake_export)
    dev = {'interface': 'gpio0', 'pin': 6, 'type': 'touch', 'name': 't2', 'pull': None}
    core.setup_pin(dev)
    assert captured['direction'] == 'in'
    assert captured['pull'] == 'up'
