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


def test_json_get_routes_are_served_with_no_store_cache_headers():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        _seed_user()

    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True

        response = client.get('/api/settings')

    assert response.status_code == 200
    assert response.headers.get('Cache-Control') == 'no-store, no-cache, must-revalidate, max-age=0'
    assert response.headers.get('Pragma') == 'no-cache'
    assert response.headers.get('Expires') == '0'
