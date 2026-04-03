import homeauto


def test_homeauto_module_exports_initialized_app():
    app = homeauto.app
    assert getattr(app, 'login_manager', None) is not None
