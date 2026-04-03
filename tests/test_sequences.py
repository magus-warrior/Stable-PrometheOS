import time
import homeauto


def test_sequence_creation_and_run():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_CATEGORIES = []
    homeauto.SEQUENCES = []
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 0},
    ]
    homeauto.setup_pins()
    client = homeauto.app.test_client()
    data = {
        'name': 'blink',
        'category': 'lights',
        'moves': [
            {'interface': 'gpio0', 'pin': 1, 'value': 1},
            {'sleep': 0.01},
            {'interface': 'gpio0', 'pin': 1, 'value': 0},
        ]
    }
    resp = client.post('/sequence', json=data)
    assert resp.status_code == 200
    assert any(seq['name'] == 'blink' for seq in homeauto.SEQUENCES)
    assert 'lights' in homeauto.SEQUENCE_CATEGORIES
    resp = client.get('/sequences')
    assert resp.status_code == 200
    data = resp.get_json()
    assert 'lights' in data
    assert any(seq['name'] == 'blink' for seq in data['lights'])
    assert data['groups'] == []
    resp = client.post('/sequence/blink/run')
    assert resp.status_code == 200
    time.sleep(0.05)
    assert homeauto.PIN_STATE[('gpio0', 1)] == 0


def test_sequence_edit_and_delete():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_CATEGORIES = []
    homeauto.SEQUENCES = []
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 0},
    ]
    homeauto.setup_pins()
    client = homeauto.app.test_client()
    data = {
        'name': 'blink',
        'category': 'lights',
        'moves': [
            {'interface': 'gpio0', 'pin': 1, 'value': 1},
            {'sleep': 0.01},
            {'interface': 'gpio0', 'pin': 1, 'value': 0},
        ]
    }
    resp = client.post('/sequence', json=data)
    assert resp.status_code == 200

    edit = {
        'name': 'blink2',
        'category': 'other',
        'moves': data['moves'],
    }
    resp = client.put('/sequence/blink', json=edit)
    assert resp.status_code == 200
    assert any(seq['name'] == 'blink2' for seq in homeauto.SEQUENCES)
    assert 'other' in homeauto.SEQUENCE_CATEGORIES
    assert 'lights' not in homeauto.SEQUENCE_CATEGORIES

    resp = client.delete('/sequence/blink2')
    assert resp.status_code == 200
    assert not homeauto.SEQUENCES
    assert not homeauto.SEQUENCE_CATEGORIES


def test_sequence_reorder_persists():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_CATEGORIES = []
    homeauto.SEQUENCES = []
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 0},
    ]
    homeauto.setup_pins()
    client = homeauto.app.test_client()
    moves = [
        {'interface': 'gpio0', 'pin': 1, 'value': 1},
        {'interface': 'gpio0', 'pin': 1, 'value': 0},
    ]
    resp = client.post('/sequence', json={'name': 'blink', 'category': 'lights', 'moves': moves})
    assert resp.status_code == 200
    new_moves = list(reversed(moves))
    resp = client.put('/sequence/blink', json={'name': 'blink', 'category': 'lights', 'moves': new_moves})
    assert resp.status_code == 200
    assert homeauto.SEQUENCES[0]['moves'] == new_moves


def test_grouped_sequence_runs():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_CATEGORIES = []
    homeauto.SEQUENCES = []
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 0},
    ]
    homeauto.setup_pins()
    client = homeauto.app.test_client()
    data = {
        'name': 'combo',
        'category': 'lights',
        'moves': [
            {'group': 'wave'},
            {'interface': 'gpio0', 'pin': 1, 'value': 1},
        ],
        'groups': [
            {'name': 'wave', 'moves': [
                {'interface': 'gpio0', 'pin': 1, 'value': 1},
                {'sleep': 0.01},
                {'interface': 'gpio0', 'pin': 1, 'value': 0},
            ]}
        ],
    }
    resp = client.post('/sequence', json=data)
    assert resp.status_code == 200
    assert any(g['name'] == 'wave' for g in homeauto.SEQUENCE_GROUPS)
    resp = client.post('/sequence/combo/run')
    assert resp.status_code == 200
    time.sleep(0.05)
    assert homeauto.PIN_STATE[('gpio0', 1)] == 1



def test_sequence_parallel_moves_run_concurrently():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_CATEGORIES = []
    homeauto.SEQUENCES = []
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 0},
        {'interface': 'gpio0', 'pin': 3, 'type': 'relay', 'name': 'r3', 'value': 0},
    ]
    homeauto.setup_pins()

    seq = {
        'name': 'dual-wrist',
        'category': 'robot',
        'parallel': True,
        'moves': [
            {'interface': 'gpio0', 'pin': 1, 'value': 1},
            {'interface': 'gpio0', 'pin': 3, 'value': 1},
        ],
    }

    homeauto.run_sequence(seq)

    assert homeauto.PIN_STATE[('gpio0', 1)] == 1
    assert homeauto.PIN_STATE[('gpio0', 3)] == 1


