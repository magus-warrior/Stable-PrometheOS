import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_category_set_sensor_change_event_includes_enabled_flag():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.CATEGORIES = ['house']
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 2, 'type': 'sensor', 'name': 's1', 'categories': ['house'], 'enabled': True},
    ]
    homeauto.setup_pins()

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)
    try:
        with homeauto.app.test_client() as client:
            resp = client.post('/category/house/set', json={'value': 0})
            assert resp.status_code == 200
    finally:
        homeauto.scheduler.queue_event = old_queue

    assert captured
    evt = captured[-1]
    assert evt['event'] == 'change'
    assert evt['data']['interface'] == 'gpio0'
    assert evt['data']['pin'] == 2
    assert evt['data']['value'] == 0
    assert evt['data']['enabled'] is False
