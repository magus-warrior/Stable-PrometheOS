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


def test_dashboard_uses_asset_version_query_param_and_no_store_cache_headers():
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
    asset_version = str(homeauto.core.ASSET_VERSION)
    assert f"js/main.js?v={asset_version}" in body
    assert f"css/index.css?v={asset_version}" in body
    assert resp.headers.get('Cache-Control') == 'no-store, no-cache, must-revalidate, max-age=0'
    assert resp.headers.get('Pragma') == 'no-cache'
    assert resp.headers.get('Expires') == '0'


def test_static_assets_are_served_with_no_store_cache_headers():
    homeauto.app.testing = True
    with homeauto.app.test_client() as client:
        resp = client.get('/static/js/main.js')

    assert resp.status_code == 200
    assert resp.headers.get('Cache-Control') == 'no-store, no-cache, must-revalidate, max-age=0'
    assert resp.headers.get('Pragma') == 'no-cache'
    assert resp.headers.get('Expires') == '0'


def test_login_template_uses_versioned_static_assets():
    body = Path('templates/login.html').read_text()
    assert "url_for('static', filename='css/login.css', v=asset_version)" in body
    assert "url_for('static', filename='js/bootstrap/bootstrap.bundle.min.js', v=asset_version)" in body
