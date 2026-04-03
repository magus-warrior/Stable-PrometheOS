import homeauto
import homeauto.core as core
from unittest.mock import patch


def _fake_uuid():
    class U:
        hex = 'tok'
    return U()


def test_flash_route_wifi_firmware():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    core.INTERFACES = {}
    with patch('homeauto.esp32.flash.list_serial_ports', return_value=['/dev/ttyUSB0']), \
         patch('homeauto.core.flash_and_provision', return_value='AA:BB:CC:DD:EE:FF') as fp, \
         patch('uuid.uuid4', _fake_uuid):
        client = homeauto.app.test_client()
        res = client.post('/api/esp32/flash', json={'name': 'esp1', 'ssid': 'wifi', 'password': 'pw'})
        assert res.status_code == 202
        assert res.get_json()['token'] == 'tok'
        fp.assert_called_once_with('/dev/ttyUSB0', 'wifi', 'pw', 'esp1', 'tok', 'http://localhost', None, force_claim=False)
        assert core.INTERFACES['esp1']['mac'] == 'AA:BB:CC:DD:EE:FF'


def test_flash_route_usb_firmware():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    core.INTERFACES = {}
    with patch('homeauto.esp32.flash.list_serial_ports', return_value=['/dev/ttyUSB0']), \
         patch('homeauto.core.flash_and_provision', return_value='AA:BB:CC:DD:EE:FF') as fp, \
         patch('uuid.uuid4', _fake_uuid):
        client = homeauto.app.test_client()
        res = client.post('/api/esp32/flash', json={'name': 'esp2'})
        assert res.status_code == 202
        fp.assert_called_once_with('/dev/ttyUSB0', '', '', 'esp2', 'tok', 'http://localhost', None, force_claim=False)
        assert core.INTERFACES['esp2']['mac'] == 'AA:BB:CC:DD:EE:FF'


def test_flash_route_with_pin_schema():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    core.INTERFACES = {}
    schema = {'pins': [{'pin': 1}]}
    with patch('homeauto.esp32.flash.list_serial_ports', return_value=['/dev/ttyUSB0']), \
         patch('homeauto.core.flash_and_provision', return_value='AA:BB:CC:DD:EE:FF') as fp, \
         patch('uuid.uuid4', _fake_uuid):
        client = homeauto.app.test_client()
        res = client.post('/api/esp32/flash', json={'name': 'esp3', 'ssid': 'wifi', 'password': 'pw', 'pin_schema': schema})
        assert res.status_code == 202
        fp.assert_called_once_with('/dev/ttyUSB0', 'wifi', 'pw', 'esp3', 'tok', 'http://localhost', schema, force_claim=False)
        assert core.INTERFACES['esp3']['mac'] == 'AA:BB:CC:DD:EE:FF'
        assert core.INTERFACES['esp3']['pin_schema'] == schema


def test_flash_route_multiple_ports_requires_selection():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    core.INTERFACES = {}
    with patch('homeauto.esp32.flash.list_serial_ports', return_value=['/dev/ttyUSB0', '/dev/ttyUSB1']):
        client = homeauto.app.test_client()
        res = client.post('/api/esp32/flash', json={'name': 'esp1'})
        assert res.status_code == 400
        assert 'specify serial_port' in res.get_data(as_text=True)

