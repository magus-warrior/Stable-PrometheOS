import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_set_pin_string_pin():
    homeauto.app.config['LOGIN_DISABLED'] = True
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES.clear()
    homeauto.DEVICES.append({'interface': 'gpio0', 'pin': '8', 'type': 'relay', 'name': 'r1', 'value': 0})
    homeauto.PIN_STATE.clear()
    homeauto.setup_pins()
    with homeauto.app.test_client() as client:
        resp = client.post('/set/gpio0/8', json={'value': 1})
        assert resp.status_code == 200
        assert homeauto.PIN_STATE[('gpio0', '8')] == 1


def test_set_pin_relay_emits_single_change_event():
    homeauto.app.config['LOGIN_DISABLED'] = True
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES.clear()
    homeauto.DEVICES.append({'interface': 'gpio0', 'pin': 9, 'type': 'relay', 'name': 'r2', 'value': 0})
    homeauto.PIN_STATE.clear()
    homeauto.setup_pins()

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    try:
        with homeauto.app.test_client() as client:
            resp = client.post('/set/gpio0/9', json={'value': 1})
            assert resp.status_code == 200
    finally:
        homeauto.scheduler.queue_event = old_queue

    relay_changes = [
        evt
        for evt in captured
        if evt.get('event') == 'change'
        and evt.get('data', {}).get('interface') == 'gpio0'
        and str(evt.get('data', {}).get('pin')) == '9'
    ]
    assert len(relay_changes) == 1


def test_set_pin_sensor_event_reports_live_value_and_enabled_state():
    homeauto.app.config['LOGIN_DISABLED'] = True
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES.clear()
    homeauto.DEVICES.append(
        {'interface': 'gpio0', 'pin': 10, 'type': 'sensor', 'name': 's1', 'value': 0, 'enabled': False}
    )
    homeauto.PIN_STATE.clear()
    # Simulate a currently-active sensor reading so enablement changes do not
    # overwrite the live value in SSE payloads.
    homeauto.PIN_STATE[('gpio0', 10)] = 1
    homeauto.setup_pins()

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    try:
        with homeauto.app.test_client() as client:
            resp = client.post('/set/gpio0/10', json={'value': 1})
            assert resp.status_code == 200
    finally:
        homeauto.scheduler.queue_event = old_queue

    sensor_changes = [
        evt
        for evt in captured
        if evt.get('event') == 'change'
        and evt.get('data', {}).get('interface') == 'gpio0'
        and str(evt.get('data', {}).get('pin')) == '10'
    ]
    assert len(sensor_changes) == 1
    assert sensor_changes[0]['data']['enabled'] is True
    assert sensor_changes[0]['data']['value'] == 1


def test_set_pin_sensor_persists_enablement_immediately(monkeypatch):
    homeauto.app.config['LOGIN_DISABLED'] = True
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES.clear()
    homeauto.DEVICES.append(
        {'interface': 'gpio0', 'pin': 11, 'type': 'sensor', 'name': 's2', 'value': 0, 'enabled': False}
    )
    homeauto.PIN_STATE.clear()
    homeauto.setup_pins()

    saved = {'called': 0}

    def fake_save_cfg():
        saved['called'] += 1
        homeauto.state.config_dirty = False
        return True

    monkeypatch.setattr(homeauto, 'save_cfg', fake_save_cfg)

    with homeauto.app.test_client() as client:
        resp = client.post('/set/gpio0/11', json={'value': 1})
        assert resp.status_code == 200

    assert saved['called'] == 1
    assert homeauto.state.config_dirty is False


def test_set_pin_relay_returns_locked_when_schedule_lock_active():
    homeauto.app.config['LOGIN_DISABLED'] = True
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES.clear()
    homeauto.DEVICES.append({'interface': 'gpio0', 'pin': 12, 'type': 'relay', 'name': 'r3', 'value': 1})
    homeauto.PIN_STATE.clear()
    homeauto.setup_pins()
    homeauto.LOCK_UNTIL[('gpio0', 12)] = {'until': time.time() + 60, 'source': 'schedule'}

    try:
        with homeauto.app.test_client() as client:
            resp = client.post('/set/gpio0/12', json={'value': 0})
            assert resp.status_code == 423
            payload = resp.get_json() or {}
            assert payload.get('error') == 'locked'
            assert payload.get('source') == 'schedule'
            assert payload.get('unlock')
        assert homeauto.PIN_STATE[('gpio0', 12)] == 1
    finally:
        homeauto.LOCK_UNTIL.clear()
