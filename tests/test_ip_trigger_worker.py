import importlib

from datetime import datetime, timedelta

import importlib

import homeauto


def _cleanup():
    homeauto.DEVICES.clear()
    homeauto.IP_TRIGGERS.clear()
    homeauto.SETTINGS.clear()
    homeauto.SEQUENCES.clear()
    background = importlib.import_module("homeauto.background")
    background._ip_trigger_cache.clear()
    with background._ip_trigger_presence_lock:
        background._ip_trigger_presence.clear()


class DummyExitEvent:
    def __init__(self, waits: int):
        self._remaining = waits
        self._set = False

    def is_set(self) -> bool:
        return self._set

    def wait(self, _timeout: float) -> None:
        if self._set:
            return
        if self._remaining <= 0:
            self._set = True
            return
        self._remaining -= 1

    def set(self) -> None:
        self._set = True


def test_ip_trigger_worker_executes_actions(monkeypatch):
    background = importlib.import_module("homeauto.background")

    _cleanup()
    homeauto.DEVICES.append(
        {
            "id": 1,
            "interface": "gpio0",
            "pin": 1,
            "type": "relay",
            "name": "relay",
            "value": 0,
        }
    )
    homeauto.IP_TRIGGERS.append(
        {
            "id": 42,
            "name": "test",
            "ip_address": "192.0.2.1",
            "device_id": 1,
            "online_action": {"state": 1, "hold_minutes": 0.001, "cooldown_seconds": 1},
            "offline_action": {"state": 0},
            "poll_interval_seconds": 0.01,
            "offline_grace_checks": 2,
            "online_grace_checks": 2,
            "respect_schedule": True,
        }
    )
    homeauto.SETTINGS["ip_trigger_timeout"] = 0.01

    # Ensure the worker rebuilds its cache using the data above.
    background.request_ip_trigger_reload()
    background._ip_trigger_cache.clear()
    with background._ip_trigger_lock:
        background._ip_trigger_last_trigger.clear()

    dummy_exit = DummyExitEvent(waits=40)
    old_exit = homeauto.state.exit_event
    homeauto.state.exit_event = dummy_exit

    statuses = iter([True, True, False, False, False, True, True, True, False, True, True, True])

    def fake_ping(_ip: str, _timeout: float) -> bool:
        try:
            return next(statuses)
        except StopIteration:
            return False

    class FakeTime:
        def __init__(self) -> None:
            self.current = 0.0

        def time(self) -> float:
            self.current += 0.2
            return self.current

        def monotonic(self) -> float:
            self.current += 0.05
            return self.current

    fake_time = FakeTime()

    calls = []
    timers = []

    def fake_set(dev, value, *, force=False, actor="system"):
        dev["value"] = value
        calls.append((value, force, actor))

    def fake_add_timer(iface, pin, minutes, state, *, force=False):
        timers.append((iface, pin, minutes, state, force))

    monkeypatch.setitem(background.ip_trigger_worker.__globals__, "_ping_ip", fake_ping)
    monkeypatch.setitem(background.ip_trigger_worker.__globals__, "time", fake_time)
    monkeypatch.setitem(background._handle_ip_trigger.__globals__, "time", fake_time)
    monkeypatch.setitem(background.ip_trigger_worker.__globals__, "set_device_state", fake_set)
    monkeypatch.setitem(background.ip_trigger_worker.__globals__, "add_timer", fake_add_timer)
    monkeypatch.setitem(background._handle_ip_trigger.__globals__, "add_timer", fake_add_timer)
    monkeypatch.setitem(background._handle_ip_trigger.__globals__, "set_device_state", fake_set)

    try:
        background.ip_trigger_worker()
    finally:
        homeauto.state.exit_event = old_exit
        background._ip_trigger_cache.clear()
        with background._ip_trigger_lock:
            background._ip_trigger_last_trigger.clear()
        _cleanup()

    # First triggered transition should turn the relay off after grace period.
    assert calls.count((0, False, "ip_trigger")) == 1
    # Online transition fires once with a hold timer and respects schedule flags.
    assert calls.count((1, False, "ip_trigger")) == 1
    assert timers and timers[0][2] == 0.001
    assert timers[0][4] is False


