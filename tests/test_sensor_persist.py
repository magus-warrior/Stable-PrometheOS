import time
import homeauto


def setup_env():
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {"gpio0": {"type": "GPIO"}}
    relay = {"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1", "value": 0}
    homeauto.DEVICES = [relay]
    homeauto.PIN_STATE = {("gpio0", 1): 0}
    homeauto.LOCK_UNTIL.clear()
    return relay


def test_sensor_trigger_blocked_by_schedule_lock():
    relay = setup_env()
    key = (relay["interface"], relay["pin"])
    homeauto.LOCK_UNTIL[key] = {"until": time.time() + 60, "source": "schedule"}
    homeauto.set_device_state(relay, 1, force=True, actor="sensor_worker")
    assert homeauto.PIN_STATE[key] == 0


def test_sensor_trigger_succeeds_after_expiration():
    relay = setup_env()
    key = (relay["interface"], relay["pin"])
    homeauto.LOCK_UNTIL[key] = {"until": time.time() + 1, "source": "schedule"}
    homeauto.set_device_state(relay, 1, force=True, actor="sensor_worker")
    assert homeauto.PIN_STATE[key] == 0
    homeauto.LOCK_UNTIL[key]["until"] = time.time() - 1
    homeauto.set_device_state(relay, 1, force=True, actor="sensor_worker")
    assert homeauto.PIN_STATE[key] == 1
