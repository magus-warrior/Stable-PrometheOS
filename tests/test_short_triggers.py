import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto
from homeauto.models import db
from homeauto.core.short_trigger import parse_short_trigger


def _normalize(triggers):
    """Return short trigger objects regardless of internal representation."""
    norm = []
    for item in triggers:
        if isinstance(item, str):
            parts = item.split(":")
            iface, pin, action = parts[0], parts[1], parts[2]
            trig = {"interface": iface, "pin": int(pin), "action": action}
            if len(parts) >= 4:
                trig["timer"] = float(parts[3])
            if len(parts) == 5:
                trig["force"] = parts[4].lower() in ("1", "true", "yes", "on")
            norm.append(trig)
        elif isinstance(item, dict):
            trig = {
                "interface": item.get("interface"),
                "pin": int(item.get("pin")),
                "action": str(item.get("action", "toggle")),
            }
            if item.get("timer") is not None:
                trig["timer"] = float(item.get("timer"))
            if item.get("force") is not None:
                trig["force"] = bool(item.get("force"))
            norm.append(trig)
    norm.sort(key=lambda d: (d["interface"], d["pin"], d["action"], d.get("timer"), d.get("force", False)))
    return norm


def test_parse_short_trigger():
    default_iface = "gpio0"
    assert parse_short_trigger(" gpio0 : 1 : On ", None) == (
        "gpio0",
        1,
        "on",
        None,
        False,
        None,
        False,
    )
    assert parse_short_trigger("1:Off", default_iface) == (
        "gpio0",
        1,
        "off",
        None,
        False,
        None,
        False,
    )
    assert parse_short_trigger({"pin": "2", "action": "TOGGLE"}, default_iface) == (
        "gpio0",
        2,
        "toggle",
        None,
        False,
        None,
        False,
    )
    assert parse_short_trigger(3, default_iface) == (
        "gpio0",
        3,
        "toggle",
        None,
        False,
        None,
        False,
    )
    assert parse_short_trigger("bad", default_iface) is None
    assert parse_short_trigger("gpio0:1:on:0.5", None) == (
        "gpio0",
        1,
        "on",
        0.5,
        False,
        None,
        False,
    )
    assert parse_short_trigger("gpio0:1:on:0.5:true", None) == (
        "gpio0",
        1,
        "on",
        0.5,
        True,
        None,
        False,
    )
    assert parse_short_trigger({"pin": "2", "action": "on", "timer": "1.2"}, default_iface) == (
        "gpio0",
        2,
        "on",
        1.2,
        False,
        None,
        False,
    )
    assert parse_short_trigger({"pin": "3", "action": "on", "force": True}, default_iface) == (
        "gpio0",
        3,
        "on",
        None,
        True,
        None,
        False,
    )
    assert parse_short_trigger(
        {"pin": "5", "action": "on", "audio_clip": "path.mp3", "interrupt": True},
        default_iface,
    ) == (
        "gpio0",
        5,
        "on",
        None,
        False,
        "path.mp3",
        True,
    )


