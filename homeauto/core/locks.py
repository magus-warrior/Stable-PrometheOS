from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, Tuple

from flask import Flask

from homeauto.extensions import db
from homeauto.models import Lock

from .state import state, LOCAL_TZ


def load_locks(flask_app: Flask | None = None) -> None:
    """Load persistent locks from the database into ``state.lock_until``."""
    from . import app, sched_log, log, DEVICES  # late import to avoid circular

    state.lock_until.clear()
    if flask_app is None:
        flask_app = app
    with flask_app.app_context():
        for l in Lock.query.all():
            state.lock_until[(l.interface_name, l.pin)] = {
                "until": l.unlock,
                "source": l.source or "schedule",
            }
    state.locks_dirty = False
    now_local = datetime.now(LOCAL_TZ)
    now_utc = datetime.now(timezone.utc)
    log.debug(
        "Loaded %d locks at %s (%s)",
        len(state.lock_until),
        now_local.isoformat(),
        now_utc.isoformat(),
    )
    sched_log("locks loaded: %s", state.lock_until)

    # Prune expired locks or those without a device schedule
    now = time.time()
    pruned = 0
    for key, lock in list(state.lock_until.items()):
        iface, pin = key
        unlock = lock.get("until", 0)
        if unlock <= now:
            del state.lock_until[key]
            pruned += 1
            continue
        dev = next(
            (d for d in DEVICES if d.get("interface") == iface and d.get("pin") == pin),
            None,
        )
        if not dev or not dev.get("schedule"):
            del state.lock_until[key]
            pruned += 1
    if pruned:
        log.debug("Pruned %d expired or unscheduled locks", pruned)
        save_locks()


def save_locks() -> None:
    """Persist ``state.lock_until`` entries to the database."""
    from . import app, sched_log, log  # late import to avoid circular

    try:
        with state.db_write_lock:
            with app.app_context():
                Lock.query.delete()
                for (iface, pin), lock in state.lock_until.items():
                    db.session.add(
                        Lock(
                            interface_name=iface,
                            pin=pin,
                            unlock=lock.get("until", 0),
                            source=lock.get("source"),
                        )
                    )
                db.session.commit()
        now_local = datetime.now(LOCAL_TZ)
        now_utc = datetime.now(timezone.utc)
        log.debug(
            "Saved %d locks at %s (%s)",
            len(state.lock_until),
            now_local.isoformat(),
            now_utc.isoformat(),
        )
        sched_log("locks saved: %s", state.lock_until)
        state.locks_dirty = False
    except Exception as e:  # pragma: no cover - defensive
        log.exception("Failed to save locks: %s", e)


__all__ = ["load_locks", "save_locks"]
