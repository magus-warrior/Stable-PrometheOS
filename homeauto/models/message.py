from datetime import datetime

from flask import url_for
from sqlalchemy.ext.mutable import MutableList
from sqlalchemy.orm import validates
from werkzeug.routing import BuildError

from ..extensions import db


class MessageTemplate(db.Model):
    """Reusable message template consisting of one or more slides."""

    name = db.Column(db.String(50), primary_key=True)
    # Store arbitrary slide data (list of dicts, etc.).
    slides = db.Column(MutableList.as_mutable(db.JSON))

    def clone_slides(self):
        """Return a deep copy of this template's slides."""
        from copy import deepcopy

        return deepcopy(self.slides or [])


class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(100), unique=True, nullable=False)
    template_name = db.Column(
        db.String(50), db.ForeignKey('message_template.name')
    )
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    slides = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    active = db.Column(db.Boolean, default=True)
    endpoint_path = db.Column(db.String(255), unique=True, nullable=False)
    interface_name = db.Column(db.String(50))
    pin = db.Column(db.Integer)
    trigger_state = db.Column(db.Integer)

    template = db.relationship(
        'MessageTemplate', backref=db.backref('messages', lazy=True)
    )
    owner = db.relationship('User', backref=db.backref('messages', lazy=True))

    __table_args__ = (
        db.UniqueConstraint('interface_name', 'pin', 'trigger_state', name='uix_message_assignment'),
    )

    def clone_template_slides(self):
        if self.template and not self.slides:
            self.slides = self.template.clone_slides()

    def get_slides(self):
        if self.slides:
            return self.slides
        if self.template:
            return self.template.slides or []
        return []

    @validates('slug')
    def _set_endpoint(self, key, value):
        self.endpoint_path = f"/messages/reels/{value}"
        return value

    def assignment(self):
        if self.interface_name is None or self.pin is None or self.trigger_state is None:
            return None
        return {
            "interface": self.interface_name,
            "pin": self.pin,
            "state": self.trigger_state,
        }

    def to_dict(self):
        endpoint_url = None
        if self.slug:
            try:
                endpoint_url = url_for(
                    "messages.get_message", slug=self.slug, _external=True
                )
            except (RuntimeError, BuildError):
                endpoint_url = None
        return {
            "id": self.id,
            "slug": self.slug,
            "slides": self.get_slides(),
            "endpoint": self.endpoint_path,
            "endpoint_url": endpoint_url,
            "assignment": self.assignment(),
        }
