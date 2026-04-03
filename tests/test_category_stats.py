import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN_JS = ROOT / 'static' / 'js' / 'main.js'


def test_category_stats(tmp_path):
    subprocess.run(['npm', 'init', '-y'], cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(['npm', 'install', 'jsdom'], cwd=tmp_path, check=True, stdout=subprocess.DEVNULL)
    script = f"""
const {{JSDOM}} = require('jsdom');
const fs = require('fs');
const mainJs = fs.readFileSync('{MAIN_JS.as_posix()}', 'utf8');
const dom = new JSDOM(`<div id='deviceGrid'></div><input id='search'><select id='categoryFilter'></select><select id='sortSelect'></select>`, {{ url: 'http://localhost', runScripts: 'dangerously' }});
const window = dom.window;
window.USER_ROLE = 'user';
window.EventSource = function(){{ return {{ addEventListener() {{}}, close() {{}}, onopen: null }}; }};
const document = window.document;
const scriptEl = document.createElement('script');
scriptEl.textContent = mainJs;
document.body.appendChild(scriptEl);
const ApiClient = window.eval('ApiClient');
const UiController = window.eval('UiController');
UiController.prototype.init = function(){{}};
const api = new ApiClient();
const ui = new UiController(api);
ui.devices = [
  {{ interface: 'gpio0', pin: 1, type: 'relay', name: 'r1', value: 1, categories: ['house'] }},
  {{ interface: 'gpio0', pin: 2, type: 'relay', name: 'r2', value: 0, categories: ['house'] }},
  {{ interface: 'gpio0', pin: 3, type: 'sensor', name: 's1', enabled: true, categories: ['house'] }},
  {{ interface: 'gpio0', pin: 4, type: 'sensor', name: 's2', enabled: false, categories: ['house'] }}
];
ui.renderGrid();
const heading = document.querySelector('.category-heading');
console.log(heading.querySelectorAll('.stat-circle').length);
"""
    result = subprocess.run(['node', '-e', script], cwd=tmp_path, capture_output=True, text=True, check=True)
    count = int(result.stdout.strip().splitlines()[-1])
    assert count == 0
