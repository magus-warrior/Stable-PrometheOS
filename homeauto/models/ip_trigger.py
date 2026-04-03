"""Models describing IP-based trigger actions."""

from __future__ import annotations

from sqlalchemy.ext.mutable import MutableDict, MutableList

from ..extensions import db


class IpTrigger(db.Model):
    """Trigger that reacts to device state changes observed via IP pings."""

    __tablename__ = 'ip_trigger'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    label = db.Column(db.String(120))
    ip_address = db.Column(db.String(45), nullable=False, index=True)
    device_id = db.Column(db.Integer, db.ForeignKey('device.id'), nullable=False)
    online_action = db.Column(
        MutableDict.as_mutable(db.JSON), nullable=False, default=dict
    )
    offline_action = db.Column(
        MutableDict.as_mutable(db.JSON), nullable=False, default=dict
    )
    rearm_seconds = db.Column(
        db.Float, nullable=False, server_default="0", default=0.0
    )
    enabled = db.Column(
        db.Boolean, nullable=False, server_default=db.text("1"), default=True
    )
    poll_interval_seconds = db.Column(
        db.Float, nullable=False, server_default="5.0", default=5.0
    )
    offline_grace_checks = db.Column(
        db.Integer, nullable=False, server_default="1", default=1
    )
    online_grace_checks = db.Column(db.Integer)
    respect_schedule = db.Column(
        db.Boolean, nullable=False, server_default=db.text("1"), default=True
    )
    schedule = db.Column(
        MutableList.as_mutable(db.JSON),
        nullable=False,
        default=list,
        server_default=db.text("'[]'"),
    )
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.now(),
        onupdate=db.func.now(),
    )

    device = db.relationship('Device', backref=db.backref('ip_triggers', lazy='dynamic'))
    profile_actions = db.relationship(
        'IpTriggerProfileAction',
        back_populates='trigger',
        cascade='all, delete-orphan',
        lazy='selectin',
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"<IpTrigger name={self.name!r} ip={self.ip_address!r} device={self.device_id}>"


class Profile(db.Model):
    """Named profile used to scope trigger-specific action bundles."""

    __tablename__ = 'profile'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False, unique=True, index=True)
    label = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.now(),
        onupdate=db.func.now(),
    )

    trigger_actions = db.relationship(
        'IpTriggerProfileAction',
        back_populates='profile',
        cascade='all, delete-orphan',
        lazy='selectin',
    )


class IpTriggerProfileAction(db.Model):
    """Profile-specific action definitions for a single IP trigger."""

    __tablename__ = 'ip_trigger_profile_action'
    __table_args__ = (
        db.UniqueConstraint('trigger_id', 'profile_id', name='uq_ip_trigger_profile_action'),
    )

    id = db.Column(db.Integer, primary_key=True)
    trigger_id = db.Column(
        db.Integer,
        db.ForeignKey('ip_trigger.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
    )
    profile_id = db.Column(
        db.Integer,
        db.ForeignKey('profile.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
    )
    device_id = db.Column(db.Integer, db.ForeignKey('device.id'), nullable=True)
    online_action = db.Column(
        MutableDict.as_mutable(db.JSON), nullable=False, default=dict
    )
    offline_action = db.Column(
        MutableDict.as_mutable(db.JSON), nullable=False, default=dict
    )
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.now())
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        server_default=db.func.now(),
        onupdate=db.func.now(),
    )

    trigger = db.relationship('IpTrigger', back_populates='profile_actions')
    profile = db.relationship('Profile', back_populates='trigger_actions')
    device = db.relationship('Device')


__all__ = ['IpTrigger', 'Profile', 'IpTriggerProfileAction']
