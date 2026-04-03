import homeauto
from datetime import datetime, timedelta


def test_next_schedule_parsing():
    dev = {"schedule": ["RRULE:FREQ=DAILY;BYHOUR=0;BYMINUTE=0=ON"]}
    after = datetime(2023, 1, 1, 0, 0)
    nxt = homeauto._next_schedule_after(dev, after)
    assert nxt.date() == (after + timedelta(days=1)).date(), f"next={nxt}" 


def test_schedule_with_persist():
    dev = {"schedule": ["RRULE:FREQ=WEEKLY;BYDAY=MO;BYHOUR=5;BYMINUTE=30=OFF;PERSIST=07:00"]}
    after = datetime(2023, 1, 1, 0, 0)
    nxt = homeauto._next_schedule_after(dev, after)
    assert nxt.weekday() == 0, f"weekday={nxt.weekday()}"  # Monday
    assert nxt.hour == 5 and nxt.minute == 30, f"time={nxt.hour}:{nxt.minute}"


def test_split_schedule_lowercase():
    r, a = homeauto._split_schedule("RRULE:FREQ=DAILY;BYHOUR=0;BYMINUTE=0=on")
    assert r.endswith("BYMINUTE=0")
    assert a.lower().startswith("on")


def test_split_schedule_spaces():
    r, a = homeauto._split_schedule("RRULE:FREQ=DAILY;BYHOUR=0;BYMINUTE=0=OFF ;PERSIST")
    assert r.endswith("BYMINUTE=0")
    assert a.startswith("OFF")


def test_split_schedule_pipe_delimiter():
    r, a = homeauto._split_schedule("RRULE:FREQ=DAILY;BYHOUR=0;BYMINUTE=0|ON")
    assert r.endswith("BYMINUTE=0")
    assert a == "ON"


def test_next_schedule_timezone_conversion():
    dev = {"schedule": ["RRULE:FREQ=DAILY;BYHOUR=0;BYMINUTE=0|ON"]}
    after = datetime(2023, 1, 1, 12, 0)  # naive local time
    nxt = homeauto._next_schedule_after(dev, after)
    assert nxt.tzinfo is not None
    assert str(nxt.tzinfo) == str(homeauto.LOCAL_TZ)


def test_human_schedule_conversion():
    s = "Mon Tue Wed 21:16 -> ON persist until 21:39"
    rule = homeauto._human_to_rrule(s)
    assert rule.startswith("RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE;BYHOUR=21;BYMINUTE=16")
    assert rule.endswith("=ON;PERSIST=21:39")


def test_split_human_schedule():
    r, a = homeauto._split_schedule("Mon Tue 21:28 -> OFF")
    assert r.startswith("RRULE:FREQ=WEEKLY;BYDAY=MO,TU")
    assert a == "OFF"


def test_split_human_schedule_no_space_arrow():
    r, a = homeauto._split_schedule("Mon Tue 21:16->ON")
    assert r.startswith("RRULE:FREQ=WEEKLY;BYDAY=MO,TU;BYHOUR=21;BYMINUTE=16")
    assert a == "ON"


def test_fmt_schedule_active_low():
    """Active-low devices store logical states in schedules."""
    rule = {"rrule": "RRULE:FREQ=DAILY;BYHOUR=0;BYMINUTE=0", "state": 1}
    text = homeauto._fmt_schedule(rule)
    assert text.endswith("=ON"), text


def test_parse_schedule_active_low():
    dev = {"active_low": True, "schedule": ["RRULE:FREQ=DAILY;BYHOUR=0;BYMINUTE=0=ON"]}
    homeauto._parse_device_schedule(dev)
    assert dev["schedule_objs"][0]["state"] == 1
