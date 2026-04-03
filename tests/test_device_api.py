import homeauto


class TestDeviceAPI:
    def setup_method(self):
        homeauto.app.testing = True
        homeauto.app.config['WTF_CSRF_ENABLED'] = False
        self.client = homeauto.app.test_client()
        homeauto.INTERFACES.clear()
        homeauto.DEVICES.clear()
        homeauto.PIN_STATE.clear()
        homeauto.STROBE_STATE.clear()
        homeauto.CATEGORIES[:] = [homeauto.DEFAULT_CATEGORY]
        homeauto.INTERFACES['gpio0'] = {'type': 'GPIO'}
        homeauto.MOCK_GPIO = True

    def test_add_device_success(self):
        resp = self.client.post(
            '/device',
            json={'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
        )
        assert resp.status_code == 201
        data = resp.get_json()
        assert data['pin'] == 1
        assert any(d['pin'] == 1 for d in homeauto.DEVICES)

    def test_add_device_duplicate(self):
        homeauto.DEVICES.append({'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'x'})
        resp = self.client.post(
            '/device',
            json={'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
        )
        assert resp.status_code == 400

    def test_relay_active_low_and_high(self):
        captured = []

        def fake_set(iface, pin, val):
            captured.append(val)

        old = homeauto._gpio_set
        homeauto._gpio_set = fake_set
        try:
            dev_hi = {'interface': 'gpio0', 'pin': 2, 'type': 'relay', 'name': 'hi', 'active_low': False}
            dev_lo = {'interface': 'gpio0', 'pin': 3, 'type': 'relay', 'name': 'lo', 'active_low': True}
            homeauto.DEVICES.extend([dev_hi, dev_lo])
            homeauto.setup_pin(dev_hi)
            homeauto.setup_pin(dev_lo)
            homeauto.set_device_state(dev_hi, 1, actor='test')
            homeauto.set_device_state(dev_lo, 1, actor='test')
        finally:
            homeauto._gpio_set = old
        assert captured[0] == homeauto._logical_to_physical(1, dev_hi)
        assert captured[1] == homeauto._logical_to_physical(1, dev_lo)

    def test_add_sensor_with_force_rearm(self):
        resp = self.client.post(
            '/device',
            json={
                'interface': 'gpio0',
                'pin': 4,
                'type': 'sensor',
                'name': 'pir',
                'force_rearm': True,
            },
        )
        assert resp.status_code == 201
        data = resp.get_json()
        assert data['force_rearm'] is True
        stored = next(d for d in homeauto.DEVICES if d['pin'] == 4)
        assert stored['force_rearm'] is True
        homeauto.DEVICES.clear()

    def test_update_sensor_force_rearm(self):
        homeauto.DEVICES.append(
            {
                'interface': 'gpio0',
                'pin': 5,
                'type': 'sensor',
                'name': 'pir',
                'categories': [],
                'schedule': [],
                'short_triggers': [],
                'short_triggers_on': [],
                'short_triggers_off': [],
                'enabled': True,
                'force_rearm': False,
            }
        )
        resp = self.client.put(
            '/device/gpio0/5',
            json={'force_rearm': True},
        )
        assert resp.status_code == 200
        stored = next(d for d in homeauto.DEVICES if d['pin'] == 5)
        assert stored['force_rearm'] is True
        homeauto.DEVICES.clear()

    def test_add_relay_requires_strobe_rate(self):
        resp = self.client.post(
            '/device',
            json={
                'interface': 'gpio0',
                'pin': 6,
                'type': 'relay',
                'name': 'strobe',
                'strobe_enabled': True,
            },
        )
        assert resp.status_code == 400
        data = resp.get_json()
        assert 'strobe_rate required' in data['error']

    def test_add_relay_strobe_rate_bounds(self):
        resp = self.client.post(
            '/device',
            json={
                'interface': 'gpio0',
                'pin': 7,
                'type': 'relay',
                'name': 'strobe',
                'strobe_enabled': True,
                'strobe_rate': homeauto.STROBE_RATE_MIN - 0.1,
            },
        )
        assert resp.status_code == 400
        data = resp.get_json()
        assert 'strobe_rate must be' in data['error']

    def test_add_relay_with_strobe_success(self):
        rate = homeauto.STROBE_RATE_MIN + 0.5
        resp = self.client.post(
            '/device',
            json={
                'interface': 'gpio0',
                'pin': 8,
                'type': 'relay',
                'name': 'strobe',
                'strobe_enabled': True,
                'strobe_rate': rate,
            },
        )
        assert resp.status_code == 201
        data = resp.get_json()
        assert data['strobe_enabled'] is True
        assert data['strobe_rate'] == rate
        stored = next(d for d in homeauto.DEVICES if d['pin'] == 8)
        assert stored['strobe_enabled'] is True
        assert stored['strobe_rate'] == rate

    def test_update_relay_strobe_disable(self):
        homeauto.DEVICES.append(
            {
                'interface': 'gpio0',
                'pin': 9,
                'type': 'relay',
                'name': 'strobe',
                'categories': [],
                'schedule': [],
                'short_triggers': [],
                'short_triggers_on': [],
                'short_triggers_off': [],
                'enabled': True,
                'strobe_enabled': True,
                'strobe_rate': homeauto.STROBE_RATE_MIN + 0.5,
            }
        )
        resp = self.client.put(
            '/device/gpio0/9',
            json={'strobe_enabled': False},
        )
        assert resp.status_code == 200
        stored = next(d for d in homeauto.DEVICES if d['pin'] == 9)
        assert stored['strobe_enabled'] is False
        assert stored['strobe_rate'] == homeauto.STROBE_RATE_MIN + 0.5
