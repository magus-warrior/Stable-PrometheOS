"""Blueprint exposing IP trigger management endpoints and pages."""

from flask import Blueprint

bp = Blueprint("ip_triggers", __name__)

# Import routes to register view functions with the blueprint
from . import routes  # noqa: E402  pylint: disable=wrong-import-position

__all__ = ["bp"]
