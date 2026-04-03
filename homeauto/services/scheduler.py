"""Scheduler service providing timer persistence and event queue utilities."""

from __future__ import annotations

from typing import Any, Dict, Tuple, Callable
import queue
import threading
import logging

from sqlalchemy.orm import Session

from homeauto.models import Timer

log = logging.getLogger(__name__)


class SchedulerService:
    """Utility class for managing scheduled timers and an event queue.

    Parameters
    ----------
    session_factory:
        Callable returning a :class:`~sqlalchemy.orm.Session`. The factory is
        invoked whenever a database session is needed.  This allows the caller
        to control how sessions are created (for example, using the Flask app's
        ``db.session`` or a standalone SQLAlchemy session in tests).
    timer_model:
        SQLAlchemy model class representing persisted timers.  Defaults to the
        application's :class:`homeauto.models.Timer` but can be replaced in
        tests.
    event_queue:
        Optional :class:`queue.Queue` instance.  If not supplied, a queue with a
        maximum size of 20,000 is created.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
        timer_model: type[Timer] = Timer,
        event_queue: queue.Queue | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._timer_model = timer_model
        self.event_queue: queue.Queue = event_queue or queue.Queue(maxsize=20000)
        self.event_lock = threading.RLock()
        self.timers: Dict[Tuple[str, int], Dict[str, float]] = {}
        self._listener_queues: set[queue.Queue] = set()

    # ------------------------------------------------------------------
    # Listener management
    # ------------------------------------------------------------------
    def register_listener(self, listener_queue: queue.Queue | None = None) -> queue.Queue:
        """Register a listener queue that receives copies of queued events."""

        if listener_queue is None:
            maxsize = getattr(self.event_queue, "maxsize", 0)
            listener_queue = queue.Queue(maxsize=maxsize)

        with self.event_lock:
            self._listener_queues.add(listener_queue)

        return listener_queue

    def unregister_listener(self, listener_queue: queue.Queue) -> None:
        """Remove a listener queue previously registered."""

        with self.event_lock:
            self._listener_queues.discard(listener_queue)

    # ------------------------------------------------------------------
    # Event queue helpers
    # ------------------------------------------------------------------
    def queue_event(self, evt: Dict[str, Any]) -> None:
        """Add an event to the queue with back-pressure and coalescing."""
        with self.event_lock:
            self._enqueue_with_coalescing(self.event_queue, evt, "Event queue")

            for listener in list(self._listener_queues):
                self._enqueue_with_coalescing(listener, evt, "Listener queue")

    def _enqueue_with_coalescing(
        self, target_queue: queue.Queue, evt: Dict[str, Any], log_prefix: str
    ) -> None:
        """Enqueue ``evt`` onto ``target_queue`` with duplicate coalescing."""

        size_before = target_queue.qsize()
        try:
            target_queue.put_nowait(evt)
            return
        except queue.Full:
            log.warning("%s full at size %s", log_prefix, size_before)

        removed = False
        temp: list[Dict[str, Any]] = []

        # Precompute the fields used for coalescing so we can safely compare
        # events whose payloads are not dictionaries (``snapshot`` events use
        # a list, for example).
        evt_data = evt.get("data") if isinstance(evt, dict) else None
        evt_iface = evt_data.get("interface") if isinstance(evt_data, dict) else None
        evt_pin = evt_data.get("pin") if isinstance(evt_data, dict) else None

        try:
            while True:
                old = target_queue.get_nowait()
                old_data = old.get("data") if isinstance(old, dict) else None
                old_iface = old_data.get("interface") if isinstance(old_data, dict) else None
                old_pin = old_data.get("pin") if isinstance(old_data, dict) else None
                if (
                    old.get("event") == evt.get("event")
                    and old_pin == evt_pin
                    and old_iface == evt_iface
                ):
                    removed = True
                    continue
                temp.append(old)
        except queue.Empty:
            pass

        for item in temp:
            target_queue.put_nowait(item)

        if not removed:
            try:
                target_queue.get_nowait()
            except queue.Empty:
                pass
        target_queue.put_nowait(evt)

    # ------------------------------------------------------------------
    # Timer persistence helpers
    # ------------------------------------------------------------------
    def load_timers(self, session: Session | None = None) -> Dict[Tuple[str, int], Dict[str, float]]:
        """Load active timers from the database into ``self.timers``.

        Parameters
        ----------
        session:
            Optional :class:`~sqlalchemy.orm.Session`. If omitted, the injected
            ``session_factory`` is used to create and later close a session.
        """
        own_session = False
        if session is None:
            session = self._session_factory()
            own_session = True

        self.timers.clear()
        for t in session.query(self._timer_model).all():
            self.timers[(t.interface_name, t.pin)] = {
                "end": t.end,
                "state": t.state,
                "start": t.start,
                "duration": t.duration,
            }

        if own_session:
            session.close()

        log.debug("Loaded %d timers", len(self.timers))
        return self.timers

    def save_timers(self, session: Session | None = None) -> None:
        """Persist ``self.timers`` to the database."""
        own_session = False
        if session is None:
            session = self._session_factory()
            own_session = True

        try:
            session.query(self._timer_model).delete()
            for (iface, pin), t in self.timers.items():
                session.add(
                    self._timer_model(
                        interface_name=iface,
                        pin=pin,
                        end=t.get("end"),
                        state=t.get("state"),
                        start=t.get("start"),
                        duration=t.get("duration"),
                    )
                )
            session.commit()
        finally:
            if own_session:
                session.close()

        log.debug("Saved %d timers", len(self.timers))


__all__ = ["SchedulerService"]
