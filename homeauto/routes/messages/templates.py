"""Message template management routes and CLI commands."""
from __future__ import annotations

from datetime import UTC, datetime

import click
from flask import jsonify

from homeauto.extensions import db
from homeauto.models.message import MessageTemplate, Message

from . import bp

# Default message templates used by the application.
DEFAULT_TEMPLATES = {
    "restroom_free": [{"text": "Restroom available"}],
    "restroom_in_use": [{"text": "Restroom in use"}],
    "restroom_out_of_service": [{"text": "Restroom out of service"}],
}


def init_message_templates() -> None:
    """Insert default message templates if they are missing."""
    for name, slides in DEFAULT_TEMPLATES.items():
        try:
            tmpl_exists = MessageTemplate.query.get(name)
        except UnicodeDecodeError:
            # Existing row contains invalid JSON data; remove it so we can insert
            db.session.execute(
                MessageTemplate.__table__.delete().where(
                    MessageTemplate.name == name
                )
            )
            tmpl_exists = None

        if not tmpl_exists:
            db.session.add(MessageTemplate(name=name, slides=slides))

    db.session.commit()


@bp.cli.command("init-default-templates")
def init_default_templates_command() -> None:
    """CLI command to insert the default message templates."""
    init_message_templates()
    click.echo("Inserted default message templates.")


@bp.route("/messages/activate/<template_name>", methods=["POST"])
def activate_message(template_name: str):
    """Activate the given message template."""
    tmpl = MessageTemplate.query.get(template_name)
    if tmpl is None:
        return jsonify({"error": "unknown template"}), 404

    # Deactivate any existing messages
    Message.query.filter_by(active=True).update({"active": False})

    msg = Message.query.filter_by(template_name=tmpl.name).one_or_none()
    if msg is None:
        msg = Message(
            slug=tmpl.name,
            template_name=tmpl.name,
        )
        db.session.add(msg)

    msg.slides = tmpl.clone_slides()
    msg.template_name = tmpl.name
    msg.slug = tmpl.name
    msg.active = True
    msg.updated_at = datetime.now(UTC)
    db.session.commit()

    return jsonify({"status": "activated", "template": template_name})

__all__ = ["init_message_templates"]
