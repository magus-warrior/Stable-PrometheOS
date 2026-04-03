import json

import homeauto
from homeauto.models import db, Profile, Role, User, Setting


def _auth_client():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
        role = Role(id=1, name='admin')
        user = User(id=1, username='admin', password_hash='', role=role)
        db.session.add_all([role, user])
        db.session.commit()
    client = homeauto.app.test_client()
    with client.session_transaction() as sess:
        sess['_user_id'] = '1'
        sess['_fresh'] = True
    return client


def test_cannot_delete_last_profile():
    client = _auth_client()
    with homeauto.app.app_context():
        db.session.add(Profile(name='Home', label='Home'))
        db.session.commit()
        profile_id = Profile.query.filter_by(name='Home').first().id

    resp = client.delete(f'/api/ip-triggers/profiles/{profile_id}')
    assert resp.status_code == 400
    assert 'last profile' in resp.get_json()['error'].lower()


def test_cannot_disable_last_enabled_profile():
    client = _auth_client()
    with homeauto.app.app_context():
        p1 = Profile(name='Home', label='Home')
        p2 = Profile(name='Away', label='Away')
        db.session.add_all([p1, p2])
        db.session.commit()
        db.session.add(Setting(key='ip_trigger_enabled_profile_ids', value=json.dumps([p1.id])))
        db.session.commit()
        profile_id = p1.id

    resp = client.post(f'/api/ip-triggers/profiles/{profile_id}/enabled', json={'enabled': False})
    assert resp.status_code == 400
    assert 'at least one enabled profile' in resp.get_json()['error'].lower()


def test_set_profile_override_with_expiry():
    client = _auth_client()
    with homeauto.app.app_context():
        db.session.add(Profile(name='Home', label='Home'))
        db.session.commit()

    resp = client.post(
        '/api/ip-triggers/profile-selection',
        json={
            'profile': 'Home',
            'override': True,
            'override_until': '2099-01-01T12:00:00Z',
        },
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body['override']['active'] is True
    assert body['override']['profile'] == 'Home'
    assert body['override']['expires_at']


def test_create_profile_rejects_overlapping_windows_strict_mode():
    client = _auth_client()
    with homeauto.app.app_context():
        db.session.add(Profile(name='Home', label='Home'))
        db.session.commit()

    create_home = client.post(
        '/api/ip-triggers/profiles',
        json={
            'name': 'Night',
            'windows': [{'start': '09:00', 'end': '12:00'}],
        },
    )
    assert create_home.status_code == 201

    resp = client.post(
        '/api/ip-triggers/profiles',
        json={
            'name': 'Away',
            'windows': [{'start': '11:30', 'end': '13:00'}],
        },
    )
    assert resp.status_code == 400
    message = resp.get_json()['error']
    assert 'strict schedule conflict' in message.lower()
    assert 'night' in message.lower()
    assert 'away' in message.lower()
    assert '11:30-13:00' in message


def test_update_profile_rejects_overlapping_windows_strict_mode():
    client = _auth_client()

    create_first = client.post(
        '/api/ip-triggers/profiles',
        json={
            'name': 'Home',
            'windows': [{'start': '07:00', 'end': '09:00'}],
        },
    )
    assert create_first.status_code == 201
    create_second = client.post(
        '/api/ip-triggers/profiles',
        json={
            'name': 'Away',
            'windows': [{'start': '12:00', 'end': '14:00'}],
        },
    )
    assert create_second.status_code == 201

    state = create_second.get_json()
    away = next(profile for profile in state['profiles'] if profile['name'] == 'Away')

    resp = client.put(
        f"/api/ip-triggers/profiles/{away['id']}",
        json={'windows': [{'start': '08:30', 'end': '10:00'}]},
    )
    assert resp.status_code == 400
    message = resp.get_json()['error']
    assert 'strict schedule conflict' in message.lower()
    assert 'away' in message.lower()
    assert 'home' in message.lower()
    assert '08:30-10:00' in message
