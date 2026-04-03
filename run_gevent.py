from gevent import monkey
monkey.patch_all(os=False, subprocess=False)

import logging
import os

from gevent.pywsgi import WSGIServer

from homeauto.wsgi import create_app

log_level_name = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, log_level_name, logging.WARNING), force=True
)

if __name__ == "__main__":
    app = create_app()

    server = WSGIServer(("0.0.0.0", 5000), app)

    server.serve_forever()
