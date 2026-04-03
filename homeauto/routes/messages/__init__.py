"""Messages blueprint package consolidating routes and CLI commands."""
from flask import Blueprint

bp = Blueprint("messages", __name__)

# Import submodules to register routes and commands
from . import templates, stream, media  # noqa: E402  pylint: disable=wrong-import-position
from .templates import init_message_templates  # noqa: E402  pylint: disable=wrong-import-position

__all__ = ["bp", "init_message_templates"]
