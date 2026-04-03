import builtins
import subprocess
import sys
from types import ModuleType
from unittest.mock import patch

import pytest

from homeauto.esp32.flash import flash_and_provision
from homeauto.esp32.flash import resolve_esptool_command


@pytest.fixture(autouse=True)
def stub_firmware(monkeypatch, tmp_path):
    firmware_dir = tmp_path / 'firmware'
    firmware_dir.mkdir()
    for name in ('firmware_usb_mode.bin', 'firmware_wifi_mode.bin'):
        path = firmware_dir / name
        path.write_bytes(bytes([0xE9]) + (b'\x00' * 5000))

    monkeypatch.setattr(
        'homeauto.esp32.flash.firmware_utils.firmware_directory',
        lambda: firmware_dir,
    )
    monkeypatch.setattr(
        'homeauto.esp32.flash.firmware_utils.ensure_firmware_images',
        lambda directory: None,
    )


def test_flash_requires_esptool(monkeypatch):
    monkeypatch.setattr('homeauto.esp32.flash.shutil.which', lambda x: None)

    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == 'esptool':
            raise ImportError
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', fake_import)

    with patch('subprocess.run') as sr, \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None):
        with pytest.raises(RuntimeError, match='esptool is required'):
            flash_and_provision('/dev/ttyUSB0', '', '', 'esp', 'tok', 'http://host')
        sr.assert_not_called()


def test_flash_falls_back_to_python_module(monkeypatch):
    monkeypatch.setattr('homeauto.esp32.flash.shutil.which', lambda _: None)
    monkeypatch.setitem(sys.modules, 'esptool', ModuleType('esptool'))

    commands = []

    def fake_run(cmd, capture_output=True, text=True, check=True, **kwargs):
        commands.append(cmd)
        if 'read_mac' in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='MAC: aa:bb:cc:dd:ee:ff')
        return subprocess.CompletedProcess(cmd, 0)

    with patch('subprocess.run', side_effect=fake_run), \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None):
        flash_and_provision('/dev/ttyUSB0', '', '', 'esp', 'tok', 'http://host')

    assert commands, 'subprocess.run should be invoked'
    expected_prefix = [sys.executable, '-m', 'esptool']
    for cmd in commands:
        assert cmd[:3] == expected_prefix


def test_flash_prefers_esptool_binary(monkeypatch):
    def fake_which(name: str) -> str | None:
        if name == 'esptool':
            return '/usr/bin/esptool'
        return None

    monkeypatch.setattr('homeauto.esp32.flash.shutil.which', fake_which)

    commands: list[list[str]] = []

    def fake_run(cmd, capture_output=True, text=True, check=True, **kwargs):
        commands.append(cmd)
        if 'read_mac' in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='MAC: aa:bb:cc:dd:ee:ff')
        return subprocess.CompletedProcess(cmd, 0)

    with patch('subprocess.run', side_effect=fake_run), \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None):
        flash_and_provision('/dev/ttyUSB0', '', '', 'esp', 'tok', 'http://host')

    assert commands, 'subprocess.run should be invoked'
    for cmd in commands:
        assert cmd[0] == '/usr/bin/esptool'


def test_env_override_used(monkeypatch, tmp_path):
    custom_esptool = tmp_path / 'custom_esptool'
    custom_esptool.write_text('#!/bin/sh')
    custom_esptool.chmod(0o755)

    monkeypatch.setenv('HOMEAUTO_ESPTOOL', str(custom_esptool))
    monkeypatch.setattr('homeauto.esp32.flash.shutil.which', lambda _: None)

    commands: list[list[str]] = []

    def fake_run(cmd, capture_output=True, text=True, check=True, **kwargs):
        commands.append(cmd)
        if 'read_mac' in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='MAC: aa:bb:cc:dd:ee:ff')
        return subprocess.CompletedProcess(cmd, 0)

    with patch('subprocess.run', side_effect=fake_run), \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None):
        flash_and_provision('/dev/ttyUSB0', '', '', 'esp', 'tok', 'http://host')

    assert commands, 'subprocess.run should be invoked'
    for cmd in commands:
        assert cmd[0] == str(custom_esptool)


def test_error_reports_path_and_attempts(monkeypatch):
    monkeypatch.setenv('HOMEAUTO_ESPTOOL', '/missing/custom_esptool')
    monkeypatch.setenv('PATH', '/foo:/bar')
    monkeypatch.setattr('homeauto.esp32.flash.shutil.which', lambda _: None)

    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == 'esptool':
            raise ImportError
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', fake_import)

    with pytest.raises(RuntimeError) as excinfo:
        resolve_esptool_command()

    message = str(excinfo.value)
    assert "/foo:/bar" in message
    assert 'Attempted executables: /missing/custom_esptool, esptool.py, esptool' in message

