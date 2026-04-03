import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_disable_touch_category():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.CATEGORIES = ['kitchen', 'other']
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'sensor', 'sensor_type': 'button', 'name': 'b1', 'enabled': True, 'categories': ['kitchen']},
        {'interface': 'gpio0', 'pin': 3, 'type': 'relay', 'name': 'r1', 'categories': ['kitchen'], 'value': 1},
        {'interface': 'gpio0', 'pin': 4, 'type': 'sensor', 'sensor_type': 'button', 'name': 'b2', 'enabled': True, 'categories': ['other']},
    ]
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        admin_role = homeauto.Role(id=1, name='admin')
        user_role = homeauto.Role(id=2, name='user')
        homeauto.db.session.add_all([admin_role, user_role])
        admin_user = homeauto.User(id=1, username='admin', password_hash='', role=admin_role)
        reg_user = homeauto.User(id=2, username='user', password_hash='', role=user_role)
        homeauto.db.session.add_all([admin_user, reg_user])
        homeauto.db.session.commit()
    homeauto.setup_pins()
    with homeauto.app.test_client() as client:
        resp = client.post('/category/kitchen/touch_off')
        assert resp.status_code == 302
        with client.session_transaction() as sess:
            sess['_user_id'] = '2'
            sess['_fresh'] = True
        resp = client.post('/category/kitchen/touch_off')
        assert resp.status_code == 403
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.post('/category/kitchen/touch_off')
        assert resp.status_code == 200
        assert homeauto.DEVICES[0]['enabled'] is False
        assert homeauto.DEVICES[2]['enabled'] is True
