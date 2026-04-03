import pytest

from homeauto.esp32.flash import _validate_firmware_image


def test_validate_firmware_accepts_expected_magic(tmp_path):
    path = tmp_path / 'firmware.bin'
    path.write_bytes(bytes([0xE9, 0x00, 0x00, 0x00]) + (b'\x00' * 5000))

    _validate_firmware_image(path, 'demo')


def test_validate_firmware_rejects_placeholder(tmp_path):
    path = tmp_path / 'firmware.bin'
    path.write_text('binary stub')

    with pytest.raises(RuntimeError) as exc:
        _validate_firmware_image(path, 'demo')

    assert 'placeholder' in str(exc.value)


def test_validate_firmware_rejects_short_file(tmp_path):
    path = tmp_path / 'firmware.bin'
    path.write_bytes(b'\x01')

    with pytest.raises(RuntimeError) as exc:
        _validate_firmware_image(path, 'demo')

    assert 'too small' in str(exc.value)
