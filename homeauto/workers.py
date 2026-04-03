"""Worker thread management utilities."""

from __future__ import annotations

import threading
from typing import Callable, Dict


class WorkerManager:
    """Manage background worker threads.

    Workers are registered by callable and started on demand. Threads are
    launched as daemons so they will not block interpreter shutdown. The
    manager tracks started threads to expose liveness information and to
    allow joining them during graceful shutdown.
    """

    def __init__(self) -> None:
        self._registry: Dict[str, Callable[[], None]] = {}
        self._threads: Dict[str, threading.Thread] = {}
        self._started = False

    # ------------------------------------------------------------------
    # Registration & startup
    # ------------------------------------------------------------------
    def register(self, func: Callable[[], None], name: str | None = None) -> None:
        """Register a background job.

        Parameters
        ----------
        func:
            Callable target to run in a background thread.
        name:
            Optional explicit thread name. If omitted the callable's
            ``__name__`` attribute is used.
        """

        if name is None:
            name = getattr(func, "__name__", f"worker-{len(self._registry)}")
        self._registry[name] = func

    def start(self) -> None:
        """Start all registered workers once."""
        if self._started:
            return
        for name, func in self._registry.items():
            t = threading.Thread(target=func, daemon=True, name=name)
            t.start()
            self._threads[name] = t
        self._started = True

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------
    def statuses(self) -> Dict[str, bool]:
        """Return liveness information for managed threads."""
        return {name: t.is_alive() for name, t in self._threads.items()}

    @property
    def threads(self) -> list[threading.Thread]:
        return list(self._threads.values())

    @property
    def started(self) -> bool:
        return self._started

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------
    def stop(self, timeout: float = 5.0) -> None:
        """Join all worker threads."""
        for t in self._threads.values():
            t.join(timeout=timeout)
        self._started = False


# Global manager instance used by the application
manager = WorkerManager()

# Convenience functions mirroring the instance methods for ease of use
register = manager.register
start = manager.start
stop = manager.stop
statuses = manager.statuses

__all__ = ["WorkerManager", "manager", "register", "start", "stop", "statuses"]
