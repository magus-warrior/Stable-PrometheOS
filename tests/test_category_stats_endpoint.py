import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_category_stats_endpoint():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.CATEGORIES = ['Living Room', 'Kitchen']
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'categories': ['Living Room'], 'value': 1},
        {'interface': 'gpio0', 'pin': 2, 'type': 'relay', 'name': 'r2', 'categories': ['Living Room'], 'value': 0},
        {'interface': 'gpio0', 'pin': 3, 'type': 'sensor', 'sensor_type': 'button', 'name': 't1', 'categories': ['Living Room'], 'enabled': True},
        {'interface': 'gpio0', 'pin': 4, 'type': 'sensor', 'sensor_type': 'button', 'name': 't2', 'categories': ['Living Room'], 'enabled': False},
        {'interface': 'gpio0', 'pin': 5, 'type': 'sensor', 'sensor_type': 'button', 'name': 's3', 'categories': ['Living Room'], 'enabled': True},
        {'interface': 'gpio0', 'pin': 6, 'type': 'relay', 'name': 'k1', 'categories': ['Kitchen'], 'value': 1},
    ]
    homeauto.setup_pins()
    with homeauto.app.test_client() as client:
        resp = client.get('/categories/stats')
        assert resp.status_code == 200
        data = resp.get_json()
        living = next(item for item in data if item['name'] == 'Living Room')
        assert living['relay'] == {'total': 2, 'on': 1, 'off': 1}
        assert living['touch'] == {'total': 3, 'on': 2, 'off': 1}
        kitchen = next(item for item in data if item['name'] == 'Kitchen')
        assert kitchen['relay'] == {'total': 1, 'on': 1, 'off': 0}
        assert kitchen['touch'] == {'total': 0, 'on': 0, 'off': 0}
