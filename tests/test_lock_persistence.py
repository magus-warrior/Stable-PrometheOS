import time

import homeauto


def _reset():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
    homeauto.state.lock_until.clear()
    homeauto.DEVICES.clear()


def test_lock_persistence():
    _reset()
    homeauto.DEVICES.append({
        'interface': 'gpio0',
        'pin': 1,
        'type': 'relay',
        'name': 'r',
        'schedule': ['RRULE:FREQ=HOURLY=ON'],
    })
    key = ('gpio0', 1)
    unlock_time = time.time() + 100
    homeauto.state.lock_until[key] = {'until': unlock_time, 'source': 'schedule'}
    homeauto.save_locks()

    homeauto.state.lock_until.clear()
    homeauto.load_locks(homeauto.app)
    assert homeauto.state.lock_until[key]['until'] == unlock_time
    assert homeauto.state.lock_until[key]['source'] == 'schedule'


def test_expired_lock_pruned():
    _reset()
    homeauto.DEVICES.append({
        'interface': 'gpio0',
        'pin': 1,
        'type': 'relay',
        'name': 'r',
        'schedule': ['RRULE:FREQ=HOURLY=ON'],
    })
    key = ('gpio0', 1)
    homeauto.state.lock_until[key] = {'until': time.time() - 10, 'source': 'schedule'}
    homeauto.save_locks()

    homeauto.state.lock_until.clear()
    homeauto.load_locks(homeauto.app)
    assert key not in homeauto.state.lock_until
    with homeauto.app.app_context():
        assert homeauto.Lock.query.count() == 0


def test_unscheduled_lock_pruned():
    _reset()
    # Device without schedule
    homeauto.DEVICES.append({
        'interface': 'gpio0',
        'pin': 1,
        'type': 'relay',
        'name': 'r',
    })
    key = ('gpio0', 1)
    homeauto.state.lock_until[key] = {'until': time.time() + 100, 'source': 'schedule'}
    homeauto.save_locks()

    homeauto.state.lock_until.clear()
    homeauto.load_locks(homeauto.app)
    assert key not in homeauto.state.lock_until
    with homeauto.app.app_context():
        assert homeauto.Lock.query.count() == 0
