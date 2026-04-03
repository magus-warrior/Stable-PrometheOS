import homeauto.background as background
from homeauto.core import state


class _FakeExitEvent:
    def __init__(self, loops: int):
        self._loops = loops

    def is_set(self):
        return self._loops <= 0

    def wait(self, _timeout):
        self._loops -= 1


def test_periodic_save_worker_uses_independent_save_timestamps(monkeypatch):
    calls = {"cfg": 0, "timers": 0, "locks": 0}

    class _Scheduler:
        def save_timers(self):
            calls["timers"] += 1

    fake_event = _FakeExitEvent(loops=4)
    monkeypatch.setattr(state, "exit_event", fake_event)
    monkeypatch.setattr(state, "config_dirty", True)
    monkeypatch.setattr(state, "timers_dirty", True)
    monkeypatch.setattr(background.core, "LOCKS_DIRTY", True)
    monkeypatch.setattr(background.core, "_last_config_save_time", 0.0)
    monkeypatch.setattr(background.core, "_last_timers_save_time", 0.0)
    monkeypatch.setattr(background.core, "_last_locks_save_time", 0.0)
    monkeypatch.setattr(background, "PERIODIC_SAVE_INTERVAL", 30)
    monkeypatch.setattr(background.core, "scheduler", _Scheduler())

    timeline = iter([100.0, 100.1, 100.2, 130.5])
    monkeypatch.setattr(background.time, "time", lambda: next(timeline))

    def _save_cfg():
        calls["cfg"] += 1
        return True

    def _save_locks():
        calls["locks"] += 1

    monkeypatch.setattr(background, "save_cfg", _save_cfg)
    monkeypatch.setattr(background, "save_locks", _save_locks)

    background.periodic_save_worker()

    assert calls == {"cfg": 2, "timers": 1, "locks": 1}
