import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_enable_touch_category():
    homeauto.app.testing = True
    homeauto.app.config["WTF_CSRF_ENABLED"] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {"gpio0": {"type": "GPIO"}}
    homeauto.CATEGORIES = ["kitchen", "other"]
    homeauto.DEVICES = [
        {
            "interface": "gpio0",
            "pin": 1,
            "type": "sensor",
            "sensor_type": "button",
            "name": "b1",
            "enabled": False,
            "categories": ["kitchen"],
        },
        {
            "interface": "gpio0",
            "pin": 3,
            "type": "relay",
            "name": "r1",
            "categories": ["kitchen"],
            "value": 1,
        },
        {
            "interface": "gpio0",
            "pin": 4,
            "type": "sensor",
            "sensor_type": "button",
            "name": "b2",
            "enabled": False,
            "categories": ["other"],
        },
    ]
    homeauto.setup_pins()
    with homeauto.app.test_client() as client:
        resp = client.post("/category/kitchen/touch_on")
        assert resp.status_code == 200
        assert homeauto.DEVICES[0]["enabled"] is True
        assert homeauto.DEVICES[2]["enabled"] is False



def test_enable_touch_category_uses_cached_value_without_forcing_on():
    homeauto.app.testing = True
    homeauto.app.config["WTF_CSRF_ENABLED"] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {"gpio0": {"type": "GPIO"}}
    homeauto.CATEGORIES = ["kitchen"]
    homeauto.DEVICES = [
        {
            "interface": "gpio0",
            "pin": 5,
            "type": "touch",
            "name": "t1",
            "enabled": False,
            "value": 0.33,
            "categories": ["kitchen"],
        },
    ]
    homeauto.setup_pins()
    homeauto.PIN_STATE.pop(("gpio0", 5), None)

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)
    with homeauto.app.test_client() as client:
        try:
            resp = client.post("/category/kitchen/touch_on")
            assert resp.status_code == 200
            assert homeauto.DEVICES[0]["enabled"] is True
            assert captured[0]["data"]["value"] == 0.33
            assert captured[0]["data"]["enabled"] is True
        finally:
            homeauto.scheduler.queue_event = old_queue
