import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def _reset():
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES.clear()
    homeauto.DEVICES.clear()
    homeauto.CATEGORIES.clear()
    homeauto.PIN_STATE.clear()
    homeauto.TIMERS.clear()
    homeauto.STROBE_STATE.clear()


def test_relay_auto_off_pulse_schedules_timer():
    _reset()
    homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}
    relay = {
        'interface': 'gpio0',
        'pin': 7,
        'type': 'relay',
        'name': 'gate pulse',
        'auto_off_enabled': True,
        'auto_off_ms': 500,
        'value': 0,
    }
    homeauto.DEVICES.append(relay)

    homeauto.set_device_state(relay, 1, actor='test')

    timer = homeauto.TIMERS[('gpio0', 7)]
    assert timer['state'] == 0
    assert timer['duration'] == 0.5


def test_sensor_trigger_on_with_auto_off_does_not_schedule_duplicate_timer(monkeypatch):
    _reset()
    homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}
    relay = {
        'interface': 'gpio0',
        'pin': 7,
        'type': 'relay',
        'name': 'gate pulse',
        'auto_off_enabled': True,
        'auto_off_ms': 500,
        'value': 0,
    }
    sensor = {
        'interface': 'gpio0',
        'pin': 8,
        'type': 'sensor',
        'debounce': 0,
        'enabled': True,
        'short_triggers_on': [
            {'interface': 'gpio0', 'pin': 7, 'action': 'on', 'timer': 1}
        ],
    }
    homeauto.DEVICES.extend([relay, sensor])

    calls = []
    original_bg_add_timer = homeauto.sensor_worker.__globals__['add_timer']
    original_core_add_timer = homeauto.set_device_state.__globals__['add_timer']

    def counting_add_timer(*args, **kwargs):
        calls.append((args, kwargs))
        return original_core_add_timer(*args, **kwargs)

    monkeypatch.setitem(homeauto.sensor_worker.__globals__, 'add_timer', counting_add_timer)
    monkeypatch.setitem(homeauto.set_device_state.__globals__, 'add_timer', counting_add_timer)

    class DummyEvent:
        def __init__(self, loops: int):
            self._remaining_waits = loops * 2

        def is_set(self) -> bool:
            return self._remaining_waits <= 0

        def wait(self, _timeout: float) -> None:
            self._remaining_waits -= 1

    reads = iter([0, 0, 1, 1])

    def fake_read(_iface, pins):
        try:
            value = next(reads)
        except StopIteration:
            value = 1
        return {pins[0]: value}

    old_read = homeauto.sensor_worker.__globals__['read_pins']
    old_exit = homeauto.state.exit_event
    homeauto.sensor_worker.__globals__['read_pins'] = fake_read
    homeauto.state.exit_event = DummyEvent(6)

    try:
        homeauto.sensor_worker()
    finally:
        homeauto.sensor_worker.__globals__['add_timer'] = original_bg_add_timer
        homeauto.set_device_state.__globals__['add_timer'] = original_core_add_timer
        homeauto.sensor_worker.__globals__['read_pins'] = old_read
        homeauto.state.exit_event = old_exit

    assert calls
    minutes_seen = [entry[0][2] for entry in calls]
    assert all(abs(minutes - (0.5 / 60.0)) < 1e-9 for minutes in minutes_seen)
    timer = homeauto.TIMERS[('gpio0', 7)]
    assert timer['duration'] == 0.5


def test_category_strobe_route_updates_relays_and_turns_on():
    _reset()
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}
    homeauto.CATEGORIES.extend(['entry', 'other'])
    homeauto.DEVICES.extend(
        [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'door1', 'categories': ['entry'], 'value': 0},
            {'interface': 'gpio0', 'pin': 2, 'type': 'relay', 'name': 'door2', 'categories': ['entry'], 'value': 0},
            {'interface': 'gpio0', 'pin': 3, 'type': 'relay', 'name': 'other', 'categories': ['other'], 'value': 0},
        ]
    )
    homeauto.setup_pins()

    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        admin_role = homeauto.Role(id=1, name='admin')
        homeauto.db.session.add(admin_role)
        homeauto.db.session.add(homeauto.User(id=1, username='admin', password_hash='', role=admin_role))
        homeauto.db.session.commit()

    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.post('/category/entry/strobe', json={'rate': 2.0})
        assert resp.status_code == 200

    entry_relays = [d for d in homeauto.DEVICES if 'entry' in d.get('categories', [])]
    assert all(d.get('strobe_enabled') for d in entry_relays)
    assert all(d.get('strobe_rate') == 2.0 for d in entry_relays)
    assert all(homeauto.PIN_STATE[(d['interface'], d['pin'])] == 1 for d in entry_relays)

    other = next(d for d in homeauto.DEVICES if d['pin'] == 3)
    assert other.get('strobe_enabled') is None


def test_category_strobe_off_route_disables_strobe_runtime():
    _reset()
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}
    homeauto.CATEGORIES.append('entry')
    homeauto.DEVICES.extend(
        [
            {
                'interface': 'gpio0',
                'pin': 1,
                'type': 'relay',
                'name': 'door1',
                'categories': ['entry'],
                'value': 1,
                'strobe_enabled': True,
                'strobe_rate': 3.0,
            },
            {
                'interface': 'gpio0',
                'pin': 2,
                'type': 'relay',
                'name': 'door2',
                'categories': ['entry'],
                'value': 1,
                'strobe_enabled': True,
                'strobe_rate': 3.0,
            },
        ]
    )
    homeauto.setup_pins()

    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        admin_role = homeauto.Role(id=1, name='admin')
        homeauto.db.session.add(admin_role)
        homeauto.db.session.add(homeauto.User(id=1, username='admin', password_hash='', role=admin_role))
        homeauto.db.session.commit()

    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.post('/category/entry/strobe_off')
        assert resp.status_code == 200

    entry_relays = [d for d in homeauto.DEVICES if 'entry' in d.get('categories', [])]
    assert all(d.get('strobe_enabled') is False for d in entry_relays)


def test_load_cfg_resets_auto_off_enabled_on_startup(monkeypatch):
    _reset()
    homeauto.app.testing = True
    monkeypatch.setattr(homeauto, 'setup_pins', lambda: None)
    monkeypatch.setattr(homeauto, 'init_pin_states', lambda: None)
    monkeypatch.setattr(homeauto, 'force_pin_states', lambda: None)

    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        homeauto.db.session.add(homeauto.Interface(name='gpio0', type='GPIO'))
        homeauto.db.session.add(
            homeauto.Device(
                interface_name='gpio0',
                pin=11,
                name='startup pulse',
                type='relay',
                auto_off_enabled=True,
                auto_off_ms=1500,
                value=0,
            )
        )
        homeauto.db.session.commit()

    homeauto.load_cfg(homeauto.app)

    loaded = next(d for d in homeauto.DEVICES if d['interface'] == 'gpio0' and d['pin'] == 11)
    assert loaded['auto_off_enabled'] is False
    assert loaded['auto_off_ms'] == 1500

    with homeauto.app.app_context():
        stored = homeauto.Device.query.filter_by(interface_name='gpio0', pin=11).first()
        assert stored is not None
        assert stored.auto_off_enabled is False
