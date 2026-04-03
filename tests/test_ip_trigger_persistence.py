import homeauto


def _reset_db():
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()


def test_ip_trigger_settings_survive_restart(monkeypatch):
    monkeypatch.setattr(homeauto.core, "setup_pins", lambda: None)
    monkeypatch.setattr(homeauto.core, "force_pin_states", lambda: None)
    monkeypatch.setattr(homeauto.core, "_build_schedule_heap", lambda: None)

    _reset_db()

    homeauto.INTERFACES = {"gpio0": {"type": "GPIO"}}
    homeauto.DEVICES = [
        {
            "id": 1,
            "interface": "gpio0",
            "pin": 7,
            "type": "relay",
            "name": "Lamp",
            "value": 0,
            "enabled": True,
        }
    ]
    homeauto.CATEGORIES = []
    homeauto.SETTINGS = {"timezone": "UTC"}
    homeauto.SEQUENCE_CATEGORIES = []
    homeauto.SEQUENCES = []
    homeauto.SEQUENCE_GROUPS = []

    homeauto.IP_TRIGGERS = [
        {
            "name": "Desk Badge",
            "label": "Desk",
            "ip_address": "192.0.2.50",
            "device_id": 1,
            "online_action": {"state": 1},
            "offline_action": {"state": 0},
            "enabled": False,
            "poll_interval_seconds": 15.0,
            "offline_grace_checks": 3,
            "online_grace_checks": 2,
            "respect_schedule": False,
            "schedule": ["08:00-10:00"],
        }
    ]

    assert homeauto.save_cfg()

    # Clear in-memory state to force loading from the database
    homeauto.INTERFACES = {}
    homeauto.DEVICES = []
    homeauto.IP_TRIGGERS = []
    homeauto.CATEGORIES = []
    homeauto.SETTINGS = {}
    homeauto.SEQUENCE_CATEGORIES = []
    homeauto.SEQUENCES = []
    homeauto.SEQUENCE_GROUPS = []

    homeauto.load_cfg(homeauto.app)

    assert homeauto.IP_TRIGGERS
    trigger = homeauto.IP_TRIGGERS[0]
    assert trigger["enabled"] is False
    assert trigger["poll_interval_seconds"] == 15.0
    assert trigger["offline_grace_checks"] == 3
    assert trigger["online_grace_checks"] == 2
    assert trigger["respect_schedule"] is False
    assert trigger["schedule"] == ["08:00-10:00"]
