import homeauto
from homeauto.models import db
from homeauto.models.message import MessageTemplate, Message
from urllib.parse import urljoin


def test_cli_initializes_templates():
    """CLI command should insert default message templates."""
    # Remove any existing templates to ensure command inserts them
    with homeauto.app.app_context():
        MessageTemplate.query.delete()
        db.session.commit()

    runner = homeauto.app.test_cli_runner()
    result = runner.invoke(args=["messages", "init-default-templates"])
    assert result.exit_code == 0
    assert "Inserted default message templates" in result.output

    with homeauto.app.app_context():
        names = {t.name for t in MessageTemplate.query.all()}
        assert {
            "restroom_free",
            "restroom_in_use",
            "restroom_out_of_service",
        } <= names


def test_activate_message_route():
    client = homeauto.app.test_client()

    # Activate a known template
    rv = client.post("/messages/activate/restroom_free")
    assert rv.status_code == 200
    assert rv.get_json()["template"] == "restroom_free"

    with homeauto.app.app_context():
        tmpl = MessageTemplate.query.get("restroom_free")
        active = Message.query.filter_by(active=True).one()
        assert active.template_name == "restroom_free"
        assert active.slides == tmpl.slides

    # Activating an unknown template should return 404
    rv = client.post("/messages/activate/unknown")
    assert rv.status_code == 404

    # Activating a second template should deactivate the first
    rv = client.post("/messages/activate/restroom_in_use")
    assert rv.status_code == 200
    with homeauto.app.app_context():
        active_templates = Message.query.filter_by(active=True).all()
        assert len(active_templates) == 1
        assert active_templates[0].template_name == "restroom_in_use"


def test_reactivate_template_reuses_existing_message():
    client = homeauto.app.test_client()

    with homeauto.app.app_context():
        Message.query.delete()
        db.session.commit()

    rv = client.post("/messages/activate/restroom_free")
    assert rv.status_code == 200

    with homeauto.app.app_context():
        free_template = MessageTemplate.query.get("restroom_free")
        assert free_template is not None
        free_template.slides = [{"text": "Restroom available"}]
        db.session.commit()

    rv = client.post("/messages/activate/restroom_in_use")
    assert rv.status_code == 200

    with homeauto.app.app_context():
        free_template = MessageTemplate.query.get("restroom_free")
        free_template.slides = [{"text": "Updated availability"}]
        db.session.commit()

    rv = client.post("/messages/activate/restroom_free")
    assert rv.status_code == 200

    with homeauto.app.app_context():
        active = Message.query.filter_by(active=True).one()
        assert active.template_name == "restroom_free"
        assert active.slides == [{"text": "Updated availability"}]
        assert Message.query.filter_by(template_name="restroom_free").count() == 1
        in_use = Message.query.filter_by(template_name="restroom_in_use").one()
        assert not in_use.active

def test_message_assignment_and_retrieval():
    client = homeauto.app.test_client()

    with homeauto.app.app_context():
        Message.query.delete()
        db.session.commit()

    payload = {
        "slug": "restroom_open",
        "slides": [{"text": "Restroom open", "color": "#28a745"}],
        "assignment": {"interface": "gpio", "pin": 5, "state": 1},
    }
    rv = client.post("/messages", json=payload)
    assert rv.status_code == 201
    data = rv.get_json()
    assert data["slug"] == "restroom_open"
    assert data["assignment"] == {"interface": "gpio", "pin": 5, "state": 1}
    assert data["endpoint"].endswith("/messages/reels/restroom_open")
    expected_endpoint_url = urljoin("http://localhost", data["endpoint"])
    assert data["endpoint_url"] == expected_endpoint_url

    rv = client.get("/messages/reels/restroom_open")
    assert rv.status_code == 200
    reel = rv.get_json()
    assert reel["slides"][0]["text"] == "Restroom open"

    rv = client.get("/messages/by-pin/gpio/5/1")
    assert rv.status_code == 200
    by_pin = rv.get_json()
    assert by_pin["slug"] == "restroom_open"
    assert by_pin["endpoint_url"] == expected_endpoint_url

    rv = client.post(
        "/messages",
        json={
            "slug": "restroom_closed",
            "slides": [{"text": "Restroom closed"}],
            "assignment": {"interface": "gpio", "pin": 5, "state": 1},
        },
    )
    assert rv.status_code == 409


