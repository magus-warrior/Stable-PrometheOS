import homeauto
from homeauto.models import db, Interface


def test_get_sorted_interfaces_returns_alpha_order():
    with homeauto.app.app_context():
        Interface.query.delete()
        db.session.commit()
        db.session.add_all(
            [
                Interface(name="charlie", ip="10.0.0.3", type="GPIO"),
                Interface(name="alpha", ip="10.0.0.1", type="GPIO"),
                Interface(name="bravo", ip="10.0.0.2", type="GPIO"),
            ]
        )
        db.session.commit()
        rows = homeauto.get_sorted_interfaces()

    names = [row["name"] for row in rows]
    assert names == sorted(names)
    assert rows[0]["ip"] == "10.0.0.1"


def test_monitor_announcements_use_monitor_slug(monkeypatch):
    client = homeauto.app.test_client()
    published = []

    def fake_publish(slug, index, slide):  # pragma: no cover - injected via monkeypatch
        published.append((slug, index, slide))

    monkeypatch.setattr(homeauto.SSE_UI_SERVICE, "publish_slide", fake_publish)

    payload = {"interface": "Voyager", "ip": "192.0.2.10"}

    arrival = client.post("/api/monitor/ips/arrival", json=payload)
    assert arrival.status_code == 200
    arrival_slide = arrival.get_json()["slide"]
    assert arrival_slide["tone"] == "arrival"
    assert published[-1][0] == homeauto.IP_MONITOR_SSE_SLUG
    assert published[-1][2]["tone"] == "arrival"

    departure = client.post("/api/monitor/ips/departure", json=payload)
    assert departure.status_code == 200
    departure_slide = departure.get_json()["slide"]
    assert departure_slide["tone"] == "departure"
    assert published[-1][2]["tone"] == "departure"
