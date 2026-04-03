import sys
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_build_rrule_weekly_next_day():
    after = datetime(2023, 1, 1, 9, 0, tzinfo=ZoneInfo('UTC'))
    rule = homeauto.build_rrule('WEEKLY', 'MO', 8, 0, 'UTC', after)
    r = homeauto.rrule.rrulestr(rule)
    nxt = r.after(after, inc=True)
    assert nxt.weekday() == 0
    assert nxt.hour == 8 and nxt.minute == 0
