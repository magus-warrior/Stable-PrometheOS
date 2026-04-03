import urllib.error
from pathlib import Path

import pytest

from homeauto.esp32 import flash


@pytest.fixture(autouse=True)
def _clear_flash_diagnostics():
    with flash.FLASH_DIAGNOSTICS_LOCK:
        flash.FLASH_DIAGNOSTICS.clear()


def test_record_flash_diagnostic_updates_existing_stage():
    first = flash.record_flash_diagnostic(
        attempt_id='a1',
        serial_port='/dev/ttyUSB0',
        stage='preflight',
        success=False,
        error='first',
    )

    second = flash.record_flash_diagnostic(
        attempt_id='a1',
        serial_port='/dev/ttyUSB0',
        stage='preflight',
        success=True,
        stdout='ok',
    )

    status = flash.get_flash_diagnostics()
    assert first is second
    assert len(status['attempts']) == 1
    assert status['latest']['success'] is True
    assert status['latest']['stdout'] == 'ok'


def test_record_flash_diagnostic_can_append_without_update():
    flash.record_flash_diagnostic(
        attempt_id='a1',
        serial_port='/dev/ttyUSB0',
        stage='flash',
        success=False,
    )
    flash.record_flash_diagnostic(
        attempt_id='a1',
        serial_port='/dev/ttyUSB0',
        stage='flash',
        success=True,
        update_existing=False,
    )

    status = flash.get_flash_diagnostics()
    assert len(status['attempts']) == 2
    assert status['latest']['success'] is True


def test_select_firmware_generation_method_prefers_download(monkeypatch):
    monkeypatch.setenv('HOMEAUTO_FIRMWARE_BASE_URL', 'https://example.invalid/fw')
    monkeypatch.setattr(flash.firmware_utils.firmware_bundle, 'bundled_modes', lambda: ())

    assert flash._select_firmware_generation_method() == 'download'


def test_preflight_maps_urlerror_to_structured_error(monkeypatch, tmp_path):
    monkeypatch.setenv('HOMEAUTO_FIRMWARE_BASE_URL', 'https://example.invalid/fw')
    firmware_dir = tmp_path / 'firmware'
    monkeypatch.setattr(flash.firmware_utils, 'firmware_directory', lambda: firmware_dir)
    monkeypatch.setattr(
        flash.firmware_utils,
        'ensure_firmware_images',
        lambda **_: (_ for _ in ()).throw(urllib.error.URLError('offline')),
    )

    with pytest.raises(flash.FirmwarePreflightError) as excinfo:
        flash._preflight_firmware_images()

    assert excinfo.value.error_code == 'download'
    assert 'offline' in excinfo.value.details


def test_preflight_maps_runtimeerror_to_build_error(monkeypatch, tmp_path):
    monkeypatch.delenv('HOMEAUTO_FIRMWARE_BASE_URL', raising=False)
    monkeypatch.setattr(flash.firmware_utils, 'DEFAULT_FIRMWARE_BASE_URL', None)
    monkeypatch.setattr(flash.firmware_utils.firmware_bundle, 'bundled_modes', lambda: ())

    firmware_dir = tmp_path / 'firmware'
    monkeypatch.setattr(flash.firmware_utils, 'firmware_directory', lambda: firmware_dir)
    monkeypatch.setattr(
        flash.firmware_utils,
        'ensure_firmware_images',
        lambda **_: (_ for _ in ()).throw(RuntimeError('arduino-cli missing from PATH')),
    )

    with pytest.raises(flash.FirmwarePreflightError) as excinfo:
        flash._preflight_firmware_images()

    assert excinfo.value.error_code == 'missing_toolchain'
    assert 'arduino-cli missing' in excinfo.value.details


def test_preflight_validation_error_after_generation(monkeypatch, tmp_path):
    monkeypatch.delenv('HOMEAUTO_FIRMWARE_BASE_URL', raising=False)
    monkeypatch.setattr(flash.firmware_utils, 'DEFAULT_FIRMWARE_BASE_URL', None)
    monkeypatch.setattr(flash.firmware_utils.firmware_bundle, 'bundled_modes', lambda: ())

    firmware_dir = tmp_path / 'firmware'
    firmware_dir.mkdir()
    usb = firmware_dir / 'firmware_usb_mode.bin'
    wifi = firmware_dir / 'firmware_wifi_mode.bin'
    usb.write_bytes(b'binary stub')
    wifi.write_bytes(b'binary stub')

    monkeypatch.setattr(flash.firmware_utils, 'firmware_directory', lambda: firmware_dir)

    def fake_ensure(**_kwargs):
        usb.write_bytes(bytes([0xE9]) + (b'\x00' * 5000))
        wifi.write_bytes(b'bad-image')

    monkeypatch.setattr(flash.firmware_utils, 'ensure_firmware_images', fake_ensure)

    with pytest.raises(flash.FirmwarePreflightError) as excinfo:
        flash._preflight_firmware_images()

    assert excinfo.value.error_code == 'validation'
    assert 'firmware image' in excinfo.value.details
