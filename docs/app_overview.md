# App Overview (Code-Scanned)

This document summarizes the current application as implemented in the repository code.

## 1) High-level architecture

HomeAuto is a monolithic Flask application with supporting modules for background workers, device abstractions, auth/models, and ESP32 workflows.

### Request/runtime shape

- **Main WSGI app:** `homeauto.wsgi:create_app()`
- **Mounted sub-apps:**
  - `/metrics` → Prometheus WSGI exporter
  - `/audio` → lazily mounted ASGI adapter for the audio service
- **Auth/session model:** Flask-Login + role checks (admin-protected management routes)
- **Realtime model:** Server-Sent Events (SSE)

### Data/storage shape

- Primary persistence is SQLite via SQLAlchemy models.
- Core runtime state tracks interfaces/devices/pin state/timers/locks.
- Backup/export/import flows exist for configuration and state restoration.

## 2) Main modules and what they do

## `homeauto/core/__init__.py`

This is the largest application core and includes:

- Global runtime state wiring
- Flask route registrations (UI + API)
- Device/interface CRUD and pin control
- Timer/lock/schedule logic
- ESP32 registration/provisioning/flash/diagnostics routes
- ASR endpoint wiring
- Category + sequence orchestration routes
- SSE event stream endpoint

## `homeauto/__init__.py`

- Exposes a module proxy so `homeauto.<attr>` mirrors to `homeauto.core`.
- Re-exports extension instances (`db`, `login_manager`, etc.) and worker helpers.

## `homeauto/wsgi.py`

- Builds app via `create_app` and mounts:
  - `/metrics` via `prometheus_client`
  - `/audio` via lazy-loading middleware adapter (`a2wsgi` required)

## `homeauto/routes/*`

- Blueprint-based modular routes:
  - `auth` → login and auth utilities
  - `settings` → settings endpoints/pages
  - `messages` → message CRUD/media/streaming helpers
  - `ip_triggers` → profile + trigger management
  - `system` → dependency/install status and install hooks

## 3) Core capabilities by feature area

## Device and interface control

- Supports interface-scoped pin addressing (e.g. `/set/<iface>/<pin>`).
- Device CRUD routes include validations (type/pin/interface constraints).
- Category operations support grouped relay/touch behaviors.

## Scheduling / timers / locks

- Timer create/delete APIs per device.
- Lock APIs and lock-aware state transitions.
- Scheduler/background workers for recurring and one-shot actions.

## ESP32 operations

- Port discovery and diagnostics
- Flashing + recovery endpoints
- Firmware upload/status endpoints
- Board schema upload/selection and pin-map-aware validation
- Command publish and correlated ack endpoint support

## IP triggers and presence automation

- IP monitor API and announcement routes
- Trigger profiles with schedule-aware behavior
- Presence snapshots and decision observability in debug/state surfaces

## Messaging and SSE

- Message reel CRUD and assignment to interface/pin/state
- SSE stream endpoint with snapshot/change/timer/heartbeat patterns
- Signed payload support (HMAC) when configured

## Audio integration

- Dedicated FastAPI service under `audio_service/`
- Mounted through `/audio` in the primary WSGI stack
- Separate launcher script for standalone service mode

## 4) Background workers

Background worker orchestration is exposed from `homeauto.background` and `homeauto.workers`.

Key worker areas include:

- Sensor polling/processing
- Status/heartbeat updates
- Scheduler execution
- Timer handling
- Periodic save/backup
- IP trigger worker reload + evaluation

## 5) Operational scripts

- `start.sh`: bootstraps local `.venv` and launches Gunicorn.
- `start_audio_service.sh`: bootstraps local `.venv` and launches Uvicorn for audio service.
- `install.sh`: installation/dependency orchestration with status logging.
- `scripts/validate_templates.py`: template compile/syntax validation helper.

## 6) UI surfaces

Template and static asset folders indicate the app includes:

- Main dashboard and desktop dashboard
- Device/category/sequence management
- Message reel management and viewer
- ESP32 management pages
- Dependency and maintenance pages
- IP trigger and IP monitor interfaces

## 7) Suggested doc usage

- Start with this file for architecture orientation.
- Use `docs/README.md` for environment/configuration and import/export operations.
- Use `docs/audio_service.md` for audio-specific setup and behavior.

