from importlib import reload

from unittest.mock import MagicMock

import pytest

pytest.importorskip("httpx")

from fastapi.testclient import TestClient


def _get_client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUDIO_LIBRARY_PATH", str(tmp_path))
    import audio_service
    player_mock = MagicMock()
    player_mock.set_idle_callback = MagicMock()
    player_mock.get_queue.return_value = []
    monkeypatch.setattr(audio_service, "Player", lambda: player_mock)
    from audio_service import main
    reload(main)
    return TestClient(main.app), main


def test_upload_and_list(tmp_path, monkeypatch):
    client, _ = _get_client(tmp_path, monkeypatch)
    files = {"file": ("track.mp3", b"data", "audio/mpeg")}
    resp = client.post("/upload", files=files)
    assert resp.status_code == 200
    data = resp.json()
    assert data["filename"] == "track.mp3"
    assert "detail" not in data
    assert (tmp_path / "track.mp3").exists()
    resp = client.get("/tracks")
    assert resp.status_code == 200
    assert resp.json()["tracks"] == ["track.mp3"]


def test_sanitizes_upload_name(tmp_path, monkeypatch):
    client, _ = _get_client(tmp_path, monkeypatch)
    files = {"file": ("Door?#Chime.mp3", b"data", "audio/mpeg")}
    resp = client.post("/upload", files=files)
    assert resp.status_code == 200
    data = resp.json()
    assert data == {
        "filename": "Door_Chime.mp3",
        "detail": "filename sanitized from Door?#Chime.mp3",
    }
    assert (tmp_path / "Door_Chime.mp3").exists()
    tracks_resp = client.get("/tracks")
    assert tracks_resp.status_code == 200
    assert tracks_resp.json()["tracks"] == ["Door_Chime.mp3"]


def test_rejects_unsalvageable_upload(tmp_path, monkeypatch):
    client, _ = _get_client(tmp_path, monkeypatch)
    files = {"file": ("!!!.mp3", b"data", "audio/mpeg")}
    resp = client.post("/upload", files=files)
    assert resp.status_code == 400
    assert resp.json()["detail"] == "could not derive a safe filename"


def test_rejects_bad_extension(tmp_path, monkeypatch):
    client, _ = _get_client(tmp_path, monkeypatch)
    files = {"file": ("track.txt", b"data", "text/plain")}
    resp = client.post("/upload", files=files)
    assert resp.status_code == 400


def test_resolves_library_path(tmp_path, monkeypatch):
    client, main = _get_client(tmp_path, monkeypatch)
    (tmp_path / "song.mp3").write_bytes(b"data")
    resp = client.post("/play", json={"path": "song.mp3"})
    assert resp.status_code == 200
    main.player.load_track.assert_called_once_with(str(tmp_path / "song.mp3"))


def test_cors_preflight(tmp_path, monkeypatch):
    client, _ = _get_client(tmp_path, monkeypatch)
    origin = "http://192.168.1.25:5000"
    resp = client.options(
        "/play",
        headers={
            "origin": origin,
            "access-control-request-method": "POST",
            "access-control-request-headers": "content-type",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == origin
