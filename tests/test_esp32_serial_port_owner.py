from unittest.mock import patch

from homeauto.esp32 import flash


def test_get_port_owner_ignores_non_positive_pid_entries_from_fuser():
    with patch('homeauto.esp32.flash.psutil', None), \
         patch('homeauto.esp32.flash.subprocess.check_output', return_value='0 1234'):
        owner = flash._get_port_owner('/dev/ttyUSB0')

    assert owner == {'processes': [{'pid': 1234}]}


def test_get_port_owner_ignores_current_process():
    fake_pid = 4321
    with patch('homeauto.esp32.flash.psutil', None), \
         patch('homeauto.esp32.flash.os.getpid', return_value=fake_pid), \
         patch('homeauto.esp32.flash.subprocess.check_output', return_value=str(fake_pid)):
        owner = flash._get_port_owner('/dev/ttyUSB0')

    assert owner is None

