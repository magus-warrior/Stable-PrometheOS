"""Prometheus metrics for the HomeAuto professional automation platform."""

from prometheus_client import Counter, Gauge

# Gauge tracking current state of each device (1 for on, 0 for off)
DEVICE_STATE = Gauge("device_state", "Current state of device", ["device"])

# Counter for total number of device state changes
DEVICE_STATE_CHANGES = Counter(
    "device_state_changes_total", "Total device state changes"
)

# Counter for login attempts labelled by result (success/failure)
LOGIN_ATTEMPTS = Counter(
    "login_attempts_total", "Total login attempts", ["result"]
)

# Counter for ASR requests processed
ASR_REQUESTS = Counter("asr_requests_total", "Total ASR requests")

# Counter for sensor read failures
SENSOR_READ_FAILURES = Counter(
    "sensor_read_failures_total", "Total sensor read failures", ["sensor"]
)

# Metrics for touch sensor debugging
TOUCH_RAW_READING = Gauge(
    "touch_raw_reading", "Latest raw touch sensor reading", ["sensor"]
)
TOUCH_FILTERED_READING = Gauge(
    "touch_filtered_reading", "Latest filtered touch sensor value", ["sensor"]
)
TOUCH_DEBOUNCE_ELAPSED = Gauge(
    "touch_debounce_elapsed_seconds",
    "Seconds since last raw change for touch sensor",
    ["sensor"],
)
TOUCH_TRIGGER_DECISION = Gauge(
    "touch_trigger_decision", "Trigger decision at last poll (1=triggered)", ["sensor"]
)

__all__ = [
    "DEVICE_STATE",
    "DEVICE_STATE_CHANGES",
    "LOGIN_ATTEMPTS",
    "ASR_REQUESTS",
    "SENSOR_READ_FAILURES",
    "TOUCH_RAW_READING",
    "TOUCH_FILTERED_READING",
    "TOUCH_DEBOUNCE_ELAPSED",
    "TOUCH_TRIGGER_DECISION",
]

