import sys
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto
from homeauto.models import db


class DummyEvent:
    """Event-like object to control sensor_worker loops deterministically."""

    def __init__(self, loops: int):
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
    homeauto.PIN_STATE.clear()


def _run_worker(interrupt: bool, post_side_effect=None):
    """Run ``sensor_worker`` once with a trigger using ``interrupt``."""

    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES["gpio0"] = {"type": "GPIO"}
    homeauto.DEVICES[:] = [
        {"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"},
        {
            "interface": "gpio0",
            "pin": 2,
            "type": "sensor",
            "debounce": 0,
            "enabled": True,
            "short_triggers": [
                {
                    "interface": "gpio0",
                    "pin": 1,
                    "action": "on",
                    "audio_clip": "clip.mp3",
                    "interrupt": interrupt,
                }
            ],
        },
    ]
    homeauto.CATEGORIES[:] = ["all"]
    homeauto.SETTINGS["audio_url"] = "http://audio"

    reads = iter([0, 1])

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
    worker.__globals__["set_device_state"] = lambda *a, **k: None
    homeauto.state.exit_event = DummyEvent(3)

    resp_ok = SimpleNamespace(status_code=200, raise_for_status=lambda: None)
    if post_side_effect is None:
        post_side_effect = lambda *a, **k: resp_ok

    with patch("homeauto.background.requests.post", side_effect=post_side_effect) as mock_post:
        worker()
        calls = [c.args[0] for c in mock_post.call_args_list]

    worker.__globals__["read_pins"] = old_read
    worker.__globals__["set_device_state"] = old_set
    homeauto.state.exit_event = old_exit
    _cleanup()
    return calls


def test_trigger_clip_calls_clip_endpoint():
    calls = _run_worker(False)
    assert calls and calls[0] == "http://audio/clip"


def test_trigger_interrupt_calls_interrupt_endpoint():
    calls = _run_worker(True)
    assert calls and calls[0] == "http://audio/interrupt"


def test_trigger_clip_falls_back_to_play_on_error():
    def side_effect(url, json, timeout):
        if url.endswith("/clip"):
            raise Exception("boom")
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None)

    calls = _run_worker(False, post_side_effect=side_effect)
    assert calls == ["http://audio/clip", "http://audio/play"]


def test_short_trigger_audio_metadata_roundtrip(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        "interfaces": {"gpio0": {"type": "GPIO"}},
        "settings": {},
        "categories": [],
        "devices": [
            {"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"},
            {
                "interface": "gpio0",
                "pin": 2,
                "type": "touch",
                "name": "t1",
                "short_triggers": [],
            },
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()

    homeauto.import_config(cfg)
    homeauto.app.config["WTF_CSRF_ENABLED"] = False
    payload = {
        "short_triggers": [
            {
                "interface": "gpio0",
                "pin": 1,
                "action": "on",
                "audio_clip": "alert.mp3",
                "interrupt": True,
            }
        ]
    }
    with homeauto.app.test_client() as client:
        resp = client.put("/device/gpio0/2", json=payload)
        assert resp.status_code == 200

    touch = next(d for d in homeauto.DEVICES if d["type"] == "touch")
    assert touch["short_triggers"], "Trigger list should not be empty"
    trigger = touch["short_triggers"][0]
    assert isinstance(trigger, dict)
    assert trigger["audio_clip"] == "alert.mp3"
    assert trigger["interrupt"] is True

    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)

    touch = next(d for d in homeauto.DEVICES if d["type"] == "touch")
    assert touch["short_triggers"], "Trigger list should not be empty"
    trigger = touch["short_triggers"][0]
    assert isinstance(trigger, dict)
    assert trigger["audio_clip"] == "alert.mp3"
    assert trigger["interrupt"] is True

    _cleanup()
    with homeauto.app.app_context():
        db.drop_all()

