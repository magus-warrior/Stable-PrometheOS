# HomeAuto / Stable-PrometheOS

HomeAuto is a self-hosted automation platform for GPIO, MCP23017, and ESP32-based control systems. It provides a Flask web UI, a REST + SSE API surface, background workers for scheduling/sensors/IP presence, and an optional audio microservice mount.

This repository appears to be a production-focused app with:

- **Device orchestration** (relays, sensors, touch, composite multi-pin devices)
- **Scheduling/timers/locks** with persistence
- **ESP32 fleet support** (schema-driven pins, provisioning, flashing, command/ack)
- **IP-trigger automation profiles**
- **Message reels + SSE streaming**
- **Authentication + role-based admin pages**
- **Install/runtime scripts** for venv bootstrap and service startup

## Documentation map

- **System overview and architecture:** [`docs/app_overview.md`](docs/app_overview.md)
- **Configuration and operational notes:** [`docs/README.md`](docs/README.md)
- **Audio service details:** [`docs/audio_service.md`](docs/audio_service.md)
- **SSL troubleshooting:** [`docs/ssl_troubleshooting.md`](docs/ssl_troubleshooting.md)

## Quick start (developer)

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pip install -e .
./start.sh
```

The main app starts via Gunicorn on `HOMEAUTO_PORT` (default `5000`).

## Runtime entrypoints

## Remove generated artifacts

The app and installer can generate local artifacts (for example `.venv`, `piper/`, `whisper.cpp/`, local database WAL/SHM files, upload payloads, and install logs).

Use the cleanup helper from the repo root:

```bash
./scripts/cleanup_generated_artifacts.sh --dry-run
./scripts/cleanup_generated_artifacts.sh
```

Use `--dry-run` first to preview removals.


- `./start.sh` → Flask/Gunicorn app (`homeauto.wsgi:create_app()`)
- `./start_audio_service.sh` → FastAPI/Uvicorn audio service
- `./install.sh` → host bootstrap/dependency installer and environment setup

## Notes

- Environment is loaded from `${XDG_CONFIG_HOME:-~/.config}/homeauto/.env` unless `HOMEAUTO_ENV_FILE` is set.
- The WSGI app mounts `/metrics` (Prometheus) and a lazy `/audio` adapter.
- Most detailed route and subsystem documentation is now in [`docs/app_overview.md`](docs/app_overview.md).
