import io
from unittest.mock import patch

import homeauto


def test_recover_route_calls_recover_function():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with patch('homeauto.esp32.flash.list_serial_ports', return_value=['/dev/ttyUSB0']), \
         patch('homeauto.core.recover_and_flash_factory', return_value={'attempt_id': 'a1', 'command': 'esptool'}) as recover:
        client = homeauto.app.test_client()
        res = client.post('/api/esp32/recover', json={'name': 'recover1', 'serial_port': '/dev/ttyUSB0'})

    assert res.status_code == 200
    assert res.get_json()['ok'] is True
    recover.assert_called_once_with('/dev/ttyUSB0', force_claim=False)


def test_firmware_upload_rejects_unknown_slot():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    client = homeauto.app.test_client()
    res = client.post(
        '/api/esp32/firmware/upload',
        data={'slot': 'unknown', 'file': (io.BytesIO(b'1234'), 'bad.bin')},
        content_type='multipart/form-data',
    )
    assert res.status_code == 400
