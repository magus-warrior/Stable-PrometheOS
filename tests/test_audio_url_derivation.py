import homeauto


def _setup_admin_user():
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        role = homeauto.Role(id=1, name='admin')
        homeauto.db.session.add(role)
        user = homeauto.User(id=1, username='admin', password_hash='', role=role)
        homeauto.db.session.add(user)
        homeauto.db.session.commit()


def test_index_derives_audio_url_from_request_host():
    original_audio = homeauto.SETTINGS.pop('audio_url', None)
    cached_audio = homeauto.state.derived_audio_url
    original_server_name = homeauto.app.config.get('SERVER_NAME')
    original_cookie_domain = homeauto.app.config.get('SESSION_COOKIE_DOMAIN')
    homeauto.state.derived_audio_url = None
    homeauto.app.config['SERVER_NAME'] = 'example.test:7000'
    homeauto.app.config['SESSION_COOKIE_DOMAIN'] = 'example.test'
    try:
        _setup_admin_user()
        with homeauto.app.test_client() as client:
            with client.session_transaction() as sess:
                sess['_user_id'] = '1'
                sess['_fresh'] = True
            response = client.get('/', base_url='http://example.test:7000')
            assert response.status_code == 200
            body = response.get_data(as_text=True)
            assert 'http://example.test:5001' in body
            assert homeauto.state.derived_audio_url == 'http://example.test:5001'
    finally:
        homeauto.state.derived_audio_url = cached_audio
        if original_server_name is not None:
            homeauto.app.config['SERVER_NAME'] = original_server_name
        else:
            homeauto.app.config.pop('SERVER_NAME', None)
        if original_cookie_domain is not None:
            homeauto.app.config['SESSION_COOKIE_DOMAIN'] = original_cookie_domain
        else:
            homeauto.app.config.pop('SESSION_COOKIE_DOMAIN', None)
        if original_audio is not None:
            homeauto.SETTINGS['audio_url'] = original_audio
        else:
            homeauto.SETTINGS.pop('audio_url', None)


def test_index_prefers_forwarded_proto_for_audio_url():
    original_audio = homeauto.SETTINGS.pop('audio_url', None)
    cached_audio = homeauto.state.derived_audio_url
    original_server_name = homeauto.app.config.get('SERVER_NAME')
    original_cookie_domain = homeauto.app.config.get('SESSION_COOKIE_DOMAIN')
    homeauto.state.derived_audio_url = None
    homeauto.app.config['SERVER_NAME'] = 'example.test:7000'
    homeauto.app.config['SESSION_COOKIE_DOMAIN'] = 'example.test'
    try:
        _setup_admin_user()
        with homeauto.app.test_client() as client:
            with client.session_transaction() as sess:
                sess['_user_id'] = '1'
                sess['_fresh'] = True
            response = client.get(
                '/',
                base_url='http://example.test:7000',
                headers={'X-Forwarded-Proto': 'https'},
            )
            assert response.status_code == 200
            body = response.get_data(as_text=True)
            assert '"/audio"' in body
            assert homeauto.state.derived_audio_url == '/audio'
    finally:
        homeauto.state.derived_audio_url = cached_audio
        if original_server_name is not None:
            homeauto.app.config['SERVER_NAME'] = original_server_name
        else:
            homeauto.app.config.pop('SERVER_NAME', None)
        if original_cookie_domain is not None:
            homeauto.app.config['SESSION_COOKIE_DOMAIN'] = original_cookie_domain
        else:
            homeauto.app.config.pop('SESSION_COOKIE_DOMAIN', None)
        if original_audio is not None:
            homeauto.SETTINGS['audio_url'] = original_audio
        else:
            homeauto.SETTINGS.pop('audio_url', None)


def test_https_request_rewrites_same_host_audio_port_to_proxy_path():
    original_audio = homeauto.SETTINGS.get('audio_url')
    cached_audio = homeauto.state.derived_audio_url
    original_server_name = homeauto.app.config.get('SERVER_NAME')
    original_cookie_domain = homeauto.app.config.get('SESSION_COOKIE_DOMAIN')
    homeauto.state.derived_audio_url = None
    homeauto.app.config['SERVER_NAME'] = 'example.test:7000'
    homeauto.app.config['SESSION_COOKIE_DOMAIN'] = 'example.test'
    homeauto.SETTINGS['audio_url'] = 'https://example.test:5001'
    try:
        _setup_admin_user()
        with homeauto.app.test_client() as client:
            with client.session_transaction() as sess:
                sess['_user_id'] = '1'
                sess['_fresh'] = True
            response = client.get(
                '/',
                base_url='http://example.test:7000',
                headers={'X-Forwarded-Proto': 'https'},
            )
            assert response.status_code == 200
            body = response.get_data(as_text=True)
            assert '"/audio"' in body
            assert 'https://example.test:5001' not in body
            assert homeauto.state.derived_audio_url == '/audio'
    finally:
        homeauto.state.derived_audio_url = cached_audio
        if original_server_name is not None:
            homeauto.app.config['SERVER_NAME'] = original_server_name
        else:
            homeauto.app.config.pop('SERVER_NAME', None)
        if original_cookie_domain is not None:
            homeauto.app.config['SESSION_COOKIE_DOMAIN'] = original_cookie_domain
        else:
            homeauto.app.config.pop('SESSION_COOKIE_DOMAIN', None)
        if original_audio is not None:
            homeauto.SETTINGS['audio_url'] = original_audio
        else:
            homeauto.SETTINGS.pop('audio_url', None)
