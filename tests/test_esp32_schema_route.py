import types
import homeauto
import homeauto.core as core
from unittest.mock import patch


def test_esp32_schema_route_sends_http_request():
    iface = {'type': 'ESP32', 'ip': '1.2.3.4', 'token': 'tok'}
    core.INTERFACES.clear()
    core.INTERFACES['esp'] = iface
    sent = {}

    class FakeResponse:
        status = 200
        def read(self):
            return b'OK\n'

    class FakeConn:
        def __init__(self, host, port, timeout=None, **_):
            sent['host'] = host
            sent['port'] = port
            sent['timeout'] = timeout
            self.request_args = None
        def request(self, method, url, body=None, headers=None):
            self.request_args = (method, url, body, headers)
        def getresponse(self):
            sent['request'] = self.request_args
            return FakeResponse()
        def close(self):
            sent['closed'] = True

    with patch('homeauto.core.http.client.HTTPConnection', FakeConn):
        app = homeauto.app.test_client()
        res = app.post('/api/esp32/schema', json={'name': 'esp', 'pin_schema': {'pin':1}})
    assert res.status_code == 200
    assert res.get_json()['ok'] is True
    assert sent['host'] == '1.2.3.4'
    assert sent['port'] == 8266
    assert sent['timeout'] == 2
    method, url, body, headers = sent['request']
    assert method == 'POST'
    assert url == '/schema'
    assert body.startswith('PINSCHEMA:')
    assert headers['Content-Type'] == 'text/plain'
    assert sent['closed'] is True
    assert core.INTERFACES['esp']['pin_schema'] == {'pin': 1}


def test_esp32_schema_route_serial_fallback():
    iface = {'type': 'ESP32', 'serial_port': '/dev/ttyUSB0', 'token': 'tok'}
    core.INTERFACES.clear()
    core.INTERFACES['esp'] = iface
    writes: list[bytes] = []

    class FakeSerial:
        def __init__(self, *_, **__):
            pass
        def write(self, data):
            writes.append(data)
        def flush(self):
            pass
        def readline(self):
            return b'OK\n'
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc, tb):
            return False

    serial_mod = types.SimpleNamespace(Serial=FakeSerial)

    with patch.dict('sys.modules', {'serial': serial_mod}):
        app = homeauto.app.test_client()
        res = app.post('/api/esp32/schema', json={'name': 'esp', 'pin_schema': {'pin': 1}})

    assert res.status_code == 200
    assert res.get_json()['ok'] is True
    assert writes[0].startswith(b'PINSCHEMA:')
    assert core.INTERFACES['esp']['pin_schema'] == {'pin': 1}
