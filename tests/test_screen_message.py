import homeauto
from homeauto.models.message import Message


class TestScreenMessageRoute:
    def setup_method(self):
        homeauto.app.testing = True
        homeauto.app.config['WTF_CSRF_ENABLED'] = False
        self.client = homeauto.app.test_client()
        with homeauto.app.app_context():
            homeauto.db.drop_all()
            homeauto.db.create_all()
            role = homeauto.Role(id=1, name='admin')
            homeauto.db.session.add(role)
            user = homeauto.User(id=1, username='admin', password_hash='', role=role)
            homeauto.db.session.add(user)
            homeauto.db.session.commit()
        homeauto.INTERFACES.clear()
        homeauto.DEVICES.clear()
        homeauto.SETTINGS['screen_i2c_bus'] = 1
        homeauto.SETTINGS['screen_i2c_address'] = '0x3C'
        homeauto.SETTINGS['screen_message_slug'] = 'screen-display'
        homeauto.SETTINGS['screen_message_text'] = ''
        homeauto.SETTINGS['screen_interface'] = ''
        homeauto.SETTINGS['screen_sda_pin'] = ''
        homeauto.SETTINGS['screen_scl_pin'] = ''
        homeauto.INTERFACES['gpio0'] = {'type': 'GPIO', 'bus': 1}
        homeauto.INTERFACES['esp0'] = {'type': 'ESP32'}
        homeauto.DEVICES.extend([
            {
                'interface': 'gpio0',
                'pin': 8,
                'name': 'I2C Bus',
                'type': 'i2c',
                'pins': [{'pin': 9, 'label': 'scl'}],
                'schedule': [],
                'short_triggers': [],
                'categories': [],
                'enabled': True,
            },
            {
                'interface': 'esp0',
                'pin': 21,
                'name': 'ESP32 I2C',
                'type': 'i2c',
                'pins': [{'pin': 22, 'label': 'scl'}],
                'schedule': [],
                'short_triggers': [],
                'categories': [],
                'enabled': True,
            },
        ])
        # Reset SSE cache between tests
        homeauto.SSE_UI_SERVICE._messages.clear()
        homeauto.SSE_UI_SERVICE._slug_index.clear()
        homeauto.SSE_UI_SERVICE._loaded = False

    def _login(self):
        with self.client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True

    def test_create_gpio_screen_message_without_pins(self):
        self._login()
        resp = self.client.post('/screen-message', json={
            'interface': 'gpio0',
            'message': 'Hello OLED',
            'slug': 'screen-display',
            'address': '0x3C',
        })
        assert resp.status_code == 201
        data = resp.get_json()
        assert data['ok'] is True
        assert data['reel']['slug'] == 'screen-display'
        assert data['reel']['assignment']['pin'] == 8
        assert homeauto.SETTINGS['screen_interface'] == 'gpio0'
        assert homeauto.SETTINGS['screen_sda_pin'] == 8
        assert homeauto.SETTINGS['screen_scl_pin'] == 9
        assert homeauto.SSE_UI_SERVICE.has_message('screen-display')
        with homeauto.app.app_context():
            row = Message.query.filter_by(slug='screen-display').first()
            assert row is not None
            assert row.assignment()['pin'] == 8

    def test_gpio_screen_message_without_known_pins_allows_assignmentless(self):
        self._login()
        # Remove GPIO device and previous pin settings to force fallback
        homeauto.DEVICES = [d for d in homeauto.DEVICES if d['interface'] != 'gpio0']
        homeauto.SETTINGS['screen_sda_pin'] = ''
        homeauto.SETTINGS['screen_scl_pin'] = ''
        resp = self.client.post('/screen-message', json={
            'interface': 'gpio0',
            'message': 'Hello OLED',
            'slug': 'screen-display',
        })
        assert resp.status_code == 201
        data = resp.get_json()
        assert data['reel']['assignment'] is None
        assert data['settings']['screen_sda_pin'] is None
        assert data['settings']['screen_scl_pin'] is None

    def test_esp32_requires_pins(self):
        self._login()
        resp = self.client.post('/screen-message', json={
            'interface': 'esp0',
            'message': 'Hello ESP32',
            'slug': 'screen-display',
        })
        assert resp.status_code == 400
        assert b'Invalid I2C pins' in resp.data

    def test_create_esp32_screen_message(self):
        self._login()
        resp = self.client.post('/screen-message', json={
            'interface': 'esp0',
            'sda': 21,
            'scl': 22,
            'message': 'Hello ESP32',
            'slug': 'screen-display',
        })
        assert resp.status_code == 201
        data = resp.get_json()
        assert data['reel']['assignment']['pin'] == 21
        assert homeauto.SETTINGS['screen_interface'] == 'esp0'
        assert homeauto.SETTINGS['screen_sda_pin'] == 21
        assert homeauto.SETTINGS['screen_scl_pin'] == 22

    def test_update_esp32_screen_message(self):
        self.test_create_esp32_screen_message()
        resp = self.client.post('/screen-message', json={
            'interface': 'esp0',
            'sda': 21,
            'scl': 22,
            'message': 'Updated line\nSecond slide',
            'slug': 'screen-display',
            'bus': 2,
        })
        assert resp.status_code == 200
        data = resp.get_json()
        assert data['settings']['screen_i2c_bus'] == 2
        assert homeauto.SETTINGS['screen_i2c_bus'] == 2
        msg = homeauto.SSE_UI_SERVICE.get_message('screen-display')
        assert msg
        assert len(msg['slides']) == 2
        assert msg['slides'][0]['text'] == 'Updated line'