def test_short_trigger_update(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}, 'gpio1': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {'interface': 'gpio1', 'pin': 1, 'type': 'relay', 'name': 'r2'},
            {
                'interface': 'gpio0',
                'pin': 2,
                'type': 'touch',
                'name': 't1',
                'short_triggers': [
                    {'interface': 'gpio0', 'pin': 1, 'action': 'toggle'}
                ],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert _normalize(homeauto.DEVICES[2]['short_triggers']) == [
        {"interface": "gpio0", "pin": 1, "action": "toggle"}
    ]

    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.test_client() as client:
        resp = client.put(
            '/device/gpio0/2',
            json={
                'short_triggers': [
                    {'interface': 'gpio0', 'pin': 1, 'action': 'toggle'},
                    ' GPIO1 : 1 : On ',
                    {'interface': 'gpio0', 'pin': 1, 'action': 'toggle'},
                ]
            },
        )
        assert resp.status_code == 200

    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert _normalize(homeauto.DEVICES[2]['short_triggers']) == [
        {"interface": "gpio0", "pin": 1, "action": "toggle"},
        {"interface": "gpio1", "pin": 1, "action": "on"},
    ]


def test_short_trigger_force_preserved(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {
                'interface': 'gpio0',
                'pin': 2,
                'type': 'touch',
                'name': 't1',
                'short_triggers': [
                    {'interface': 'gpio0', 'pin': 1, 'action': 'on', 'timer': '1', 'force': True}
                ],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert _normalize(homeauto.DEVICES[1]['short_triggers']) == [
        {"interface": "gpio0", "pin": 1, "action": "on", "timer": 1.0, "force": True}
    ]


def test_force_only_trigger_bypass_cooldown(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {
                'interface': 'gpio0',
                'pin': 2,
                'type': 'touch',
                'name': 't1',
                'short_triggers': [
                    {'interface': 'gpio0', 'pin': 1, 'action': 'on', 'force': True}
                ],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert _normalize(homeauto.DEVICES[1]['short_triggers']) == [
        {"interface": "gpio0", "pin": 1, "action": "on", "force": True}
    ]

    relay = homeauto.DEVICES[0]
    key = (relay['interface'], relay['pin'])
    homeauto.PIN_STATE[key] = 0
    lock = {'until': time.time() + 60, 'source': 'timer'}
    homeauto.state.lock_until[key] = lock
    homeauto.LOCK_UNTIL[key] = lock
    homeauto.set_device_state(relay, 1, force=False, actor='test')
    assert homeauto.PIN_STATE[key] == 0

    touch = homeauto.DEVICES[1]
    iface, pin, action, timer, force, *_ = parse_short_trigger(
        touch['short_triggers'][0], touch['interface']
    )
    target = next(
        d
        for d in homeauto.DEVICES
        if d['type'] == 'relay' and d['interface'] == iface and d['pin'] == pin
    )
    homeauto.set_device_state(target, 1 if action == 'on' else 0, force=force, actor='sensor')
    assert homeauto.PIN_STATE[key] == 1


def test_touch_trigger_respects_persistent_lock(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {
                'interface': 'gpio0',
                'pin': 2,
                'type': 'touch',
                'name': 't1',
                'short_triggers': [
                    {'interface': 'gpio0', 'pin': 1, 'action': 'on'}
                ],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)

    relay = homeauto.DEVICES[0]
    key = (relay['interface'], relay['pin'])
    homeauto.PIN_STATE[key] = 0
    homeauto.state.lock_until[key] = time.time() + 60
    homeauto.LOCK_UNTIL[key] = homeauto.state.lock_until[key]

    touch = homeauto.DEVICES[1]
    iface, pin, action, timer, force, *_ = parse_short_trigger(
        touch['short_triggers'][0], touch['interface']
    )
    target = next(
        d
        for d in homeauto.DEVICES
        if d['type'] == 'relay' and d['interface'] == iface and d['pin'] == pin
    )

    now = time.time()
    force_flag = force
    if touch['type'] == 'touch' and not force_flag:
        trg_key = (iface, pin)
        if now >= homeauto.LOCK_UNTIL.get(trg_key, 0):
            force_flag = True
    homeauto.set_device_state(target, 1 if action == 'on' else 0, force=force_flag, actor='sensor')
    assert homeauto.PIN_STATE[key] == 0

    homeauto.state.lock_until[key] = time.time() - 1
    homeauto.LOCK_UNTIL[key] = homeauto.state.lock_until[key]
    now = time.time()
    force_flag = force
    if touch['type'] == 'touch' and not force_flag:
        trg_key = (iface, pin)
        if now >= homeauto.LOCK_UNTIL.get(trg_key, 0):
            force_flag = True
    homeauto.set_device_state(target, 1 if action == 'on' else 0, force=force_flag, actor='sensor')
    assert homeauto.PIN_STATE[key] == 1




def test_touch_trigger_respects_active_timer_lock_dict(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {
                'interface': 'gpio0',
                'pin': 2,
                'type': 'touch',
                'name': 't1',
                'short_triggers': [
                    {'interface': 'gpio0', 'pin': 1, 'action': 'on'}
                ],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)

    relay = homeauto.DEVICES[0]
    touch = homeauto.DEVICES[1]
    key = (relay['interface'], relay['pin'])
    homeauto.PIN_STATE[key] = 0

    lock_entry = {'until': time.time() + 60, 'source': 'timer'}
    homeauto.state.lock_until[key] = lock_entry
    homeauto.LOCK_UNTIL[key] = lock_entry

    iface, pin, action, _timer, force, *_ = parse_short_trigger(
        touch['short_triggers'][0], touch['interface']
    )
    target = next(
        d
        for d in homeauto.DEVICES
        if d['type'] == 'relay' and d['interface'] == iface and d['pin'] == pin
    )

    now = time.time()
    force_flag = bool(force)
    lock = homeauto.LOCK_UNTIL.get((iface, pin))
    lock_until = 0.0
    lock_source = ''
    if isinstance(lock, dict):
        lock_until = float(lock.get('until') or 0.0)
        lock_source = str(lock.get('source') or '')
    elif lock is not None:
        lock_until = float(lock)

    if touch['type'] == 'touch' and not force_flag:
        if lock_source != 'schedule' and now >= lock_until:
            force_flag = True

    homeauto.set_device_state(target, 1 if action == 'on' else 0, force=force_flag, actor='sensor')
    assert homeauto.PIN_STATE[key] == 0

    lock_entry['until'] = time.time() - 1
    now = time.time()
    force_flag = bool(force)
    lock = homeauto.LOCK_UNTIL.get((iface, pin))
    lock_until = 0.0
    lock_source = ''
    if isinstance(lock, dict):
        lock_until = float(lock.get('until') or 0.0)
        lock_source = str(lock.get('source') or '')
    elif lock is not None:
        lock_until = float(lock)

    if touch['type'] == 'touch' and not force_flag:
        if lock_source != 'schedule' and now >= lock_until:
            force_flag = True

    homeauto.set_device_state(target, 1 if action == 'on' else 0, force=force_flag, actor='sensor')
    assert homeauto.PIN_STATE[key] == 1
def test_force_only_trigger_mixed_save_reload(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {'interface': 'gpio0', 'pin': 2, 'type': 'relay', 'name': 'r2'},
            {'interface': 'gpio0', 'pin': 3, 'type': 'relay', 'name': 'r3'},
            {
                'interface': 'gpio0',
                'pin': 4,
                'type': 'touch',
                'name': 't1',
                'short_triggers': [
                    {'interface': 'gpio0', 'pin': 1, 'action': 'on'}
                ],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)

    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.test_client() as client:
        resp = client.put(
            '/device/gpio0/4',
            json={
                'short_triggers': [
                    {'interface': 'gpio0', 'pin': 1, 'action': 'on'},
                    {'interface': 'gpio0', 'pin': 2, 'action': 'on', 'force': True},
                    'gpio0:3:on:1',
                ]
            },
        )
        assert resp.status_code == 200

    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert _normalize(homeauto.DEVICES[3]['short_triggers']) == [
        {"interface": "gpio0", "pin": 1, "action": "on"},
        {"interface": "gpio0", "pin": 2, "action": "on", "force": True},
        {"interface": "gpio0", "pin": 3, "action": "on", "timer": 1.0},
    ]


def test_short_trigger_actions(tmp_path):
    """Each action should update the relay to the proper state."""
    homeauto.MOCK_GPIO = True
    homeauto.LOCK_UNTIL.clear()
    cfg = {
        "interfaces": {"gpio0": {"type": "GPIO"}},
        "settings": {},
        "categories": [],
        "devices": [
            {"interface": "gpio0", "pin": 1, "type": "relay", "name": "on"},
            {"interface": "gpio0", "pin": 2, "type": "relay", "name": "off"},
            {"interface": "gpio0", "pin": 3, "type": "relay", "name": "tog"},
            {
                "interface": "gpio0",
                "pin": 4,
                "type": "touch",
                "name": "t1",
                "debounce": 0,
                "short_triggers": [
                    {"interface": "gpio0", "pin": 1, "action": "on"},
                    {"interface": "gpio0", "pin": 2, "action": "off"},
                    {"interface": "gpio0", "pin": 3, "action": "toggle"},
                ],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)

    # Initial states before trigger
    homeauto.PIN_STATE.update({("gpio0", 1): 0, ("gpio0", 2): 1, ("gpio0", 3): 0})

    touch = next(d for d in homeauto.DEVICES if d["type"] == "touch")
    for item in touch["short_triggers"]:
        iface, p, action = item.split(":")
        pin = int(p)
        trg = next(
            d
            for d in homeauto.DEVICES
            if d["type"] == "relay" and d["interface"] == iface and d["pin"] == pin
        )
        current = homeauto.PIN_STATE.get((iface, pin), 0)
        if action == "on":
            new_val = 1
        elif action == "off":
            new_val = 0
        else:  # toggle
            new_val = 1 - current
        homeauto.set_device_state(trg, new_val, actor="sensor")

    assert homeauto.PIN_STATE[("gpio0", 1)] == 1
    assert homeauto.PIN_STATE[("gpio0", 2)] == 0
    assert homeauto.PIN_STATE[("gpio0", 3)] == 1


def test_sequence_short_trigger(tmp_path):
    homeauto.MOCK_GPIO = True
    homeauto.LOCK_UNTIL.clear()
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {
                'interface': 'gpio0',
                'pin': 2,
                'type': 'touch',
                'name': 't1',
                'short_triggers': ['seq:blink'],
            },
        ],
        'sequences': [
            {
                'name': 'blink',
                'category': 'misc',
                'moves': [
                    {'interface': 'gpio0', 'pin': 1, 'value': 0},
                ],
            }
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    touch = next(d for d in homeauto.DEVICES if d['type'] == 'touch')
    assert touch['short_triggers'] == ['seq:blink']
    homeauto.PIN_STATE[("gpio0", 1)] = 1
    for item in touch['short_triggers']:
        if item.startswith('seq:'):
            name = item.split(':', 1)[1]
            seq = next(s for s in homeauto.SEQUENCES if s['name'] == name)
            homeauto.run_sequence(seq)
    assert homeauto.PIN_STATE[("gpio0", 1)] == 0

    homeauto.DEVICES.clear()
    homeauto.INTERFACES.clear()
    homeauto.CATEGORIES.clear()
    homeauto.PIN_STATE.clear()


def test_short_trigger_pin_action_string(tmp_path):
    """A string in the form ``"pin:action"`` should default to the device interface."""
    homeauto.MOCK_GPIO = True
    homeauto.LOCK_UNTIL.clear()
    cfg = {
        "interfaces": {"gpio0": {"type": "GPIO"}},
        "settings": {},
        "categories": [],
        "devices": [
            {"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"},
            {
                "interface": "gpio0",
                "pin": 2,
                "type": "touch",
                "name": "t1",
                "debounce": 0,
                "short_triggers": ["1:ON "],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)

    touch = next(d for d in homeauto.DEVICES if d["type"] == "touch")
    # ``1:on`` should be normalized to include the interface
    assert touch["short_triggers"] == ["gpio0:1:on"]

    # Simulate pressing the sensor and executing the trigger
    homeauto.PIN_STATE[("gpio0", 1)] = 0
    iface, p, action = touch["short_triggers"][0].split(":")
    pin = int(p)
    trg = next(
        d
        for d in homeauto.DEVICES
        if d["type"] == "relay" and d["interface"] == iface and d["pin"] == pin
    )
    homeauto.set_device_state(trg, 1 if action == "on" else 0, actor="sensor")

    assert homeauto.PIN_STATE[("gpio0", 1)] == 1

    homeauto.DEVICES.clear()
    homeauto.INTERFACES.clear()
    homeauto.CATEGORIES.clear()
    homeauto.PIN_STATE.clear()


def test_short_trigger_invalid_action(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}, 'gpio1': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {
                'interface': 'gpio0',
                'pin': 2,
                'type': 'touch',
                'name': 't1',
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)

    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.test_client() as client:
        resp = client.put(
            '/device/gpio0/2',
            json={'short_triggers': [{'interface': 'gpio0', 'pin': 1, 'action': ' BAD '}]},
        )
        assert resp.status_code == 400


def test_short_trigger_case_and_spaces(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {'interface': 'gpio0', 'pin': 2, 'type': 'relay', 'name': 'r2'},
            {
                'interface': 'gpio0',
                'pin': 3,
                'type': 'touch',
                'name': 't1',
                'debounce': 0,
                'short_triggers': [' GPIo0 : 1 : On ', ' 2 : Off '],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    touch = next(d for d in homeauto.DEVICES if d['type'] == 'touch')
    assert touch['short_triggers'] == ['gpio0:1:on', 'gpio0:2:off']


def test_sensor_update_accepts_split_trigger_fields(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {
                'interface': 'gpio0',
                'pin': 2,
                'type': 'sensor',
                'name': 's1',
                'debounce': 0,
                'short_triggers_on': ['gpio0:1:on'],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.test_client() as client:
        resp = client.put(
            '/device/gpio0/2',
            json={
                'type': 'sensor',
                'short_triggers_on': [{'interface': 'gpio0', 'pin': 1, 'action': 'on'}],
                'short_triggers_off': [{'interface': 'gpio0', 'pin': 1, 'action': 'off'}],
            },
        )
        assert resp.status_code == 200, resp.get_data(as_text=True)

    sensor = next(d for d in homeauto.DEVICES if d['pin'] == 2)
    assert sensor['short_triggers_on'] == ['gpio0:1:on']
    assert sensor['short_triggers_off'] == ['gpio0:1:off']
    assert sensor['short_triggers'] == ['gpio0:1:on']


def test_short_trigger_conflicting_actions(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
            {
                'interface': 'gpio0',
                'pin': 2,
                'type': 'touch',
                'name': 't1',
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)

    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.test_client() as client:
        resp = client.put(
            '/device/gpio0/2',
            json={
                'short_triggers': [
                    {'interface': 'gpio0', 'pin': 1, 'action': 'toggle'},
                    {'interface': 'gpio0', 'pin': 1, 'action': 'on'},
                ]
            },
        )
        assert resp.status_code == 200

    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert homeauto.DEVICES[1]['short_triggers'] == ['gpio0:1:on']
