import sys, io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto
from unittest.mock import patch


def test_asr_route_toggle():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [{'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'kitchen', 'value': 0}]
    homeauto.setup_pins()
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        role = homeauto.Role(id=1, name='admin')
        homeauto.db.session.add(role)
        user = homeauto.User(id=1, username='admin', password_hash='', role=role)
        homeauto.db.session.add(user)
        homeauto.db.session.commit()
    with patch('homeauto.ASR') as MockASR:
        MockASR.return_value.transcribe.return_value = 'turn on kitchen light'
        client = homeauto.app.test_client()
        with client.session_transaction() as sess:
            sess['_user_id'] = '1'
            sess['_fresh'] = True
        data = {'file': (io.BytesIO(b'data'), 'audio.webm')}
        resp = client.post('/api/asr', data=data)
        assert resp.status_code == 200
        assert homeauto.PIN_STATE[('gpio0', 1)] == 1
        assert resp.get_json()['text'] == 'turn on kitchen light'
