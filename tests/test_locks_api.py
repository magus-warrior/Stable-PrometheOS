import time

import homeauto


def _setup_env():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.LOCK_UNTIL.clear()


def test_list_locks_returns_only_active_entries():
    _setup_env()
    now = time.time()
    homeauto.LOCK_UNTIL[('gpio0', 1)] = {'until': now + 90, 'source': 'sensor'}
    homeauto.LOCK_UNTIL[('gpio0', 2)] = {'until': now - 1, 'source': 'schedule'}
    homeauto.LOCK_UNTIL[('gpio0', 3)] = now + 120  # legacy format

    with homeauto.app.test_client() as client:
        resp = client.get('/locks')

    assert resp.status_code == 200
    data = resp.get_json()
    assert 'gpio0:1' in data
    assert data['gpio0:1']['source'] == 'sensor'
    assert 'gpio0:2' not in data
    assert data['gpio0:3']['source'] == 'schedule'


def test_cancel_lock_removes_entry():
    _setup_env()
    homeauto.LOCK_UNTIL[('gpio0', 4)] = {'until': time.time() + 90, 'source': 'motion'}

    with homeauto.app.test_client() as client:
        resp = client.delete('/lock/gpio0/4')
        missing = client.delete('/lock/gpio0/4')

    assert resp.status_code == 200
    assert resp.get_json() == {'ok': True}
    assert ('gpio0', 4) not in homeauto.LOCK_UNTIL
    assert missing.status_code == 404
