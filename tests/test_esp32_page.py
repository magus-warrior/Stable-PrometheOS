import homeauto
import homeauto.core as core


def test_esp32_devices_page_lists_interfaces():
    homeauto.app.testing = True
    core.INTERFACES = {
        'esp1': {
            'type': 'ESP32',
            'ip': '1.2.3.4',
            'serial_port': '/dev/ttyUSB0',
            'board': 'esp32_s3',
            'connection_status': 'online',
            'connection_detail': 'Registered from Wi-Fi firmware and accepted by HomeAuto.',
            'connection_updated_at': 1700000000,
        },
        'gpio0': {'type': 'GPIO'},
    }
    core.SETTINGS['esp32_schema_assignments'] = {'esp1': 'esp32_s3'}
    client = homeauto.app.test_client()
    res = client.get('/esp32_devices')
    assert res.status_code == 200
    body = res.data.decode()
    assert 'esp1' in body
    assert '1.2.3.4' in body
    assert 'esp32_s3' in body
    assert 'Registered from Wi-Fi firmware and accepted by HomeAuto.' in body
    assert 'Last update:' in body


def test_esp32_devices_page_shows_registration_error():
    homeauto.app.testing = True
    core.INTERFACES = {
        'esp2': {
            'type': 'ESP32',
            'ip': None,
            'serial_port': '/dev/ttyUSB0',
            'token': 'tok',
            'mac': 'AA:BB:CC:DD:EE:FF',
            'connection_status': 'registration_error',
            'connection_detail': 'Registration rejected because MAC did not match provisioned device.',
            'connection_updated_at': 1700000000,
        },
    }
    client = homeauto.app.test_client()
    res = client.get('/esp32_devices')
    assert res.status_code == 200
    body = res.data.decode()
    assert 'Registration error' in body
    assert 'Registration rejected because MAC did not match provisioned device.' in body
