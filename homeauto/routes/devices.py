"""Device related routes exposed as a blueprint."""

from flask import Blueprint
from homeauto.devices import clear_relay_locks, turn_off_relays, turn_on_relays

bp = Blueprint("devices", __name__)

bp.add_url_rule("/relays/on", view_func=turn_on_relays, methods=["POST"])
bp.add_url_rule("/relays/off", view_func=turn_off_relays, methods=["POST"])
bp.add_url_rule("/relays/clear-locks", view_func=clear_relay_locks, methods=["POST"])

__all__ = ["bp"]
