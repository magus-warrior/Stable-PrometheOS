import homeauto

def test_esp32_schema_accepts():
    cfg = {
        'interfaces': {
            'esp1': {
                'type': 'ESP32',
                'serial_port': '/dev/ttyUSB0',
                'ip': '192.168.0.2',
                'token': 'abc'
            }
        },
        'devices': []
    }
    homeauto._val.validate(cfg)
