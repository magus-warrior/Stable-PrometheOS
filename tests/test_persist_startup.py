import sys
from pathlib import Path
from datetime import datetime, timedelta

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def _setup_env():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}


def test_persist_with_until_applied_on_start():
    _setup_env()
    now = datetime.now(homeauto.LOCAL_TZ).replace(second=0, microsecond=0)
    start = now - timedelta(minutes=1)
    end = start + timedelta(minutes=2)
    rule = (
        f"RRULE:FREQ=DAILY;BYHOUR={start.hour};BYMINUTE={start.minute}=ON;"
        f"PERSIST={end.strftime('%H:%M')}"
    )
    homeauto.DEVICES = [
        {
            'interface': 'gpio0',
            'pin': 1,
            'type': 'relay',
            'name': 'r1',
            'value': 0,
            'schedule': [rule],
        }
    ]
    homeauto.setup_pins()
    homeauto.SCHEDULE_HEAP.clear()
    homeauto.LOCK_UNTIL.clear()
    homeauto.TIMERS.clear()

    captured = []
    original_write = homeauto.write_pin

    def fake_write(dev, val):
        captured.append(val)

    homeauto.write_pin = fake_write
    homeauto._build_schedule_heap()
    homeauto.write_pin = original_write

    assert captured and captured[-1] == 1
    key = ('gpio0', 1)
    end_ts = end.replace(tzinfo=homeauto.LOCAL_TZ).timestamp()
    assert key in homeauto.LOCK_UNTIL
    lock = homeauto.LOCK_UNTIL[key]
    assert lock['source'] == 'schedule'
    assert abs(lock['until'] - end_ts) < 2
    assert key in homeauto.TIMERS
    timer = homeauto.TIMERS[key]
    assert timer['state'] == 0
    assert abs(timer['end'] - end_ts) < 2
    homeauto.LOCK_UNTIL.clear()
    homeauto.TIMERS.clear()


def test_persist_until_next_event_on_start():
    _setup_env()
    now = datetime.now(homeauto.LOCAL_TZ).replace(second=0, microsecond=0)
    start = now - timedelta(minutes=1)
    off_time = start + timedelta(minutes=2)
    on_rule = (
        f"RRULE:FREQ=DAILY;BYHOUR={start.hour};BYMINUTE={start.minute}=ON;PERSIST"
    )
    off_rule = (
        f"RRULE:FREQ=DAILY;BYHOUR={off_time.hour};BYMINUTE={off_time.minute}=OFF"
    )
    homeauto.DEVICES = [
        {
            'interface': 'gpio0',
            'pin': 1,
            'type': 'relay',
            'name': 'r1',
            'value': 0,
            'schedule': [on_rule, off_rule],
        }
    ]
    homeauto.setup_pins()
    homeauto.SCHEDULE_HEAP.clear()
    homeauto.LOCK_UNTIL.clear()
    homeauto.TIMERS.clear()

    captured = []
    original_write = homeauto.write_pin

    def fake_write(dev, val):
        captured.append(val)

    homeauto.write_pin = fake_write
    homeauto._build_schedule_heap()
    homeauto.write_pin = original_write

    assert captured and captured[-1] == 1
    key = ('gpio0', 1)
    off_ts = off_time.replace(tzinfo=homeauto.LOCAL_TZ).timestamp()
    assert key in homeauto.LOCK_UNTIL
    lock = homeauto.LOCK_UNTIL[key]
    assert lock['source'] == 'schedule'
    assert abs(lock['until'] - off_ts) < 2
    assert key not in homeauto.TIMERS
    homeauto.LOCK_UNTIL.clear()
    homeauto.TIMERS.clear()
