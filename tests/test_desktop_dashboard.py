import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def _seed_user():
    role = homeauto.Role.query.filter_by(name='admin').first()
    if role is None:
        role = homeauto.Role(id=1, name='admin')
        homeauto.db.session.add(role)
        homeauto.db.session.flush()
    user = homeauto.User.query.get(1)
    if user is None:
        user = homeauto.User(id=1, username='admin', password_hash='', role=role)
        homeauto.db.session.add(user)
    homeauto.db.session.commit()


def _login(client):
    with client.session_transaction() as sess:
        sess['_user_id'] = '1'
        sess['_fresh'] = True


def test_default_dashboard_uses_standard_device_modal():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        _seed_user()

    with homeauto.app.test_client() as client:
        _login(client)
        resp = client.get('/')
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert 'modal-dialog modal-lg modal-dialog-scrollable modal-dialog-centered' in body
        assert 'modal-xl modal-fullscreen-lg-down' not in body
        assert 'Accept terminal provisioning registration payloads (IP required; MAC optional on first pairing)' in body


def test_desktop_dashboard_uses_fullscreen_device_modal():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        _seed_user()

    with homeauto.app.test_client() as client:
        _login(client)
        resp = client.get('/desktop')
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert 'modal-xl modal-fullscreen-lg-down' in body
        assert 'Desktop Editor' in body


def test_dashboard_exposes_touch_tuning_global_settings():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        _seed_user()

    with homeauto.app.test_client() as client:
        _login(client)
        resp = client.get('/')
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        for key in (
            'touch_debounce',
            'sensor_debounce',
            'touch_sensitivity',
            'sensor_threshold',
            'touch_alpha',
            'sensor_alpha',
            'touch_on_threshold',
            'touch_off_threshold',
            'poll_interval',
        ):
            assert f'id="setting-{key}"' in body
