import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


class DummyEvent:
    def __init__(self, loops: int):
        self._remaining_waits = loops * 2

    def is_set(self) -> bool:
        return self._remaining_waits <= 0

    def wait(self, _timeout: float) -> None:
        self._remaining_waits -= 1

    def set(self) -> None:
        self._remaining_waits = 0


def _cleanup():
    homeauto.DEVICES.clear()
    homeauto.INTERFACES.clear()
    homeauto.CATEGORIES.clear()
    homeauto.SETTINGS.clear()
    homeauto.TIMERS.clear()


def test_sensor_trigger_timer():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"})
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

    captured = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append(val)

    timers = []

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force))

    reads = iter([0, 1, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:
            val = 1
        return {pins[0]: val}

    times = iter([0.0, 0.01, 0.02, 0.03, 0.04])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:
                self.last += 0.1
            return self.last

        def sleep(self, _):
            pass

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(5)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        _cleanup()

    assert captured
    assert timers and timers[0][2] == 0.001


def test_sensor_on_trigger_dedupes_identical_state_without_force_rearm():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1", "value": 0})
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers_on": [
                {"interface": "gpio0", "pin": 1, "action": "on"}
            ],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = int(val)
        captured.append(int(val))

    reads = iter([0, 1, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:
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


def test_force_rearm_sensor_off_action_dedupes_when_relay_already_off():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1", "value": 0})
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "touch",
            "debounce": 0,
            "enabled": True,
            "short_triggers": [
                {"interface": "gpio0", "pin": 1, "action": "off"}
            ],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = int(val)
        captured.append((int(val), bool(force), actor))

    reads = iter([0, 1, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:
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

    assert captured == []


def test_sensor_cooldown_retrigger():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.SETTINGS['poll_interval'] = 0.01
    homeauto.SETTINGS['cooldown_retrigger_window'] = 0.05
    homeauto.SETTINGS['cooldown_retrigger_interval'] = 0
    start_time = 0.01
    trig_minutes = 0.001
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"})
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers_on": [
                {"interface": "gpio0", "pin": 1, "action": "on", "timer": trig_minutes}
            ],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append(val)

    timers = []

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force, fake_time.last))

    reads = iter([0, 1, 1, 0, 0, 1, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:
            val = 1
        return {pins[0]: val}

    times = iter([
        0.0,
        start_time,
        start_time + 0.01,
        start_time + 0.02,
        start_time + 0.03,
        start_time + 0.04,
        start_time + 0.05,
        start_time + 0.06,
        start_time + 0.07,
        start_time + 0.08,
    ])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:
                self.last += 0.1
            return self.last

        def sleep(self, _):
            pass

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(10)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer

    poll_interval = homeauto.SETTINGS['poll_interval']
    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        _cleanup()

    assert len(timers) > 1
    assert all(t[2] == trig_minutes for t in timers)
    expected_deadline = start_time + trig_minutes * 60 - poll_interval
    assert timers[1][5] < expected_deadline
    assert 0 not in captured


def test_sensor_cooldown_retrigger_requires_recent_activity():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.SETTINGS['poll_interval'] = 0.01
    homeauto.SETTINGS['cooldown_retrigger_window'] = 0.05
    homeauto.SETTINGS['cooldown_retrigger_interval'] = 0
    start_time = 0.01
    trig_minutes = 0.001
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"})
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers_on": [
                {"interface": "gpio0", "pin": 1, "action": "on", "timer": trig_minutes}
            ],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured: list[tuple[float, int]] = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append((fake_time.last, val))

    timers: list[tuple] = []

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force, fake_time.last))

    reads = iter([0, 1, 1, 1, 1, 1, 1, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:
            val = 1
        return {pins[0]: val}

    times = iter([
        0.0,
        start_time,
        start_time + 0.01,
        start_time + 0.02,
        start_time + 0.03,
        start_time + 0.04,
        start_time + 0.05,
        start_time + 0.06,
        start_time + 0.07,
        start_time + 0.08,
        start_time + 0.09,
        start_time + 0.1,
    ])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:
                self.last += 0.1
            return self.last

        def sleep(self, _):
            pass

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(12)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        _cleanup()

    assert captured and captured[0][1] == 1
    assert len(timers) == 1


def test_sensor_cooldown_retrigger_skips_duplicate_writes():
    """Extending timers should not rewrite relays already at the target state."""

    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.SETTINGS['poll_interval'] = 0.01
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1", "value": 0})
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers_on": [
                {"interface": "gpio0", "pin": 1, "action": "on", "timer": 0.001}
            ],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured: list[tuple[float, int]] = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append((fake_time.last, val))

    timers: list[tuple] = []

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force, fake_time.last))

    reads = iter([0, 1, 1, 0, 0, 1, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:
            val = 1
        return {pins[0]: val}

    times = iter([0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:
                self.last += 0.1
            return self.last

        def sleep(self, _):
            pass

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(10)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        _cleanup()

    assert len(captured) == 1
    assert captured[0][1] == 1
    assert len(timers) > 1
    assert all(t[2] == 0.001 for t in timers)


def test_sensor_cooldown_timer_expires_without_retriggering():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.SETTINGS['poll_interval'] = 0.01
    trig_minutes = 0.001
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"})
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers_on": [
                {"interface": "gpio0", "pin": 1, "action": "on", "timer": trig_minutes}
            ],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append((fake_time.last, val))

    timers = []

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force, fake_time.last))

    reads = iter([0, 1, 0, 0, 0, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:
            val = 1
        return {pins[0]: val}

    times = iter([0.0, 0.01, 0.02, 0.07, 0.08, 0.09])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:
                self.last += 0.1
            return self.last

        def sleep(self, _):
            pass

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(6)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        _cleanup()

    assert len(timers) == 2
    assert len(captured) == 1
    assert all(t[2] == trig_minutes for t in timers)
    first_trigger_time = captured[0][0]
    assert first_trigger_time < 0.03
    # Ensure no trigger fired while the sensor idled through the timer expiry
    assert all(ts < 0.03 or ts > 0.08 for ts, _ in captured)


def test_sensor_group_cooldown_shared_timer():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.SETTINGS['poll_interval'] = 0.01
    homeauto.SETTINGS['cooldown_retrigger_window'] = 60
    homeauto.SETTINGS['cooldown_retrigger_interval'] = 0
    trig_minutes = 0.001
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"})
    group_label = "restroom"
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "cooldown_group": group_label,
            "short_triggers": [
                {"interface": "gpio0", "pin": 1, "action": "on", "timer": trig_minutes}
            ],
        }
    )
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 3,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "cooldown_group": group_label,
            "short_triggers": [],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append(val)

    timers = []

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force, fake_time.last))

    read_sequence = iter(
        [
            {2: 0, 3: 0},
            {2: 1, 3: 0},
            {2: 1, 3: 0},
            {2: 1, 3: 1},
            {2: 1, 3: 1},
            {2: 1, 3: 1},
        ]
    )
    last_values = {2: 0, 3: 0}

    def fake_read(iface, pins):
        nonlocal last_values
        try:
            vals = next(read_sequence)
            last_values = vals
        except StopIteration:
            vals = last_values
        return {p: vals.get(p, 0) for p in pins}

    times = iter([0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:
                self.last += 0.1
            return self.last

        def sleep(self, _):
            pass

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(8)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        _cleanup()

    assert len(timers) >= 2
    # Both timer entries should target the relay with the configured duration
    assert all(t[0] == "gpio0" and t[1] == 1 and t[2] == trig_minutes for t in timers)
    # Ensure the second sensor kept the timer alive
    assert any(ts > timers[0][5] for _, _, _, _, _, ts in timers[1:])
    assert all(val == 1 for val in captured if val is not None)


def test_sensor_group_membership_refresh_without_restart():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.SETTINGS['poll_interval'] = 0.01
    homeauto.SETTINGS['cooldown_retrigger_window'] = 60
    homeauto.SETTINGS['cooldown_retrigger_interval'] = 0
    trig_minutes = 0.001
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"})
    group_label = "restroom"
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "cooldown_group": group_label,
            "short_triggers": [
                {"interface": "gpio0", "pin": 1, "action": "on", "timer": trig_minutes}
            ],
        }
    )
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 3,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            # cooldown_group assigned later to simulate runtime update
            "short_triggers": [],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append(val)

    timers = []

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force, fake_time.last))

    read_sequence = [
        {2: 0, 3: 0},
        {2: 1, 3: 0},
        {2: 1, 3: 0},
        {2: 1, 3: 1},
        {2: 1, 3: 1},
        {2: 1, 3: 1},
    ]
    call_count = 0
    last_values = read_sequence[-1]

    def fake_read(iface, pins):
        nonlocal call_count, last_values
        if call_count < len(read_sequence):
            vals = read_sequence[call_count]
            last_values = vals
        else:
            vals = last_values
        call_count += 1
        if call_count == 3:
            homeauto.DEVICES[2]["cooldown_group"] = group_label
        return {p: vals.get(p, 0) for p in pins}

    times = iter([0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:
                self.last += 0.1
            return self.last

        def sleep(self, _):
            pass

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(9)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        _cleanup()

    assert len(timers) >= 2
    assert all(t[0] == "gpio0" and t[1] == 1 and t[2] == trig_minutes for t in timers)
    assert any(ts > timers[0][5] for _, _, _, _, _, ts in timers[1:])
    assert all(val == 1 for val in captured if val is not None)



def test_sensor_group_cooldown_shared_timer_third_sensor_and_near_expiry():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.SETTINGS['poll_interval'] = 0.01
    homeauto.SETTINGS['cooldown_retrigger_window'] = 60
    homeauto.SETTINGS['cooldown_retrigger_interval'] = 0
    trig_minutes = 0.001
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"})
    group_label = "restroom"
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "cooldown_group": group_label,
            "short_triggers_on": [
                {"interface": "gpio0", "pin": 1, "action": "on", "timer": trig_minutes}
            ],
        }
    )
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 3,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "cooldown_group": group_label,
            "short_triggers_on": [],
        }
    )
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 4,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "cooldown_group": group_label,
            "short_triggers_on": [],
        }
    )
    homeauto.CATEGORIES.append("all")

    timers = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force, fake_time.last))

    read_sequence = iter(
        [
            {2: 0, 3: 0, 4: 0},
            {2: 1, 3: 0, 4: 0},
            {2: 1, 3: 0, 4: 0},
            {2: 1, 3: 1, 4: 0},
            {2: 1, 3: 1, 4: 0},
            {2: 1, 3: 1, 4: 1},
            {2: 1, 3: 1, 4: 1},
            {2: 1, 3: 1, 4: 1},
            {2: 1, 3: 1, 4: 1},
        ]
    )
    last_values = {2: 1, 3: 1, 4: 1}

    def fake_read(iface, pins):
        nonlocal last_values
        try:
            vals = next(read_sequence)
            last_values = vals
        except StopIteration:
            vals = last_values
        return {p: vals.get(p, 0) for p in pins}

    times = iter([0.0, 0.01, 0.02, 0.03, 0.04, 0.055, 0.06, 0.065, 0.07, 0.08])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:
                self.last += 0.1
            return self.last

        def sleep(self, _):
            pass

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(10)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        _cleanup()

    assert len(timers) >= 3
    assert all(t[0] == "gpio0" and t[1] == 1 and t[2] == trig_minutes for t in timers)
    # third sensor transition near the original expiry should still retrigger
    assert timers[-1][5] >= 0.06