def test_sequence_parallel_step_runs_concurrently():
    homeauto.app.testing = True
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 0},
        {'interface': 'gpio0', 'pin': 3, 'type': 'relay', 'name': 'r3', 'value': 0},
    ]
    homeauto.setup_pins()

    seq = {
        'name': 'parallel-step',
        'category': 'robot',
        'moves': [
            {
                'parallel': [
                    {'sleep': 0.2},
                    {'sleep': 0.2},
                ]
            }
        ],
    }

    start = time.perf_counter()
    homeauto.run_sequence(seq)
    elapsed = time.perf_counter() - start

    assert elapsed < 0.35


def test_sequences_page_lists_sequences():
    homeauto.app.testing = True
    homeauto.app.config['LOGIN_DISABLED'] = True
    homeauto.SEQUENCES = [
        {'name': 'blink', 'category': 'lights', 'moves': []},
    ]
    homeauto.SEQUENCE_CATEGORIES = ['lights']
    homeauto.SEQUENCE_GROUPS = []
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1'},
    ]
    client = homeauto.app.test_client()
    resp = client.get('/sequences-ui')
    assert resp.status_code == 200
    body = resp.data.decode()
    assert 'blink' in body
    assert 'lights' in body


def test_sequence_duplicate_create_rejected_case_insensitive():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_CATEGORIES = []
    homeauto.SEQUENCES = []
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 0},
    ]
    homeauto.setup_pins()
    client = homeauto.app.test_client()
    payload = {
        'name': 'Blink',
        'category': 'lights',
        'moves': [{'interface': 'gpio0', 'pin': 1, 'value': 1}],
    }
    resp = client.post('/sequence', json=payload)
    assert resp.status_code == 200

    dup = dict(payload)
    dup['name'] = 'blink'
    resp = client.post('/sequence', json=dup)
    assert resp.status_code == 409


def test_sequence_rename_to_existing_rejected():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_CATEGORIES = []
    homeauto.SEQUENCES = []
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 0},
    ]
    homeauto.setup_pins()
    client = homeauto.app.test_client()

    resp = client.post('/sequence', json={
        'name': 'alpha',
        'category': 'lights',
        'moves': [{'interface': 'gpio0', 'pin': 1, 'value': 1}],
    })
    assert resp.status_code == 200

    resp = client.post('/sequence', json={
        'name': 'beta',
        'category': 'lights',
        'moves': [{'interface': 'gpio0', 'pin': 1, 'value': 0}],
    })
    assert resp.status_code == 200

    resp = client.put('/sequence/alpha', json={
        'name': 'beta',
        'category': 'lights',
        'moves': [{'interface': 'gpio0', 'pin': 1, 'value': 1}],
    })
    assert resp.status_code == 409


def test_sequence_empty_group_name_rejected():
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_CATEGORIES = []
    homeauto.SEQUENCES = []
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 1, 'type': 'relay', 'name': 'r1', 'value': 0},
    ]
    homeauto.setup_pins()
    client = homeauto.app.test_client()

    resp = client.post('/sequence', json={
        'name': 'combo',
        'category': 'lights',
        'moves': [{'group': 'bad'}],
        'groups': [{'name': '   ', 'moves': []}],
    })
    assert resp.status_code == 400


def test_sequence_sensor_enable_uses_cached_value_for_event():
    homeauto.app.testing = True
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 7, 'type': 'sensor', 'name': 's1', 'enabled': False, 'value': 0},
    ]
    homeauto.setup_pins()
    homeauto.PIN_STATE[('gpio0', 7)] = 0

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)
    try:
        seq = {
            'name': 'sensor-enable',
            'moves': [
                {'interface': 'gpio0', 'pin': 7, 'value': 1},
            ],
        }

        homeauto.run_sequence(seq)

        assert homeauto.DEVICES[0]['enabled'] is True
        assert captured[0]['data']['value'] == 0
        assert captured[0]['data']['enabled'] is True
    finally:
        homeauto.scheduler.queue_event = old_queue


def test_sequence_sensor_enable_falls_back_to_device_value_when_pin_state_missing():
    homeauto.app.testing = True
    homeauto.MOCK_GPIO = True
    homeauto.SEQUENCE_GROUPS = []
    homeauto.INTERFACES = {'gpio0': {'type': 'GPIO'}}
    homeauto.DEVICES = [
        {'interface': 'gpio0', 'pin': 8, 'type': 'touch', 'name': 't1', 'enabled': False, 'value': 0.42},
    ]
    homeauto.setup_pins()
    homeauto.PIN_STATE.pop(('gpio0', 8), None)

    captured = []
    old_queue = homeauto.scheduler.queue_event
    homeauto.scheduler.queue_event = lambda evt: captured.append(evt)
    try:
        seq = {
            'name': 'touch-enable',
            'moves': [
                {'interface': 'gpio0', 'pin': 8, 'value': 1},
            ],
        }

        homeauto.run_sequence(seq)

        assert homeauto.DEVICES[0]['enabled'] is True
        assert captured[0]['data']['value'] == 0.42
        assert captured[0]['data']['enabled'] is True
    finally:
        homeauto.scheduler.queue_event = old_queue