def test_handle_ip_trigger_respects_schedule(monkeypatch):
    background = importlib.import_module("homeauto.background")

    device = {"interface": "gpio0", "pin": 1, "value": 0}
    action = {"state": 1, "force": True, "hold_minutes": 0.5, "hold_force": True}
    entry = {
        "id": 99,
        "name": "respect",
        "device": device,
        "actions": {True: action, False: None},
        "respect_schedule": True,
    }

    calls: list[tuple[int, bool, str]] = []
    timers: list[tuple[bool, float]] = []

    def fake_set(dev, value, *, force=False, actor="system"):
        dev["value"] = value
        calls.append((value, force, actor))

    def fake_add_timer(iface, pin, minutes, state, *, force=False):
        timers.append((force, minutes))

    monkeypatch.setitem(background._handle_ip_trigger.__globals__, "set_device_state", fake_set)
    monkeypatch.setitem(background._handle_ip_trigger.__globals__, "add_timer", fake_add_timer)

    with background._ip_trigger_lock:
        background._ip_trigger_last_trigger.clear()

    background._handle_ip_trigger(entry, True, 1.0)
    assert calls[-1] == (1, False, "ip_trigger")
    assert timers[-1] == (False, 0.5)

    entry["respect_schedule"] = False
    background._handle_ip_trigger(entry, True, 2.0)
    assert calls[-1] == (1, True, "ip_trigger")
    assert timers[-1] == (True, 0.5)


def test_handle_ip_trigger_custom_schedule_window(monkeypatch):
    background = importlib.import_module("homeauto.background")

    device = {"interface": "gpio1", "pin": 2, "value": 0}
    action = {"state": 1}
    schedule_rules = [
        "RRULE:FREQ=DAILY;BYHOUR=8;BYMINUTE=0=ON",
        "RRULE:FREQ=DAILY;BYHOUR=9;BYMINUTE=0=OFF",
    ]
    anchor = datetime(2023, 1, 1, 8, 30, tzinfo=homeauto.LOCAL_TZ)
    pseudo = {"schedule": schedule_rules}
    homeauto._parse_device_schedule(pseudo, anchor=anchor)

    entry = {
        "id": 321,
        "name": "scheduled",
        "device": device,
        "actions": {True: action, False: None},
        "respect_schedule": True,
        "schedule": schedule_rules,
        "schedule_objs": pseudo.get("schedule_objs", []),
    }

    calls: list[tuple[int, bool, str]] = []

    def fake_set(dev, value, *, force=False, actor="system"):
        dev["value"] = value
        calls.append((value, force, actor))

    monkeypatch.setitem(background._handle_ip_trigger.__globals__, "set_device_state", fake_set)

    with background._ip_trigger_lock:
        background._ip_trigger_last_trigger.clear()

    background._handle_ip_trigger(entry, True, anchor.timestamp())
    assert calls[-1] == (1, False, "ip_trigger")

    late = datetime(2023, 1, 1, 10, 0, tzinfo=homeauto.LOCAL_TZ)
    background._handle_ip_trigger(entry, True, late.timestamp())
    assert calls[-1] == (1, False, "ip_trigger")
    assert calls.count((1, False, "ip_trigger")) == 1


def test_trigger_schedule_supports_weekly_ranges(monkeypatch):
    background = importlib.import_module("homeauto.background")
    from homeauto.routes.ip_triggers.routes import _normalize_schedule_entries

    schedule_rules = _normalize_schedule_entries(
        [
            "Mon-Fri 07:30 -> ON",
            "Mon-Fri 19:45 -> OFF",
        ]
    )
    morning = datetime(2023, 1, 2, 8, 0, tzinfo=homeauto.LOCAL_TZ)  # Monday
    pseudo = {"schedule": schedule_rules}
    homeauto._parse_device_schedule(pseudo, anchor=morning)

    entry = {
        "id": 555,
        "name": "weekday-window",
        "device": {"interface": "gpio9", "pin": 9, "value": 0},
        "actions": {True: {"state": 1}, False: None},
        "respect_schedule": True,
        "schedule": schedule_rules,
        "schedule_objs": pseudo.get("schedule_objs", []),
    }

    assert background._schedule_allows_trigger(entry, morning.timestamp())

    evening = datetime(2023, 1, 2, 21, 0, tzinfo=homeauto.LOCAL_TZ)
    assert not background._schedule_allows_trigger(entry, evening.timestamp())


def test_normalize_schedule_entries_accepts_day_ranges():
    from homeauto.routes.ip_triggers.routes import _normalize_schedule_entries

    normalized = _normalize_schedule_entries(
        ["Sat,Sun 10:15 -> OFF", "Fri-Mon 22:30 -> ON"],
    )

    assert normalized[0].startswith(
        "RRULE:FREQ=WEEKLY;BYDAY=SA,SU;BYHOUR=10;BYMINUTE=15=OFF"
    )
    # Fri-Mon should wrap around the week and deduplicate day entries.
    assert normalized[1].startswith(
        "RRULE:FREQ=WEEKLY;BYDAY=FR,SA,SU,MO;BYHOUR=22;BYMINUTE=30=ON"
    )