def test_sensor_group_off_release_retrigger_uses_group_activity():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.SETTINGS['poll_interval'] = 0.01
    homeauto.SETTINGS['cooldown_retrigger_window'] = 60
    homeauto.SETTINGS['cooldown_retrigger_interval'] = 0
    trig_minutes = 0.001
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append({"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1", "value": 1})
    group_label = "restroom"
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "cooldown_group": group_label,
            "short_triggers_off": [
                {"interface": "gpio0", "pin": 1, "action": "off", "timer": trig_minutes}
            ],
        }
    )
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 3,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "cooldown_group": group_label,
            "short_triggers_off": [],
        }
    )
    homeauto.CATEGORIES.append("all")

    captured = []
    timers = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append((fake_time.last, val))

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force, fake_time.last))

    read_sequence = iter(
        [
            {2: 1, 3: 1},
            {2: 0, 3: 1},
            {2: 0, 3: 1},
            {2: 0, 3: 0},
            {2: 0, 3: 0},
            {2: 0, 3: 0},
        ]
    )
    last_values = {2: 0, 3: 0}

    def fake_read(iface, pins):
        nonlocal last_values
        try:
            vals = next(read_sequence)
            last_values = vals
        except StopIteration:
            vals = last_values
        return {p: vals.get(p, 0) for p in pins}

    times = iter([0.0, 0.01, 0.02, 0.03, 0.04, 0.055, 0.06, 0.07])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:
                self.last += 0.1
            return self.last

        def sleep(self, _):
            pass

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(8)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        _cleanup()

    assert len(timers) >= 2
    assert all(t[3] == 1 for t in timers)
    assert captured and all(v == 0 for _, v in captured)


