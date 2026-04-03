"""Integration tests ensuring the audio service status follows playback."""

from importlib import reload
from typing import Callable, Optional

import pytest

pytest.importorskip("httpx")

from fastapi.testclient import TestClient


class DummyPlayer:
    """Minimal stub player exposing the methods FastAPI expects."""

    def __init__(self) -> None:
        self.queue: list[str] = []
        self.priority: list[str] = []
        self.clips: list[str] = []
        self.loop = False
        self._idle_callback: Optional[Callable[[], None]] = None
        self.loaded: Optional[str] = None

    def set_idle_callback(self, callback: Callable[[], None]) -> None:
        self._idle_callback = callback

    def load_track(self, path: str) -> None:
        self.loaded = path

    def play(self) -> None:  # pragma: no cover - no behavior needed
        return None

    def pause(self) -> None:  # pragma: no cover - no behavior needed
        return None

    def stop(self) -> None:  # pragma: no cover - no behavior needed
        return None

    def enqueue_track(self, path: str) -> None:
        self.queue.append(path)

    def enqueue_clip(self, path: str) -> None:  # pragma: no cover
        self.clips.append(path)

    def enqueue_interrupt(self, path: str) -> None:  # pragma: no cover
        self.priority.append(path)
        self.loaded = path

    def set_loop(self, loop: bool) -> None:  # pragma: no cover
        self.loop = loop

    def get_queue(self) -> list[str]:
        return list(self.queue)

    def current_track(self) -> Optional[str]:
        return self.loaded

    def priority_queue(self) -> list[str]:
        return list(self.priority)

    def clip_queue(self) -> list[str]:
        return list(self.clips)

    def loop_enabled(self) -> bool:
        return self.loop

    def clear_queue(self) -> None:
        self.queue.clear()

    def skip_current(self) -> bool:
        if self.queue:
            self.loaded = self.queue.pop(0)
            return True
        self.loaded = None
        return False

    def trigger_idle(self) -> None:
        if self._idle_callback is not None:
            self._idle_callback()


def _get_client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUDIO_LIBRARY_PATH", str(tmp_path))
    import audio_service
    dummy = DummyPlayer()
    monkeypatch.setattr(audio_service, "Player", lambda: dummy)
    from audio_service import main
    reload(main)
    return TestClient(main.app), main, dummy


def test_status_updates_to_stopped_when_queue_drains(tmp_path, monkeypatch):
    client, main, dummy = _get_client(tmp_path, monkeypatch)
    (tmp_path / "song.mp3").write_bytes(b"data")

    response = client.post("/play", json={"path": "song.mp3"})
    assert response.status_code == 200
    assert response.json()["status"] == "playing"
    assert dummy._idle_callback is not None

    dummy.trigger_idle()

    status_response = client.get("/status")
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "stopped"
    assert status_response.json()["queue"] == []
    assert "current" in status_response.json()
    assert "priority" in status_response.json()
    assert "clips" in status_response.json()


def test_queue_endpoint_returns_details(tmp_path, monkeypatch):
    client, main, dummy = _get_client(tmp_path, monkeypatch)
    dummy.queue = ["a.mp3", "b.mp3"]
    dummy.priority = ["alert.mp3"]
    dummy.clips = ["chime.mp3"]
    dummy.loaded = "current.mp3"
    dummy.loop = True

    response = client.get("/queue")
    assert response.status_code == 200
    data = response.json()
    assert data["queue"] == ["a.mp3", "b.mp3"]
    assert data["priority"] == ["alert.mp3"]
    assert data["clips"] == ["chime.mp3"]
    assert data["current"] == "current.mp3"
    assert data["loop"] is True


def test_skip_endpoint_advances_queue(tmp_path, monkeypatch):
    client, main, dummy = _get_client(tmp_path, monkeypatch)
    dummy.loaded = "playing.mp3"
    dummy.queue = ["next.mp3"]

    response = client.post("/skip")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "playing"
    assert data["current"] == "next.mp3"
    assert data["queue"] == []


def test_skip_endpoint_sets_stopped_when_idle(tmp_path, monkeypatch):
    client, main, dummy = _get_client(tmp_path, monkeypatch)
    dummy.loaded = "playing.mp3"

    response = client.post("/skip")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "stopped"
    assert data["current"] is None


def test_clear_queue_endpoint(tmp_path, monkeypatch):
    client, main, dummy = _get_client(tmp_path, monkeypatch)
    dummy.queue = ["a.mp3", "b.mp3"]

    response = client.delete("/queue")
    assert response.status_code == 200
    data = response.json()
    assert data["queue"] == []
    assert dummy.queue == []
