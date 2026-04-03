import homeauto
from datetime import datetime, timedelta

def setup_env(start, end):
    homeauto.app.testing = True
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        role = homeauto.Role(id=1, name='user')
        user = homeauto.User(id=1, username='u', password_hash='', role=role)
        iface = homeauto.Interface(name='gpio0', type='GPIO')
        dev = homeauto.Device(id=1, interface_name='gpio0', pin=1, type='relay', name='r1')
        homeauto.db.session.add_all([role, user, iface, dev])
        homeauto.db.session.commit()
        perm = homeauto.UserDeviceAccess(user_id=user.id, device_id=dev.id, can_read=True, can_write=True)
        sched = homeauto.AccessSchedule(
            user_id=user.id,
            device_id=dev.id,
            day=datetime.now(homeauto.LOCAL_TZ).weekday(),
            start_time=start,
            end_time=end,
        )
        homeauto.db.session.add_all([perm, sched])
        homeauto.db.session.commit()
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [{'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'}]


def test_device_writable_within_schedule():
    now = datetime.now(homeauto.LOCAL_TZ)
    start = (now - timedelta(minutes=1)).time()
    end = (now + timedelta(minutes=1)).time()
    setup_env(start, end)
    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.get('/config')
        data = resp.get_json()
        assert data['devices'][0]['can_write'] is True


def test_device_non_writable_outside_schedule():
    now = datetime.now(homeauto.LOCAL_TZ)
    start = (now + timedelta(minutes=1)).time()
    end = (now + timedelta(minutes=2)).time()
    setup_env(start, end)
    with homeauto.app.test_client() as client:
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        resp = client.get('/config')
        data = resp.get_json()
        assert data['devices'][0]['can_write'] is False
