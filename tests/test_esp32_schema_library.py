import io
import json

import homeauto
import homeauto.core as core


def reset_schema_settings():
    core.SETTINGS['esp32_schema_library'] = {}
    core.SETTINGS['esp32_schema_assignments'] = {}


def test_list_includes_builtin_schemas():
    reset_schema_settings()
    client = homeauto.app.test_client()
    res = client.get('/api/esp32/schemas')
    assert res.status_code == 200
    data = res.get_json()
    names = {entry['name'] for entry in data.get('schemas', [])}
    assert 'esp32_devkit_v1' in names


def test_upload_schema_saved_and_listed():
    reset_schema_settings()
    client = homeauto.app.test_client()
    payload = {'board': 'custom_board', 'pins': {1: ['relay']}}
    body = json.dumps(payload)
    res = client.post(
        '/api/esp32/schemas/upload',
        data={
            'file': (io.BytesIO(body.encode()), 'custom_schema.json'),
            'name': 'custom_schema',
            'label': 'Custom Schema',
            'description': 'Test schema upload',
        },
        content_type='multipart/form-data',
    )
    assert res.status_code == 201

    listing = client.get('/api/esp32/schemas')
    assert listing.status_code == 200
    schemas = listing.get_json().get('schemas', [])
    saved = next((s for s in schemas if s['name'] == 'custom_schema'), None)
    assert saved is not None
    assert saved.get('board') == 'custom_board'
    assert saved.get('source') == 'saved'

