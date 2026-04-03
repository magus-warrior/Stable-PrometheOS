import homeauto
import homeauto.core as core
from unittest.mock import patch, MagicMock

def test_dht22_route_gpio():
    core.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    core.DEVICES = [{'interface': 'gpio0', 'pin': 5, 'type': 'dht22', 'name': 't'}]
    with patch('subprocess.run') as sp:
        cp = MagicMock(returncode=0, stdout='25.0,55.0')
        sp.return_value = cp
        app = homeauto.app.test_client()
        res = app.get('/dht22/gpio0/5')
        assert res.status_code == 200
        data = res.get_json()
        assert abs(data['temperature_f'] - 77.0) < 0.1
        assert data['humidity'] == 55.0


def test_dht22_route_esp32():
    core.INTERFACES = {'esp0': {'type': 'ESP32', 'ip': '1.2.3.4', 'token': 'tok'}}
    core.DEVICES = [{'interface': 'esp0', 'pin': 4, 'type': 'dht22', 'name': 't'}]
    with patch('homeauto.core._esp32_rpc') as rpc:
        rpc.return_value = {'temperature': 25.0, 'humidity': 55.0}
        app = homeauto.app.test_client()
        res = app.get('/dht22/esp0/4')
        assert res.status_code == 200
        rpc.assert_called_with(core.INTERFACES['esp0'], {'action': 'dht22', 'pin': 4, 'token': 'tok'})
        data = res.get_json()
        assert abs(data['temperature_f'] - 77.0) < 0.1
        assert data['humidity'] == 55.0
