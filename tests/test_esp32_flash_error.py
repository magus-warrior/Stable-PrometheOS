import homeauto
import homeauto.core as core
import subprocess
from unittest.mock import patch
from homeauto.esp32.flash import flash_and_provision


def test_flash_failure_cleanup():
    core.INTERFACES = {'esp1': {'type': 'ESP32'}}
    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)
    try:
        with patch('homeauto.esp32.flash.shutil.which', return_value='esptool.py'), \
             patch('subprocess.run', side_effect=RuntimeError('boom')):
            try:
                flash_and_provision('/dev/ttyUSB0', '', '', 'esp1', 'tok', 'http://host')
            except RuntimeError:
                pass
    finally:
        homeauto.scheduler.queue_event = old_queue
    assert 'esp1' not in core.INTERFACES
    assert captured and captured[0]['event'] == 'flash_failed'
    assert captured[0]['data']['retry'] is True


def test_flash_failure_reports_process_output():
    core.INTERFACES = {'esp1': {'type': 'ESP32'}}
    error = subprocess.CalledProcessError(
        2,
        ['esptool.py', '--port', '/dev/ttyUSB0', 'read_mac'],
        stderr='Failed to connect to Espressif device',
    )

    with patch('homeauto.esp32.flash.shutil.which', return_value='esptool.py'), \
         patch('homeauto.scheduler.queue_event'), \
         patch('subprocess.run', side_effect=error):
        try:
            flash_and_provision('/dev/ttyUSB0', '', '', 'esp1', 'tok', 'http://host')
        except RuntimeError as exc:
            msg = str(exc)
        else:  # pragma: no cover - defensive
            raise AssertionError('flash_and_provision should raise RuntimeError')

    assert 'Failed to connect to Espressif device' in msg
    assert 'exited with status 2' in msg
    assert 'Ensure the ESP32 is connected' in msg
