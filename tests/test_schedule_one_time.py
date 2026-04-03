import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_parse_one_time_schedule_next_occurrence_uses_dtstart():
    rule = "RRULE:FREQ=DAILY;COUNT=1;BYHOUR=6;BYMINUTE=45;DTSTART=20301224T064500=ON"
    anchor = datetime(2030, 12, 24, 6, 0, tzinfo=homeauto.LOCAL_TZ)
    dev = {"schedule": [rule]}

    nxt = homeauto._next_schedule_after(dev, anchor)

    assert nxt == datetime(2030, 12, 24, 6, 45, tzinfo=homeauto.LOCAL_TZ)


def test_one_time_schedule_round_trips_through_split_format():
    rule = "RRULE:FREQ=DAILY;COUNT=1;BYHOUR=7;BYMINUTE=30;DTSTART=20310102T073000=OFF"

    rrule_part, action = homeauto._split_schedule(rule)
    rebuilt = homeauto._fmt_schedule({"rrule": rrule_part, "state": 1 if action == "ON" else 0})

    assert "COUNT=1" in rebuilt
    assert "DTSTART=20310102T073000" in rebuilt
    assert rebuilt.endswith("=OFF")
