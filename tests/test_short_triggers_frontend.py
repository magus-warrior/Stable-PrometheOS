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


def test_populate_short_triggers_keeps_sequences_without_writable_relays():
    js = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

class FakeElement {
  constructor(tagName) {
    this.tagName = String(tagName || '').toLowerCase();
    this.children = [];
    this.parentNode = null;
    this.className = '';
    this.dataset = {};
    this.attributes = {};
    this.textContent = '';
    this.value = '';
    this.checked = false;
    this.type = '';
  }
  append(...nodes) {
    nodes.forEach((node) => {
      if (node === null || node === undefined) return;
      node.parentNode = this;
      this.children.push(node);
    });
  }
  set innerHTML(v) {
    this.children = [];
    this.textContent = v ? String(v) : '';
  }
  get innerHTML() {
    return '';
  }
  _matches(selector) {
    const clsAndData = selector.match(/^\.([\w-]+)(?:\[data-section="([^"]+)"\])?$/);
    if (clsAndData) {
      const cls = clsAndData[1];
      const section = clsAndData[2];
      const hasClass = this.className.split(/\s+/).filter(Boolean).includes(cls);
      if (!hasClass) return false;
      if (section !== undefined) return this.dataset.section === section;
      return true;
    }
    const exactData = selector.match(/^\[data-section="([^"]+)"\]$/);
    if (exactData) {
      return this.dataset.section === exactData[1];
    }
    if (selector === 'input[type="checkbox"]') {
      return this.tagName === 'input' && this.type === 'checkbox';
    }
    if (selector === 'input[type="number"]') {
      return this.tagName === 'input' && this.type === 'number';
    }
    if (selector === 'select[data-iface]') {
      return this.tagName === 'select' && this.dataset.iface !== undefined;
    }
    if (selector === 'select[data-role="audio"]') {
      return this.tagName === 'select' && this.dataset.role === 'audio';
    }
    return false;
  }
  querySelectorAll(selector) {
    const out = [];
    const walk = (node) => {
      node.children.forEach((child) => {
        if (child._matches(selector)) out.push(child);
        walk(child);
      });
    };
    walk(this);
    return out;
  }
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
}

const fakeDocument = {
  createElement: (tag) => new FakeElement(tag),
  addEventListener: () => {},
};

const file = path.join(__dirname, 'static', 'js', 'main.js');
const source = fs.readFileSync(file, 'utf8');
const context = {
  window: {
    USER_ROLE: 'admin',
    location: { protocol: 'http:', hostname: 'localhost' },
    AUDIO_BASE_URL: 'http://localhost:5001',
  },
  document: fakeDocument,
  console,
  URL,
};
vm.createContext(context);
vm.runInContext(source + ';this.UiController = UiController;', context);

const shortSel = fakeDocument.createElement('div');
const ui = {
  shortSel,
  devices: [
    { type: 'relay', can_write: false, interface: 'gpio0', pin: 1, name: 'Relay 1' },
  ],
  cache: {
    sequences: [{ name: 'Pulse' }],
    audioTracks: [],
  },
  refreshSequences: async () => {},
};

(async () => {
  await context.UiController.prototype.populateShortSel.call(
    ui,
    { on: ['seq:Pulse'], off: [] },
    { deviceType: 'sensor' }
  );

  const sections = shortSel.querySelectorAll('.short-trigger-section');
  const notes = sections.map((section) =>
    section.children.some((child) => child.className.includes('text-muted') && child.textContent === 'No writable relays available')
  );
  const seqRows = shortSel.querySelectorAll('.short-trigger-row[data-section="active"]')
    .filter((row) => row.dataset.sequence === 'Pulse');

  const payload = context.UiController.prototype.collectTriggerPayload.call(ui, 'sensor');

  console.log(JSON.stringify({
    sectionCount: sections.length,
    notes,
    activeSequenceRows: seqRows.length,
    payload,
  }));
})();
"""
    out = run_node(js)
    data = json.loads(out.strip().splitlines()[-1])
    assert data["sectionCount"] == 2
    assert data["notes"] == [True, True]
    assert data["activeSequenceRows"] == 1
    assert data["payload"]["short_triggers_on"] == ["seq:Pulse"]
    assert data["payload"]["short_triggers_off"] == []
    assert data["payload"]["short_triggers"] == ["seq:Pulse"]


def test_sensor_label_marks_disabled_sensors_clearly():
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

const disabledSensor = context.UiController.prototype.sensorLabel.call(
  {},
  { type: 'sensor', enabled: false, sensor_type: 'pir' },
  false
);
const touchWhenEnabled = context.UiController.prototype.sensorLabel.call(
  {},
  { type: 'touch', enabled: true, sensor_type: 'button' },
  true
);
console.log(JSON.stringify({ disabledSensor, touchWhenEnabled }));
"""
    out = run_node(js)
    data = json.loads(out.strip().splitlines()[-1])
    assert data["disabledSensor"] == "Disabled"
    assert data["touchWhenEnabled"] == "Pressed"
