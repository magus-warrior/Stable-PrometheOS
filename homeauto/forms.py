from flask_wtf import FlaskForm
from wtforms import (
    StringField,
    PasswordField,
    SubmitField,
    SelectMultipleField,
    BooleanField,
    TimeField,
    IntegerField,
    FloatField,
    SelectField,
)
from wtforms.validators import DataRequired, EqualTo, Optional, NumberRange, URL

class LoginForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired()])
    remember_me = BooleanField('Remember me')
    submit = SubmitField('Login')

class PasswordSetupForm(FlaskForm):
    password = PasswordField('Password', validators=[DataRequired()])
    confirm = PasswordField('Confirm', validators=[DataRequired(), EqualTo('password')])
    submit = SubmitField('Set Password')

class UserForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired()])
    password = PasswordField('Password')
    is_admin = BooleanField('Admin')
    access_level = SelectField('Access Level', coerce=int, validators=[Optional()], validate_choice=False)
    days = SelectMultipleField(
        'Days',
        choices=[(i, d) for i, d in enumerate(['Mon','Tue','Wed','Thu','Fri','Sat','Sun'])],
        coerce=int,
        validators=[Optional()],
    )
    start = TimeField('Start', format='%H:%M', validators=[Optional()])
    end = TimeField('End', format='%H:%M', validators=[Optional()])
    submit = SubmitField('Save')

    def validate(self, extra_validators=None):
        rv = super().validate(extra_validators=extra_validators)
        if not rv:
            return False

        # Non-admin users must select an access level
        if not self.is_admin.data and not self.access_level.data:
            self.access_level.errors.append('Access level required for users')
            return False

        filled = bool(self.start.data) or bool(self.end.data)
        if filled and (not self.start.data or not self.end.data):
            msg = 'Start and end must both be set.'
            self.end.errors.append(msg)
            return False
        if filled and not self.days.data:
            self.days.errors.append('Day must be selected when using a schedule.')
            return False

        return True


class AccessLevelForm(FlaskForm):
    """Form for managing access level groups."""

    name = StringField('Name', validators=[DataRequired()])
    pins = SelectMultipleField('Pins', coerce=int, validate_choice=False)
    days = SelectMultipleField('Days',
                              choices=[(i, d) for i, d in enumerate(['Mon','Tue','Wed','Thu','Fri','Sat','Sun'])],
                              coerce=int,
                              validators=[Optional()])
    start = TimeField('Start', format='%H:%M', validators=[Optional()])
    end = TimeField('End', format='%H:%M', validators=[Optional()])
    submit = SubmitField('Save')

    def validate(self, extra_validators=None):
        rv = super().validate(extra_validators=extra_validators)
        if not rv:
            return False
        filled = bool(self.start.data) or bool(self.end.data)
        if filled and (not self.start.data or not self.end.data):
            self.end.errors.append('Start and end must both be set.')
            return False
        if filled and not self.days.data:
            self.days.errors.append('Day must be selected when using a schedule.')
            return False
        return True


class TriggerForm(FlaskForm):
    """Form for creating device triggers with optional audio clips."""

    interface = StringField('Interface', validators=[Optional()])
    pin = IntegerField('Pin', validators=[DataRequired()])
    action = SelectField(
        'Action',
        choices=[('on', 'On'), ('off', 'Off'), ('toggle', 'Toggle')],
        validators=[DataRequired()],
    )
    timer = IntegerField('Timer', validators=[Optional()])
    force = BooleanField('Force')
    audio_clip = StringField('Audio Clip', validators=[Optional()])
    interrupt = BooleanField('Interrupt')
    submit = SubmitField('Save')


class SettingsForm(FlaskForm):
    """Form for editing core application environment settings."""

    log_level = SelectField(
        'Log Level',
        choices=[('DEBUG', 'Debug'), ('INFO', 'Info'), ('WARNING', 'Warning'), ('ERROR', 'Error')],
        validators=[DataRequired()],
    )
    app_log = StringField('Log File Path', validators=[DataRequired()])
    audio_service_port = IntegerField(
        'Audio Service Port',
        validators=[DataRequired(), NumberRange(min=1, max=65535)],
    )
    audio_base_url = StringField(
        'Audio Base URL',
        validators=[Optional(), URL(require_tld=False)],
    )
    shutdown_timeout = FloatField(
        'Shutdown Timeout (seconds)',
        validators=[DataRequired(), NumberRange(min=0, max=120)],
    )
    timezone = StringField('Timezone', validators=[Optional()])
    ignore_locks = BooleanField('Ignore Locks')
    sensor_debug = BooleanField('Sensor Debug Mode')
    mock_gpio = BooleanField('Mock GPIO')

    secret_key = StringField('Flask Secret Key', validators=[DataRequired()])
    homeauto_sse_secret = StringField('SSE Signing Secret', validators=[Optional()])

    homeauto_firmware_base_url = StringField(
        'Firmware Base URL', validators=[Optional(), URL(require_tld=False)]
    )
    homeauto_esptool = StringField('Custom esptool Path', validators=[Optional()])
    homeauto_esp_port = StringField('ESP Flash Port', validators=[Optional()])
    homeauto_esp_flash_address = StringField(
        'ESP Flash Address', validators=[Optional()]
    )

    submit = SubmitField('Save Settings')
