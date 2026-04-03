import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def _setup_admin():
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


def _login(client):
    with client.session_transaction() as sess:
        sess['_user_id'] = '1'
        sess['_fresh'] = True


def test_update_threshold_and_poll():
    _setup_admin()
    with homeauto.app.test_client() as client:
        _login(client)
        resp = client.put(
            '/settings',
            json={
                'touch_on_threshold': 0.7,
                'touch_off_threshold': 0.3,
                'poll_interval': 0.2,
            },
        )
        assert resp.status_code == 200
        assert homeauto.SETTINGS['touch_on_threshold'] == 0.7
        assert homeauto.SETTINGS['touch_off_threshold'] == 0.3
        assert homeauto.SETTINGS['poll_interval'] == 0.2


def test_touch_off_threshold_must_be_below_on():
    _setup_admin()
    with homeauto.app.test_client() as client:
        _login(client)
        resp = client.put(
            '/settings',
            json={'touch_on_threshold': 0.5, 'touch_off_threshold': 0.5},
        )
        assert resp.status_code == 400
        assert resp.get_json()['error'] == 'touch_off_threshold must be lower than touch_on_threshold'


def test_touch_off_threshold_minimum():
    _setup_admin()
    with homeauto.app.test_client() as client:
        _login(client)
        resp = client.put('/settings', json={'touch_off_threshold': 0.1})
        assert resp.status_code == 400
        assert resp.get_json()['error'] == 'touch_off_threshold must be at least 0.2'


def test_update_unrelated_setting_with_invalid_existing_thresholds():
    _setup_admin()
    homeauto.SETTINGS['touch_on_threshold'] = 0.5
    homeauto.SETTINGS['touch_off_threshold'] = 0.5
    with homeauto.app.test_client() as client:
        _login(client)
        resp = client.put('/settings', json={'touch_debounce': 0.1})
        assert resp.status_code == 200
        assert homeauto.SETTINGS['touch_debounce'] == 0.1
