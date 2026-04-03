import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_category_set_route(tmp_path):
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.CATEGORIES = ['house']
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'categories': ['house'], 'value': 0},
        {'interface': 'gpio0', 'pin': 2, 'type': 'sensor', 'name': 's1', 'categories': ['house'], 'enabled': True},
    ]
    homeauto.setup_pins()
    with homeauto.app.test_client() as client:
        resp = client.post('/category/house/set', json={'value': 1})
        assert resp.status_code == 200
        assert homeauto.PIN_STATE[('gpio0', 1)] == 1
        assert homeauto.DEVICES[1]['enabled'] is True
        resp = client.post('/category/house/set', json={'value': 0, 'include_sensors': False})
        assert resp.status_code == 200
        assert homeauto.PIN_STATE[('gpio0', 1)] == 0
        assert homeauto.DEVICES[1]['enabled'] is True
        resp = client.post('/category/house/set', json={'value': 0})
        assert resp.status_code == 200
        assert homeauto.DEVICES[1]['enabled'] is False
