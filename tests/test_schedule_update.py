import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import time
import homeauto
from homeauto.models import db


def test_update_device_schedule(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {
                'interface': 'gpio0',
                'pin': 1,
                'type': 'relay',
                'name': 'r1',
                'schedule': [
                    'RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE;BYHOUR=19;BYMINUTE=39=ON;PERSIST=19:43'
                ],
            }
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert len(homeauto.DEVICES[0]['schedule']) == 1

    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.test_client() as client:
        resp = client.put(
            '/device/gpio0/1',
            json={
                'schedule': [
                    'RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH;BYHOUR=19;BYMINUTE=39=ON;PERSIST=19:43',
                    'RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH;BYHOUR=22;BYMINUTE=12=OFF;PERSIST=22:24',
                    'RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH;BYHOUR=19;BYMINUTE=39=ON;PERSIST=19:43',
                ]
            },
        )
        assert resp.status_code == 200

    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert homeauto.DEVICES[0]['schedule'] == [
        'RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH;BYHOUR=19;BYMINUTE=39=ON;PERSIST=19:43',
        'RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH;BYHOUR=22;BYMINUTE=12=OFF;PERSIST=22:24',
    ]
    homeauto.SCHEDULE_HEAP.clear()


def test_update_device_schedules_key(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {
                'interface': 'gpio0',
                'pin': 1,
                'type': 'relay',
                'name': 'r1',
            }
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)

    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.test_client() as client:
        resp = client.put(
            '/device/gpio0/1',
            json={
                'schedules': [
                    'RRULE:FREQ=DAILY;BYHOUR=1;BYMINUTE=0=ON',
                ]
            },
        )
        assert resp.status_code == 200

    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert homeauto.DEVICES[0]['schedule'] == [
        'RRULE:FREQ=DAILY;BYHOUR=1;BYMINUTE=0=ON'
    ]
    homeauto.SCHEDULE_HEAP.clear()


def test_add_device_schedules_key(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)

    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.test_client() as client:
        resp = client.post(
            '/device',
            json={
                'interface': 'gpio0',
                'pin': 1,
                'type': 'relay',
                'name': 'r1',
                'schedules': ['RRULE:FREQ=DAILY;BYHOUR=2;BYMINUTE=0=ON'],
            },
        )
        assert resp.status_code == 201

    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert len(homeauto.DEVICES) == 1
    assert homeauto.DEVICES[0]['schedule'] == ['RRULE:FREQ=DAILY;BYHOUR=2;BYMINUTE=0=ON']
    homeauto.SCHEDULE_HEAP.clear()


def test_delete_schedule_clears_lock(tmp_path):
    homeauto.MOCK_GPIO = True
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': [],
        'devices': [
            {
                'interface': 'gpio0',
                'pin': 1,
                'type': 'relay',
                'name': 'r1',
                'schedule': ['RRULE:FREQ=DAILY;BYHOUR=1;BYMINUTE=0=ON'],
            }
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)

    key = ('gpio0', 1)
    homeauto.LOCK_UNTIL[key] = {'until': time.time() + 123, 'source': 'schedule'}
    homeauto.save_locks()
    with homeauto.app.app_context():
        assert homeauto.Lock.query.get(('gpio0', 1)) is not None

    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.test_client() as client:
        resp = client.put('/device/gpio0/1', json={'schedule': []})
        assert resp.status_code == 200

    assert key not in homeauto.LOCK_UNTIL
    with homeauto.app.app_context():
        assert homeauto.Lock.query.get(('gpio0', 1)) is None
    homeauto.SCHEDULE_HEAP.clear()
