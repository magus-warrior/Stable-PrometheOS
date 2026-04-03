from __future__ import annotations

import threading
import queue
import time
import os
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any, Dict, List, Tuple, Set, Optional

# Determine default timezone from system
try:
    _local_tz = datetime.now().astimezone().tzinfo
    DEFAULT_TZ_NAME = os.environ.get("TZ") or getattr(_local_tz, "key", str(_local_tz))
    ZoneInfo(DEFAULT_TZ_NAME)
except Exception:  # pragma: no cover - fallback path
    DEFAULT_TZ_NAME = "UTC"

# Timezone for all scheduled events
LOCAL_TZ = ZoneInfo(DEFAULT_TZ_NAME)


@dataclass
class State:
    """Container for mutable application state."""

    exit_event: threading.Event = field(default_factory=threading.Event)
    # Track process start using a monotonic clock so uptime calculations are
    # unaffected by system clock adjustments.
    start_time: float = field(default_factory=time.monotonic)
    sched_event: threading.Event = field(default_factory=threading.Event)
    schedule_heap: List[Tuple[datetime, int, Dict[str, Any], Dict[str, Any]]] = field(default_factory=list)
    sched_counter: int = 0
    event_queue: queue.Queue = field(default_factory=lambda: queue.Queue(maxsize=20000))
    sensor_rearm_queue: queue.Queue = field(default_factory=queue.Queue)
    timers: Dict[Tuple[str, int], Dict[str, float]] = field(default_factory=dict)
    # Each lock entry stores an expiration timestamp and the source of the lock
    # (e.g. "schedule", "timer").
    lock_until: Dict[Tuple[str, int], Dict[str, Any]] = field(default_factory=dict)
    ip_allowlist: Set[str] = field(default_factory=set)
    ip_blocklist: Set[str] = field(default_factory=set)
    messages: List[Dict[str, str]] = field(default_factory=list)
    default_messages: Dict[str, List[Dict[str, str]]] = field(
        default_factory=lambda: {
            "open": [{"text": "Restrooms Open", "color": "#28a745", "media": ""}],
            "closed": [{"text": "Restrooms Closed", "color": "#dc3545", "media": ""}],
        }
    )
    db_write_lock: threading.Lock = field(default_factory=threading.Lock)
    cfg_lock: threading.RLock = field(default_factory=threading.RLock)
    periodic_save_interval: int = 30
    last_save_time: float = 0.0
    last_config_save_time: float = 0.0
    last_timers_save_time: float = 0.0
    last_locks_save_time: float = 0.0
    config_dirty: bool = False
    timers_dirty: bool = False
    locks_dirty: bool = False
    maintenance_mode: bool = False
    maintenance_error: str = ""
    scheduler: "SchedulerService | None" = None
    derived_audio_url: Optional[str] = None


state = State()

__all__ = [
    "State",
    "state",
    "DEFAULT_TZ_NAME",
    "LOCAL_TZ",
]
