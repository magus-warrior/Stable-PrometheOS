import time
import homeauto
from homeauto.models import db


def setup_env():
    homeauto.MOCK_GPIO = True
    cfg = {
        "interfaces": {"gpio0": {"type": "GPIO"}},
        "settings": {},
        "categories": [],
        "devices": [{"interface": "gpio0", "pin": 1, "type": "relay", "name": "r1"}],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    return homeauto.DEVICES[0]


def test_respects_locks(tmp_path):
    dev = setup_env()
    homeauto.LOCK_UNTIL[(dev["interface"], dev["pin"])] = {
        'until': time.time() + 10,
        'source': 'schedule',
    }
    homeauto.set_device_state(dev, 1, actor="test")
    assert dev.get("value") != 1


def test_ignore_locks(tmp_path):
    dev = setup_env()
    homeauto.LOCK_UNTIL[(dev["interface"], dev["pin"])] = {
        'until': time.time() + 10,
        'source': 'schedule',
    }
    homeauto.app.config["IGNORE_LOCKS"] = True
    homeauto.set_device_state(dev, 1, actor="test")
    assert dev.get("value") == 1
    homeauto.app.config["IGNORE_LOCKS"] = False
