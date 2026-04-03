import json
import queue

import homeauto


def _cleanup():
    homeauto.DEVICES.clear()
    homeauto.INTERFACES.clear()
    homeauto.CATEGORIES.clear()
    homeauto.SETTINGS.clear()
    homeauto.PIN_STATE.clear()
    if homeauto.scheduler is not None:
        try:
            while True:
                homeauto.scheduler.event_queue.get_nowait()
        except queue.Empty:
            pass


def test_sse_snapshot_includes_interface_and_updates_sensor():
    _cleanup()
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES.append(
        {"interface": "gpio0", "pin": 1, "type": "sensor", "name": "s1"}
    )

    client = homeauto.app.test_client()
    rv = client.get("/events")

    # Parse initial snapshot
    chunk = next(rv.response)
    lines = chunk.decode().splitlines()
    data_line = next(line for line in lines if line.startswith("data: "))
    snap = json.loads(data_line[6:])
    assert snap[0]["interface"] == "gpio0"
    assert snap[0]["pin"] == 1
    assert snap[0]["enabled"] is True

    # Mock UI state updated from snapshot
    ui_state = {
        (entry["interface"], entry["pin"]): entry.get("value")
        for entry in snap
    }
    enabled_state = {
        (entry["interface"], entry["pin"]): entry.get("enabled")
        for entry in snap
    }

    # Send change event and ensure UI state updates
    homeauto.scheduler.queue_event(
        {
            "event": "change",
            "data": {"interface": "gpio0", "pin": 1, "value": 1, "enabled": True},
        }
    )
    chunk = next(rv.response)
    lines = chunk.decode().splitlines()
    data_line = next(line for line in lines if line.startswith("data: "))
    evt = json.loads(data_line[6:])
    ui_state[(evt["interface"], evt["pin"])] = evt.get("value")
    enabled_state[(evt["interface"], evt["pin"])] = evt.get("enabled")
    assert ui_state[("gpio0", 1)] == 1
    assert enabled_state[("gpio0", 1)] is True

    rv.close()
    _cleanup()
