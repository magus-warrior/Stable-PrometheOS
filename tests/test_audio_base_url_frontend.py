import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_node(code: str) -> str:
    """Run ``node`` with the provided JS code and return stdout."""
    proc = subprocess.run(
        ["node", "-e", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def test_audio_base_url_endpoints():
    # Prepare JS snippet to load ApiClient from main.js and output its audio endpoints
    js = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const file = path.join(__dirname, 'static', 'js', 'main.js');
const source = fs.readFileSync(file, 'utf8');
const context = {
  window: {AUDIO_BASE_URL: 'http://example.com'},
  console,
};
vm.createContext(context);
// Only evaluate the portion defining ApiClient and related constants
const truncated = source.split('// ----------- UI Controller -----------')[0];
vm.runInContext(truncated + '\nthis.ApiClient = ApiClient;', context);
const api = new context.ApiClient();
console.log(JSON.stringify({
  play: api.endpoints.audioPlay,
  status: api.endpoints.audioStatus,
}));
""";
    out = run_node(js)
    data = json.loads(out.strip())
    assert data["play"] == "http://example.com/play"
    assert data["status"] == "http://example.com/status"


def test_audio_base_url_upgrades_for_https_page():
    js = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const file = path.join(__dirname, 'static', 'js', 'main.js');
const source = fs.readFileSync(file, 'utf8');
const context = {
  window: {
    AUDIO_BASE_URL: 'http://192.168.7.190:5001',
    location: {protocol: 'https:', hostname: '192.168.7.190'},
  },
  console,
  URL,
};
vm.createContext(context);
const truncated = source.split('// ----------- UI Controller -----------')[0];
vm.runInContext(truncated + '\nthis.ApiClient = ApiClient;', context);
const api = new context.ApiClient();
console.log(JSON.stringify({
  tracks: api.endpoints.audioTracks,
}));
""";
    out = run_node(js)
    data = json.loads(out.strip())
    assert data["tracks"] == "https://192.168.7.190:5001/tracks"


def test_audio_https_error_hint_for_http_only_service():
    js = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const file = path.join(__dirname, 'static', 'js', 'main.js');
const source = fs.readFileSync(file, 'utf8');
const context = {
  window: {
    AUDIO_BASE_URL: 'https://192.168.7.190:5001',
    location: {
      protocol: 'https:',
      hostname: '192.168.7.190',
      href: 'https://192.168.7.190/',
    },
  },
  console,
  URL,
  fetch: async () => { throw new TypeError('Failed to fetch'); },
  performance: { now: () => 0 },
  setTimeout: () => 1,
  clearTimeout: () => {},
  AbortController: class {
    constructor() { this.signal = {}; }
    abort() {}
  },
  document: { cookie: '' },
};
vm.createContext(context);
const truncated = source.split('// ----------- UI Controller -----------')[0];
vm.runInContext(truncated + ';this.ApiClient = ApiClient;', context);
const api = new context.ApiClient();
api.audioTracks()
  .then(() => {
    console.log(JSON.stringify({ ok: true }));
  })
  .catch((err) => {
    console.log(JSON.stringify({ ok: false, message: err.message }));
  });
"""
    out = run_node(js)
    data = json.loads(out.strip().splitlines()[-1])
    assert data["ok"] is False
    assert "HTTP-only" in data["message"]
