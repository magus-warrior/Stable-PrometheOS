import threading

from homeauto.workers import WorkerManager


def test_register_and_start_worker():
    evt = threading.Event()

    def job():
        evt.set()

    mgr = WorkerManager()
    mgr.register(job, "TestWorker")
    mgr.start()
    assert "TestWorker" in mgr.statuses()
    # Wait briefly for the worker to run
    assert evt.wait(0.2)
    mgr.stop()