def test_handle_ip_trigger_runs_sequence(monkeypatch):
    background = importlib.import_module("homeauto.background")

    _cleanup()
    monkeypatch.setattr(homeauto, "SEQUENCES", [])
    homeauto.SEQUENCES.append({"name": "Party Mode", "moves": []})

    entry = {
        "id": 1234,
        "name": "sequence-only",
        "device": {"interface": "gpio0", "pin": 7, "value": 0},
        "actions": {True: {"sequence": "Party Mode"}, False: None},
        "respect_schedule": True,
    }

    calls = []

    def fake_run_sequence(seq):
        calls.append(seq)

    class ImmediateThread:
        def __init__(self, *, target=None, args=(), kwargs=None, daemon=None):
            self._target = target
            self._args = args
            self._kwargs = kwargs or {}

        def start(self):
            if self._target:
                self._target(*self._args, **self._kwargs)

    monkeypatch.setattr(background, "run_sequence", fake_run_sequence)
    monkeypatch.setattr(background.threading, "Thread", ImmediateThread)

    with background._ip_trigger_lock:
        background._ip_trigger_last_trigger.clear()

    background._handle_ip_trigger(entry, True, 3.0)

    assert calls and calls[0].get("name") == "Party Mode"
    with background._ip_trigger_lock:
        assert background._ip_trigger_last_trigger[(entry["id"], True)] == 3.0
        background._ip_trigger_last_trigger.clear()


def test_build_ip_trigger_cache_prefers_trigger_schedule_over_master():
    background = importlib.import_module("homeauto.background")

    _cleanup()
    homeauto.DEVICES.append(
        {"id": 5, "interface": "gpio0", "pin": 5, "type": "relay", "name": "Desk", "value": 0}
    )
    homeauto.SETTINGS["ip_trigger_master_schedule_enabled"] = True
    homeauto.SETTINGS["ip_trigger_master_schedule"] = [
        "RRULE:FREQ=WEEKLY;BYDAY=MO;BYHOUR=6;BYMINUTE=0=ON",
    ]
    homeauto.IP_TRIGGERS.append(
        {
            "id": 500,
            "name": "desk-badge",
            "ip_address": "198.51.100.5",
            "device_id": 5,
            "online_action": {"state": 1},
            "offline_action": {"state": 0},
            "schedule": [
                "RRULE:FREQ=WEEKLY;BYDAY=TU;BYHOUR=9;BYMINUTE=0=ON",
            ],
        }
    )

    cache = background._build_ip_trigger_cache()
    assert cache
    entry = cache["198.51.100.5"][0]
    assert entry["schedule"] == [
        "RRULE:FREQ=WEEKLY;BYDAY=TU;BYHOUR=9;BYMINUTE=0=ON",
    ]

    _cleanup()

def test_ip_trigger_presence_snapshot():
    background = importlib.import_module("homeauto.background")

    _cleanup()
    homeauto.DEVICES.append(
        {"id": 7, "interface": "gpio0", "pin": 3, "type": "relay", "name": "lamp", "value": 0}
    )
    homeauto.IP_TRIGGERS.append(
        {
            "id": 77,
            "name": "Badge",
            "label": "Atrium",
            "ip_address": "203.0.113.9",
            "device_id": 7,
            "online_action": {"state": 1},
            "offline_action": {"state": 0},
        }
    )

    cache = background._build_ip_trigger_cache()
    assert cache
    entry = next(iter(cache.values()))[0]

    background._sync_ip_trigger_presence(entry, None, 0.0)
    rows = background.get_ip_trigger_presence_snapshot()
    assert rows and rows[0]["label"] == "Atrium"
    assert rows[0]["online"] is None

    background._sync_ip_trigger_presence(entry, True, 10.0)
    rows = background.get_ip_trigger_presence_snapshot()
    assert rows[0]["online"] is True
    assert rows[0]["last_change"].endswith("+00:00")

    background._sync_ip_trigger_presence(entry, False, 20.0)
    rows = background.get_ip_trigger_presence_snapshot()
    assert rows[0]["online"] is False
    assert rows[0]["display_name"] == "Atrium"

    _cleanup()


def test_notify_ip_triggers_updated(monkeypatch):
    background = importlib.import_module("homeauto.background")

    called = []

    def fake_request() -> None:
        called.append(True)

    monkeypatch.setattr(background, "request_ip_trigger_reload", fake_request)

    homeauto.notify_ip_triggers_updated()

    assert called


