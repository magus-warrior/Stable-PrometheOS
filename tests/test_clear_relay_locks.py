import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def setup_db():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.app.config['LOGIN_DISABLED'] = False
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


def test_clear_relay_locks_route():
    setup_db()
    homeauto.LOCK_UNTIL.clear()
    homeauto.LOCK_UNTIL[('gpio0', 1)] = {'until': time.time() + 123, 'source': 'schedule'}
    homeauto.LOCK_UNTIL[('gpio0', 2)] = {'until': time.time() + 456, 'source': 'schedule'}
    homeauto.save_locks()
    with homeauto.app.test_client() as client:
        resp = client.post('/relays/clear-locks')
        assert resp.status_code == 302
        with client.session_transaction() as sess:
            sess['_user_id'] = '2'
            sess['_fresh'] = True
        resp = client.post('/relays/clear-locks')
        assert resp.status_code == 403
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.post('/relays/clear-locks')
        assert resp.status_code == 200
        data = resp.get_json()
        assert data == {'ok': True, 'cleared_count': 2}
        assert homeauto.LOCK_UNTIL == {}
