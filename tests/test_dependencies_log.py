import json
from pathlib import Path

import homeauto


def _setup_admin():
    with homeauto.app.app_context():
        role = homeauto.Role.query.filter_by(name='admin').first()
        if role is None:
            role = homeauto.Role(id=1, name='admin')
            homeauto.db.session.add(role)
            homeauto.db.session.commit()

        user = homeauto.User.query.filter_by(username='admin').first()
        if user is None:
            user = homeauto.User(id=1, username='admin', password_hash='', role=role)
            homeauto.db.session.add(user)
            homeauto.db.session.commit()


def _login(client):
    with client.session_transaction() as sess:
        sess['_user_id'] = '1'


def test_dependencies_page_shows_log_link(tmp_path):
    _setup_admin()
    data = {
        "python_dependencies": {
            "status": "installed",
            "log": "logs/test.log",
            "code": 0,
            "non_zero": []
        }
    }
    Path("install_status.json").write_text(json.dumps(data))
    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)
    (log_dir / "test.log").write_text("hello")

    with homeauto.app.test_client() as client:
        _login(client)
        resp = client.get('/dependencies')
        assert b'/logs/test.log' in resp.data

        resp2 = client.get('/logs/test.log')
        assert resp2.status_code == 200
        assert b'hello' in resp2.data


def test_install_dependency_requires_admin_login():
    with homeauto.app.test_client() as client:
        resp = client.post('/api/dependencies/python/install')
        assert resp.status_code in (302, 401)
