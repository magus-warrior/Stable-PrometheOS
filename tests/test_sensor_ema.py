import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


class DummyEvent:
    """Event-like object to control sensor_worker loops deterministically."""

    def __init__(self, loops: int):
        # sensor_worker calls state.exit_event.wait twice per loop
        self._remaining_waits = loops * 2

    def is_set(self) -> bool:
        return self._remaining_waits <= 0

    def wait(self, _timeout: float) -> None:
        self._remaining_waits -= 1

    def set(self) -> None:  # pragma: no cover - trivial
        self._remaining_waits = 0


def _cleanup():
    homeauto.DEVICES.clear()
    homeauto.INTERFACES.clear()
    homeauto.CATEGORIES.clear()
    homeauto.SETTINGS.clear()


def test_ema_filters_spikes():
    """Sensors using EMA should ignore isolated spikes and trigger after sustained input."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append(
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "analog",
            "debounce": 0,
            "enabled": True,
            "use_ema": True,
            "sensor_threshold": 0.5,
        }
    )
    homeauto.CATEGORIES.append("all")
    homeauto.SETTINGS["sensor_alpha"] = 0.3

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)

    reads = iter([0, 1, 0, 1, 1, 0])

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
    homeauto.state.exit_event = DummyEvent(6)

    try:
        worker()
    finally:
        worker.__globals__["read_pins"] = old_read
        homeauto.state.exit_event = old_exit
        homeauto.scheduler.queue_event = old_queue
        _cleanup()

    assert [evt["data"]["value"] for evt in captured] == [0, 1, 0]