def test_reel_viewer_html_response():
    client = homeauto.app.test_client()

    with homeauto.app.app_context():
        Message.query.delete()
        db.session.commit()

    payload = {
        "slug": "restroom_display",
        "slides": [
            {"text": "Restroom closed", "color": "#8b0000", "duration": 7},
            {"text": "Use lobby restroom", "color": "#1b263b", "duration": 5},
        ],
    }
    rv = client.post("/messages", json=payload)
    assert rv.status_code == 201

    html_response = client.get(
        "/messages/reels/restroom_display",
        headers={"Accept": "text/html"},
    )
    assert html_response.status_code == 200
    body = html_response.get_data(as_text=True)
    assert "restroom_display" in body
    assert "id=\"reelRoot\"" in body


def test_reel_viewer_not_found_html():
    client = homeauto.app.test_client()

    response = client.get(
        "/messages/reels/unknown", headers={"Accept": "text/html"}
    )
    assert response.status_code == 404
    body = response.get_data(as_text=True)
    assert "Reel not found" in body


def test_message_assignment_with_static_state():
    client = homeauto.app.test_client()

    with homeauto.app.app_context():
        Message.query.delete()
        db.session.commit()

    payload = {
        "slug": "restroom_static",
        "slides": [{"text": "Applies to all states"}],
        "assignment": {"interface": "gpio", "pin": 7, "state": 2},
    }
    rv = client.post("/messages", json=payload)
    assert rv.status_code == 201

    rv = client.get("/messages/by-pin/gpio/7/2")
    assert rv.status_code == 200
    data = rv.get_json()
    assert data["slug"] == "restroom_static"

    rv = client.get("/messages/by-pin/gpio/7/3")
    assert rv.status_code == 400


def test_combined_pin_endpoint_uses_detected_state_and_fallback():
    client = homeauto.app.test_client()

    with homeauto.app.app_context():
        Message.query.delete()
        db.session.commit()

    on_payload = {
        "slug": "restroom_on",
        "slides": [{"text": "Restroom on"}],
        "assignment": {"interface": "gpio", "pin": 9, "state": 1},
    }
    rv = client.post("/messages", json=on_payload)
    assert rv.status_code == 201

    static_payload = {
        "slug": "restroom_all",
        "slides": [{"text": "Restroom information"}],
        "assignment": {"interface": "gpio", "pin": 9, "state": 2},
    }
    rv = client.post("/messages", json=static_payload)
    assert rv.status_code == 201

    homeauto.PIN_STATE[("gpio", 9)] = 1

    rv = client.get("/messages/by-pin/gpio/9")
    assert rv.status_code == 200
    data = rv.get_json()
    assert data["slug"] == "restroom_on"
    assert data["resolved_state"] == 1
    assert data["detected_state"] == 1
    assert data["requested_state"] is None

    homeauto.PIN_STATE[("gpio", 9)] = 0
    rv = client.get("/messages/by-pin/gpio/9", query_string={"state": 0})
    assert rv.status_code == 200
    data = rv.get_json()
    assert data["slug"] == "restroom_all"
    assert data["resolved_state"] == 2
    assert data["requested_state"] == 0

    html_response = client.get(
        "/messages/by-pin/gpio/9",
        headers={"Accept": "text/html"},
    )
    assert html_response.status_code == 200
    body = html_response.get_data(as_text=True)
    assert "restroom_on" in body or "restroom_all" in body

    homeauto.PIN_STATE.pop(("gpio", 9), None)


def test_update_message_reel():
    client = homeauto.app.test_client()

    with homeauto.app.app_context():
        Message.query.delete()
        db.session.commit()

    create_payload = {
        "slug": "restroom_update",
        "slides": [{"text": "Initial", "color": "#abcdef"}],
        "assignment": {"interface": "gpio", "pin": 11, "state": 1},
    }
    rv = client.post("/messages", json=create_payload)
    assert rv.status_code == 201

    update_payload = {
        "slides": [{"text": "Updated text", "color": "#123456", "duration": 8}],
        "assignment": {"interface": "gpio", "pin": 11, "state": 0},
    }
    rv = client.patch("/messages/restroom_update", json=update_payload)
    assert rv.status_code == 200
    data = rv.get_json()
    assert data["assignment"] == {"interface": "gpio", "pin": 11, "state": 0}
    assert data["slides"][0]["text"] == "Updated text"

    rv = client.get("/messages/reels/restroom_update")
    assert rv.status_code == 200
    reel = rv.get_json()
    assert reel["slides"][0]["text"] == "Updated text"

    clear_assignment_payload = {
        "slides": [{"text": "No assignment"}],
        "assignment": None,
    }
    rv = client.patch("/messages/restroom_update", json=clear_assignment_payload)
    assert rv.status_code == 200
    cleared = rv.get_json()
    assert cleared["assignment"] is None

    rv = client.get("/messages/by-pin/gpio/11/0")
    assert rv.status_code == 404
