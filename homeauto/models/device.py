from sqlalchemy.ext.mutable import MutableList

from ..extensions import db

# Association table for many-to-many relation between devices and categories

device_category = db.Table(
    'device_category',
    db.Column('device_id', db.Integer, db.ForeignKey('device.id')),
    db.Column('category_id', db.Integer, db.ForeignKey('category.id'))
)


class Interface(db.Model):
    name = db.Column(db.String(50), primary_key=True)
    type = db.Column(db.String(20), nullable=False)
    bus = db.Column(db.Integer)
    address = db.Column(db.String(10))
    mux_interface = db.Column(db.String(50))
    mux_channel = db.Column(db.Integer)
    serial_port = db.Column(db.String(100))
    ip = db.Column(db.String(100))
    token = db.Column(db.String(64))


class Device(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    interface_name = db.Column(db.String(50), db.ForeignKey('interface.name'))
    pin = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    type = db.Column(db.String(20), nullable=False)
    group = db.Column(db.String(50))
    cooldown_group = db.Column(db.String(50))
    value = db.Column(db.Integer)
    timer = db.Column(db.Integer)
    timer_on = db.Column(db.Float)
    timer_off = db.Column(db.Float)
    active_low = db.Column(db.Boolean)
    pull = db.Column(db.String(5))
    schedule = db.Column(MutableList.as_mutable(db.JSON))
    debounce = db.Column(db.Float)
    # Each trigger may include optional 'audio_clip' and 'interrupt' fields.
    short_triggers = db.Column(MutableList.as_mutable(db.JSON))
    short_triggers_on = db.Column(MutableList.as_mutable(db.JSON))
    short_triggers_off = db.Column(MutableList.as_mutable(db.JSON))
    strobe_enabled = db.Column(db.Boolean, default=False)
    strobe_rate = db.Column(db.Float)
    auto_off_enabled = db.Column(db.Boolean, default=False)
    auto_off_ms = db.Column(db.Integer)
    touch_sensitivity = db.Column(db.Float)
    sensor_threshold = db.Column(db.Float)
    touch_on_threshold = db.Column(db.Float)
    touch_off_threshold = db.Column(db.Float)
    use_ema = db.Column(db.Boolean)
    force_rearm = db.Column(db.Boolean)
    pwm_duty = db.Column(db.Float)
    angle = db.Column(db.Float)
    enabled = db.Column(db.Boolean, default=True)

    __table_args__ = (
        db.UniqueConstraint('interface_name', 'pin', name='uix_interface_pin'),
    )

    interface = db.relationship('Interface', backref=db.backref('devices', lazy=True))
    categories = db.relationship('Category', secondary=device_category, backref='devices')


class Category(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True)


class Setting(db.Model):
    key = db.Column(db.String(50), primary_key=True)
    value = db.Column(db.String(200))


class Timer(db.Model):
    interface_name = db.Column(db.String(50), primary_key=True)
    pin = db.Column(db.Integer, primary_key=True)
    end = db.Column(db.Float)
    state = db.Column(db.Integer)
    start = db.Column(db.Float)
    duration = db.Column(db.Float)


class Lock(db.Model):
    """Persisted LOCK_UNTIL entries."""

    interface_name = db.Column(db.String(50), primary_key=True)
    pin = db.Column(db.Integer, primary_key=True)
    unlock = db.Column(db.Float)
    source = db.Column(db.String(20))
