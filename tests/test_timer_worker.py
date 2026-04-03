import sys
from pathlib import Path
import builtins

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


class DummyEvent:
    def __init__(self, loops: int):
        self._remaining = loops

    def is_set(self) -> bool:
        return self._remaining <= 0

    def wait(self, _timeout: float) -> None:
        self._remaining -= 1

    def set(self) -> None:
        self._remaining = 0


def _cleanup():
    homeauto.DEVICES.clear()
    homeauto.INTERFACES.clear()
    homeauto.CATEGORIES.clear()
    homeauto.SETTINGS.clear()
    homeauto.TIMERS.clear()
    homeauto.LOCK_UNTIL.clear()


def test_timer_retrigger_avoids_flicker():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    relay = {"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1", "value": 1}
    homeauto.DEVICES.append(relay)

    homeauto.add_timer("gpio0", 1, 0.001, 0, force=True)
    old_end = homeauto.TIMERS[("gpio0", 1)]["end"]

    captured = []

    def fake_set(dev, val, force=False, actor="system"):
        dev["value"] = val
        captured.append(val)

    orig_list = builtins.list

    def list_hook(iterable):
        res = orig_list(iterable)
        homeauto.add_timer("gpio0", 1, 1, 0, force=True)
        return res

    class FakeTime:
        def __init__(self, t: float):
            self.t = t

        def time(self) -> float:
            return self.t

    fake_time = FakeTime(old_end + 0.01)

    worker = homeauto.timer_worker
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_exit = homeauto.state.exit_event
    old_sched = worker.__globals__["core"].scheduler

    builtins.list = list_hook
    worker.__globals__["time"] = fake_time
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["core"].scheduler = type("S", (), {"queue_event": lambda self, evt: None})()
    homeauto.state.exit_event = DummyEvent(1)

    try:
        worker()
        timer_still = ("gpio0", 1) in homeauto.TIMERS
    finally:
        builtins.list = orig_list
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["core"].scheduler = old_sched
        homeauto.state.exit_event = old_exit
        _cleanup()

    assert captured == []
    assert timer_still


def test_timer_worker_emits_snapshot_payload_contract():
    _cleanup()
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    relay = {"interface": "gpio0", "pin": 2, "type": "relay", "name": "r2", "value": 1}
    homeauto.DEVICES.append(relay)

    homeauto.TIMERS[("gpio0", 2)] = {
        "end": 1.0,
        "state": 0,
        "start": 0.0,
        "duration": 1.0,
        "force": False,
    }
    homeauto.TIMERS[("gpio0", 3)] = {
        "end": 999.0,
        "state": 1,
        "start": 0.0,
        "duration": 999.0,
        "force": False,
    }

    class FakeScheduler:
        def __init__(self):
            self.events = []

        def queue_event(self, evt):
            self.events.append(evt)

    class FakeTime:
        def time(self) -> float:
            return 2.0

    worker = homeauto.timer_worker
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_exit = homeauto.state.exit_event
    old_sched = worker.__globals__["core"].scheduler

    sched = FakeScheduler()
    worker.__globals__["time"] = FakeTime()
    worker.__globals__["set_device_state"] = lambda *args, **kwargs: None
    worker.__globals__["core"].scheduler = sched
    homeauto.state.exit_event = DummyEvent(1)

    try:
        worker()
    finally:
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["core"].scheduler = old_sched
        homeauto.state.exit_event = old_exit
        _cleanup()

    assert sched.events == [
        {
            "event": "timer",
            "data": {
                "gpio0:3": {
                    "end": 999.0,
                    "state": 1,
                    "start": 0.0,
                    "duration": 999.0,
                    "force": False,
                }
            },
        }
    ]


def test_add_timer_force_preserves_longer_existing_lock_window():
    _cleanup()
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}

    now = 5000.0
    existing_until = now + 120.0
    homeauto.LOCK_UNTIL[("gpio0", 5)] = {"until": existing_until, "source": "schedule"}

    class FakeTime:
        def time(self) -> float:
            return now

    add_timer = homeauto.add_timer
    old_time = add_timer.__globals__["time"]

    try:
        add_timer.__globals__["time"] = FakeTime()
        # 30 seconds is shorter than the pre-existing lock, so the lock
        # window and source should remain tied to the schedule hold.
        homeauto.add_timer("gpio0", 5, 0.5, 0, force=True)
    finally:
        add_timer.__globals__["time"] = old_time

    lock = homeauto.LOCK_UNTIL[("gpio0", 5)]
    timer = homeauto.TIMERS[("gpio0", 5)]
    _cleanup()

    assert lock["until"] == existing_until
    assert lock["source"] == "schedule"
    assert timer["force"] is True


def test_timer_worker_force_timer_clears_lock_and_forces_apply():
    _cleanup()
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    relay = {"interface": "gpio0", "pin": 6, "type": "relay", "name": "r6", "value": 1}
    homeauto.DEVICES.append(relay)
    homeauto.TIMERS[("gpio0", 6)] = {
        "end": 1.0,
        "state": 0,
        "start": 0.0,
        "duration": 1.0,
        "force": True,
    }
    homeauto.LOCK_UNTIL[("gpio0", 6)] = {"until": 999.0, "source": "timer"}

    calls = []

    def fake_set(dev, val, force=False, actor="system"):
        calls.append({"dev": dev, "val": val, "force": force, "actor": actor})

    class FakeTime:
        def time(self) -> float:
            return 2.0

    worker = homeauto.timer_worker
    old_time = worker.__globals__["time"]
    old_set = worker.__globals__["set_device_state"]
    old_exit = homeauto.state.exit_event
    old_sched = worker.__globals__["core"].scheduler

    worker.__globals__["time"] = FakeTime()
    worker.__globals__["set_device_state"] = fake_set
    worker.__globals__["core"].scheduler = type("S", (), {"queue_event": lambda self, evt: None})()
    homeauto.state.exit_event = DummyEvent(1)

    try:
        worker()
    finally:
        worker.__globals__["time"] = old_time
        worker.__globals__["set_device_state"] = old_set
        worker.__globals__["core"].scheduler = old_sched
        homeauto.state.exit_event = old_exit

    assert calls == [{"dev": relay, "val": 0, "force": True, "actor": "timer_worker"}]
    assert ("gpio0", 6) not in homeauto.LOCK_UNTIL
    assert ("gpio0", 6) not in homeauto.TIMERS
    _cleanup()