def test_sensor_trigger_respects_relay_auto_off_timer():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "relay",
            "name": "r1",
            "auto_off_enabled": True,
            "auto_off_ms": 500,
        }
    )
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers": [
                {"interface": "gpio0", "pin": 1, "action": "on", "timer": 2}
            ],
        }
    )
    homeauto.CATEGORIES.append("all")

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val

    timers = []

    def fake_timer(iface, pin, minutes, state, force=False):
        timers.append((iface, pin, minutes, state, force))

    reads = iter([0, 1, 1, 1, 1])

    def fake_read(iface, pins):
        try:
            val = next(reads)
        except StopIteration:
            val = 1
        return {pins[0]: val}

    times = iter([0.0, 0.01, 0.02, 0.03, 0.04])

    class FakeTime:
        def __init__(self, it):
            self.it = it
            self.last = 0.0

        def time(self):
            try:
                self.last = next(self.it)
            except StopIteration:
                self.last += 0.1
            return self.last

        def sleep(self, _):
            pass

    fake_time = FakeTime(times)

    worker = homeauto.sensor_worker
    old_read = worker.__globals__["read_pins"]
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_timer = worker.__globals__["add_timer"]
    worker.__globals__["read_pins"] = fake_read
    homeauto.state.exit_event = DummyEvent(5)
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["add_timer"] = fake_timer

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["add_timer"] = old_timer
        _cleanup()

    assert timers
    assert timers[0][2] == 0.5 / 60.0
