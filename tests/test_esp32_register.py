import homeauto
import homeauto.core as core
from unittest.mock import patch


def test_esp32_register_updates_ip():
    core.INTERFACES['esp1'] = {'type': 'ESP32', 'token': 'tok', 'ip': None, 'mac': 'aa'}
    app = homeauto.app.test_client()
    res = app.post('/api/esp32/register', json={'name': 'esp1', 'token': 'tok', 'ip': '1.2.3.4', 'mac': 'aa'})
    assert res.status_code == 200
    assert core.INTERFACES['esp1']['ip'] == '1.2.3.4'


def test_esp32_register_runs_sequence():
    core.INTERFACES['esp1'] = {'type': 'ESP32', 'token': 'tok', 'ip': None, 'mac': 'aa'}
    core.DEVICES = [{'interface': 'esp1', 'pin': 0, 'type': 'relay', 'name': 'r'}]
    app = homeauto.app.test_client()
    with patch('homeauto.core._esp32_rpc') as rpc:
        res = app.post('/api/esp32/register', json={'name': 'esp1', 'token': 'tok', 'ip': '1.2.3.4', 'mac': 'aa'})
        assert res.status_code == 200
        assert rpc.call_count >= 2


def test_esp32_register_allows_missing_mac():
    core.INTERFACES['esp1'] = {'type': 'ESP32', 'token': 'tok', 'ip': None, 'mac': None}
    app = homeauto.app.test_client()
    res = app.post('/api/esp32/register', json={'name': 'esp1', 'token': 'tok', 'ip': '1.2.3.4', 'mac': 'aa'})
    assert res.status_code == 200
    assert core.INTERFACES['esp1']['mac'] == 'aa'


def test_esp32_register_missing_mac_input_allowed_when_unset():
    core.INTERFACES['esp1'] = {'type': 'ESP32', 'token': 'tok', 'ip': None, 'mac': None}
    app = homeauto.app.test_client()
    with patch('homeauto.core._esp32_rpc'):
        res = app.post('/api/esp32/register', json={'name': 'esp1', 'token': 'tok', 'ip': '1.2.3.4'})
    assert res.status_code == 200
    assert core.INTERFACES['esp1']['ip'] == '1.2.3.4'
    assert core.INTERFACES['esp1']['mac'] is None


def test_esp32_register_missing_mac_input_rejected_when_stored():
    core.INTERFACES['esp1'] = {'type': 'ESP32', 'token': 'tok', 'ip': None, 'mac': 'aa'}
    app = homeauto.app.test_client()
    res = app.post('/api/esp32/register', json={'name': 'esp1', 'token': 'tok', 'ip': '1.2.3.4'})
    assert res.status_code == 400


def test_esp32_register_marks_online_status_on_success():
    core.INTERFACES['esp1'] = {
        'type': 'ESP32',
        'token': 'tok',
        'ip': None,
        'mac': 'AA:BB:CC:DD:EE:FF',
        'connection_status': 'awaiting_registration',
    }
    app = homeauto.app.test_client()
    res = app.post('/api/esp32/register', json={
        'name': 'esp1',
        'token': 'tok',
        'ip': '1.2.3.4',
        'mac': 'AA:BB:CC:DD:EE:FF',
    })
    assert res.status_code == 200
    assert core.INTERFACES['esp1']['connection_status'] == 'online'


def test_esp32_register_marks_error_on_mac_mismatch():
    core.INTERFACES['esp1'] = {'type': 'ESP32', 'token': 'tok', 'ip': None, 'mac': 'AA:BB:CC:DD:EE:FF'}
    app = homeauto.app.test_client()
    res = app.post('/api/esp32/register', json={
        'name': 'esp1',
        'token': 'tok',
        'ip': '1.2.3.4',
        'mac': '11:22:33:44:55:66',
    })
    assert res.status_code == 404
    assert core.INTERFACES['esp1']['connection_status'] == 'registration_error'


def test_esp32_register_recovers_when_name_mismatched_but_token_mac_match():
    core.INTERFACES['esp1'] = {
        'type': 'ESP32',
        'token': 'tok',
        'ip': None,
        'mac': 'AA:BB:CC:DD:EE:FF',
    }
    app = homeauto.app.test_client()
    with patch('homeauto.core._esp32_rpc'):
        res = app.post('/api/esp32/register', json={
            'name': 'stale-name',
            'token': 'tok',
            'ip': '1.2.3.4',
            'mac': 'AA:BB:CC:DD:EE:FF',
        })
    assert res.status_code == 200
    assert core.INTERFACES['esp1']['ip'] == '1.2.3.4'


def test_esp32_register_rejects_ambiguous_token_mac_fallback():
    core.INTERFACES['esp1'] = {
        'type': 'ESP32',
        'token': 'tok',
        'ip': None,
        'mac': None,
    }
    core.INTERFACES['esp2'] = {
        'type': 'ESP32',
        'token': 'tok',
        'ip': None,
        'mac': None,
    }
    app = homeauto.app.test_client()
    res = app.post('/api/esp32/register', json={
        'name': 'stale-name',
        'token': 'tok',
        'ip': '1.2.3.4',
    })
    assert res.status_code == 404


