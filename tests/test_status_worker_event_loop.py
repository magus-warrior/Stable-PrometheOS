import threading
import homeauto.core as core
from homeauto.background import status_worker
from homeauto.core.state import state
from homeauto.services.scheduler import SchedulerService


def test_status_worker_forwards_events():
    old_sched = core.scheduler
    core.scheduler = SchedulerService(lambda: None)
    try:
        # ensure queues are empty
        while not core.EVENT_QUEUE.empty():
            core.EVENT_QUEUE.get()
        while not core.scheduler.event_queue.empty():
            core.scheduler.event_queue.get()
        # put event into EVENT_QUEUE
        core.EVENT_QUEUE.put({"event": "test", "data": {"value": 1}})
        t = threading.Thread(target=status_worker)
        t.start()
        evt = core.scheduler.event_queue.get(timeout=1)
        assert evt["data"]["value"] == 1
    finally:
        state.exit_event.set()
        t.join(timeout=1)
        state.exit_event.clear()
        core.scheduler = old_sched
