import sys
from datetime import time, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def _setup_env():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.app.config['LOGIN_DISABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [{'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 0}]
    homeauto.setup_pins()


def test_set_pin_authorized():
    _setup_env()
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        u1 = homeauto.User(id=1, username='u1', password_hash='')
        d1 = homeauto.Device(id=1, interface_name='gpio0', pin=1, name='r1', type='relay')
        homeauto.db.session.add_all([u1, d1])
        homeauto.db.session.flush()
        homeauto.db.session.add(homeauto.UserDeviceAccess(user_id=1, device_id=1, can_write=True))
        homeauto.db.session.commit()
    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.post('/set/gpio0/1', json={'value': 1})
        assert resp.status_code == 200
        assert homeauto.PIN_STATE[('gpio0', 1)] == 1
    homeauto.app.config['LOGIN_DISABLED'] = True


def test_set_pin_unauthorized():
    _setup_env()
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        u1 = homeauto.User(id=1, username='u1', password_hash='')
        u2 = homeauto.User(id=2, username='u2', password_hash='')
        d1 = homeauto.Device(id=1, interface_name='gpio0', pin=1, name='r1', type='relay')
        homeauto.db.session.add_all([u1, u2, d1])
        homeauto.db.session.flush()
        homeauto.db.session.add(homeauto.UserDeviceAccess(user_id=1, device_id=1, can_write=True))
        homeauto.db.session.commit()
    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '2'
            sess['_fresh'] = True
        resp = client.post('/set/gpio0/1', json={'value': 1})
        assert resp.status_code == 403
    homeauto.app.config['LOGIN_DISABLED'] = True


def test_set_pin_out_of_schedule():
    _setup_env()
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        u1 = homeauto.User(id=1, username='u1', password_hash='')
        d1 = homeauto.Device(id=1, interface_name='gpio0', pin=1, name='r1', type='relay')
        homeauto.db.session.add_all([u1, d1])
        homeauto.db.session.flush()
        homeauto.db.session.add(homeauto.UserDeviceAccess(user_id=1, device_id=1, can_write=True))
        # schedule outside current time
        day = homeauto.datetime.now(homeauto.LOCAL_TZ).weekday()
        homeauto.db.session.add(
            homeauto.AccessSchedule(
                user_id=1,
                device_id=1,
                day=day,
                start_time=time(0, 0),
                end_time=time(0, 1),
            )
        )
        homeauto.db.session.commit()
    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.post('/set/gpio0/1', json={'value': 1})
        assert resp.status_code == 403
    homeauto.app.config['LOGIN_DISABLED'] = True


def test_set_pin_authorized_overnight(monkeypatch):
    _setup_env()

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2024, 1, 2, 0, 30, tzinfo=tz)

    monkeypatch.setattr(homeauto, 'datetime', FixedDateTime)

    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        u1 = homeauto.User(id=1, username='u1', password_hash='')
        d1 = homeauto.Device(id=1, interface_name='gpio0', pin=1, name='r1', type='relay')
        homeauto.db.session.add_all([u1, d1])
        homeauto.db.session.flush()
        homeauto.db.session.add(homeauto.UserDeviceAccess(user_id=1, device_id=1, can_write=True))
        day = homeauto.datetime.now(homeauto.LOCAL_TZ).weekday()
        homeauto.db.session.add(
            homeauto.AccessSchedule(
                user_id=1,
                device_id=1,
                day=day,
                start_time=time(23, 0),
                end_time=time(1, 0),
            )
        )
        homeauto.db.session.commit()

    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.post('/set/gpio0/1', json={'value': 1})
        assert resp.status_code == 200
        assert homeauto.PIN_STATE[('gpio0', 1)] == 1
    homeauto.app.config['LOGIN_DISABLED'] = True


def test_set_pin_unauthorized_overnight(monkeypatch):
    _setup_env()

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2024, 1, 2, 12, 0, tzinfo=tz)

    monkeypatch.setattr(homeauto, 'datetime', FixedDateTime)

    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        u1 = homeauto.User(id=1, username='u1', password_hash='')
        d1 = homeauto.Device(id=1, interface_name='gpio0', pin=1, name='r1', type='relay')
        homeauto.db.session.add_all([u1, d1])
        homeauto.db.session.flush()
        homeauto.db.session.add(homeauto.UserDeviceAccess(user_id=1, device_id=1, can_write=True))
        day = homeauto.datetime.now(homeauto.LOCAL_TZ).weekday()
        homeauto.db.session.add(
            homeauto.AccessSchedule(
                user_id=1,
                device_id=1,
                day=day,
                start_time=time(23, 0),
                end_time=time(1, 0),
            )
        )
        homeauto.db.session.commit()

    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.post('/set/gpio0/1', json={'value': 1})
        assert resp.status_code == 403
    homeauto.app.config['LOGIN_DISABLED'] = True
