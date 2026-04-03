import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_node(code: str) -> str:
    proc = subprocess.run(
        ["node", "-e", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def test_populate_setting_inputs_coerces_false_like_strings_for_checkboxes():
    js = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const file = path.join(__dirname, 'static', 'js', 'main.js');
const source = fs.readFileSync(file, 'utf8');

const checkbox = { type: 'checkbox', checked: null };

const context = {
  window: {
    USER_ROLE: 'admin',
    location: { protocol: 'http:', hostname: 'localhost' },
    AUDIO_BASE_URL: 'http://localhost:5001',
    SETTING_INFO: {
      ignore_locks: { default: true },
      sensor_debug: { default: false },
    },
  },
  document: { addEventListener: () => {} },
  console,
  URL,
};

vm.createContext(context);
vm.runInContext(source + ';this.UiController = UiController;', context);

const ui = {
  settingInputs: { ignore_locks: checkbox },
  cache: { settings: { ignore_locks: 'false' } },
  coerceBoolean: context.UiController.prototype.coerceBoolean,
};

context.UiController.prototype.populateSettingInputs.call(ui);
console.log(JSON.stringify({ checked: checkbox.checked }));
"""

    out = run_node(js)
    payload = json.loads(out.strip().splitlines()[-1])
    assert payload["checked"] is False


def test_sync_device_state_coerces_false_like_enabled_values():
    js = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const file = path.join(__dirname, 'static', 'js', 'main.js');
const source = fs.readFileSync(file, 'utf8');

const context = {
  window: {
    USER_ROLE: 'admin',
    location: { protocol: 'http:', hostname: 'localhost' },
    AUDIO_BASE_URL: 'http://localhost:5001',
  },
  document: { addEventListener: () => {} },
  console,
  URL,
};

vm.createContext(context);
vm.runInContext(source + ';this.UiController = UiController;', context);

const device = { interface: 'gpio0', pin: 7, type: 'sensor', enabled: true, value: 1 };
const ui = {
  devices: [device],
  normalizeValue: context.UiController.prototype.normalizeValue,
  coerceBoolean: context.UiController.prototype.coerceBoolean,
  findDevice: context.UiController.prototype.findDevice,
  shouldDeferRemoteState: () => false,
  updateCatStatsForDevice: () => {},
  scheduleLiveRender: () => {},
};

context.UiController.prototype.syncDeviceState.call(ui, 'gpio0', 7, 0, { enabled: 'false', schedule: false, remote: true });
console.log(JSON.stringify({ enabled: device.enabled, value: device.value }));
"""

    out = run_node(js)
    payload = json.loads(out.strip().splitlines()[-1])
    assert payload["enabled"] is False
    assert payload["value"] == 0


def test_clear_pending_device_command_prevents_stale_remote_defer():
    js = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const file = path.join(__dirname, 'static', 'js', 'main.js');
const source = fs.readFileSync(file, 'utf8');

const context = {
  window: {
    USER_ROLE: 'admin',
    location: { protocol: 'http:', hostname: 'localhost' },
    AUDIO_BASE_URL: 'http://localhost:5001',
  },
  document: { addEventListener: () => {} },
  console,
  URL,
};

vm.createContext(context);
vm.runInContext(source + ';this.UiController = UiController;', context);

const ui = {
  devices: [{ interface: 'gpio0', pin: 7, type: 'sensor', enabled: true, value: 1 }],
  pendingDeviceCommands: new Map(),
  normalizeValue: context.UiController.prototype.normalizeValue,
  coerceBoolean: context.UiController.prototype.coerceBoolean,
  findDevice: context.UiController.prototype.findDevice,
  getDeviceStateKey: context.UiController.prototype.getDeviceStateKey,
  getPendingDeviceCommand: context.UiController.prototype.getPendingDeviceCommand,
  shouldDeferRemoteState: context.UiController.prototype.shouldDeferRemoteState,
  markPendingDeviceCommand: context.UiController.prototype.markPendingDeviceCommand,
  clearPendingDeviceCommand: context.UiController.prototype.clearPendingDeviceCommand,
};

ui.markPendingDeviceCommand('gpio0', 7, 1, true);
const deferBefore = ui.shouldDeferRemoteState('gpio0', 7, 1, false);
ui.clearPendingDeviceCommand('gpio0', 7);
const deferAfter = ui.shouldDeferRemoteState('gpio0', 7, 1, false);
console.log(JSON.stringify({ deferBefore, deferAfter }));
"""

    out = run_node(js)
    payload = json.loads(out.strip().splitlines()[-1])
    assert payload["deferBefore"] is True
    assert payload["deferAfter"] is False


def test_get_device_display_state_treats_disabled_sensor_as_off():
    js = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const file = path.join(__dirname, 'static', 'js', 'main.js');
const source = fs.readFileSync(file, 'utf8');

const context = {
  window: {
    USER_ROLE: 'admin',
    location: { protocol: 'http:', hostname: 'localhost' },
    AUDIO_BASE_URL: 'http://localhost:5001',
  },
  document: { addEventListener: () => {} },
  console,
  URL,
};

vm.createContext(context);
vm.runInContext(source + ';this.UiController = UiController;', context);

const ui = {
  normalizeValue: context.UiController.prototype.normalizeValue,
  parseBinaryState: context.UiController.prototype.parseBinaryState,
};

const device = { interface: 'gpio0', pin: 7, type: 'sensor', enabled: false, value: 1 };
const displayState = context.UiController.prototype.getDeviceDisplayState.call(ui, device);
console.log(JSON.stringify({ displayState }));
"""

    out = run_node(js)
    payload = json.loads(out.strip().splitlines()[-1])
    assert payload["displayState"] is False