def test_esp32_register_response_remains_backward_compatible_without_mqtt_config():
    core.INTERFACES['esp1'] = {'type': 'ESP32', 'token': 'tok', 'ip': None, 'mac': 'aa'}
    core.SETTINGS.pop('esp32_mqtt_bootstrap', None)
    app = homeauto.app.test_client()
    res = app.post('/api/esp32/register', json={'name': 'esp1', 'token': 'tok', 'ip': '1.2.3.4', 'mac': 'aa'})
    assert res.status_code == 200
    assert res.get_json() == {'ok': True}


def test_esp32_register_returns_mqtt_bootstrap_when_configured():
    core.INTERFACES['esp1'] = {'type': 'ESP32', 'token': 'tok', 'ip': None, 'mac': 'aa'}
    core.SETTINGS['esp32_mqtt_bootstrap'] = {
        'host': 'mqtt.local',
        'port': 1884,
        'tls': True,
        'username': 'bootstrap-user',
        'keepalive_s': 45,
        'qos_defaults': {'telemetry': 1, 'commands': 2},
    }
    app = homeauto.app.test_client()
    res = app.post('/api/esp32/register', json={'name': 'esp1', 'token': 'tok', 'ip': '1.2.3.4', 'mac': 'aa'})
    assert res.status_code == 200
    payload = res.get_json()
    assert payload['ok'] is True
    assert payload['mqtt'] == {
        'host': 'mqtt.local',
        'port': 1884,
        'tls': True,
        'client_id': 'esp1',
        'username': 'bootstrap-user',
        'token_ref': 'interface.token',
        'topic_base': 'devices/esp1',
        'topics': {
            'telemetry': 'devices/esp1/telemetry',
            'state': 'devices/esp1/state',
            'cmd': 'devices/esp1/cmd',
            'cmd_ack': 'devices/esp1/cmd_ack',
            'config': 'devices/esp1/config',
        },
        'acl': {
            'principal': 'esp1',
            'publish': [
                'devices/esp1/telemetry',
                'devices/esp1/state',
                'devices/esp1/cmd_ack',
            ],
            'subscribe': [
                'devices/esp1/cmd',
                'devices/esp1/config',
            ],
        },
        'keepalive_s': 45,
        'qos_defaults': {'telemetry': 1, 'commands': 2},
    }


def test_esp32_register_returns_mqtt_bootstrap_defaults():
    core.INTERFACES['esp-defaults'] = {'type': 'ESP32', 'token': 'tok', 'ip': None, 'mac': 'aa'}
    core.SETTINGS['esp32_mqtt_bootstrap'] = {
        'host': 'broker.local',
    }
    app = homeauto.app.test_client()
    res = app.post('/api/esp32/register', json={'name': 'esp-defaults', 'token': 'tok', 'ip': '1.2.3.4', 'mac': 'aa'})
    assert res.status_code == 200
    mqtt = res.get_json()['mqtt']
    assert mqtt['host'] == 'broker.local'
    assert mqtt['port'] == 1883
    assert mqtt['tls'] is False
    assert mqtt['client_id'] == 'esp-defaults'
    assert mqtt['username'] == 'esp-defaults'
    assert mqtt['token_ref'] == 'interface.token'
    assert mqtt['topic_base'] == 'devices/esp-defaults'
    assert mqtt['topics'] == {
        'telemetry': 'devices/esp-defaults/telemetry',
        'state': 'devices/esp-defaults/state',
        'cmd': 'devices/esp-defaults/cmd',
        'cmd_ack': 'devices/esp-defaults/cmd_ack',
        'config': 'devices/esp-defaults/config',
    }
    assert mqtt['acl'] == {
        'principal': 'esp-defaults',
        'publish': [
            'devices/esp-defaults/telemetry',
            'devices/esp-defaults/state',
            'devices/esp-defaults/cmd_ack',
        ],
        'subscribe': [
            'devices/esp-defaults/cmd',
            'devices/esp-defaults/config',
        ],
    }
    assert mqtt['keepalive_s'] == 60
    assert mqtt['qos_defaults'] == {'telemetry': 0, 'state': 1, 'commands': 1}



def test_esp32_register_mqtt_topic_base_template_uses_device_id_placeholder():
    core.INTERFACES['esp-template'] = {'type': 'ESP32', 'token': 'tok', 'ip': None, 'mac': 'aa'}
    core.SETTINGS['esp32_mqtt_bootstrap'] = {
        'host': 'broker.local',
        'topic_base': 'fleet/{device_id}',
    }
    app = homeauto.app.test_client()
    res = app.post('/api/esp32/register', json={'name': 'esp-template', 'token': 'tok', 'ip': '1.2.3.4', 'mac': 'aa'})
    assert res.status_code == 200
    mqtt = res.get_json()['mqtt']
    assert mqtt['topic_base'] == 'fleet/esp-template'
    assert mqtt['topics']['cmd'] == 'fleet/esp-template/cmd'
