import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_turn_off_relays_route():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.app.config['LOGIN_DISABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.CATEGORIES = ['all']
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 1},
        {'interface': 'gpio0', 'pin': 2, 'type': 'relay', 'name': 'r2', 'value': 1},
        {'interface': 'gpio0', 'pin': 3, 'type': 'sensor', 'name': 's1', 'enabled': True},
    ]
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        admin_role = homeauto.Role(id=1, name='admin')
        user_role = homeauto.Role(id=2, name='user')
        homeauto.db.session.add_all([admin_role, user_role])
        admin_user = homeauto.User(id=1, username='admin', password_hash='', role=admin_role)
        reg_user = homeauto.User(id=2, username='user', password_hash='', role=user_role)
        d1 = homeauto.Device(id=1, interface_name='gpio0', pin=1, name='r1', type='relay')
        d2 = homeauto.Device(id=2, interface_name='gpio0', pin=2, name='r2', type='relay')
        homeauto.db.session.add_all([admin_user, reg_user, d1, d2])
        homeauto.db.session.flush()
        homeauto.db.session.add_all([
            homeauto.UserDeviceAccess(user_id=1, device_id=1, can_write=True),
            homeauto.UserDeviceAccess(user_id=1, device_id=2, can_write=True),
        ])
        homeauto.db.session.commit()
    homeauto.setup_pins()
    with homeauto.app.test_client() as client:
        resp = client.post('/relays/off')
        assert resp.status_code == 302
        with client.session_transaction() as sess:
            sess['_user_id'] = '2'
            sess['_fresh'] = True
        resp = client.post('/relays/off')
        assert resp.status_code == 403
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.post('/relays/off')
        assert resp.status_code == 200
        assert homeauto.PIN_STATE[('gpio0', 1)] == 0
        assert homeauto.PIN_STATE[('gpio0', 2)] == 0
        assert homeauto.DEVICES[2]['enabled'] is True
