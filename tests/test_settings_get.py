import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_settings_get_returns_info():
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
    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.get('/settings')
        assert resp.status_code == 200
        data = resp.get_json()
        assert 'settings' in data
        assert 'setting_info' in data
        for key, info in data['setting_info'].items():
            assert key in data['settings']
            assert 'default' in info and 'description' in info
