import importlib
from pathlib import Path

import pytest
from fastapi import HTTPException


class DummyPlayer:
    def __init__(self):
        self.loaded = None
        self.queue = []
        self.loop = False

    def load_track(self, path):
        self.loaded = path

    def play(self):
        return True

    def pause(self):
        return True

    def stop(self):
        return True

    def enqueue_track(self, path):
        self.queue.append(path)

    def enqueue_clip(self, path):
        return True

    def enqueue_interrupt(self, path):
        return True

    def skip_current(self):
        return False

    def clear_queue(self):
        self.queue.clear()

    def current_track(self):
        return self.loaded

    def get_queue(self):
        return list(self.queue)

    def priority_queue(self):
        return []

    def clip_queue(self):
        return []

    def loop_enabled(self):
        return self.loop

    def set_loop(self, value):
        self.loop = bool(value)


@pytest.fixture()
def audio_service_module(tmp_path, monkeypatch):
    usb_root = tmp_path / "usb"
    usb_root.mkdir()
    (usb_root / "Albums").mkdir()
    track = usb_root / "song.mp3"
    track.write_bytes(b"data")

    library = tmp_path / "library"
    monkeypatch.setenv("AUDIO_LIBRARY_PATH", str(library))
    monkeypatch.setenv("AUDIO_USB_PATHS", str(usb_root))

    import audio_service.main as audio_main

    importlib.reload(audio_main)
    dummy = DummyPlayer()
    audio_main.player = dummy
    return audio_main, dummy, track


def get_device(audio_main, expected_root: Path):
    devices = audio_main.usb_devices().get("devices", [])
    assert devices, "expected at least one USB device"
    for device in devices:
        mount_path = Path(device["mount_path"]) if device.get("mount_path") else None
        if mount_path and mount_path == expected_root:
            return device
    return devices[0]


def test_usb_devices_list(audio_service_module):
    audio_main, _dummy, track = audio_service_module
    device = get_device(audio_main, track.parent)
    assert Path(device["mount_path"]).exists()
    assert device["label"]


def test_usb_browse_returns_directories_and_tracks(audio_service_module):
    audio_main, _dummy, track = audio_service_module
    device = get_device(audio_main, track.parent)
    payload = audio_main.usb_browse(device=device["id"], path="")
    track_names = [item["name"] for item in payload.get("tracks", [])]
    assert track.name in track_names
    dir_names = [item["name"] for item in payload.get("directories", [])]
    assert "Albums" in dir_names


def test_usb_play_and_queue(audio_service_module):
    audio_main, dummy, track = audio_service_module
    device = get_device(audio_main, track.parent)
    audio_main.usb_play(audio_main.UsbActionRequest(device=device["id"], path=track.name))
    assert dummy.loaded == str(track)
    audio_main.usb_queue(audio_main.UsbActionRequest(device=device["id"], path=track.name))
    assert str(track) in dummy.queue


def test_usb_invalid_path_rejected(audio_service_module):
    audio_main, _dummy, track = audio_service_module
    device = get_device(audio_main, track.parent)
    with pytest.raises(HTTPException):
        audio_main.usb_play(audio_main.UsbActionRequest(device=device["id"], path="../hack.mp3"))
