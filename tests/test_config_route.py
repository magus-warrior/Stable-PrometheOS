import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_config_route_removes_rrule():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        role = homeauto.Role(id=1, name='admin')
        homeauto.db.session.add(role)
        user = homeauto.User(id=1, username='admin', password_hash='', role=role)
        homeauto.db.session.add(user)
        homeauto.db.session.commit()

    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [{
        'interface': 'gpio0',
        'pin': 1,
        'type': 'relay',
        'name': 'r1',
        'schedule': ['RRULE:FREQ=DAILY;BYHOUR=0;BYMINUTE=0=ON'],
    }]
    # compile schedule to create rrule objects
    homeauto._parse_device_schedule(homeauto.DEVICES[0])

    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.get('/config')
        assert resp.status_code == 200
        data = resp.get_json()
        assert 'devices' in data
        assert 'schedule_objs' not in data['devices'][0]
