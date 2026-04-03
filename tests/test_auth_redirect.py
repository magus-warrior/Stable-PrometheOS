import homeauto


def _setup_admin(password=None):
    homeauto.app.testing = True
    homeauto.app.config['WTF_CSRF_ENABLED'] = False
    with homeauto.app.app_context():
        homeauto.db.drop_all()
        homeauto.db.create_all()
        role = homeauto.Role(id=1, name='admin')
        homeauto.db.session.add(role)
        if password is None:
            password_hash = ''
        else:
            password_hash = homeauto.bcrypt.generate_password_hash(password).decode('utf-8')
        user = homeauto.User(id=1, username='admin', password_hash=password_hash, role=role)
        homeauto.db.session.add(user)
        homeauto.db.session.commit()


def test_redirect_to_setup_password_when_admin_password_blank():
    _setup_admin()
    with homeauto.app.test_client() as client:
        resp = client.get('/login')
        assert resp.status_code == 302
        assert resp.headers['Location'].endswith('/setup_password')


def test_login_with_remember_sets_cookie():
    _setup_admin(password='hunter2')
    with homeauto.app.test_client() as client:
        resp = client.post(
            '/login',
            data={'username': 'admin', 'password': 'hunter2', 'remember_me': 'y'},
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert resp.headers['Location'].endswith('/')
        cookies = resp.headers.getlist('Set-Cookie')
        assert any('remember_token=' in cookie for cookie in cookies)


def test_login_without_remember_has_no_cookie():
    _setup_admin(password='hunter2')
    with homeauto.app.test_client() as client:
        resp = client.post(
            '/login',
            data={'username': 'admin', 'password': 'hunter2'},
            follow_redirects=False,
        )
        assert resp.status_code == 302
        cookies = resp.headers.getlist('Set-Cookie')
        assert not any('remember_token=' in cookie for cookie in cookies)
