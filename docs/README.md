# HomeAuto Professional Automation Platform

## Documentation Index

- **New:** [`docs/app_overview.md`](app_overview.md) – code-scanned architecture, modules, and feature map.
- [`docs/audio_service.md`](audio_service.md) – audio service behavior and endpoints.
- [`docs/ssl_troubleshooting.md`](ssl_troubleshooting.md) – TLS and certificate troubleshooting.

## What this file covers

This file focuses on runtime configuration, environment variables, import/export semantics, and operational behaviors.

HomeAuto is a professional automation platform for robots, homes, buildings, and custom projects, independent of third-party ecosystems like Google or Amazon.

## Environment Configuration

Environment variables are loaded from the external HomeAuto env file via
[`python-dotenv`](https://pypi.org/project/python-dotenv/) and are sourced by
all helper scripts. By default, the env file lives at
`~/.config/homeauto/.env` (or `${XDG_CONFIG_HOME:-~/.config}/homeauto/.env`).
To override the location, set `HOMEAUTO_ENV_FILE` to the desired path. Use the
`.env.example` file in the repo as a template when creating the external env
file; the app, Flask runner (`start.sh`), audio service
(`start_audio_service.sh`), and installer (`install.sh`) will all use the same
settings. Runtime scripts create/reuse `./.venv` automatically and run with Gunicorn/Uvicorn from that managed environment, which avoids system PATH drift.

Common variables include:

- `HOMEAUTO_ENV` – selects `development`, `testing`, or `production` config.
- `LOG_LEVEL` / `APP_LOG` – control logging verbosity and destination.
- `DB_PATH`, `CFG_FILE`, `SQLALCHEMY_DATABASE_URI`, `BACKUP_CFG_FILE` – data
  file locations.
- `HOMEAUTO_SSE_SECRET` – optional HMAC key for signed SSE payloads.
- `AUDIO_SERVICE_PORT` – TCP port for the audio service.
- `AUDIO_BASE_URL` – optional override for the audio service base URL.
- ESP provisioning helpers: `HOMEAUTO_FIRMWARE_BASE_URL` for optional firmware
  downloads (defaults to reconstructing the bundled ESP32 images locally) and
  `HOMEAUTO_ESPTOOL` to override the flashing tool path.

The SQLite connection string defaults to `sqlite:///<DB_PATH>`, so relocating
the database only requires updating `DB_PATH`. Set `SQLALCHEMY_DATABASE_URI`
only when you need a custom URI (for example, using a different driver or
adding options) and keep it in sync with `DB_PATH` if both are specified.

If the HomeAuto UI is served over HTTPS, browsers block mixed-content HTTP
requests to the audio service. HomeAuto now defaults to the same-origin
`/audio` proxy path for HTTPS requests, which matches the nginx configuration
installed by `./install.sh` and works out of the box. If you are not using the
nginx proxy, set `AUDIO_BASE_URL` to an explicit HTTPS endpoint such as
`https://<host>:5001` (or `https://<host>:<port>` if you changed
`AUDIO_SERVICE_PORT`). Use HTTP only when the UI itself is served over HTTP.

Running `./install.sh` with the nginx option installs/enables nginx, rewrites
`/etc/nginx/sites-available/homeauto` on every run, and ensures
`/etc/nginx/sites-enabled/homeauto` points at that file so existing stale
configs are replaced. The installer also manages a self-signed certificate at
`local.crt`/`local.key` and regenerates it when required SAN entries (host IP,
`127.0.0.1`, `localhost`, and detected hostname) are missing, helping HTTPS
work consistently for both the main app and proxied `/audio/` endpoints.

## Configuration Import

Persistent configuration is stored in the `homeauto.db` SQLite database. A JSON
file can still be imported to bootstrap or replace the contents of the database,
but normal operation no longer reads or writes `config.json`.

1. Open the **Settings** sidebar in the web UI.
2. Click **Export** to download the current configuration as a JSON file.
3. Select the JSON file using the *Import Config* input and click **Import** to
   restore it or replace the existing configuration.
4. The configuration will replace all interfaces and devices in the database.
5. Use the *IP Access* fields to manage allowlisted and blocked IPs directly
   from the sidebar.
6. Numeric values may be quoted in the JSON; the server automatically converts
  them to the proper types during import.

Pins are unique per interface rather than globally. API endpoints therefore use
the pattern ``/<route>/<interface>/<pin>``. For example, to toggle pin ``1`` on
interface ``mcp0`` send a POST to ``/set/mcp0/1``.

The optional `ip_access` section controls which IP addresses may connect. When
present, `allow` lists permitted addresses and `block` lists denied addresses.
If `allow` is non-empty, only those IPs may access the service.
Avoid placing `ip_allow` or `ip_block` under the `settings` section when using
`ip_access`; if both styles are provided the `ip_access` values take precedence
and a warning is logged during import.

Sensor devices on GPIO or MCP23017 interfaces may include an optional `pull`
field to control the internal resistor state. Valid values are `"up"`,
`"down"`, or `"tri"` for floating; if omitted sensors default to `"up"`.

### Multi-pin Devices

Some hardware, such as RFID readers, uses several GPIOs as a single logical
device. These composite devices can specify additional pins with the `pins`
field. Each entry contains a `pin` number and an optional `label` describing
its purpose. For example, an ESP32-based RFID reader reserves the SPI bus pins
alongside its chip select line:

```json
{
  "interface": "esp1",
  "pin": 5,
  "type": "rfid",
  "name": "entry",
  "pins": [
    {"pin": 18, "label": "mosi"},
    {"pin": 19, "label": "miso"}
  ]
}
```

### Motor Board Wiring

Motor driver boards that communicate over I²C are supported on ESP32
interfaces. Connect the control bus in this order: **ESP32 SDA → motor board
SDA**, **ESP32 SCL → motor board SCL**, then wire each motor output to its load
per the board's documentation. All motor-board devices on the same interface
must reuse the same SDA/SCL pair so the bus stays consistent. Avoid using
input-only ESP32 pins (GPIO 34–39) for SDA/SCL to ensure the bus can drive both
lines, and keep any reserved pins free for their dedicated peripherals.


`show_intro` under `settings` toggles the startup screen.
`touch_debounce` delays subsequent touch activations for the given number of seconds.
`sensor_debounce` sets the default debounce period for generic sensors.
`touch_alpha` controls smoothing for touch sensors (0-1 range; lower values add more filtering).
`sensor_alpha` sets the EMA weight for noisy analog sensors that opt into smoothing.
`poll_interval` controls sensor polling frequency in seconds.
`force_pins` forces GPIO pins to their configured states on startup.
`sensor_debounce` sets the default debounce period for generic sensors. Each
device can override this value through the Debounce field in the configuration
UI.
`asr_engine` selects the speech recognizer (`vosk` or `whisper`).
`timezone` sets the local timezone for scheduled actions.
`machine` overrides automatic board detection.

The `/autosetup` route now reads pin modes from `gpio readall` and only
configures pins already in safe GPIO modes (`IN` or `OUT`). Pins with alternate
functions are skipped unless `force_pins` is enabled.

### Touch Sensor Tuning

Touch devices use three settings that govern responsiveness:

- `touch_debounce` – seconds a raw change must persist before triggering
  (values above ~1&nbsp;s noticeably slow responsiveness; typical 0.1–0.5).
- `touch_alpha` – exponential filter weight from 0–1; lower values add more
  smoothing (typical 0.1–0.5).
- `touch_sensitivity` – threshold for filtered values (typical 0.1–0.4; lower
  values are more sensitive).

Enable debug logging or watch the `/metrics` endpoint to view `touch_raw_reading`,
`touch_filtered_reading`, `touch_debounce_elapsed_seconds`, and
`touch_trigger_decision`. These metrics help determine whether noise or
insufficient sensitivity prevents a trigger. Increase `touch_debounce` when a
sensor chatters, lower `touch_alpha` to smooth erratic readings, and adjust
`touch_sensitivity` until the filtered value consistently crosses the threshold
only on intentional touches.

Analog sensors can enable the same smoothing by adding `"use_ema": true` to the
device definition. These sensors use `sensor_alpha` (falling back to
`touch_alpha`) as the exponential moving average weight. Devices may also
override global thresholds with the following optional fields:

- `sensor_threshold` – minimum normalized value for generic sensors to register
  as active.
- `touch_on_threshold` – activation point for touch sensors.
- `touch_off_threshold` – release point for touch sensors.

Include these values alongside `use_ema` in a device's definition to tune
individual sensors.

### Sensor Debounce

Binary and analog sensors without a device-specific `debounce` value use
`sensor_debounce` to determine how long a raw change must persist before a
toggle is emitted. Increase this value if generic sensors chatter due to noise.
Individual devices may override the default by specifying a `debounce` value in
the configuration UI.

### Short Trigger Cooldown

Short triggers can include an optional cooldown timer. In the device editor's
*Short Press* section a numeric input appears next to each trigger's action
selector. Enter a number of seconds to delay reactivation after the trigger
fires. Leave the field blank for no cooldown. A **Force** toggle can lock the
target device in the triggered state for the duration of the cooldown so other
events cannot interrupt it.
If a sensor remains active when its cooldown expires, the trigger fires again
automatically so the target device stays on seamlessly.

## Authentication

A default **admin** account is created when the database is initialized. The
account starts with an empty password and the first login attempt redirects to a
setup form for choosing a secure password. All routes except the login page
require authentication. Users with the **admin** role can manage other users and
change settings from the web interface.

A sample configuration file is provided as `sample_config.json`.

## Server-Sent Events Endpoint

Real-time device updates are delivered via Server-Sent Events (SSE). The
endpoint `/events` streams JSON data using the following event types:

- `snapshot` – full state of all devices
- `change` – a single device state update
- `timer` – current timer configuration

## Manual QA

### Copy Endpoint Button Fallback

The **Copy Endpoint** button in the Messages UI falls back to an invisible input
element when `navigator.clipboard.writeText` is unavailable (for example, when
serving the app over HTTP or when the page does not have clipboard
permissions).

To verify the fallback manually:

1. Open the Messages UI in your browser.
2. In the developer tools console run `delete navigator.clipboard` to simulate
   an insecure/offline context.
3. Click a **Copy Endpoint** button and confirm the endpoint still ends up in
   your clipboard and the button displays the success state.
4. Repeat the click with the console open to ensure the fallback does not log
   unexpected errors.

Restoring clipboard functionality (reload the page) should return the button to
its fast `navigator.clipboard` path.
- `heartbeat` – periodic keep-alive every 15 seconds

On connection the server immediately emits a `snapshot` and, if any timers are
active, a `timer` event. Clients should reconnect with exponential backoff on
errors and log heartbeat reception for troubleshooting.

### Message Signing

For deployments where clients need to verify the authenticity of SSE payloads,
set the `HOMEAUTO_SSE_SECRET` environment variable. When configured, the server
appends an HMAC-SHA256 signature to each message. Client-side code can verify
the signature using `verifySSEPayload` from `static/js/messages.js`:

```html
<script>
  window.sseSigningSecret = 'shared-secret';
  // payload is the parsed SSE message
  verifySSEPayload(payload, window.sseSigningSecret).then(valid => {
    if (!valid) {
      console.error('Invalid signature');
    }
  });
</script>
```

The helper expects the secret used on the server and returns `true` when the
signature matches. Messages received without a secret configured are left
unsigned.

### Ignoring Device Locks

By default, state changes blocked by scheduled locks are rejected. Set the
`IGNORE_LOCKS` environment variable to `1` or add `"IGNORE_LOCKS": true` under
the `app` section of `config.json` to bypass these locks. When enabled, the
server logs a warning and proceeds with the requested change instead of
blocking.
An equivalent toggle is available in the web interface under **Settings → General → Ignore Device Locks**.

## Category Toggle Endpoint

`POST /category/<name>/set` toggles all devices in a category. The JSON payload
must include a `value` of `0` or `1` and may include `include_sensors` to
control whether sensors in the category are enabled or disabled. Relays are
always set to the requested state.

## Clearing Relay Locks

Sometimes relays remain locked after testing or maintenance. POST to
`/relays/clear-locks` to remove all active relay locks. The endpoint requires
an authenticated admin session and returns a JSON object with `ok` and
`cleared_count` for troubleshooting.

## Auto Setup

Click **Auto Setup GPIO** in the Settings sidebar to automatically detect
available pins using the `gpio readall` command from WiringOP. If the `gpio`
utility is not present, the server attempts to install WiringOP first. The
detected pins are saved in a new configuration that replaces all existing
interfaces and devices, so be sure to back up any important data beforehand.
The installer first tries the default password `orangepi` for sudo. If that
fails, the web UI will prompt for a password.

## Daily Backups

The server automatically saves a JSON export of the current configuration
every night at 2 AM to the `backup` directory and updates `config.json`
with the latest backup. Each file is timestamped and can be used to restore
the system if needed.

Adding an MCP23017 pin extender through the **Interfaces** sidebar now
automatically populates all 16 pins as unused relays in the *Unused* category,
so individual pins no longer need to be created manually.

### Resetting MCP Extenders

When an MCP23017 pin extender becomes unresponsive, click **Reset Extenders**
under **Settings → Maintenance**. The server closes open SMBus handles, clears
cached objects, and drives all extender pins low before reinitializing them.
After resetting, click **Force Pins Now** to restore the configured relay
states.

### Adding an ESP32 Interface

To use the built-in flashing feature, install the optional `esp32` dependencies,
which install `esptool` and `pyserial` required by the `/api/esp32/flash`
endpoint:

```bash
pip install .[esp32]
```

The installer (`install.sh`) also provisions the Arduino toolchain used for
automatic firmware builds. On Debian/Ubuntu systems it installs `arduino-cli`
via apt when available; otherwise it falls back to downloading the official
Arduino CLI release for `arm64`/`armhf` and installs it to
`/usr/local/bin/arduino-cli`. The installer runs `arduino-cli core update-index`
and `arduino-cli core install esp32:esp32`, then logs whether the CLI and ESP32
core were detected.

If your board needs a different fully qualified board name, set
`HOMEAUTO_ESP32_FQBN` (defaults to `esp32:esp32:esp32`) before launching the
server or running the installer so firmware auto-builds target the correct
board.

Select **ESP32** from the Interfaces sidebar to provision a board. Available
serial ports are detected automatically and offered in a drop-down list that
refreshes every few seconds so newly attached boards appear without reloading.
Provide Wi-Fi credentials (or leave blank to remain in USB mode). The server
flashes the board and the firmware posts its IP to `/api/esp32/register` once
Wi-Fi connects, allowing the server to store the address automatically. ESP32
pins then behave like any other interface.

#### Troubleshooting Setup Failures

If flashing fails, follow this quick checklist before trying again:

1. **Confirm dependencies** – the optional `esp32` extra installs
   `esptool.py` and `pyserial`. Run `pip install .[esp32]` on the HomeAuto
   host and restart the server to ensure both tools are importable.
2. **Verify the USB port** – check `Tools → Serial Ports` (or run
   `python -m serial.tools.list_ports`) to see the detected device. When
   multiple ports are connected you must explicitly choose the correct one in
   the UI; otherwise the server aborts the flash request with an informative
   error.
3. **Put the board in bootloader mode** – some dev kits require holding the
   *BOOT/IO0* button while tapping *EN/RST*. If `esptool` reports it cannot
   sync, repeat the hardware boot sequence and retry.
4. **Inspect server logs** – the server surfaces the raw error message from
   `esptool` and provisioning in both the toast notification and the Flask
   logs. Capture that output when opening a support ticket so failures can be
   reproduced.

Once provisioning succeeds, edit the interface from the sidebar to adjust any
credentials needed for pin setup.

#### Manual Flash Procedure

1. Install the serial driver for your board (for example CP210x or CH340).
2. Install `esptool.py`:

   ```bash
   pip install esptool
   ```

3. Connect the ESP32 via USB and locate the new port such as `/dev/ttyUSB0`.
4. Flash the provisioning firmware:

   ```bash
   esptool.py --port /dev/ttyUSB0 write_flash 0x10000 hardware/firmware/esp32/firmware_usb_mode.bin
   ```

   After progress reaches 100% it prints *Hash of data verified*. The
   command automatically erases the necessary sectors before writing, so do
   not run `erase_flash` separately—keeping the factory bootloader in place
   avoids the *invalid header: 0xffffffff* startup error.
5. Start the HomeAuto server and add the board through the web UI. Once Wi-Fi connects the firmware POSTs `name`, `token` and its address to `/api/esp32/register` so the server marks the board online.

The registration response remains backward-compatible (`{"ok": true}`) and can optionally include MQTT bootstrap details when `esp32_mqtt_bootstrap` is configured in server settings:

```json
{
  "ok": true,
  "mqtt": {
    "host": "mqtt.local",
    "port": 8883,
    "tls": true,
    "client_id": "esp1",
    "username": "esp1",
    "token_ref": "interface.token",
    "topic_base": "devices/esp1",
    "topics": {
      "telemetry": "devices/esp1/telemetry",
      "state": "devices/esp1/state",
      "cmd": "devices/esp1/cmd",
      "cmd_ack": "devices/esp1/cmd_ack",
      "config": "devices/esp1/config"
    },
    "acl": {
      "principal": "esp1",
      "publish": [
        "devices/esp1/telemetry",
        "devices/esp1/state",
        "devices/esp1/cmd_ack"
      ],
      "subscribe": [
        "devices/esp1/cmd",
        "devices/esp1/config"
      ]
    },
    "keepalive_s": 60,
    "qos_defaults": {
      "telemetry": 0,
      "state": 1,
      "commands": 1
    }
  }
}
```



### Shared MQTT Topic Contract

Backend and firmware should use the same canonical topic map derived from `topic_base` (registration response):

- Publish: `{topic_base}/telemetry`
- Publish (retained): `{topic_base}/state`
- Subscribe: `{topic_base}/cmd`
- Publish ack: `{topic_base}/cmd_ack`
- Subscribe: `{topic_base}/config`

For device-scoped defaults this resolves to `devices/{device_id}/...` and aligns with the default registration payload `topic_base`.

Consumer wildcard examples (for ingestion/automation services):

- Telemetry fan-in: `devices/+/telemetry`
- State fan-in (retained): `devices/+/state`
- Command acknowledgements: `devices/+/cmd_ack`
- Config updates across fleet: `devices/+/config`

Common envelope schema for `telemetry`, `state`, and `cmd_ack`:

```json
{
  "v": 1,
  "ts": "2026-01-15T12:34:56Z",
  "device_id": "esp1",
  "msg_id": "b8f2ff09b4cf4f66b3a962f1c57ce48e",
  "type": "telemetry",
  "data": {
    "temperature_c": 22.4,
    "humidity_pct": 41.8
  }
}
```

`cmd_ack` sample:

```json
{
  "v": 1,
  "ts": "2026-01-15T12:35:01Z",
  "device_id": "esp1",
  "msg_id": "9d8b3db54a124f9f8d11ae2187e6309f",
  "type": "cmd_ack",
  "data": {
    "schema_version": 1,
    "correlation_id": "2d556f4f-a2f6-4127-8a35-9f3181f2e57d",
    "ok": true,
    "result": {
      "applied": true
    }
  }
}
```

`state` sample (retained/LWT payload body):

```json
{
  "v": 1,
  "ts": "2026-01-15T12:34:56Z",
  "device_id": "esp1",
  "msg_id": "f2dc8a4954ca4a34849d73909573d70f",
  "type": "state",
  "data": {
    "state": "online",
    "firmware_version": "wifi_mode_v1"
  }
}
```

For command acks, echo the command's `correlation_id` under `data` so orchestrators can join request/response events reliably.

### Envelope version migration strategy (`v2+`)

- Consumers **must parse by `v` first** and dispatch to a version-specific parser.
- Unknown versions should be rejected with a structured error and an observability log event.
- Rollout strategy:
  1. Add parser support for `v2` in backend while continuing to emit `v1`.
  2. Firmware starts emitting `v2` after backend readiness.
  3. Remove `v1` emitters only after downstream consumers confirm `v2` readiness.
- Keep `msg_id` stable as a unique message identity and preserve domain correlation keys (`data.correlation_id`) across versions.

### Retained Presence State Schema (`{topic_base}/state`)

Firmware publishes a retained state document to `{topic_base}/state` and sets Last Will/Testament (LWT) on the same topic.

- LWT payload: retained `offline` state.
- Successful MQTT connect: retained `online` state.
- Graceful shutdown/restart path (when reachable): retained `offline` state before disconnect.
- Backend consumers should treat the retained message as the source-of-truth for current presence.

Schema:

```json
{
  "v": 1,
  "ts": "2026-01-15T12:34:56Z",
  "device_id": "esp1",
  "msg_id": "f2dc8a4954ca4a34849d73909573d70f",
  "type": "state",
  "data": {
    "state": "online",
    "firmware_version": "wifi_mode_v1"
  }
}
```

Allowed `data.state` values are exactly:

- `online`
- `offline`

### MQTT ACL Provisioning Template

HomeAuto currently provisions MQTT identity in the ESP32 registration payload (`client_id`/`username`) and emits a broker-agnostic ACL contract under `mqtt.acl`. The active broker is deployment-defined (Mosquitto/EMQX/managed), but each device receives a per-device policy template bound to its own `device_id` namespace:

- `publish`: `{topic_base}/telemetry`, `{topic_base}/state`, `{topic_base}/cmd_ack`
- `subscribe`: `{topic_base}/cmd`, `{topic_base}/config`
- default stance: deny anything not listed, including cross-device topics.

Template used during registration/provisioning:

```json
{
  "principal": "{device_id}",
  "publish": [
    "{topic_base}/telemetry",
    "{topic_base}/state",
    "{topic_base}/cmd_ack"
  ],
  "subscribe": [
    "{topic_base}/cmd",
    "{topic_base}/config"
  ]
}
```

Map this template to your broker's native ACL model (e.g., Mosquitto pattern ACLs, EMQX authorization rules, or managed IoT policy documents).


#### Considering a Mosquitto (MQTT) migration

Current ESP32 onboarding is HTTP-first: the terminal provisioning workflow flashes and seeds credentials, then firmware registers via `/api/esp32/register`. Moving to Mosquitto would usually introduce:

- **Broker lifecycle management** (service health, auth, ACLs, persistence/backups).
- **Topic contract design** for device birth/registration, state sync, commands, and retained messages.
- **Dual-stack transition period** where HTTP registration remains available while firmware rolls out MQTT support.
- **UI/API adjustments** so registration status can be sourced from MQTT session + birth events without regressing existing install scripts.

A safe migration path is to add MQTT as an optional transport first, while keeping the current HTTP registration endpoint as the compatibility fallback.

### ESP32 Devices Page

The navigation bar now includes a **sensors** icon that links to a page listing all
ESP32 interfaces. Each entry shows the configured name, last known IP address and
whether the server currently considers the board online (IP present).

### ESP32 Pin Map

The server exposes an API at `/api/esp32/pins` that returns a JSON map of every
ESP32 GPIO. Each entry includes a human-readable name, a short description, and
flags indicating whether the pin is generally usable and if it supports output.
Input-only pins such as `GPIO34`–`GPIO39` therefore appear only when configuring
sensors.

When adding devices to an ESP32 interface, the web UI fetches this map to
populate the pin selector. Pins not marked as usable are hidden and the list is
further filtered based on the device type – for example, relays show only
output-capable pins while touch sensors show only pins with touch support.
Selecting a pin also displays any warnings from the map, such as notes about
boot‑strapping pins like `GPIO0` or `GPIO2` that must be held at specific levels
during reset. Avoid forcing these pins to the wrong state at boot or the ESP32
may fail to start.

## Installation

HomeAuto now standardizes on a local virtual environment (`.venv`) to make
runtime resolution reliable and eliminate PATH-related issues.

### Recommended bootstrap (venv-first)

From the repository root:

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python -m pip install -e .
```

Use optional extras when needed (for example, ESP32 flashing tools):

```bash
./.venv/bin/python -m pip install .[esp32]
```

`install.sh` follows the same pattern: it creates/reuses `./.venv`, upgrades pip, installs dependencies there, and rewrites `start.sh`/`start_audio_service.sh` so services are launched via Gunicorn/Uvicorn from the managed venv.

Set `HOMEAUTO_VENV_AUTO_UPDATE=1` if you want `start.sh` and `start_audio_service.sh` to re-run dependency sync (`pip install -r requirements.txt` and `pip install -e .`) on each start.


### Cleaning generated artifacts

HomeAuto may create local artifacts during install/runtime, including `.venv/`, `piper/`, `whisper.cpp/`, database WAL/SHM files, uploaded media, and install logs.

From the repository root, use:

```bash
./scripts/cleanup_generated_artifacts.sh --dry-run
./scripts/cleanup_generated_artifacts.sh
```

Always run `--dry-run` first so you can verify what will be removed.

### Audio service dependencies

Audio HTTP endpoints require the audio-service dependencies in addition to the
Python packages above. Specifically:

- `python-vlc` is included in HomeAuto dependencies.
- System VLC must also be installed (for example, `sudo apt-get install vlc`).

```bash
sudo apt-get install vlc
```

See [`docs/audio_service.md`](audio_service.md#installation) for full
audio-service installation details.

## Logging

`start.sh` launches the server with `python -m gunicorn homeauto.wsgi:create_app()` and sets
`LOG_LEVEL` to `WARNING` by default, so scheduler logs are not recorded at the
INFO level. However, scheduler activity is always printed to the
console with the `[sched]` prefix regardless of log level. Set `LOG_LEVEL=INFO`
only if you also want these messages written to the log file. Scheduler messages
appear once the log level is `INFO` or lower. Launch the server with a custom
level to see these events:

```bash
LOG_LEVEL=INFO ./start.sh
```

Use `LOG_LEVEL=DEBUG` for even more verbose output. When running `main.py`
directly, logs are also written to `/tmp/prometheos.log`.

### Sequences

Open the **Sequences** page from the navigation bar to view or run configured
sequences. Administrators can click **Add Sequence** to open a dialog that lets
you build a sequence step by step. Each step can either set a device state or
pause for a number of seconds. The form converts the steps into JSON
automatically. After saving, the new sequence appears in the table and can be
executed with the **Run** button.
Sequences may also be triggered by a sensor's short trigger using the
`seq:<name>` notation.

## Switching ASR model

The voice panel supports both Vosk and Whisper speech recognition. Choose the
engine from the **Settings** sidebar in the web UI. The selected value is stored
in the database under `asr_engine`. You can still override it with the
`ENGINE` environment variable or a CLI flag when running `voice_panel.py`.
Use `whisper` on the Orange Pi 5 for best results.

### Web Voice Control

Click the microphone button in the bottom-right corner of the dashboard to issue
voice commands. The browser will prompt for permission the first time. Recorded
audio is sent to `/api/asr` and the recognized text is displayed as a toast.
Commands like "turn on kitchen light" or "set timer porch light for 5 minutes"
are executed automatically.


## Voice Recognition Setup

Run the installer from the repository root to install all required APT packages and speech models:

```bash
./install.sh
```

The script checks for the Whisper and Piper binaries, the English voice model, and the Vosk model directory. Any missing components are downloaded and built automatically.
If recognition fails, verify that `/opt/vosk` exists and that the `whisper.cpp/main` executable was built, then re-run the script.

## UI Helpers

### createStatCircle

Use `createStatCircle(label, value)` in the front-end to generate a statistic badge:

```javascript
const html = createStatCircle('on', 5);
// => <span class="stat-circle" data-label="on">5</span>
```

The element relies on CSS variables defined in `static/css/index.css` so visual tweaks can be made globally:

```css
:root {
  --stat-bg: var(--bg-900);
  --stat-color: var(--txt-100);
  --stat-size: 1.6rem;
  --stat-font-size: .8rem;
  --stat-font-weight: 600;
}
```

Adjusting these variables keeps stat circles uniform throughout the UI.

## Engineering roadmap

- See the no-logic-change refactor roadmap in [docs/refactor_plan.md](refactor_plan.md).
