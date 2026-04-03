import types
from unittest.mock import MagicMock, patch
import subprocess

from homeauto.esp32.flash import flash_and_provision


def test_flash_and_provision_sends_pin_schema():
    # mock subprocess.run to handle read_mac/erase/write operations
    def fake_run(cmd, capture_output=True, text=True, check=True, **kwargs):
        if 'read_mac' in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='MAC: aa:bb:cc:dd:ee:ff')
        return subprocess.CompletedProcess(cmd, 0)

    # mock serial module
    mock_ser = MagicMock()
    mock_ser.__enter__.return_value = mock_ser
    mock_ser.__exit__.return_value = None
    mock_ser.readline.side_effect = [b'', b'Iets Jul 29 2019 12:21:46\n', b'OK\n']
    serial_mod = types.SimpleNamespace(Serial=MagicMock(return_value=mock_ser))

    schema = {'pins': [{'pin': 1}]}
    with patch('homeauto.esp32.flash.subprocess.run', side_effect=fake_run), \
         patch('homeauto.esp32.flash.serial', serial_mod), \
         patch('homeauto.esp32.flash.time.sleep', lambda s: None), \
         patch('homeauto.esp32.flash.shutil.which', return_value='esptool.py'), \
         patch('homeauto.esp32.flash._validate_firmware_image', lambda *a, **k: None), \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None):
        mac = flash_and_provision('/dev/ttyUSB0', 'wifi', 'pw', 'esp', 'tok', 'http://host', schema)

    # first write is wifi credentials, second is schema
    writes = [call.args[0].decode() for call in mock_ser.write.call_args_list]
    assert any(w.startswith('WIFI_SSID:wifi') for w in writes)
    assert any(w.startswith('PINSCHEMA:') for w in writes)
    assert mock_ser.readline.call_count >= 2
    assert mac == 'aa:bb:cc:dd:ee:ff'


def test_flash_and_provision_sends_null_schema_when_missing():
    def fake_run(cmd, capture_output=True, text=True, check=True, **kwargs):
        if 'read_mac' in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='MAC: aa:bb:cc:dd:ee:ff')
        return subprocess.CompletedProcess(cmd, 0)

    mock_ser = MagicMock()
    mock_ser.__enter__.return_value = mock_ser
    mock_ser.__exit__.return_value = None
    mock_ser.readline.return_value = b'OK\n'
    serial_mod = types.SimpleNamespace(Serial=MagicMock(return_value=mock_ser))

    with patch('homeauto.esp32.flash.subprocess.run', side_effect=fake_run), \
         patch('homeauto.esp32.flash.serial', serial_mod), \
         patch('homeauto.esp32.flash.time.sleep', lambda s: None), \
         patch('homeauto.esp32.flash.shutil.which', return_value='esptool.py'), \
         patch('homeauto.esp32.flash._validate_firmware_image', lambda *a, **k: None), \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None):
        mac = flash_and_provision('/dev/ttyUSB0', 'wifi', 'pw', 'esp', 'tok', 'http://host')

    writes = [call.args[0].decode() for call in mock_ser.write.call_args_list]
    assert any(w.startswith('WIFI_SSID:wifi') for w in writes)
    assert 'PINSCHEMA:null\n' in writes
    assert mac == 'aa:bb:cc:dd:ee:ff'


def test_flash_and_provision_reports_pin_schema_error():
    def fake_run(cmd, capture_output=True, text=True, check=True, **kwargs):
        if 'read_mac' in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='MAC: aa:bb:cc:dd:ee:ff')
        return subprocess.CompletedProcess(cmd, 0)

    mock_ser = MagicMock()
    mock_ser.__enter__.return_value = mock_ser
    mock_ser.__exit__.return_value = None
    mock_ser.readline.side_effect = [b'', b'ERROR:JSON\n']
    serial_mod = types.SimpleNamespace(Serial=MagicMock(return_value=mock_ser))

    with patch('homeauto.esp32.flash.subprocess.run', side_effect=fake_run), \
         patch('homeauto.esp32.flash.serial', serial_mod), \
         patch('homeauto.esp32.flash.time.sleep', lambda s: None), \
         patch('homeauto.esp32.flash.shutil.which', return_value='esptool.py'), \
         patch('homeauto.esp32.flash._validate_firmware_image', lambda *a, **k: None), \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None), \
         patch('homeauto.scheduler.queue_event'):
        try:
            flash_and_provision('/dev/ttyUSB0', 'wifi', 'pw', 'esp', 'tok', 'http://host', {'pins': []})
        except RuntimeError as exc:
            msg = str(exc)
        else:  # pragma: no cover - defensive
            raise AssertionError('flash_and_provision should raise RuntimeError')

    assert 'PIN schema not accepted' in msg
    assert 'ERROR:JSON' in msg


def test_flash_and_provision_reports_legacy_err_prefix():
    def fake_run(cmd, capture_output=True, text=True, check=True, **kwargs):
        if 'read_mac' in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='MAC: aa:bb:cc:dd:ee:ff')
        return subprocess.CompletedProcess(cmd, 0)

    mock_ser = MagicMock()
    mock_ser.__enter__.return_value = mock_ser
    mock_ser.__exit__.return_value = None
    mock_ser.readline.side_effect = [b'', b'ERR:bad pin\n']
    serial_mod = types.SimpleNamespace(Serial=MagicMock(return_value=mock_ser))

    with patch('homeauto.esp32.flash.subprocess.run', side_effect=fake_run), \
         patch('homeauto.esp32.flash.serial', serial_mod), \
         patch('homeauto.esp32.flash.time.sleep', lambda s: None), \
         patch('homeauto.esp32.flash.shutil.which', return_value='esptool.py'), \
         patch('homeauto.esp32.flash._validate_firmware_image', lambda *a, **k: None), \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None), \
         patch('homeauto.scheduler.queue_event'):
        try:
            flash_and_provision('/dev/ttyUSB0', 'wifi', 'pw', 'esp', 'tok', 'http://host', {'pins': []})
        except RuntimeError as exc:
            msg = str(exc)
        else:  # pragma: no cover - defensive
            raise AssertionError('flash_and_provision should raise RuntimeError')

    assert 'PIN schema not accepted' in msg
    assert 'ERR:bad pin' in msg


