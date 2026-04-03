from __future__ import annotations

"""Device-related view functions."""

import logging

from flask import jsonify
from flask_login import login_required

from homeauto import (
    admin_required,
    DEVICES,
    require_device_write_access,
    save_locks,
    set_device_state,
)
from homeauto.core.state import state

log = logging.getLogger(__name__)


@login_required
@admin_required
def turn_on_relays():
    """Set all relay devices to ON."""
    log.debug("Turning on all relays")
    count = 0
    for dev in DEVICES:
        if dev["type"] == "relay":
            require_device_write_access(dev["interface"], dev["pin"])
            set_device_state(dev, 1, actor="all_relays")
            count += 1
    log.debug("Turned on %d relays", count)
    return jsonify(ok=True, updated=count)


@login_required
@admin_required
def turn_off_relays():
    """Set all relay devices to OFF."""
    log.debug("Turning off all relays")
    count = 0
    for dev in DEVICES:
        if dev["type"] == "relay":
            require_device_write_access(dev["interface"], dev["pin"])
            set_device_state(dev, 0, actor="all_relays")
            count += 1
    log.debug("Turned off %d relays", count)
    return jsonify(ok=True, updated=count)


@login_required
@admin_required
def clear_relay_locks():
    """Remove all relay locks."""
    count = len(state.lock_until)
    log.debug("Clearing %d relay locks", count)
    state.lock_until.clear()
    save_locks()
    return jsonify(ok=True, cleared_count=count)


__all__ = ["turn_on_relays", "turn_off_relays", "clear_relay_locks"]
