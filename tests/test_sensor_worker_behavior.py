import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import queue

import homeauto
import pytest


class DummyEvent:
    """Event-like object to control sensor_worker loops deterministically."""

    def __init__(self, loops: int):
        # sensor_worker calls state.exit_event.wait twice per loop
        self._remaining_waits = loops * 2

    def is_set(self) -> bool:
        return self._remaining_waits <= 0

    def wait(self, _timeout: float) -> None:  # pragma: no cover - trivial
        self._remaining_waits -= 1

    def set(self) -> None:  # pragma: no cover - trivial
        self._remaining_waits = 0


def _cleanup():
    homeauto.DEVICES.clear()
    homeauto.INTERFACES.clear()
    homeauto.CATEGORIES.clear()
    homeauto.SETTINGS.clear()
    # Ensure no residual pin states bleed between tests.
    homeauto.PIN_STATE.clear()
    # Drain any pending sensor rearm requests queued during tests.
    try:
        while True:
            homeauto.state.sensor_rearm_queue.get_nowait()
    except queue.Empty:
        pass


def test_binary_sensor_ignores_touch_thresholds():
    """Binary sensors should ignore global touch thresholds settings."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.SETTINGS["touch_on_threshold"] = 0.9
    homeauto.SETTINGS["touch_off_threshold"] = 0.8
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "button",
            "debounce": 0,
            "enabled": True,
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    reads = iter([0, 1, 0])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 0
        return {pins[0]: val}

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(3)

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    assert [evt["data"]["value"] for evt in captured] == [0, 1, 0]


def test_sensor_threshold_setting():
    """Sensors should respect the sensor_threshold setting."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.SETTINGS["sensor_threshold"] = 0.5
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "button",
            "debounce": 0,
            "enabled": True,
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    reads = iter([0.4, 0.6])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 0
        return {pins[0]: val}

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(3)

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    assert [evt["data"]["value"] for evt in captured] == [0, 1, 0]


def test_sensor_ema_filters_noise():
    """EMA filtering should suppress brief spikes for sensors."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "button",
            "touch_on_threshold": 0.5,
            "touch_off_threshold": 0.4,
            "debounce": 0,
            "enabled": True,
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    reads = iter([0, 1, 0, 0])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 0
        return {pins[0]: val}

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(4)

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    assert captured, "Expected initial state event"
    assert all(evt["data"]["value"] == 0 for evt in captured)


def test_sensor_failure_event():
    """Sensor worker should mark failed sensors and emit a change event."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "button",
            "debounce": 0,
            "enabled": True,
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    def fake_read(iface, pins):
        return {pins[0]: None}

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(1)

    try:
        worker()
        failed = homeauto.DEVICES[0].get("failed")
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    assert captured and captured[0]["data"]["value"] is None
    assert failed is True


