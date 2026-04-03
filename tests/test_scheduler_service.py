import queue

import homeauto
from homeauto.models import Timer
from homeauto.extensions import db
from homeauto.services.scheduler import SchedulerService


def test_queue_event_coalesces():
    service = homeauto.scheduler
    old_queue = service.event_queue
    service.event_queue = queue.Queue(maxsize=1)
    evt1 = {"event": "pin", "data": {"interface": "i1", "pin": 1, "value": 0}}
    evt2 = {"event": "pin", "data": {"interface": "i1", "pin": 1, "value": 1}}
    service.queue_event(evt1)
    service.queue_event(evt2)
    assert service.event_queue.qsize() == 1
    assert service.event_queue.get()["data"]["value"] == 1
    service.event_queue = old_queue


def test_load_and_save_timers():
    service = homeauto.scheduler
    with homeauto.app.app_context():
        db.session.query(Timer).delete()
        db.session.add(
            Timer(interface_name="i1", pin=1, end=1.0, state=1, start=0.0, duration=5.0)
        )
        db.session.commit()
        service.load_timers()
    assert service.timers == {("i1", 1): {"end": 1.0, "state": 1, "start": 0.0, "duration": 5.0}}
    service.timers[("i1", 1)] = {"end": 2.0, "state": 0, "start": 1.0, "duration": 4.0}
    with homeauto.app.app_context():
        service.save_timers()
        rows = Timer.query.all()
    assert len(rows) == 1
    row = rows[0]
    assert row.end == 2.0 and row.state == 0 and row.start == 1.0 and row.duration == 4.0


def test_queue_event_handles_non_dict_payload_when_full():
    """Events with list payloads should not crash when the queue is full."""

    q = queue.Queue(maxsize=1)
    scheduler = SchedulerService(lambda: None, event_queue=q)

    snapshot_evt = {
        "event": "snapshot",
        "data": [{"interface": "gpio", "pin": 1, "value": 0}],
    }
    q.put_nowait(snapshot_evt)

    change_evt = {
        "event": "change",
        "data": {"interface": "gpio", "pin": 1, "value": 1},
    }

    scheduler.queue_event(change_evt)

    assert q.qsize() == 1
    assert q.get_nowait() == change_evt


def test_queue_event_drops_all_duplicate_change_events():
    """When full, duplicate change events should be pruned to avoid backlog."""

    q = queue.Queue(maxsize=3)
    scheduler = SchedulerService(lambda: None, event_queue=q)

    evt_old_1 = {"event": "change", "data": {"interface": "i1", "pin": 1, "value": 0}}
    evt_old_2 = {"event": "change", "data": {"interface": "i1", "pin": 1, "value": 1}}
    evt_other = {"event": "change", "data": {"interface": "i2", "pin": 2, "value": 0}}

    q.put_nowait(evt_old_1)
    q.put_nowait(evt_old_2)
    q.put_nowait(evt_other)

    latest_evt = {"event": "change", "data": {"interface": "i1", "pin": 1, "value": 2}}
    scheduler.queue_event(latest_evt)

    assert q.qsize() == 2
    assert q.get_nowait() == evt_other
    assert q.get_nowait() == latest_evt


def test_queue_event_fans_out_to_all_registered_listeners():
    scheduler = SchedulerService(lambda: None)

    listener_one = scheduler.register_listener()
    listener_two = scheduler.register_listener()

    change_evt = {"event": "change", "data": {"interface": "i1", "pin": 1, "value": 42}}

    scheduler.queue_event(change_evt)

    assert listener_one.qsize() == 1
    assert listener_two.qsize() == 1
    assert listener_one.get_nowait() == change_evt
    assert listener_two.get_nowait() == change_evt

    scheduler.unregister_listener(listener_one)
    scheduler.unregister_listener(listener_two)
