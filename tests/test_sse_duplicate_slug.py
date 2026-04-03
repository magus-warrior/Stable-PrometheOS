import uuid

import homeauto
import pytest

from homeauto.services.sse import SSEService
from homeauto.routes.messages import stream


def test_create_message_duplicate_slug_service():
    service = SSEService()
    slug = f"test-service-{uuid.uuid4().hex}"
    with homeauto.app.app_context():
        service.create_message(slug=slug)
        with pytest.raises(ValueError):
            service.create_message(slug=slug)


def test_create_message_duplicate_slug_route():
    stream._sse = SSEService()
    client = homeauto.app.test_client()
    slug = f"test-route-{uuid.uuid4().hex}"
    payload = {"slug": slug, "slides": [["hello"]]}
    rv1 = client.post("/messages", json=payload)
    assert rv1.status_code == 201
    rv2 = client.post("/messages", json=payload)
    assert rv2.status_code == 409


def test_create_message_broadcasts_full_payload(monkeypatch):
    service = SSEService()
    slug = f"test-broadcast-{uuid.uuid4().hex}"
    captured: list[tuple[str, dict]] = []

    def capture(slug_value, payload):
        captured.append((slug_value, payload))

    monkeypatch.setattr(service, "_broadcast", capture)
    with homeauto.app.app_context():
        service.create_message(slug=slug, slides=[{"text": "hello"}, {"text": "world"}])

        matching = [payload for slug_value, payload in captured if slug_value == slug and "slides" in payload]
        assert matching
        assert matching[-1]["slides"] == service.get_message(slug)["slides"]


def test_upsert_message_broadcasts_full_payload(monkeypatch):
    service = SSEService()
    slug = f"test-upsert-{uuid.uuid4().hex}"
    captured: list[tuple[str, dict]] = []

    def capture(slug_value, payload):
        captured.append((slug_value, payload))

    monkeypatch.setattr(service, "_broadcast", capture)
    with homeauto.app.app_context():
        service.create_message(slug=slug, slides=[{"text": "hello"}, {"text": "world"}])
        captured.clear()

        service.upsert_message(slug, slides=[{"text": "updated"}])

        matching = [payload for slug_value, payload in captured if slug_value == slug and "slides" in payload]
        assert matching
        assert matching[-1]["slides"] == service.get_message(slug)["slides"]