def test_debounce_prevents_rapid_toggle():
    """Debounce timing should prevent rapid toggles from producing events."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "button",
            "touch_on_threshold": 0.5,
            "touch_off_threshold": 0.4,
            "debounce": 0.5,
            "enabled": True,
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    reads = iter([0, 1, 1, 1, 0, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 1
        return {pins[0]: val}

    times = iter([0.0, 0.1, 0.6, 1.2, 1.3, 1.35, 2.0])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:  # pragma: no cover - defensive
                self.last += 1.0
            return self.last

        def sleep(self, _duration: float) -> None:  # pragma: no cover - trivial
            """No-op sleep to satisfy sensor worker calls."""
            
    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(7)
    worker.__globals__["time"] = fake_time

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    # The worker emits an initial event representing the starting state.
    # Ignore that when verifying debounce behavior.
    assert [evt["data"]["value"] for evt in captured][1:] == [1]


def test_default_sensor_debounce_applied():
    """Sensors without device debounce use the global ``sensor_debounce``."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.SETTINGS["sensor_debounce"] = 0.5
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "button",
            "touch_on_threshold": 0.5,
            "touch_off_threshold": 0.4,
            "enabled": True,
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    reads = iter([0, 1, 1, 1, 0, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 1
        return {pins[0]: val}

    times = iter([0.0, 0.1, 0.6, 1.2, 1.3, 1.35, 2.0])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:  # pragma: no cover - defensive
                self.last += 1.0
            return self.last

        def sleep(self, _duration: float) -> None:  # pragma: no cover - trivial
            """No-op sleep to satisfy sensor worker calls."""

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(7)
    worker.__globals__["time"] = fake_time

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    # The worker emits an initial event representing the starting state.
    # Ignore that when verifying debounce behavior.
    assert [evt["data"]["value"] for evt in captured][1:] == [1]


def test_invalid_debounce_uses_touch_setting():
    """Touch sensors with invalid debounce fall back to global setting."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.SETTINGS["touch_debounce"] = 0.2
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "touch",
            "debounce": "",
            "enabled": True,
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    reads = iter([0, 1, 1, 0, 0, 0, 0, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 0
        return {pins[0]: val}

    times = iter([0.0, 0.1, 0.6, 0.7, 0.8, 0.91, 1.12, 1.13, 1.35, 1.4])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:  # pragma: no cover - defensive
                self.last += 1.0
            return self.last

        def sleep(self, _duration: float) -> None:  # pragma: no cover - trivial
            """No-op sleep to satisfy sensor worker calls."""

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(10)
    worker.__globals__["time"] = fake_time

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    assert [evt["data"]["value"] for evt in captured] == [0, 1, 0, 1]


def test_timerless_short_trigger_executes_once():
    """A held sensor with a timer-less short_trigger should fire only once."""
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append(
        {"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"}
    )
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers": [{"interface": "gpio0", "pin": 1, "action": "on"}],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append(val)

    reads = iter([0, 1, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 1
        return {pins[0]: val}

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_set = worker.__globals__["set_device_state"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(5)
    worker.__globals__["set_device_state"] = fake_set

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["set_device_state"] = old_set
        _cleanup()

    assert captured == [1]


def test_sensor_inactive_triggers_fire():
    """Sensors execute dedicated inactive trigger lists when returning to 0."""

    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append(
        {"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"}
    )
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers_on": [{"interface": "gpio0", "pin": 1, "action": "on"}],
            "short_triggers_off": [{"interface": "gpio0", "pin": 1, "action": "off"}],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured: list[int] = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append(val)

    reads = iter([0, 1, 1, 0, 0])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 0
        return {pins[0]: val}

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_set = worker.__globals__["set_device_state"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(5)
    worker.__globals__["set_device_state"] = fake_set

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["set_device_state"] = old_set
        _cleanup()

    assert captured == [1, 0]


def test_sensor_legacy_short_triggers_do_not_fire_on_release():
    """Legacy ``short_triggers`` should fire only for the active sensor edge."""

    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append(
        {"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"}
    )
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers": [{"interface": "gpio0", "pin": 1, "action": "on"}],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured: list[int] = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append(val)

    reads = iter([0, 1, 0, 0])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 0
        return {pins[0]: val}

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_set = worker.__globals__["set_device_state"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(4)
    worker.__globals__["set_device_state"] = fake_set

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["set_device_state"] = old_set
        _cleanup()

    assert captured == [1]


def test_timed_short_trigger_emits_single_change_event():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.SETTINGS["poll_interval"] = 0.01
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append(
        {"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"}
    )
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers": [
                {"interface": "gpio0", "pin": 1, "action": "on", "timer": 0.001}
            ],
        }
    )
    homeauto.CATEGORIES.append("all")

    events = []
    timers = []

    def fake_queue(evt):
        events.append(evt)

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force))

    reads = iter([0, 1, 1, 1, 1, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 1
        return {pins[0]: val}

    times = iter([0.0, 0.01, 0.02, 0.03, 0.05, 0.065, 0.075, 0.085])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:  # pragma: no cover - defensive
                self.last += 0.1
            return self.last

        def sleep(self, _duration: float) -> None:  # pragma: no cover - trivial
            """No-op sleep to satisfy sensor worker calls."""

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    old_queue = homeauto.scheduler.queue_event
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(8)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer
    homeauto.scheduler.queue_event = fake_queue

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    presses = [
        evt for evt in events if evt["event"] == "change" and evt["data"]["value"] == 1
    ]
    assert len(presses) == 1
    assert len(timers) > 1


def test_sensor_worker_handles_interface_read_error():
    """Worker should continue polling other interfaces if one read fails."""
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.SETTINGS["poll_interval"] = 0
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.INTERFACES["gpio1"] = {"type": "GPIO"}
    homeauto.DEVICES.extend(
        [
            {
                "interface": "gpio0",
                "pin": 1,
                "type": "sensor",
                "sensor_type": "button",
                "debounce": 0,
                "enabled": True,
            },
            {
                "interface": "gpio1",
                "pin": 2,
                "type": "sensor",
                "sensor_type": "button",
                "debounce": 0,
                "enabled": True,
            },
        ]
    )
    homeauto.CATEGORIES.append("all")

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    reads0 = iter([0, 1])

    def fake_read(iface, pins):
        if iface == "gpio0":
            try:
                val = next(reads0)
            except StopIteration:  # pragma: no cover - defensive
                val = 1
            return {pins[0]: val}
        raise RuntimeError("boom")

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(2)

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    assert any(
        evt["event"] == "change"
        and evt["data"].get("interface") == "gpio0"
        and evt["data"].get("value") == 1
        for evt in captured
    )
    assert any(
        evt["event"] == "error" and evt["data"].get("interface") == "gpio1"
        for evt in captured
    )


def test_sensor_does_not_rearm_without_force_flag():
    """Self-reporting sensors should not retrigger when relays unlock."""

    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.CATEGORIES.append("all")

    relay = {
        "interface": "gpio0",
        "pin": 0,
        "type": "relay",
        "name": "Lock",
        "value": 0,
        "enabled": True,
        "short_triggers": [],
    }
    sensor = {
        "interface": "gpio0",
        "pin": 1,
        "type": "sensor",
        "sensor_type": "break",
        "debounce": 0,
        "enabled": True,
        "short_triggers": ["gpio0:0:on"],
    }
    homeauto.DEVICES.extend([relay, sensor])

    worker = homeauto.sensor_worker
    captured: list[dict] = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    def fake_write(dev, val):
        dev["value"] = int(val)
        homeauto.PIN_STATE[(dev["interface"], dev["pin"])] = int(val)

    old_write_worker = worker.__globals__["write_pin"]
    old_write_core = homeauto.write_pin
    worker.__globals__["write_pin"] = fake_write
    homeauto.write_pin = fake_write

    call_count = 0
    unlocked = False

    def fake_read(iface, pins):
        nonlocal call_count, unlocked
        call_count += 1
        if call_count == 1:
            return {pins[0]: 0}
        if call_count == 3 and not unlocked:
            homeauto.set_device_state(relay, 0, actor="test")
            unlocked = True
        return {pins[0]: 1}

    old_read = worker.__globals__["read_pins"]
    worker.__globals__["read_pins"] = fake_read
    old_exit = homeauto.state.exit_event
    homeauto.state.exit_event = DummyEvent(4)

    relay_events: list[dict] = []
    final_state: int | None = None

    try:
        worker()
        final_state = homeauto.PIN_STATE.get((relay["interface"], relay["pin"]))
        relay_events = [
            evt
            for evt in captured
            if evt["event"] == "change"
            and evt["data"].get("interface") == "gpio0"
            and evt["data"].get("pin") == 0
        ]
    finally:
        worker.__globals__["read_pins"] = old_read
        worker.__globals__["write_pin"] = old_write_worker
        homeauto.write_pin = old_write_core
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    values = [evt["data"]["value"] for evt in relay_events]
    assert values.count(1) == 1
    assert values[-1] == 0
    assert final_state == 0


def test_sensor_rearms_after_external_unlock():
    """Sensors marked force_rearm retrigger when relays unlock without movement."""

    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.CATEGORIES.append("all")

    relay = {
        "interface": "gpio0",
        "pin": 0,
        "type": "relay",
        "name": "Lock",
        "value": 0,
        "enabled": True,
        "short_triggers": [],
    }
    sensor = {
        "interface": "gpio0",
        "pin": 1,
        "type": "sensor",
        "sensor_type": "break",
        "debounce": 0,
        "enabled": True,
        "short_triggers": ["gpio0:0:on"],
        "force_rearm": True,
    }
    homeauto.DEVICES.extend([relay, sensor])

    worker = homeauto.sensor_worker
    captured: list[dict] = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    def fake_write(dev, val):
        dev["value"] = int(val)
        homeauto.PIN_STATE[(dev["interface"], dev["pin"])] = int(val)

    old_write_worker = worker.__globals__["write_pin"]
    old_write_core = homeauto.write_pin
    worker.__globals__["write_pin"] = fake_write
    homeauto.write_pin = fake_write

    call_count = 0
    unlocked = False

    def fake_read(iface, pins):
        nonlocal call_count, unlocked
        call_count += 1
        if call_count == 1:
            return {pins[0]: 0}
        if call_count == 3 and not unlocked:
            homeauto.set_device_state(relay, 0, actor="test")
            unlocked = True
        return {pins[0]: 1}

    old_read = worker.__globals__["read_pins"]
    worker.__globals__["read_pins"] = fake_read
    old_exit = homeauto.state.exit_event
    homeauto.state.exit_event = DummyEvent(4)

    relay_events: list[dict] = []
    final_state: int | None = None

    try:
        worker()
        final_state = homeauto.PIN_STATE.get((relay["interface"], relay["pin"]))
        relay_events = [
            evt
            for evt in captured
            if evt["event"] == "change"
            and evt["data"].get("interface") == "gpio0"
            and evt["data"].get("pin") == 0
        ]
    finally:
        worker.__globals__["read_pins"] = old_read
        worker.__globals__["write_pin"] = old_write_worker
        homeauto.write_pin = old_write_core
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    values = [evt["data"]["value"] for evt in relay_events]
    assert values.count(1) == 2
    assert values[-1] == 1
    assert final_state == 1


def test_sensor_rearm_respects_debounce():
    """Rearmed sensors should still honor their configured debounce."""

    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.CATEGORIES.append("all")

    relay = {
        "interface": "gpio0",
        "pin": 0,
        "type": "relay",
        "name": "Lock",
        "value": 0,
        "enabled": True,
        "short_triggers": [],
    }
    sensor = {
        "interface": "gpio0",
        "pin": 1,
        "type": "sensor",
        "sensor_type": "break",
        "debounce": 0.5,
        "enabled": True,
        "short_triggers": ["gpio0:0:on"],
        "force_rearm": True,
    }
    homeauto.DEVICES.extend([relay, sensor])

    class FakeTime:
        def __init__(self) -> None:
            self.current = 1000.0

        def time(self) -> float:
            return self.current

        def sleep(self, seconds: float) -> None:  # pragma: no cover - trivial
            self.current += seconds

    fake_time = FakeTime()

    worker = homeauto.sensor_worker
    captured: list[tuple[dict, float]] = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append((evt, fake_time.time()))

    def fake_write(dev, val):
        dev["value"] = int(val)
        homeauto.PIN_STATE[(dev["interface"], dev["pin"])] = int(val)

    old_write_worker = worker.__globals__["write_pin"]
    old_write_core = homeauto.write_pin
    worker.__globals__["write_pin"] = fake_write
    homeauto.write_pin = fake_write

    call_count = 0
    unlocked = False
    unlock_time: float | None = None

    def fake_read(iface, pins):
        nonlocal call_count, unlocked, unlock_time
        call_count += 1
        if call_count == 1:
            return {pins[0]: 0}
        if call_count == 3 and not unlocked:
            unlock_time = fake_time.time()
            homeauto.set_device_state(relay, 0, actor="test")
            unlocked = True
        return {pins[0]: 1}

    old_read = worker.__globals__["read_pins"]
    worker.__globals__["read_pins"] = fake_read
    old_exit = homeauto.state.exit_event
    homeauto.state.exit_event = DummyEvent(60)

    old_time = worker.__globals__["time"]
    worker.__globals__["time"] = fake_time

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        worker.__globals__["write_pin"] = old_write_worker
        worker.__globals__["time"] = old_time
        homeauto.write_pin = old_write_core
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    assert unlock_time is not None
    rearm_events = [
        ts
        for (evt, ts) in captured
        if evt["event"] == "change"
        and evt["data"].get("interface") == "gpio0"
        and evt["data"].get("pin") == 0
        and evt["data"].get("value") == 1
    ]
    assert rearm_events, "Expected relay to re-lock after sensor rearm"
    rearm_time = rearm_events[-1]
    assert rearm_time - unlock_time >= sensor["debounce"]


def test_touch_rearm_waits_for_release():
    """Touch sensors should not retrigger while still pressed after rearming."""

    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.CATEGORIES.append("all")

    relay = {
        "interface": "gpio0",
        "pin": 0,
        "type": "relay",
        "name": "Light",
        "value": 0,
        "enabled": True,
        "short_triggers": [],
    }
    touch = {
        "interface": "gpio0",
        "pin": 1,
        "type": "touch",
        "debounce": 0,
        "enabled": True,
        "short_triggers": ["gpio0:0:toggle"],
    }
    homeauto.DEVICES.extend([relay, touch])

    class FakeTime:
        def __init__(self) -> None:
            self.current = 1000.0

        def time(self) -> float:
            return self.current

        def sleep(self, seconds: float) -> None:  # pragma: no cover - trivial
            self.current += seconds

    worker = homeauto.sensor_worker
    fake_time = FakeTime()

    captured: list[dict] = []
    unlocked = False

    def capture(evt: dict) -> None:
        nonlocal unlocked
        captured.append(evt)
        if (
            not unlocked
            and evt.get("event") == "change"
            and evt["data"].get("interface") == "gpio0"
            and evt["data"].get("pin") == 0
            and evt["data"].get("value") in (1, True)
        ):
            unlocked = True
            homeauto.set_device_state(relay, 0, actor="test")

    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = capture

    def fake_write(dev, val):
        dev["value"] = int(val)
        homeauto.PIN_STATE[(dev["interface"], dev["pin"])] = int(val)

    old_write_worker = worker.__globals__["write_pin"]
    old_write_core = homeauto.write_pin
    worker.__globals__["write_pin"] = fake_write
    homeauto.write_pin = fake_write

    old_time = worker.__globals__["time"]
    worker.__globals__["time"] = fake_time

    call_count = 0
    release_call = 40

    def fake_read(iface, pins):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return {pins[0]: 0}
        if call_count < release_call:
            return {pins[0]: 1}
        return {pins[0]: 0}

    old_read = worker.__globals__["read_pins"]
    worker.__globals__["read_pins"] = fake_read

    old_exit = homeauto.state.exit_event
    homeauto.state.exit_event = DummyEvent(60)

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        worker.__globals__["write_pin"] = old_write_worker
        worker.__globals__["time"] = old_time
        homeauto.write_pin = old_write_core
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    relay_events = [
        evt
        for evt in captured
        if evt["event"] == "change"
        and evt["data"].get("interface") == "gpio0"
        and evt["data"].get("pin") == 0
    ]
    values = [evt["data"]["value"] for evt in relay_events]
    assert unlocked, "Expected relay unlock to trigger rearm"
    assert relay["value"] == 0, values
    assert values.count(1) == 1
    assert values[-1] == 0


def test_touch_timer_unlock_does_not_rearm_while_still_pressed():
    """Timer-driven OFF should not rearm touch input into immediate ON loops."""

    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.CATEGORIES.append("all")

    relay = {
        "interface": "gpio0",
        "pin": 0,
        "type": "relay",
        "name": "Light",
        "value": 0,
        "enabled": True,
        "short_triggers": [],
    }
    touch = {
        "interface": "gpio0",
        "pin": 1,
        "type": "touch",
        "debounce": 0,
        "enabled": True,
        "short_triggers": ["gpio0:0:toggle"],
    }
    homeauto.DEVICES.extend([relay, touch])

    worker = homeauto.sensor_worker

    class FakeTime:
        def __init__(self) -> None:
            self.current = 1000.0

        def time(self) -> float:
            return self.current

        def sleep(self, seconds: float) -> None:  # pragma: no cover - trivial
            self.current += seconds

    fake_time = FakeTime()

    captured: list[dict] = []
    simulated_timer_off = False

    def capture(evt: dict) -> None:
        nonlocal simulated_timer_off
        captured.append(evt)
        if (
            not simulated_timer_off
            and evt.get("event") == "change"
            and evt["data"].get("interface") == "gpio0"
            and evt["data"].get("pin") == 0
            and evt["data"].get("value") in (1, True)
        ):
            simulated_timer_off = True
            homeauto.set_device_state(relay, 0, actor="timer_worker")

    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = capture

    def fake_write(dev, val):
        dev["value"] = int(val)
        homeauto.PIN_STATE[(dev["interface"], dev["pin"])] = int(val)

    old_write_worker = worker.__globals__["write_pin"]
    old_write_core = homeauto.write_pin
    worker.__globals__["write_pin"] = fake_write
    homeauto.write_pin = fake_write

    old_time = worker.__globals__["time"]
    worker.__globals__["time"] = fake_time

    call_count = 0
    release_call = 40

    def fake_read(iface, pins):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return {pins[0]: 0}
        if call_count < release_call:
            return {pins[0]: 1}
        return {pins[0]: 0}

    old_read = worker.__globals__["read_pins"]
    worker.__globals__["read_pins"] = fake_read

    old_exit = homeauto.state.exit_event
    homeauto.state.exit_event = DummyEvent(60)

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        worker.__globals__["write_pin"] = old_write_worker
        worker.__globals__["time"] = old_time
        homeauto.write_pin = old_write_core
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    relay_events = [
        evt
        for evt in captured
        if evt["event"] == "change"
        and evt["data"].get("interface") == "gpio0"
        and evt["data"].get("pin") == 0
    ]
    values = [evt["data"]["value"] for evt in relay_events]
    assert simulated_timer_off, "Expected simulated timer off after touch-triggered on"
    assert relay["value"] == 0, values
    # One ON from initial touch press, one OFF from timer_worker, no rearm ON loop.
    assert values.count(1) == 1
    assert values.count(0) >= 1
    assert values[-1] == 0


def test_sensor_debounce_ignores_quick_double_pulse():
    """A bounce pattern inside debounce should emit only one press event."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.SETTINGS["poll_interval"] = 0.01
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "button",
            "debounce": 0.03,
            "enabled": True,
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    reads = iter([0, 1, 0, 1, 1, 1, 1, 1, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:  # pragma: no cover - defensive
            val = 1
        return {pins[0]: val}

    class FakeTime:
        def __init__(self):
            self.now = 0.0

        def time(self):
            self.now += 0.01
            return self.now

        def sleep(self, seconds):
            self.now += max(float(seconds), 0.0)

        def monotonic(self):
            self.now += 0.01
            return self.now

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    worker.__globals__["read_pins"] = fake_read
    worker.__globals__["time"] = FakeTime()
    homeauto.state.exit_event = DummyEvent(20)

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    assert [evt["data"]["value"] for evt in captured] == [0, 1]
