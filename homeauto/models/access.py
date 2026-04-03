from sqlalchemy.ext.mutable import MutableList

from ..extensions import db


class DeviceAccess(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    role_id = db.Column(db.Integer, db.ForeignKey('role.id'))
    device_id = db.Column(db.Integer, db.ForeignKey('device.id'))
    can_read = db.Column(db.Boolean, default=True)
    can_write = db.Column(db.Boolean, default=False)
    start_time = db.Column(db.Time)
    end_time = db.Column(db.Time)

    role = db.relationship('Role', backref=db.backref('access_rules', lazy=True))
    device = db.relationship('Device', backref=db.backref('access_rules', lazy=True))


class UserDeviceAccess(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    device_id = db.Column(db.Integer, db.ForeignKey('device.id'))
    can_read = db.Column(db.Boolean, default=True)
    can_write = db.Column(db.Boolean, default=False)

    user = db.relationship('User', backref=db.backref('device_permissions', lazy=True, cascade='all, delete-orphan'))
    device = db.relationship('Device')


class AccessSchedule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    device_id = db.Column(db.Integer, db.ForeignKey('device.id'))
    day = db.Column(db.Integer)  # 0=Monday
    start_time = db.Column(db.Time)
    end_time = db.Column(db.Time)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'day', 'device_id', name='uix_sched_user_day_device'),
    )

    user = db.relationship('User', backref=db.backref('schedules', lazy=True, cascade='all, delete-orphan'))
    device = db.relationship('Device')


accesslevel_device = db.Table(
    'accesslevel_device',
    db.Column('accesslevel_id', db.Integer, db.ForeignKey('access_level.id')),
    db.Column('device_id', db.Integer, db.ForeignKey('device.id')),
)


class AccessLevel(db.Model):
    """Group of devices that can be assigned to users."""

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    # Store allowed days of week (0=Mon). Empty list means all days.
    days = db.Column(MutableList.as_mutable(db.JSON))
    start_time = db.Column(db.Time)
    end_time = db.Column(db.Time)

    devices = db.relationship('Device', secondary=accesslevel_device, backref='access_levels')
