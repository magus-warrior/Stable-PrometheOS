import importlib
import builtins
import types
import sys


def test_wsgi_import_without_asgiref(monkeypatch):
    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith('asgiref'):
            raise ModuleNotFoundError
        return original_import(name, *args, **kwargs)

    # prevent real audio_service dependency imports
    class StubApp:
        async def __call__(self, scope, receive, send):
            pass

    monkeypatch.setitem(sys.modules, 'audio_service', types.ModuleType('audio_service'))
    monkeypatch.setitem(sys.modules, 'audio_service.main', types.SimpleNamespace(app=StubApp()))

    monkeypatch.setattr(builtins, '__import__', fake_import)
    module = importlib.reload(importlib.import_module('homeauto.wsgi'))

    assert hasattr(module, 'AsyncToSync')
    # ensure fallback implementation is used (not from asgiref)
    assert module.AsyncToSync.__module__ == 'homeauto.wsgi'
