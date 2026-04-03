import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

from homeauto.esp32 import firmware


def _write_placeholder(path: Path) -> None:
    path.write_text('binary stub')


@pytest.fixture()
def firmware_tmpdir(tmp_path):
    directory = tmp_path / 'hardware' / 'firmware' / 'esp32'
    directory.mkdir(parents=True)
    return directory


@pytest.fixture(autouse=True)
def _use_temp_firmware_directory(monkeypatch, firmware_tmpdir):
    monkeypatch.setattr(firmware, 'firmware_directory', lambda: firmware_tmpdir)
    return firmware_tmpdir


def test_is_placeholder_detects_stub(tmp_path):
    path = tmp_path / 'firmware.bin'
    _write_placeholder(path)

    assert firmware.is_placeholder(path)


def test_is_placeholder_false_for_missing(tmp_path):
    path = tmp_path / 'firmware.bin'
    assert not firmware.is_placeholder(path)


def test_ensure_downloads_from_base_url(tmp_path, firmware_tmpdir):
    release_dir = tmp_path / 'release'
    release_dir.mkdir()

    usb_source = release_dir / 'firmware_usb_mode.bin'
    wifi_source = release_dir / 'firmware_wifi_mode.bin'
    usb_source.write_bytes(bytes([0xE9, 0x01, 0x02, 0x03]))
    wifi_source.write_bytes(bytes([0xE9, 0x04, 0x05, 0x06]))

    base_url = release_dir.as_uri()

    ensured = firmware.ensure_firmware_images(
        base_url=base_url,
        directory=firmware_tmpdir,
    )

    assert {path.name for path in ensured} == {
        'firmware_usb_mode.bin',
        'firmware_wifi_mode.bin',
    }
    assert (firmware_tmpdir / 'firmware_usb_mode.bin').read_bytes().startswith(b'\xE9')
    assert (firmware_tmpdir / 'firmware_wifi_mode.bin').read_bytes().startswith(b'\xE9')


def test_ensure_uses_environment_base_url(monkeypatch, tmp_path, firmware_tmpdir):
    release_dir = tmp_path / 'release'
    release_dir.mkdir()
    (release_dir / 'firmware_usb_mode.bin').write_bytes(bytes([0xE9, 0xAA, 0xBB, 0xCC]))
    (release_dir / 'firmware_wifi_mode.bin').write_bytes(bytes([0xE9, 0xDD, 0xEE, 0xFF]))

    monkeypatch.setenv('HOMEAUTO_FIRMWARE_BASE_URL', str(release_dir))

    firmware.ensure_firmware_images(directory=firmware_tmpdir)

    assert (firmware_tmpdir / 'firmware_usb_mode.bin').exists()
    assert (firmware_tmpdir / 'firmware_wifi_mode.bin').exists()


def test_ensure_regenerates_when_no_base_url(monkeypatch, firmware_tmpdir):
    monkeypatch.delenv('HOMEAUTO_FIRMWARE_BASE_URL', raising=False)
    monkeypatch.setattr(firmware, 'DEFAULT_FIRMWARE_BASE_URL', None)
    _write_placeholder(firmware_tmpdir / 'firmware_usb_mode.bin')
    _write_placeholder(firmware_tmpdir / 'firmware_wifi_mode.bin')

    ensured = firmware.ensure_firmware_images()

    assert {path.name for path in ensured} == {
        'firmware_usb_mode.bin',
        'firmware_wifi_mode.bin',
    }
    assert all(path.read_bytes().startswith(b'\xE9') for path in ensured)
    assert all(not firmware.is_placeholder(path) for path in ensured)


def test_ensure_uses_default_base_url(monkeypatch, tmp_path, firmware_tmpdir):
    monkeypatch.delenv('HOMEAUTO_FIRMWARE_BASE_URL', raising=False)
    release_dir = tmp_path / 'release'
    release_dir.mkdir()

    (release_dir / 'firmware_usb_mode.bin').write_bytes(bytes([0xE9, 0x11, 0x22, 0x33]))
    (release_dir / 'firmware_wifi_mode.bin').write_bytes(bytes([0xE9, 0x44, 0x55, 0x66]))

    monkeypatch.setattr(firmware, 'DEFAULT_FIRMWARE_BASE_URL', release_dir.as_uri())

    ensured = firmware.ensure_firmware_images(directory=firmware_tmpdir)

    assert {path.name for path in ensured} == {
        'firmware_usb_mode.bin',
        'firmware_wifi_mode.bin',
    }
    assert (firmware_tmpdir / 'firmware_usb_mode.bin').read_bytes().startswith(b'\xE9')
    assert (firmware_tmpdir / 'firmware_wifi_mode.bin').read_bytes().startswith(b'\xE9')


def test_bundled_firmware_not_placeholder():
    bundled_paths = firmware.ensure_firmware_images(base_url=None)

    assert {path.name for path in bundled_paths} == {
        'firmware_usb_mode.bin',
        'firmware_wifi_mode.bin',
    }
    assert all(path.read_bytes().startswith(b'\xE9') for path in bundled_paths)
    assert all(not firmware.is_placeholder(path) for path in bundled_paths)


def test_cli_reports_download_failure(monkeypatch, tmp_path, capsys):
    def fake_download(*_args, **_kwargs):
        raise urllib.error.URLError('boom')

    monkeypatch.setattr(firmware, 'ensure_firmware_images', fake_download)

    code = firmware.main(['--base-url', tmp_path.as_uri()])

    assert code == 2
    assert 'boom' in capsys.readouterr().err


def test_build_from_sketches_compiles_directory_named_after_ino(monkeypatch, firmware_tmpdir):
    sketch_dir = firmware_tmpdir
    (sketch_dir / 'firmware_usb_mode.ino').write_text('// usb')

    recorded = {}

    def fake_run(cmd, capture_output, text, check):
        output_dir = Path(cmd[cmd.index('--output-dir') + 1])
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / 'firmware_usb_mode.bin').write_bytes(bytes([0xE9, 0xAA]))
        recorded['cmd'] = cmd
        return SimpleNamespace(stdout='', stderr='')

    monkeypatch.setattr(firmware.shutil, 'which', lambda _: '/usr/bin/arduino-cli')
    monkeypatch.setattr(firmware.subprocess, 'run', fake_run)

    built = firmware._build_from_sketches(sketch_dir, ['usb'])

    assert built is True
    assert (sketch_dir / 'firmware_usb_mode.bin').exists()
    compile_target = Path(recorded['cmd'][-1])
    assert compile_target.is_dir()
    assert compile_target.name == 'firmware_usb_mode'
    assert (compile_target / 'firmware_usb_mode.ino').exists()
