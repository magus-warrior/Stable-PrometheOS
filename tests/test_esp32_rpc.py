import json
import json
from unittest.mock import patch
import homeauto
import homeauto.core as core


def test_esp32_write_uses_http():
    iface = {'type': 'ESP32', 'ip': '127.0.0.1', 'token': 'tok'}
    core.INTERFACES.clear()
    core.INTERFACES['esp'] = iface
    dev = {'interface': 'esp', 'pin': 5, 'type': 'relay', 'name': 'r'}
    sent = {}

    class FakeResp:
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc, tb):
            pass
        def read(self):
            return b'{"value":1}'

    def fake_urlopen(req, timeout=2):
        nonlocal sent
        sent = json.loads(req.data.decode())
        return FakeResp()

    with patch('urllib.request.urlopen', fake_urlopen):
        homeauto.write_pin(dev, 1)
    assert sent['pin'] == 5
    assert sent['value'] == 1
    assert sent['token'] == 'tok'
from urllib import error as urlerror
import logging


def test_esp32_rpc_urlerror_logs_warning(caplog):
    iface = {'type': 'ESP32', 'ip': '1.2.3.4'}
    with patch('urllib.request.urlopen', side_effect=urlerror.URLError('fail')):
        with caplog.at_level(logging.WARNING, logger='prometheos'):
            res = homeauto._esp32_rpc(iface, {'action': 'read'})
    assert res is None
    assert iface['ip'] is None
    assert any('ESP32 RPC failed' in r.message for r in caplog.records)


def test_esp32_rpc_missing_ip(caplog):
    iface = {'type': 'ESP32', 'ip': None}
    with caplog.at_level(logging.WARNING, logger='prometheos'):
        res = homeauto._esp32_rpc(iface, {'action': 'read'})
    assert res is None
    assert any('IP unknown' in r.message for r in caplog.records)


def test_read_pin_handles_missing_ip(caplog):
    core.INTERFACES = {'esp': {'type': 'ESP32', 'ip': None}}
    dev = {'interface': 'esp', 'pin': 0, 'type': 'relay', 'name': 'r'}
    with caplog.at_level(logging.WARNING, logger='prometheos'):
        val = homeauto.read_pin(dev)
    assert isinstance(val, int)
    assert any('IP unknown' in r.message for r in caplog.records)
