import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto
from homeauto.models import db


def test_device_category_update(tmp_path):
    cfg = {
        'interfaces': {'gpio0': {'type': 'GPIO'}},
        'settings': {},
        'categories': ['c1', 'c2'],
        'devices': [
            {
                'interface': 'gpio0',
                'pin': 1,
                'type': 'relay',
                'name': 'r1',
                'categories': ['c1'],
            }
        ],
    }
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()
    homeauto.import_config(cfg)
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert homeauto.DEVICES[0]['categories'] == ['c1']

    homeauto.DEVICES[0]['categories'] = ['c2']
    homeauto.save_cfg()
    homeauto.load_cfg(homeauto.app)
    assert homeauto.DEVICES[0]['categories'] == ['c2']
