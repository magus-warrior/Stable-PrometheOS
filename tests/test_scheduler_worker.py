import time
import threading
from datetime import datetime
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_scheduler_worker_triggers():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    now = datetime.now(homeauto.LOCAL_TZ)
    sec = (now.second + 1) % 60
    homeauto.DEVICES = [
        {
            'interface': 'gpio0',
            'pin': 1,
            'type': 'relay',
            'name': 'r1',
            'value': 0,
            'schedule': [f'RRULE:FREQ=MINUTELY;BYSECOND={sec}=ON'],
        }
    ]
    homeauto.setup_pins()
    homeauto.SCHEDULE_HEAP.clear()

    captured = []
    original_write = homeauto.write_pin

    def fake_write(dev, val):
        captured.append(val)

    homeauto.write_pin = fake_write
    homeauto.state.exit_event = threading.Event()

    t = threading.Thread(target=homeauto.scheduler_worker, daemon=True)
    t.start()
    time.sleep(1.5)
    homeauto.state.exit_event.set()
    t.join(timeout=5)

    homeauto.write_pin = original_write

    assert captured, 'Scheduler did not trigger'
    assert captured[0] == 1


def test_scheduler_worker_updates_during_idle():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {
            'interface': 'gpio0',
            'pin': 1,
            'type': 'relay',
            'name': 'r1',
            'value': 0,
            'schedule': [],
        }
    ]
    homeauto.setup_pins()
    homeauto.SCHEDULE_HEAP.clear()

    captured = []
    original_write = homeauto.write_pin

    def fake_write(dev, val):
        captured.append(time.time())

    homeauto.write_pin = fake_write
    homeauto.state.exit_event = threading.Event()

    t = threading.Thread(target=homeauto.scheduler_worker, daemon=True)
    t.start()
    time.sleep(0.5)

    now = datetime.now(homeauto.LOCAL_TZ)
    sec = (now.second + 1) % 60
    start = time.time()
    homeauto.update_device(homeauto.DEVICES[0], {'schedule': [f'RRULE:FREQ=MINUTELY;BYSECOND={sec}=ON']})

    time.sleep(2)
    homeauto.state.exit_event.set()
    t.join(timeout=5)

    homeauto.write_pin = original_write

    assert captured, 'Updated schedule not processed'
    assert captured[0] - start < 2.5


def test_scheduler_worker_idle_not_busy():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = []
    homeauto.setup_pins()
    homeauto.SCHEDULE_HEAP.clear()

    loops = []
    orig_sched_log = homeauto.sched_log

    def fake_sched_log(msg, *args):
        if msg.startswith('cycle start'):
            loops.append(time.time())
        # Do not spam stdout during tests

    homeauto.sched_log = fake_sched_log
    homeauto.state.exit_event = threading.Event()

    t = threading.Thread(target=homeauto.scheduler_worker, daemon=True)
    t.start()
    time.sleep(0.3)
    homeauto.state.exit_event.set()
    homeauto.SCHED_EVENT.set()
    t.join(timeout=5)
    homeauto.sched_log = orig_sched_log

    assert len(loops) <= 2, f'scheduler ran too many cycles: {len(loops)}'


def test_scheduler_worker_recurring_minutely():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    now = datetime.now(homeauto.LOCAL_TZ)
    sec1 = (now.second + 1) % 60
    sec2 = (sec1 + 1) % 60
    homeauto.DEVICES = [
        {
            'interface': 'gpio0',
            'pin': 1,
            'type': 'relay',
            'name': 'r1',
            'value': 0,
            'schedule': [f'RRULE:FREQ=MINUTELY;BYSECOND={sec1},{sec2}=ON'],
        }
    ]
    homeauto.setup_pins()
    homeauto.SCHEDULE_HEAP.clear()

    captured = []
    original_write = homeauto.write_pin

    def fake_write(dev, val):
        captured.append(val)

    homeauto.write_pin = fake_write
    homeauto.state.exit_event = threading.Event()

    t = threading.Thread(target=homeauto.scheduler_worker, daemon=True)
    t.start()
    time.sleep(3)
    homeauto.state.exit_event.set()
    t.join(timeout=5)

    homeauto.write_pin = original_write

    assert len(captured) >= 2, f'expected multiple triggers, got {captured}'


def test_scheduler_worker_applies_persist_lock_and_timer(monkeypatch):
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {
            'interface': 'gpio0',
            'pin': 1,
            'type': 'relay',
            'name': 'r1',
            'value': 0,
            'schedule': [],
        }
    ]
    homeauto.setup_pins()
    homeauto.SCHEDULE_HEAP.clear()
    homeauto.LOCK_UNTIL.clear()

    class _FakeRule:
        def after(self, *_args, **_kwargs):
            return None

    now = datetime.now(homeauto.LOCAL_TZ).replace(second=0, microsecond=0)
    event_time = now - homeauto.timedelta(seconds=1)
    until_dt = now + homeauto.timedelta(minutes=5)
    entry = {
        'state': 1,
        'persist': True,
        'until': until_dt.strftime('%H:%M'),
        'rule': _FakeRule(),
    }
    homeauto.SCHEDULE_HEAP.append((event_time, 0, homeauto.DEVICES[0], entry))

    captured = []
    original_write = homeauto.write_pin

    def fake_write(dev, val):
        captured.append((dev['interface'], dev['pin'], val))

    homeauto.write_pin = fake_write

    added = []

    def fake_add_timer(iface, pin, minutes, new_state, force=False):
        added.append((iface, pin, minutes, new_state, force))

    monkeypatch.setattr(homeauto.core, 'add_timer', fake_add_timer)

    homeauto.state.exit_event = threading.Event()
    t = threading.Thread(target=homeauto.scheduler_worker, daemon=True)
    t.start()
    time.sleep(0.25)
    homeauto.state.exit_event.set()
    t.join(timeout=5)
    homeauto.write_pin = original_write

    assert captured and captured[0][2] == 1
    key = ('gpio0', 1)
    assert key in homeauto.LOCK_UNTIL
    assert homeauto.LOCK_UNTIL[key]['source'] == 'schedule'
    assert added and added[0][0:2] == key
    assert added[0][3] == 0
