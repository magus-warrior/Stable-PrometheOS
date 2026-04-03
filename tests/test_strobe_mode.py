import pytest

import homeauto


class TestStrobeMode:
    def setup_method(self):
        homeauto.app.testing = True
        homeauto.MOCK_GPIO = True
        homeauto.INTERFACES.clear()
        homeauto.DEVICES.clear()
        homeauto.PIN_STATE.clear()
        homeauto.STROBE_STATE.clear()
        homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}
        self.original_write = homeauto.write_pin

    def teardown_method(self):
        homeauto.write_pin = self.original_write
        homeauto.STROBE_STATE.clear()
        homeauto.PIN_STATE.clear()
        homeauto.DEVICES.clear()
        homeauto.INTERFACES.clear()

    def test_set_device_state_starts_and_stops_strobe(self):
        rate = homeauto.STROBE_RATE_MIN + 0.5
        dev = {
            'interface': 'gpio0',
            'pin': 10,
            'type': 'relay',
            'name': 'strobe',
            'categories': [],
            'schedule': [],
            'short_triggers': [],
            'short_triggers_on': [],
            'short_triggers_off': [],
            'enabled': True,
            'strobe_enabled': True,
            'strobe_rate': rate,
        }
        homeauto.DEVICES.append(dev)
        writes = []

        def fake_write(device, value):
            writes.append(value)
            homeauto.PIN_STATE[(device['interface'], device['pin'])] = value

        homeauto.write_pin = fake_write
        try:
            homeauto.set_device_state(dev, 1, actor='test')
            entries = homeauto.list_strobe_entries()
            assert entries
            key, next_toggle, interval = entries[0]
            assert key == ('gpio0', 10)
            assert interval == pytest.approx(0.5 / rate)
            before_toggle = next_toggle
            wait = homeauto.toggle_strobe_entry(key)
            assert wait == pytest.approx(interval)
            assert writes[0] == 1
            assert writes[1] == 0
            after_entries = homeauto.list_strobe_entries()
            assert after_entries[0][1] >= before_toggle
            homeauto.set_device_state(dev, 0, actor='test')
            assert homeauto.list_strobe_entries() == []
            assert writes[-1] == 0
        finally:
            homeauto.write_pin = self.original_write
