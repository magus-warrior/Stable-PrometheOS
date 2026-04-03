"""WSGI entry point for the HomeAuto professional automation platform with Prometheus metrics."""

from threading import Lock

try:
    from a2wsgi import ASGIMiddleware
except ImportError:  # pragma: no cover - optional dependency for /audio
    ASGIMiddleware = None
from prometheus_client import make_wsgi_app
from werkzeug.middleware.dispatcher import DispatcherMiddleware

from . import create_app as _create_app
from . import metrics  # noqa: F401 - ensure metrics are registered


def create_app(config_class=None):
    """Return configured Flask app with /metrics and a lazily-loaded /audio."""
    app = _create_app(config_class)
    mounts = {
        "/metrics": make_wsgi_app(),
        "/audio": _LazyAudioApp(),
    }
    app.wsgi_app = DispatcherMiddleware(app.wsgi_app, mounts)
    return app


class _LazyAudioApp:
    """Load the audio ASGI app on first use, returning 503 on failure."""

    def __init__(self) -> None:
        self._wsgi_app = None
        self._error = False
        self._lock = Lock()

    def __call__(self, environ, start_response):  # pragma: no cover - thin wrapper
        if self._wsgi_app is None and not self._error:
            with self._lock:
                if self._wsgi_app is None and not self._error:
                    try:
                        from audio_service.main import create_app as audio_create_app

                        if ASGIMiddleware is None:
                            raise RuntimeError(
                                "a2wsgi is required to mount the audio ASGI app."
                            )

                        # Use a maintained ASGI adapter to expose the FastAPI app
                        # through the WSGI stack.
                        self._wsgi_app = ASGIMiddleware(audio_create_app())
                    except Exception:
                        self._error = True
        if self._wsgi_app is None:
            start_response("503 SERVICE UNAVAILABLE", [("Content-Type", "text/plain")])
            return [b"Audio service unavailable"]
        return self._wsgi_app(environ, start_response)


__all__ = ["create_app"]
