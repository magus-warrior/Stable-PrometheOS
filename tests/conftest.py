import os

# Ensure the testing configuration is used
os.environ.setdefault("HOMEAUTO_ENV", "testing")

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import homeauto  # noqa: E402

# ``homeauto`` now exposes an application factory, so create the instance used
# throughout the test suite and disable CSRF protection.
homeauto.create_app()
homeauto.app.testing = True
homeauto.app.config["WTF_CSRF_ENABLED"] = False
