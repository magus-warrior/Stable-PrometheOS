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


def test_format_schedule_one_time_rule():
    js = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const source = fs.readFileSync(path.join(__dirname, 'static', 'js', 'main.js'), 'utf8');
const context = {
  window: {
    USER_ROLE: 'admin',
    location: { protocol: 'http:', hostname: 'localhost' },
    AUDIO_BASE_URL: 'http://localhost:5001',
  },
  document: { addEventListener: () => {}, getElementById: () => null, querySelectorAll: () => [] },
  console,
  URL,
};
vm.createContext(context);
vm.runInContext(source + ';this.UiController = UiController;', context);

const text = context.UiController.prototype.formatSchedule.call({}, 'RRULE:FREQ=DAILY;COUNT=1;BYHOUR=9;BYMINUTE=5;DTSTART=20320131T090500=ON');
console.log(text);
"""
    out = run_node(js).strip()
    assert out.startswith("One-time 2032-01-31 09:05 -> ON")
