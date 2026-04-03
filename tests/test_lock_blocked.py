import time
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto

def test_set_device_state_emits_event_when_locked():
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {"gpio0": {"type": "GPIO"}}
    dev = {"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"}
    homeauto.DEVICES = [dev]
    homeauto.PIN_STATE = {("gpio0", 1): 0}
    homeauto.app.config["IGNORE_LOCKS"] = False
    homeauto.LOCK_UNTIL[("gpio0", 1)] = {
        'until': time.time() + 10,
        'source': 'schedule',
    }

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)
    try:
        homeauto.set_device_state(dev, 1, actor="sensor_worker")
    finally:
        homeauto.scheduler.queue_event = old_queue
        homeauto.LOCK_UNTIL.clear()
        homeauto.DEVICES.clear()
        homeauto.INTERFACES.clear()
        homeauto.PIN_STATE.clear()

    assert captured and captured[0]["event"] == "lock_blocked"
    assert captured[0]["data"]["actor"] == "sensor_worker"
