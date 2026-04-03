import threading
import time
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_active_low_sensor_registers_active():
    """Ensure active-low sensors report logical high when physical level is low."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {"gpio0": {"type": "GPIO"}}
    homeauto.DEVICES = [
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "name": "s1",
            "active_low": True,
            "debounce": 0,
            "enabled": True,
        }
    ]
    homeauto.CATEGORIES = ["all"]
    homeauto.PIN_STATE = {("gpio0", 1): 0}  # physical low -> pressed

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)
    homeauto.state.exit_event = threading.Event()

    t = threading.Thread(target=homeauto.sensor_worker)
    t.start()
    time.sleep(0.05)
    homeauto.state.exit_event.set()
    t.join()

    homeauto.scheduler.queue_event = old_queue
    homeauto.PIN_STATE.clear()
    homeauto.DEVICES.clear()
    homeauto.INTERFACES.clear()
    homeauto.CATEGORIES.clear()

    assert captured, "No sensor event captured"
    assert captured[0]["data"]["value"] == 1


def test_active_low_relay_writes_low():
    """Ensure logical high results in a physical low for active-low relays."""
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {"gpio0": {"type": "GPIO"}}
    dev = {"interface": "gpio0", "pin": 2, "type": "relay", "active_low": True}

    captured = []
    old_set = homeauto._gpio_set
    homeauto._gpio_set = lambda iface, pin, val: captured.append(val)
    try:
        homeauto.write_pin(dev, 1)
    finally:
        homeauto._gpio_set = old_set
    homeauto.DEVICES.clear()
    homeauto.INTERFACES.clear()
    homeauto.PIN_STATE.clear()
    homeauto.CATEGORIES.clear()

    assert captured and captured[0] == 0
