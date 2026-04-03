import json
from pathlib import Path
from datetime import datetime
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto


def test_list_and_restore_backup(tmp_path):
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    backup_dir = Path(homeauto.app.config['BACKUP_DIR'])
    backup_file = backup_dir / 'test_backup.json'
    data = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'devices': [{'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'}]
    }
    backup_file.write_text(json.dumps(data))
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        role = homeauto.Role(id=1, name='admin')
        homeauto.db.session.add(role)
        user = homeauto.User(id=1, username='admin', password_hash='', role=role)
        homeauto.db.session.add(user)
        homeauto.db.session.commit()
    try:
        with homeauto.app.test_client() as client:
            with client.session_transaction() as sess:
                sess['_user_id'] = '1'
                sess['_fresh'] = True
            resp = client.get('/backups')
            assert resp.status_code == 200
            assert backup_file.name in resp.get_json()
            resp = client.post('/backups/restore', json={'name': backup_file.name})
            assert resp.status_code == 200
            assert resp.get_json()['ok']
            cfg = client.get('/config').get_json()
            assert any(d['name'] == 'r1' for d in cfg['devices'])
    finally:
        if backup_file.exists():
            backup_file.unlink()


def test_backup_updates_config(tmp_path, monkeypatch):
    homeauto.app.config['CFG_FILE'] = tmp_path / 'config.json'
    homeauto.app.config['BACKUP_DIR'] = tmp_path / 'backup'
    data = {'interfaces': {}, 'devices': []}
    monkeypatch.setattr(homeauto, 'export_config', lambda: data)
    now = datetime(2024, 1, 1, tzinfo=homeauto.LOCAL_TZ)
    backup_path = homeauto.perform_backup(now)
    cfg_path = Path(homeauto.app.config['CFG_FILE'])
    assert backup_path.read_text() == cfg_path.read_text()
    assert json.loads(cfg_path.read_text()) == data
