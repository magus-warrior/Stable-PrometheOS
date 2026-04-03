import homeauto
from homeauto.esp32.pins import load_schema, detect_board_schema


def test_detect_board_schema(monkeypatch):
    """Detect board schema via esptool output."""
    fake_output = "Detecting chip type... ESP32-S3\nChip ID: 0x123456\n"

    def fake_check_output(cmd, stderr=None, text=None):
        assert cmd[-1] == "chip_id"
        return fake_output

    monkeypatch.setattr(
        "homeauto.esp32.pins.subprocess.check_output", fake_check_output
    )
    schema = detect_board_schema("/dev/ttyUSB0")
    assert schema["board"] == "esp32_s3"


def test_flash_route_auto_schema(monkeypatch):
    client = homeauto.app.test_client()

    # Only one serial port available
    monkeypatch.setattr(
        "homeauto.esp32.flash.list_serial_ports", lambda: ["/dev/ttyUSB0"]
    )

    schema = load_schema("esp32_s3")

    def fake_detect(port):
        return schema

    monkeypatch.setattr(
        "homeauto.core.detect_board_schema", fake_detect
    )

    captured = {}

    def fake_flash(port, ssid, password, name, token, host_url, pin_schema):
        captured["schema"] = pin_schema
        return "AA:BB:CC"

    monkeypatch.setattr(
        "homeauto.core.flash_and_provision", fake_flash
    )

    res = client.post("/api/esp32/flash", json={"name": "test"})
    assert res.status_code == 202
    assert captured["schema"]["board"] == "esp32_s3"
