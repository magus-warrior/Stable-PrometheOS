import sys
from pathlib import Path
from datetime import datetime, timedelta

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_schedule_triggers_two_minutes():
    now = datetime.now(homeauto.LOCAL_TZ).replace(microsecond=0)
    future = now + timedelta(minutes=2)
    rule = (
        f"RRULE:FREQ=DAILY;BYHOUR={future.hour};"
        f"BYMINUTE={future.minute};BYSECOND={future.second}=ON"
    )
    dev = {"schedule": [rule]}
    nxt = homeauto._next_schedule_after(dev, now)
    assert nxt.replace(microsecond=0) == future
    assert str(nxt.tzinfo) == str(homeauto.LOCAL_TZ)

