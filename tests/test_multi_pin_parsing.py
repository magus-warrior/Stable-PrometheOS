import homeauto


def test_coerce_device_types_pins_list():
    data = {'pins': ['4', '5']}
    homeauto._coerce_device_types(data)
    assert data['pins'] == [{'pin': 4}, {'pin': 5}]
