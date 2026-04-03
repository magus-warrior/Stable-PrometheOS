import homeauto
from homeauto.esp32.pins import ESP32_PIN_MAP, load_schema


def test_esp32_pin_map_route():
    client = homeauto.app.test_client()
    res = client.get('/api/esp32/pins')
    assert res.status_code == 200
    assert res.get_json() == {str(k): v for k, v in ESP32_PIN_MAP.items()}


def test_esp32_pin_map_format():
    client = homeauto.app.test_client()
    res = client.get('/api/esp32/pins')
    data = res.get_json()
    assert isinstance(data, dict)
    for pin, meta in data.items():
        assert pin.isdigit()
        assert isinstance(meta, list)
        assert all(isinstance(m, str) for m in meta)


def test_load_all_board_schemas():
    boards = [
        "esp32_devkit_v1",
        "esp32_c3",
        "esp32_s3",
        "esp32_s2",
        "esp32_wrover",
    ]
    for board in boards:
        schema = load_schema(board)
        assert schema["board"] == board

