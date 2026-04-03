import homeauto
from homeauto.extensions import db
from homeauto.models import Timer


class DummyEvent:
    def __init__(self, loops: int):
        self._remaining = loops

    def is_set(self) -> bool:
        return self._remaining <= 0

    def wait(self, _timeout: float) -> None:
        self._remaining -= 1


def _setup_env():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.INTERFACES = {'i1': {'type': 'GPIO'}}
    homeauto.TIMERS.clear()
    homeauto.state.timers_dirty = False
    with homeauto.app.app_context():
        db.session.query(Timer).delete()
        db.session.commit()


def test_timer_persisted_on_add():
    _setup_env()
    with homeauto.app.app_context():
        homeauto.add_timer('i1', 1, 1, 1)
        rows = Timer.query.all()
        assert len(rows) == 1
        assert rows[0].interface_name == 'i1'
        assert rows[0].pin == 1
    homeauto.TIMERS.clear()


def test_timer_removed_on_cancel():
    _setup_env()
    with homeauto.app.app_context():
        homeauto.add_timer('i1', 1, 1, 1)
        client = homeauto.app.test_client()
        resp = client.delete('/timer/i1/1')
        assert resp.status_code == 200
        assert Timer.query.count() == 0
    homeauto.TIMERS.clear()


def test_timer_removed_on_cancel_with_legacy_string_pin_key():
    _setup_env()
    with homeauto.app.app_context():
        # Legacy snapshots can contain string pin keys in-memory.
        homeauto.TIMERS[("i1", "1")] = {
            "end": 9999999999,
            "state": 0,
            "start": 9999999900,
            "duration": 100,
        }
        client = homeauto.app.test_client()
        resp = client.delete('/timer/i1/1')
        assert resp.status_code == 200
        assert ("i1", "1") not in homeauto.TIMERS


def test_periodic_save_clears_state_timers_dirty_after_timer_mutation():
    _setup_env()

    class FakeScheduler:
        def __init__(self):
            self.calls = 0

        def save_timers(self):
            self.calls += 1

        def queue_event(self, _evt):
            return None

    class FakeTime:
        def time(self):
            return 10_000

    fake_scheduler = FakeScheduler()
    worker = homeauto.periodic_save_worker

    old_sched = homeauto.core.scheduler
    old_last_save = homeauto.core._last_save_time
    old_exit = homeauto.state.exit_event
    old_time = worker.__globals__['time']
    old_config_dirty = homeauto.state.config_dirty

    try:
        homeauto.core.scheduler = fake_scheduler
        homeauto.core._last_save_time = 0
        homeauto.state.exit_event = DummyEvent(1)
        homeauto.state.config_dirty = False

        homeauto.add_timer('i1', 1, 1, 1)

        assert homeauto.state.timers_dirty is True

        worker.__globals__['time'] = FakeTime()
        worker()

        assert fake_scheduler.calls == 1
        assert homeauto.state.timers_dirty is False
    finally:
        homeauto.core.scheduler = old_sched
        homeauto.core._last_save_time = old_last_save
        homeauto.state.exit_event = old_exit
        homeauto.state.config_dirty = old_config_dirty
        worker.__globals__['time'] = old_time
        homeauto.TIMERS.clear()
