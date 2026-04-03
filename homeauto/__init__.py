"""HomeAuto professional automation platform package proxy.

This module exposes the objects from :mod:`homeauto.core` while also
providing access to extension instances (database, authentication, etc.)
and background worker helpers.  Tests often mutate globals like
``DEVICES`` or ``CATEGORIES`` on the ``homeauto`` package.  To ensure those
assignments affect the actual application state housed in
``homeauto.core``, this module replaces itself with a proxy that forwards
attribute access and assignment to the core module.
"""

from __future__ import annotations

import sys
import types

from .extensions import db, bcrypt, login_manager, csrf
from .background import (
    ip_trigger_worker,
    sensor_worker,
    status_worker,
    strobe_worker,
    timer_worker,
    scheduler_worker,
    periodic_save_worker,
    backup_worker,
    ensure_workers,
    start_workers,
    perform_backup,
    request_ip_trigger_reload,
)
from .workers import manager as worker_manager

import homeauto.core as _core


class _HomeAutoModule(types.ModuleType):
    """Module proxy delegating to :mod:`homeauto.core`.

    Assignments to attributes that exist on the core module are mirrored
    there so that test code can simply do ``homeauto.DEVICES = [...]`` and
    have the core module immediately reflect the change.
    """

    def __getattr__(self, name: str):  # pragma: no cover - simple delegation
        return getattr(_core, name)

    def __setattr__(self, name: str, value) -> None:  # pragma: no cover - simple delegation
        if hasattr(_core, name):
            setattr(_core, name, value)
        else:
            super().__setattr__(name, value)


# Replace the current module with an instance of the proxy
module = sys.modules[__name__]
module.__class__ = _HomeAutoModule

# Seed selected core attributes into the module namespace so patching
# ``homeauto.<name>`` works with unittest.mock semantics.
for attr in ["ASR", "parse_intent"]:
    if hasattr(_core, attr):
        types.ModuleType.__setattr__(module, attr, getattr(_core, attr))

# Attach extension objects and helper functions to both namespaces so they
# remain available when importing either ``homeauto`` or ``homeauto.core``.
for attr, obj in [
    ("ip_trigger_worker", ip_trigger_worker),
    ("db", db),
    ("bcrypt", bcrypt),
    ("login_manager", login_manager),
    ("csrf", csrf),
    ("sensor_worker", sensor_worker),
    ("status_worker", status_worker),
    ("strobe_worker", strobe_worker),
    ("timer_worker", timer_worker),
    ("scheduler_worker", scheduler_worker),
    ("periodic_save_worker", periodic_save_worker),
    ("backup_worker", backup_worker),
    ("ensure_workers", ensure_workers),
    ("start_workers", start_workers),
    ("perform_backup", perform_backup),
    ("request_ip_trigger_reload", request_ip_trigger_reload),
    ("notify_ip_triggers_updated", _core.notify_ip_triggers_updated),
    ("worker_manager", worker_manager),
]:
    setattr(module, attr, obj)
    setattr(_core, attr, obj)

# Expose the core module as an attribute for completeness
setattr(module, "core", _core)



# Ensure the exported app is fully initialized for `flask --app homeauto run`.
if not getattr(_core.app, 'login_manager', None):
    _core.create_app()
