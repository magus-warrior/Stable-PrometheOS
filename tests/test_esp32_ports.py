import homeauto
from unittest.mock import patch, MagicMock

def test_list_ports_route():
    fake_port = MagicMock(device='/dev/ttyUSB0')
    with patch('homeauto.esp32.flash.list_ports') as lp:
        lp.comports.return_value = [fake_port]
        app = homeauto.app.test_client()
        res = app.get('/api/esp32/ports')
        assert res.status_code == 200
        assert res.get_json() == ['/dev/ttyUSB0']


