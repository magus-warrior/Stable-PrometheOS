import homeauto
from urllib.parse import quote

from homeauto.services.sse import SSEService
from homeauto.routes.messages import stream


def test_invalid_slug_rejected():
    stream._sse = SSEService()
    client = homeauto.app.test_client()
    slug = "bad<script>"
    rv = client.get(f"/messages/{quote(slug)}", headers={"Accept": "text/html"})
    assert rv.status_code == 400


def test_valid_slug_renders_html():
    stream._sse = SSEService()
    client = homeauto.app.test_client()
    slug = "good-slug_123"
    rv = client.get(f"/messages/{slug}", headers={"Accept": "text/html"})
    assert rv.status_code == 200
    assert f"<body>{slug}</body>" in rv.get_data(as_text=True)


def test_create_message_invalid_slug():
    stream._sse = SSEService()
    client = homeauto.app.test_client()
    payload = {"slug": "bad<script>", "slides": [["x"]]}
    rv = client.post("/messages", json=payload)
    assert rv.status_code == 400
