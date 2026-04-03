import homeauto
from unittest.mock import patch


def test_esp32_ports_pyserial_missing():
    with patch('homeauto.esp32.flash.list_serial_ports', side_effect=RuntimeError('PySerial missing')):
        app = homeauto.app.test_client()
        res = app.get('/api/esp32/ports')
        assert res.status_code == 500
        assert 'PySerial missing' in res.get_data(as_text=True)
