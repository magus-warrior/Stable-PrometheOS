import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_enable_touch_sensors():
    homeauto.app.testing = True
    homeauto.app.config["WTF_CSRF_ENABLED"] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {"gpio0": {"type": "GPIO"}}
    homeauto.DEVICES = [
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "button",
            "enabled": False,
        },
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "sensor_type": "button",
            "enabled": False,
        },
    ]
    homeauto.setup_pins()
    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)
    with homeauto.app.test_client() as client:
        try:
            resp = client.post("/touch_sensors/on")
            assert resp.status_code == 200
            assert homeauto.DEVICES[0]["enabled"] is True
            assert homeauto.DEVICES[1]["enabled"] is True
            assert captured[0]["data"]["value"] == 0
            assert captured[1]["data"]["value"] == 0
            assert captured[0]["data"]["enabled"] is True
            assert captured[1]["data"]["enabled"] is True
        finally:
            homeauto.scheduler.queue_event = old_queue


def test_enable_touch_sensors_prefers_cached_pin_state():
    homeauto.app.testing = True
    homeauto.app.config["WTF_CSRF_ENABLED"] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {"gpio0": {"type": "GPIO"}}
    homeauto.DEVICES = [
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "button",
            "enabled": False,
            "value": 0,
        },
    ]
    homeauto.setup_pins()
    homeauto.PIN_STATE[("gpio0", 1)] = 1
    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)
    with homeauto.app.test_client() as client:
        try:
            resp = client.post("/touch_sensors/on")
            assert resp.status_code == 200
            assert captured[0]["data"]["value"] == 1
            assert captured[0]["data"]["enabled"] is True
        finally:
            homeauto.scheduler.queue_event = old_queue