def test_flash_and_provision_reports_invalid_header_hint():
    def fake_run(cmd, capture_output=True, text=True, check=True, **kwargs):
        if 'read_mac' in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='MAC: aa:bb:cc:dd:ee:ff')
        return subprocess.CompletedProcess(cmd, 0)

    mock_ser = MagicMock()
    mock_ser.__enter__.return_value = mock_ser
    mock_ser.__exit__.return_value = None
    read_lines = iter([b'', b'invalid header: 0xffffffff\n'])

    def fake_readline():
        return next(read_lines, b'')

    mock_ser.readline.side_effect = fake_readline
    serial_mod = types.SimpleNamespace(Serial=MagicMock(return_value=mock_ser))

    time_calls = [1000.0, 1000.0, 1006.0]

    def fake_time():
        return time_calls.pop(0) if time_calls else 2000.0

    with patch('homeauto.esp32.flash.subprocess.run', side_effect=fake_run), \
         patch('homeauto.esp32.flash.serial', serial_mod), \
         patch('homeauto.esp32.flash.time.sleep', lambda s: None), \
         patch('homeauto.esp32.flash.time.time', side_effect=fake_time), \
         patch('homeauto.esp32.flash.shutil.which', return_value='esptool.py'), \
         patch('homeauto.esp32.flash._validate_firmware_image', lambda *a, **k: None), \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None), \
         patch('homeauto.scheduler.queue_event'):
        try:
            flash_and_provision('/dev/ttyUSB0', 'wifi', 'pw', 'esp', 'tok', 'http://host', {'pins': []})
        except RuntimeError as exc:
            msg = str(exc)
        else:  # pragma: no cover - defensive
            raise AssertionError('flash_and_provision should raise RuntimeError')

    assert 'Provisioning firmware did not boot' in msg
    assert 'invalid header' in msg
    assert '0x10000' in msg


def test_flash_and_provision_tolerates_single_bootloader_banner():
    def fake_run(cmd, capture_output=True, text=True, check=True, **kwargs):
        if 'read_mac' in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='MAC: aa:bb:cc:dd:ee:ff')
        return subprocess.CompletedProcess(cmd, 0)

    mock_ser = MagicMock()
    mock_ser.__enter__.return_value = mock_ser
    mock_ser.__exit__.return_value = None
    mock_ser.readline.side_effect = [b'', b'ets Jul 29 2019 12:21:46\n', b'OK\n']
    serial_mod = types.SimpleNamespace(Serial=MagicMock(return_value=mock_ser))

    with patch('homeauto.esp32.flash.subprocess.run', side_effect=fake_run), \
         patch('homeauto.esp32.flash.serial', serial_mod), \
         patch('homeauto.esp32.flash.time.sleep', lambda s: None), \
         patch('homeauto.esp32.flash.shutil.which', return_value='esptool.py'), \
         patch('homeauto.esp32.flash._validate_firmware_image', lambda *a, **k: None), \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None):
        mac = flash_and_provision('/dev/ttyUSB0', 'wifi', 'pw', 'esp', 'tok', 'http://host', {'pins': []})

    assert mac == 'aa:bb:cc:dd:ee:ff'


def test_flash_and_provision_reports_repeated_bootloader_banner():
    def fake_run(cmd, capture_output=True, text=True, check=True, **kwargs):
        if 'read_mac' in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout='MAC: aa:bb:cc:dd:ee:ff')
        return subprocess.CompletedProcess(cmd, 0)

    mock_ser = MagicMock()
    mock_ser.__enter__.return_value = mock_ser
    mock_ser.__exit__.return_value = None
    mock_ser.readline.side_effect = [
        b'',
        b'ets Jul 29 2019 12:21:46\n',
        b'ets Jul 29 2019 12:21:46\n',
    ]
    serial_mod = types.SimpleNamespace(Serial=MagicMock(return_value=mock_ser))

    with patch('homeauto.esp32.flash.subprocess.run', side_effect=fake_run), \
         patch('homeauto.esp32.flash.serial', serial_mod), \
         patch('homeauto.esp32.flash.time.sleep', lambda s: None), \
         patch('homeauto.esp32.flash.shutil.which', return_value='esptool.py'), \
         patch('homeauto.esp32.flash._validate_firmware_image', lambda *a, **k: None), \
         patch('homeauto.esp32.flash.audit_serial_port', lambda *a, **k: None), \
         patch('homeauto.scheduler.queue_event'):
        try:
            flash_and_provision('/dev/ttyUSB0', 'wifi', 'pw', 'esp', 'tok', 'http://host', {'pins': []})
        except RuntimeError as exc:
            msg = str(exc)
        else:  # pragma: no cover - defensive
            raise AssertionError('flash_and_provision should raise RuntimeError')

    assert msg == 'ESP32 stuck in bootloader'