def test_import_config_populates_ip_triggers(monkeypatch):
    monkeypatch.setattr(homeauto.core, "setup_pins", lambda: None)
    monkeypatch.setattr(homeauto.core, "_build_schedule_heap", lambda: None)

    notifications = []

    def fake_notify() -> None:
        notifications.append(True)

    monkeypatch.setattr(homeauto.core, "notify_ip_triggers_updated", fake_notify)

    _cleanup()

    config = {
        "interfaces": {},
        "devices": [],
        "settings": {"timezone": "UTC"},
        "categories": [],
        "ip_triggers": [
            {
                "name": "Ping sensor",
                "label": "Ping",
                "ip_address": "192.0.2.10",
                "device_id": 123,
                "online_action": {"state": 1},
                "offline_action": {"state": 0},
            }
        ],
    }

    homeauto.core.import_config(config)

    assert homeauto.IP_TRIGGERS
    assert homeauto.IP_TRIGGERS[0]["ip_address"] == "192.0.2.10"
    assert notifications

    _cleanup()


def test_precedence_blocks_when_master_schedule_inactive():
    background = importlib.import_module("homeauto.background")

    now = datetime(2023, 1, 1, 12, 0, tzinfo=homeauto.LOCAL_TZ)
    pseudo = {
        "schedule": ["RRULE:FREQ=DAILY;BYHOUR=23;BYMINUTE=0=ON"],
    }
    homeauto._parse_device_schedule(pseudo, anchor=now)

    entry = {
        "id": 901,
        "name": "master-block",
        "device": {"interface": "gpio0", "pin": 1, "value": 0},
        "actions": {True: {"state": 1}, False: {"state": 0}},
        "schedule": [],
        "schedule_objs": [],
        "master_schedule_enabled": True,
        "master_schedule": pseudo["schedule"],
        "master_schedule_objs": pseudo.get("schedule_objs", []),
        "respect_schedule": True,
    }

    decision = background._evaluate_ip_trigger_precedence(entry, True, now.timestamp())

    assert decision["executed"] is False
    assert decision["reason_code"] == "master_schedule_inactive"


def test_handle_ip_trigger_records_reason_metadata(monkeypatch):
    background = importlib.import_module("homeauto.background")

    _cleanup()
    device = {"interface": "gpio0", "pin": 4, "value": 0}
    entry = {
        "id": 902,
        "name": "decision-meta",
        "label": "Decision",
        "ip_address": "203.0.113.44",
        "device": device,
        "actions": {True: {"state": 1}, False: None},
        "respect_schedule": True,
        "schedule": [],
    }

    def fake_set(dev, value, *, force=False, actor="system"):
        dev["value"] = value

    monkeypatch.setitem(background._handle_ip_trigger.__globals__, "set_device_state", fake_set)

    background._prime_ip_trigger_presence(entry)
    background._handle_ip_trigger(entry, True, 42.0)

    rows = background.get_ip_trigger_presence_snapshot()
    row = next(r for r in rows if r["id"] == 902)
    assert row["last_decision"]["executed"] is True
    assert row["last_decision"]["reason_code"] == "execute"

    history = background.get_ip_trigger_presence_history(902)
    assert history["last_decision"]["reason_code"] == "execute"

    _cleanup()


def test_resolve_active_profile_name_strict_window_conflict_returns_none(monkeypatch):
    background = importlib.import_module("homeauto.background")

    _cleanup()
    homeauto.SETTINGS["ip_trigger_profile_windows_named"] = [
        {"profile": "Home", "windows": [{"start": "09:00", "end": "12:00"}]},
        {"profile": "Away", "windows": [{"start": "11:00", "end": "13:00"}]},
    ]

    fake_now = datetime(2025, 1, 1, 11, 30, tzinfo=homeauto.LOCAL_TZ)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return fake_now.replace(tzinfo=None)
            return fake_now.astimezone(tz)

        @classmethod
        def fromisoformat(cls, value):
            return datetime.fromisoformat(value)

        @classmethod
        def strptime(cls, value, fmt):
            return datetime.strptime(value, fmt)

    monkeypatch.setattr(background, "datetime", FrozenDateTime)

    assert background._resolve_active_profile_name() is None


def test_resolve_active_profile_name_uses_active_window_when_single_match(monkeypatch):
    background = importlib.import_module("homeauto.background")

    _cleanup()
    homeauto.SETTINGS["ip_trigger_profile_windows_named"] = [
        {"profile": "Home", "windows": [{"start": "09:00", "end": "12:00"}]},
        {"profile": "Away", "windows": [{"start": "12:00", "end": "14:00"}]},
    ]

    fake_now = datetime(2025, 1, 1, 9, 30, tzinfo=homeauto.LOCAL_TZ)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return fake_now.replace(tzinfo=None)
            return fake_now.astimezone(tz)

        @classmethod
        def fromisoformat(cls, value):
            return datetime.fromisoformat(value)

        @classmethod
        def strptime(cls, value, fmt):
            return datetime.strptime(value, fmt)

    monkeypatch.setattr(background, "datetime", FrozenDateTime)

    assert background._resolve_active_profile_name() == "home"
