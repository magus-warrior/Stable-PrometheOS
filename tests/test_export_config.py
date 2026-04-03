import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_export_roundtrip(tmp_path):
    homeauto.SETTINGS['timezone'] = 'UTC'
    homeauto.INTERFACES = {}
    homeauto.DEVICES = []
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
    data = homeauto.export_config()
    assert 'interfaces' in data
    assert 'devices' in data
    out = tmp_path / 'cfg.json'
    out.write_text(json.dumps(data))
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
    homeauto.import_config(data)
    homeauto.save_cfg()
    new = homeauto.export_config()
    assert new['interfaces'] == data['interfaces']
    assert new['devices'] == data['devices']
    assert new['categories'] == data['categories']
    assert new['ip_access'] == data['ip_access']
    assert new['sequences'] == data['sequences']
    assert new['settings'].get('timezone') == 'UTC'


def test_export_route():
    with homeauto.app.test_client() as client:
        resp = client.get('/export')
        assert resp.status_code == 200
        assert resp.headers['Content-Type'].startswith('application/json')
        assert 'attachment' in resp.headers.get('Content-Disposition', '')
        exported = json.loads(resp.data.decode())
    assert exported == homeauto.export_config()


def test_device_category_order(tmp_path):
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': ['home', 'extra'],
        'devices': [
            {
                'interface': 'gpio0',
                'pin': 1,
                'type': 'relay',
                'name': 'r1',
                'categories': ['home', 'extra'],
            }
        ],
    }
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert homeauto.DEVICES[0]['categories'] == ['extra', 'home']
    exported = homeauto.export_config()
    device = exported['devices'][0]
    assert device['categories'] == ['extra', 'home']
