// prometheos-frontend.js – Refactored, Modular, Vanilla ES6 Edition
const IS_ADMIN = window.USER_ROLE === 'admin';
const MULTI_PIN_TYPES = ['rfid', 'motor_board'];
// Settings that have dedicated inputs in the UI
const GLOBAL_SETTING_KEYS = [
  'touch_debounce',
  'sensor_debounce',
  'touch_sensitivity',
  'sensor_threshold',
  'touch_alpha',
  'sensor_alpha',
  'touch_on_threshold',
  'touch_off_threshold',
  'poll_interval',
];
const hasLocation = typeof window !== 'undefined' && window.location && window.location.protocol;
const defaultAudioBase = hasLocation
  ? `${window.location.protocol}//${window.location.hostname}:5001`
  : 'http://localhost:5001';
const rawAudioBase = (window.AUDIO_BASE_URL || defaultAudioBase).toString().trim();
let normalizedAudioBase = rawAudioBase.replace(/\/$/, '');
if (hasLocation && window.location.protocol === 'https:' && normalizedAudioBase.startsWith('http://')) {
  try {
    const parsed = new URL(normalizedAudioBase);
    parsed.protocol = 'https:';
    normalizedAudioBase = parsed.toString().replace(/\/$/, '');
    console.warn('Audio service URL upgraded to HTTPS to avoid mixed-content requests.', {
      requested: rawAudioBase,
      upgraded: normalizedAudioBase,
    });
  } catch (_) {
    // Keep the original value if parsing fails.
  }
}
const AUDIO_BASE_URL = normalizedAudioBase;
// Warn when a request takes longer than this but don't abort
const REQUEST_WARN_MS = 2000;
// Hard timeout for API requests
const REQUEST_TIMEOUT_MS = 15000;
const ESP32_TROUBLESHOOT_URL = 'docs/README.md#troubleshooting-setup-failures';
const COMMAND_RECONCILE_DELAY_MS = 2000;
const LIVE_RENDER_DEBOUNCE_MS = 120;
const DEFAULT_CATEGORY = 'Unused';
const I2C_SCREENS_CATEGORY = 'i2c Screens';
const PROTECTED_CATEGORIES = new Set([DEFAULT_CATEGORY, I2C_SCREENS_CATEGORY]);

// ----------- API Client -----------
class ApiClient {
  constructor(base = '') {
    this.base = base;
    this.endpoints = {
      list: '/config',
      state: '/state',
      toggle: (iface, pin) => `/set/${iface}/${pin}`,
      timer: (iface, pin) => `/timer/${iface}/${pin}`,
      timers: '/timers',
      locks: '/locks',
      lock: (iface, pin) => `/lock/${iface}/${pin}`,
      settings: '/api/settings',
      ipAccess: '/ipaccess',
      timezones: '/timezones',
      device: (iface, pin) => `/device/${iface}/${pin}`,
      addDevice: '/device',
      iface: (name) => `/interface/${name}`,
      categories: '/categories',
      categoryBase: '/category',
      category: (name) => `/category/${encodeURIComponent(name)}`,
      importCfg: '/import',
      exportCfg: '/export',
      resetDB: '/reset-db',
      createDB: '/create-db',
      autoSetup: '/autosetup',
      resetExtenders: '/reset-extenders',
      forcePins: '/force-pins',
      generateSSL: '/generate_ssl_cert',
      backups: '/backups',
      restoreBackup: '/backups/restore',
      sse: '/events',
      snapshot: '/snapshot',
      esp32Flash: '/api/esp32/flash',
      esp32Ports: '/api/esp32/ports',
      esp32Pins: '/api/esp32/pins',
      esp32Register: '/api/esp32/register',
      esp32Schema: '/api/esp32/schema',
      esp32SchemaLibrary: '/api/esp32/schemas',
      esp32SchemaUpload: '/api/esp32/schemas/upload',
      esp32Recover: '/api/esp32/recover',
      esp32FirmwareStatus: '/api/esp32/firmware/status',
      esp32FirmwareUpload: '/api/esp32/firmware/upload',
      gpioPins: '/api/gpio/pins',
      mcpPins: '/api/mcp23017/pins',
      touchOff: '/touch_sensors/off',
      relaysOff: '/relays/off',
      relaysOn: '/relays/on',
      catTouchOff: (name) => `/category/${encodeURIComponent(name)}/touch_off`,
      catTouchOn: (name) => `/category/${encodeURIComponent(name)}/touch_on`,
      catStrobe: (name) => `/category/${encodeURIComponent(name)}/strobe`,
      catStrobeOff: (name) => `/category/${encodeURIComponent(name)}/strobe_off`,
      asr: '/api/asr',
      touchOn: '/touch_sensors/on',
      categoryStats: '/categories/stats',
      audioStatus: `${AUDIO_BASE_URL}/status`,
      audioPlay: `${AUDIO_BASE_URL}/play`,
      audioPause: `${AUDIO_BASE_URL}/pause`,
      audioStop: `${AUDIO_BASE_URL}/stop`,
      audioQueue: `${AUDIO_BASE_URL}/queue`,
      audioSkip: `${AUDIO_BASE_URL}/skip`,
      sequences: '/sequences',
      audioUpload: `${AUDIO_BASE_URL}/upload`,
      audioTracks: `${AUDIO_BASE_URL}/tracks`,
      audioUsbDevices: `${AUDIO_BASE_URL}/usb/devices`,
      audioUsbBrowse: (deviceId, path = '') => {
        const encodedDevice = encodeURIComponent(deviceId || '');
        const encodedPath = path ? `&path=${encodeURIComponent(path)}` : '';
        return `${AUDIO_BASE_URL}/usb/browse?device=${encodedDevice}${encodedPath}`;
      },
      audioUsbPlay: `${AUDIO_BASE_URL}/usb/play`,
      audioUsbQueue: `${AUDIO_BASE_URL}/usb/queue`,
      audioLoop: `${AUDIO_BASE_URL}/loop`,
      oledScreen: '/screen-message',
      i2cScreens: '/i2c-screens',
      i2cScreen: (id) => `/i2c-screens/${encodeURIComponent(id)}`,
    };
  }

  getCsrfToken() {
    const m = document.cookie.match(/csrf_token=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  async request(path, method = 'GET', data = null, timeout = REQUEST_TIMEOUT_MS) {
    const opts = { method, headers: {}, credentials: 'same-origin' };
    if (method === 'GET') {
      // Ensure status/config refreshes never reuse stale browser/proxy cache entries.
      opts.cache = 'no-store';
      opts.headers['Cache-Control'] = 'no-cache';
      opts.headers.Pragma = 'no-cache';
    }
    if (method !== 'GET') opts.keepalive = true;
    const token = this.getCsrfToken();
    if (token) opts.headers['X-CSRFToken'] = token;
    if (data) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(data);
    }
    const controller = new AbortController();
    const timer = timeout ? setTimeout(() => {
      controller.abort();
      console.error('API request timed out', method, path);
    }, timeout) : null;
    opts.signal = controller.signal;
    const start = performance.now();
    console.debug('API request', method, path, data);
    try {
      const res = await fetch(this.base + path, opts);
      const end = performance.now();
      const duration = end - start;
      if (duration > REQUEST_WARN_MS) {
        console.warn(`Slow API request ${method} ${path} took ${Math.round(duration)}ms`);
      }
      console.debug('API response', method, path, res.status);
      if (!res.ok) {
        console.error('API error', method, path, res.status);
        let msg = `${method} ${path} failed (${res.status})`;
        let errData = null;
        try {
          errData = await res.json();
          if (errData) {
            if (errData.message) {
              const step = errData.step ? `[${errData.step}] ` : '';
              msg = `${step}${errData.message}`;
            } else if (errData.details) {
              msg = errData.details;
            } else if (errData.error) {
              msg = errData.error;
            }
          }
        } catch (_) {
          try { msg = await res.text(); } catch (_) {}
        }
        const err = new Error(msg);
        if (errData && typeof errData === 'object') {
          if (errData.hint) err.hint = errData.hint;
          if (!err.hint && errData.suggested_action) err.hint = errData.suggested_action;
          if (errData.details) err.details = errData.details;
          if (errData.step) err.step = errData.step;
        }
        throw err;
      }
      return res.json();
    } catch (err) {
      if (err.name === 'AbortError') {
        throw new Error(`Request to ${path} timed out`);
      }
      if (err && err.name === 'TypeError' && hasLocation && window.location.protocol === 'https:') {
        let endpoint = null;
        try {
          endpoint = new URL(this.base + path, window.location.href);
        } catch (_) {
          endpoint = null;
        }
        if (endpoint && endpoint.protocol === 'https:' && endpoint.port === '5001') {
          const sslError = new Error(
            `Failed to reach audio service at ${endpoint.origin}. ` +
            'This usually means HomeAuto is served via HTTPS but the audio service on port 5001 is still HTTP-only. ' +
            'Enable TLS for the audio service, proxy it through HomeAuto/nginx, or set AUDIO_BASE_URL to a working HTTPS endpoint.'
          );
          sslError.cause = err;
          throw sslError;
        }
      }
      throw err;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  listDevices() { return this.request(this.endpoints.list); }
  getState() { return this.request(this.endpoints.state); }
  setDevice(iface, pin, value) { return this.request(this.endpoints.toggle(iface, pin), 'POST', { value }); }
  listTimers() { return this.request(this.endpoints.timers); }
  createTimer(iface, pin, minutes, state) { return this.request(this.endpoints.timer(iface, pin), 'POST', { minutes, state }); }
  deleteTimer(iface, pin) { return this.request(this.endpoints.timer(iface, pin), 'DELETE'); }
  listLocks() { return this.request(this.endpoints.locks); }
  deleteLock(iface, pin) { return this.request(this.endpoints.lock(iface, pin), 'DELETE'); }
  async saveSettings(settings, ipData) {
    const results = await Promise.allSettled([
      this.request(this.endpoints.settings, 'PUT', settings),
      this.request(this.endpoints.ipAccess, 'PUT', ipData)
    ]);
    const errors = results.filter(r => r.status === 'rejected').map(r => r.reason.message);
    if (errors.length) {
      throw new Error(errors.join('; '));
    }
    return results.map(r => r.value);
  }

  listTimezones() { return this.request(this.endpoints.timezones); }

  addDevice(data) { return this.request(this.endpoints.addDevice, 'POST', data); }
  updateDevice(iface, pin, data) { return this.request(this.endpoints.device(iface, pin), 'PUT', data); }
  deleteDevice(iface, pin) { return this.request(this.endpoints.device(iface, pin), 'DELETE'); }
  addInterface(name, data) { return this.request(this.endpoints.iface(name), 'PUT', data); }
  deleteInterface(name) { return this.request(this.endpoints.iface(name), 'DELETE'); }
  listCategories() { return this.request(this.endpoints.categories); }
  createCategory(name) { return this.request(this.endpoints.categoryBase, 'POST', { name }); }
  renameCategory(oldName, newName) { return this.request(this.endpoints.category(oldName), 'PUT', { name: newName }); }
  deleteCategory(name) { return this.request(this.endpoints.category(name), 'DELETE'); }
  setCategory(name, value, includeSensors = true) {
    return this.request(`${this.endpoints.category(name)}/set`, 'POST', { value, include_sensors: includeSensors });
  }
  setCategoryStrobe(name, rate) {
    return this.request(this.endpoints.catStrobe(name), 'POST', { rate });
  }
  setCategoryStrobeOff(name) {
    return this.request(this.endpoints.catStrobeOff(name), 'POST');
  }
  listSequences() { return this.request(this.endpoints.sequences); }
  importConfig(file) {
    console.debug('Importing config', file);
    const fd = new FormData();
    fd.append('file', file);
    const opts = {
      method: 'POST',
      body: fd,
      headers: { 'X-CSRFToken': this.getCsrfToken() },
      credentials: 'same-origin'
    };
    return fetch(this.base + this.endpoints.importCfg, opts).then(async r => {
      console.debug('Import response status', r.status);
      if (!r.ok) {
        const text = await r.text();
        console.error('Import failed', r.status, text);
        throw new Error('Import failed');
      }
      return r.json();
    });
  }
  exportConfig() {
    const opts = { credentials: 'same-origin' };
    return fetch(this.base + this.endpoints.exportCfg, opts).then(r => {
      if (!r.ok) throw new Error('Export failed');
      return r.blob();
    });
  }
  listBackups() { return this.request(this.endpoints.backups); }
  restoreBackup(name) { return this.request(this.endpoints.restoreBackup, 'POST', { name }); }
  resetDB() { return this.request(this.endpoints.resetDB, 'POST'); }
  createDB() { return this.request(this.endpoints.createDB, 'POST'); }
  autoSetup(password) { return this.request(this.endpoints.autoSetup, 'POST', password ? { password } : {}); }
  resetExtenders() { return this.request(this.endpoints.resetExtenders, 'POST'); }
  forcePins() { return this.request(this.endpoints.forcePins, 'POST'); }
  generateSSL() { return this.request(this.endpoints.generateSSL, 'POST'); }
  saveOledScreen(data) { return this.request(this.endpoints.oledScreen, 'POST', data); }
  listI2cScreens() { return this.request(this.endpoints.i2cScreens); }
  createI2cScreen(data) { return this.request(this.endpoints.i2cScreens, 'POST', data); }
  updateI2cScreen(id, data) { return this.request(this.endpoints.i2cScreen(id), 'PUT', data); }
  deleteI2cScreen(id) { return this.request(this.endpoints.i2cScreen(id), 'DELETE'); }
  flashEsp32(data) {
    return this.request(this.endpoints.esp32Flash, 'POST', data, 120000);
  }
  listEsp32Ports() { return this.request(this.endpoints.esp32Ports); }
  recoverEsp32(data) { return this.request(this.endpoints.esp32Recover, 'POST', data, 180000); }
  getEsp32FirmwareStatus() { return this.request(this.endpoints.esp32FirmwareStatus); }
  esp32Register(data) { return this.request(this.endpoints.esp32Register, 'POST', data); }
  esp32SendSchema(data) { return this.request(this.endpoints.esp32Schema, 'POST', data); }
  listEsp32Schemas() { return this.request(this.endpoints.esp32SchemaLibrary); }
  uploadEsp32Schema(payload) {
    const fd = new FormData();
    fd.append('file', payload.file);
    if (payload.name) fd.append('name', payload.name);
    if (payload.label) fd.append('label', payload.label);
    if (payload.board) fd.append('board', payload.board);
    if (payload.description) fd.append('description', payload.description);
    const opts = {
      method: 'POST',
      body: fd,
      headers: { 'X-CSRFToken': this.getCsrfToken() },
      credentials: 'same-origin',
    };
    return fetch(this.base + this.endpoints.esp32SchemaUpload, opts).then(async res => {
      if (!res.ok) {
        const text = await res.text();
        throw new Error(text || 'Upload failed');
      }
      return res.json();
    });
  }
  uploadEsp32Firmware(slot, file) {
    const fd = new FormData();
    fd.append('slot', slot);
    fd.append('file', file);
    const opts = {
      method: 'POST',
      body: fd,
      headers: { 'X-CSRFToken': this.getCsrfToken() },
      credentials: 'same-origin',
    };
    return fetch(this.base + this.endpoints.esp32FirmwareUpload, opts).then(async res => {
      if (!res.ok) {
        const text = await res.text();
        throw new Error(text || 'Firmware upload failed');
      }
      return res.json();
    });
  }
  listPins(type) {
    const key = typeof type === 'string' ? type.toUpperCase() : type;
    const map = {
      ESP32: this.endpoints.esp32Pins,
      GPIO: this.endpoints.gpioPins,
      MCP23017: this.endpoints.mcpPins,
    };
    const ep = map[key];
    return ep ? this.request(ep) : {};
  }
  disableTouchSensors() { return this.request(this.endpoints.touchOff, 'POST'); }
  enableTouchSensors() { return this.request(this.endpoints.touchOn, 'POST'); }
  turnOffRelays() { return this.request(this.endpoints.relaysOff, 'POST'); }
  turnOnRelays() { return this.request(this.endpoints.relaysOn, 'POST'); }
  disableTouchCategory(name) { return this.request(this.endpoints.catTouchOff(name), 'POST'); }
  enableTouchCategory(name) { return this.request(this.endpoints.catTouchOn(name), 'POST'); }
  categoryStats() { return this.request(this.endpoints.categoryStats); }
  transcribeAudio(blob) {
    const fd = new FormData();
    fd.append('file', blob, 'audio.webm');
    const opts = {
      method: 'POST',
      body: fd,
      headers: { 'X-CSRFToken': this.getCsrfToken() },
      credentials: 'same-origin'
    };
    return fetch(this.base + this.endpoints.asr, opts).then(r => r.json());
  }

  audioStatus() { return this.request(this.endpoints.audioStatus); }
  audioTracks() { return this.request(this.endpoints.audioTracks); }
  audioPlay(path) { return this.request(this.endpoints.audioPlay, 'POST', { path }); }
  audioPause() { return this.request(this.endpoints.audioPause, 'POST'); }
  audioStop() { return this.request(this.endpoints.audioStop, 'POST'); }
  audioQueue(path) { return this.request(this.endpoints.audioQueue, 'POST', { path }); }
  audioQueueState() { return this.request(this.endpoints.audioQueue); }
  audioQueueClear() { return this.request(this.endpoints.audioQueue, 'DELETE'); }
  audioSkip() { return this.request(this.endpoints.audioSkip, 'POST'); }
  audioLoop(loop) { return this.request(this.endpoints.audioLoop, 'POST', { loop }); }
  audioUsbDevices() { return this.request(this.endpoints.audioUsbDevices); }
  audioUsbBrowse(deviceId, path = '') { return this.request(this.endpoints.audioUsbBrowse(deviceId, path)); }
  audioUsbPlay(device, path) { return this.request(this.endpoints.audioUsbPlay, 'POST', { device, path }); }
  audioUsbQueue(device, path) { return this.request(this.endpoints.audioUsbQueue, 'POST', { device, path }); }
  audioUpload(file) {
    const fd = new FormData();
    fd.append('file', file);
    const opts = {
      method: 'POST',
      body: fd,
      headers: { 'X-CSRFToken': this.getCsrfToken() },
      credentials: 'same-origin'
    };
    return fetch(this.base + this.endpoints.audioUpload, opts).then(r => {
      if (!r.ok) throw new Error('Upload failed');
      return r.json();
    });
  }
}

// ----------- UI Controller -----------
class UiController {
  constructor(api) {
    this.api = api;
    this.devices = [];
    this.interfaces = {};
    this.timers = {};
    this.locks = {};
    this.cache = {};
    this.pendingDeviceCommands = new Map();
    this.latestEventMetaByKey = new Map();
    this.pendingToggleRequests = new Set();
    this.savingSettings = false;
    this.deviceSaveInFlight = false;
    this.pendingRegistrationWarned = new Set();
    this.sse = null;
    this.scheduleRules = [];
    this.sseReloadTimer = null;

    // Elements
    this.gridEl = document.getElementById('deviceGrid');
    this.searchInput = document.getElementById('search');
    this.categorySelect = document.getElementById('categoryFilter');
    this.sortSelect = document.getElementById('sortSelect');
    this.sidebarList = document.getElementById('sidebarTimerList');
    this.sidebarLockList = document.getElementById('sidebarLockList');
    this.timerForm = document.getElementById('sidebarTimerForm');
    this.timerDevice = document.getElementById('sidebarDevice');
    this.timerMinutes = document.getElementById('sidebarMinutes');
    this.timerState = document.getElementById('sidebarState');
    this.timerToggle = document.getElementById('timerToggle');
    this.settingsToggle = document.getElementById('settingsToggle');
    this.navbarCollapseEl = document.getElementById('navbarControls');
    this.darkToggle = document.getElementById('darkToggle');
    this.saveSettingsBtns = document.querySelectorAll('.btn-save-settings');
    this.settingsForm = document.getElementById('settingsForm');
    this.allowIpsInput = document.getElementById('ipAllow');
    this.blockIpsInput = document.getElementById('ipBlock');
    this.settingInputs = {};
    this.setupSettingInputs();
    this.tzInput = this.settingInputs['timezone'];
    this.introOverlay = document.getElementById('introOverlay');
    this.newDeviceItem = document.getElementById('menu-add-device');
    this.newOledItem = document.getElementById('menu-add-oled');
    this.ifaceList = document.getElementById('ifaceList');
    this.ifaceForm = document.getElementById('ifaceForm');
    this.ifaceSubmitBtn = this.ifaceForm ? this.ifaceForm.querySelector('button[type="submit"]') : null;
    this.ifaceSubmitDefaultText = this.ifaceSubmitBtn ? this.ifaceSubmitBtn.textContent : '';
    this.ifaceCancelBtn = document.getElementById('ifaceCancelEdit');
    this.deviceModalEl = document.getElementById('deviceModal');
    this.deviceForm = document.getElementById('deviceForm');
    this.deviceSubmitBtn = this.deviceForm ? this.deviceForm.querySelector('button[type="submit"]') : null;
    this.pinList = document.getElementById('pinList');
    this.pinWarn = document.getElementById('pinWarn');
    this.typeInfo = document.getElementById('typeInfo');
    this.pinMaps = {};
    this.currentPinMap = null;
    this.currentPinMapIface = '';
    this.deviceDeleteBtn = document.getElementById('deviceDelete');
    this.categoryOptions = document.getElementById('categoryOptions');
    this.schList = document.getElementById('schList');
    this.schedMode = document.getElementById('schedMode');
    this.schedTime = document.getElementById('schedTime');
    this.schedDate = document.getElementById('schedDate');
    this.schedDateWrap = document.getElementById('schedDateWrap');
    this.dayChecks = document.getElementById('dayChecks');
    this.schedDaysWrap = document.getElementById('schedDaysWrap');
    this.schedAction = document.getElementById('schedAction');
    this.schedPersist = document.getElementById('schedPersist');
    this.schedEnd = document.getElementById('schedEnd');
    this.schedAdd = document.getElementById('schedAdd');
    this.shortSel = document.getElementById('shortSel');
    this.sensorTriggerTabs = document.getElementById('sensorTriggerTabs');
    this.sensorTriggerTabContent = document.getElementById('sensorTriggerTabContent');
    this.sensorTriggerActivePane = document.getElementById('sensor-trigger-active-pane');
    this.sensorTriggerInactivePane = document.getElementById('sensor-trigger-inactive-pane');
    this.pullWrap = document.getElementById('pullWrap');
    this.cooldownGroupWrap = document.getElementById('cooldownGroupWrap');
    this.cooldownGroupAddBtn = document.getElementById('cooldownGroupAddBtn');
    this.cooldownGroupCreateWrap = document.getElementById('cooldownGroupCreateWrap');
    this.cooldownGroupCreateInput = document.getElementById('cooldownGroupCreateInput');
    this.cooldownGroupCreateConfirm = document.getElementById('cooldownGroupCreateConfirm');
    this.cooldownGroupCreateCancel = document.getElementById('cooldownGroupCreateCancel');
    this.forceRearmWrap = document.getElementById('forceRearmWrap');
    this.forceRearmToggle = document.getElementById('forceRearmToggle');
    this.strobeToggleWrap = document.getElementById('strobeToggleWrap');
    this.strobeRateWrap = document.getElementById('strobeRateWrap');
    this.strobeToggle = document.getElementById('strobeEnabled');
    this.strobeRateInput = document.getElementById('strobeRate');
    this.autoOffWrap = document.getElementById('autoOffWrap');
    this.autoOffToggle = document.getElementById('autoOffEnabled');
    this.autoOffMsWrap = document.getElementById('autoOffMsWrap');
    this.autoOffMsInput = document.getElementById('autoOffMs');
    this.cooldownGroupInput = document.getElementById('cooldownGroupInput');
    this.cache.cooldownGroups = [];
    this.cooldownGroupCreatedThisEdit = null;
    this.touchWrap = document.getElementById('touchSensWrap');
    this.sensorFieldGroups = this.deviceForm
      ? Array.from(this.deviceForm.querySelectorAll('[data-sensor-types]'))
      : [];
    this.multiPinsWrap = document.getElementById('multiPinsWrap');
    this.multiPinsWarn = document.getElementById('multiPinsWarn');
    this.analogWrap = document.getElementById('analogWrap');
    this.i2cWrap = document.getElementById('i2cWrap');
    this.i2cOptionsWrap = document.getElementById('i2cOptionsWrap');
    this.i2cSummary = document.getElementById('i2cSelectionSummary');
    this.spiWrap = document.getElementById('spiWrap');
    this.servoWrap = document.getElementById('servoWrap');
    this.trigWrap = document.getElementById('trigWrap');
    this.i2cSdaSelect = document.getElementById('sdaSelect');
    this.i2cSclSelect = document.getElementById('sclSelect');
    this.oledModalEl = document.getElementById('oledScreenModal');
    this.oledModal = this.oledModalEl ? new bootstrap.Modal(this.oledModalEl) : null;
    this.oledForm = document.getElementById('oledScreenForm');
    this.oledProfile = document.getElementById('oledScreenProfile');
    this.oledProfileName = document.getElementById('oledScreenName');
    this.oledInterface = document.getElementById('oledScreenInterface');
    this.oledInterfaceDetails = document.getElementById('oledScreenInterfaceDetails');
    this.oledBus = document.getElementById('oledScreenBus');
    this.oledAddress = document.getElementById('oledScreenAddress');
    this.oledPinRow = document.getElementById('oledScreenPinRow');
    this.oledPinNote = document.getElementById('oledScreenPinsAutoNote');
    this.oledSda = document.getElementById('oledScreenSda');
    this.oledScl = document.getElementById('oledScreenScl');
    this.oledSlug = document.getElementById('oledScreenSlug');
    this.oledMessage = document.getElementById('oledScreenMessage');
    this.spiMosiSelect = document.getElementById('mosiSelect');
    this.spiMisoSelect = document.getElementById('misoSelect');
    this.spiSckSelect = document.getElementById('sckSelect');
    this.importFile = document.getElementById('importFile');
    this.importBtn = document.getElementById('btnImport');
    this.exportBtn = document.getElementById('btnExport');
    this.backupSelect = document.getElementById('backupSelect');
    this.restoreBackupBtn = document.getElementById('btnRestoreBackup');
    this.autoSetupBtn = document.getElementById('btnAutoSetup');
    this.resetDbBtn = document.getElementById('btnResetDB');
    this.createDbBtn = document.getElementById('btnCreateDB');
    this.resetExtBtn = document.getElementById('btnResetExtenders');
    this.forcePinsBtn = document.getElementById('btnForcePins');
    this.regenCertBtn = document.getElementById('regenCertBtn');
    this.micBtn = document.getElementById('btn-mic');
    this.statusSidebar = document.getElementById('statusSidebar');
    this.liveRelays = document.getElementById('liveRelays');
    this.liveSensors = document.getElementById('liveSensors');
    this.liveTouch = document.getElementById('liveTouch');
    this.liveRFID = document.getElementById('liveRFID');
    this.liveTimer = null;
    this.toastContainer = document.querySelector('.toast-container');
    this.msgModalEl = document.getElementById('messageModal');
    this.msgModalBody = this.msgModalEl ? this.msgModalEl.querySelector('.modal-body') : null;
    this.msgModal = this.msgModalEl ? new bootstrap.Modal(this.msgModalEl) : null;
    this.modal = this.deviceModalEl ? new bootstrap.Modal(this.deviceModalEl) : null;
    this.catBtn = document.getElementById('btn-manage-categories');
    this.catModalEl = document.getElementById('categoryModal');
    this.catModal = this.catModalEl ? new bootstrap.Modal(this.catModalEl) : null;
    this.catList = document.getElementById('categoryList');
    this.catName = document.getElementById('categoryName');
    this.catCreate = document.getElementById('catCreate');
    this.catRename = document.getElementById('catRename');
    this.catDelete = document.getElementById('catDelete');
    this.catOff = document.getElementById('catOff');
    this.catTouchOff = document.getElementById('catTouchOff');
    this.catTouchOn = document.getElementById('catTouchOn');
    this.catStrobeOn = document.getElementById('catStrobeOn');
    this.catStrobeOff = document.getElementById('catStrobeOff');
    this.catStrobeRate = document.getElementById('catStrobeRate');
    this.catStrobeRateValue = document.getElementById('catStrobeRateValue');
    this.disableTouchBtn = document.getElementById('btnDisableTouch');
    this.enableTouchBtn = document.getElementById('btnEnableTouch');
    this.relaysOnBtn = document.getElementById('btnRelaysOnAll');
    this.relaysOffBtn = document.getElementById('btnRelaysOffAll');
    this.touchOffGlobalBtn = document.getElementById('btnTouchOffAll');
    this.touchOnGlobalBtn = document.getElementById('btnTouchOnAll');
    this.onRelaysBtnSettings = document.getElementById('btnOnRelays');
    this.offRelaysBtnSettings = document.getElementById('btnOffRelays');
    this.scheduleBlocks = document.getElementById('scheduleBlocks');
    this.audioUploadForm = document.getElementById('audioUploadForm');
    this.audioFileInput = document.getElementById('audioFile');
    this.audioLibrary = document.getElementById('audioLibrary');
    this.audioLibrarySearch = document.getElementById('audioLibrarySearch');
    this.audioPlaylist = document.getElementById('audioPlaylist');
    this.audioPlayBtn = document.getElementById('audioPlay');
    this.audioPauseBtn = document.getElementById('audioPause');
    this.audioStopBtn = document.getElementById('audioStop');
    this.audioLoopToggle = document.getElementById('audioLoop');
    this.audioStatus = document.getElementById('audioStatus');
    this.audioCurrent = document.getElementById('audioCurrent');
    this.audioQueueStateList = document.getElementById('audioQueueState');
    this.audioPriorityQueue = document.getElementById('audioPriorityQueue');
    this.audioClipQueue = document.getElementById('audioClipQueue');
    this.audioSkipBtn = document.getElementById('audioSkip');
    this.audioClearBtn = document.getElementById('audioClear');
    this.audioSidebar = document.getElementById('audioSidebar');
    this.audioUsbSection = document.getElementById('audioUsbSection');
    this.audioUsbSelect = document.getElementById('audioUsbSelect');
    this.audioUsbBrowser = document.getElementById('audioUsbBrowser');
    this.audioUsbEmpty = document.getElementById('audioUsbEmpty');
    this.audioUsbList = document.getElementById('audioUsbList');
    this.audioUsbBreadcrumb = document.getElementById('audioUsbBreadcrumb');
    this.audioUsbLoading = document.getElementById('audioUsbLoading');
    this.audioUsbMeta = document.getElementById('audioUsbMeta');
    this.esp32RegisterForm = document.getElementById('esp32RegisterForm');
    this.esp32RegisterSelect = document.getElementById('esp32RegisterSelect');
    this.esp32RegisterIp = document.getElementById('esp32RegisterIp');
    this.esp32RegisterMacInput = document.getElementById('esp32RegisterMac');
    this.esp32RegisterTokenInput = document.getElementById('esp32RegisterToken');
    this.esp32RegisterStatusBadge = document.getElementById('esp32RegisterStatus');
    this.esp32RegisterFeedback = document.getElementById('esp32RegisterFeedback');
    this.esp32RecoverBtn = document.getElementById('esp32RecoverBtn');
    this.esp32FirmwareUploadForm = document.getElementById('esp32FirmwareUploadForm');
    this.esp32FirmwareSlot = document.getElementById('esp32FirmwareSlot');
    this.esp32FirmwareFile = document.getElementById('esp32FirmwareFile');
    this.esp32RecoverExpectedBinaries = document.getElementById('esp32RecoverExpectedBinaries');
    this.esp32SchemaSection = document.getElementById('esp32SchemaSection');
    this.esp32SchemaForm = document.getElementById('esp32SchemaForm');
    this.esp32SchemaSelect = document.getElementById('esp32SchemaSelect');
    this.esp32SchemaInput = document.getElementById('esp32SchemaInput');
    this.esp32SchemaFileInput = document.getElementById('esp32SchemaFile');
    this.esp32SchemaFeedback = document.getElementById('esp32SchemaFeedback');
    this.esp32SchemaLibrarySelect = document.getElementById('esp32SchemaLibrary');
    this.esp32SchemaLibraryMeta = document.getElementById('esp32SchemaLibraryMeta');
    this.esp32SchemaLoadBtn = document.getElementById('esp32SchemaLoad');
    this.esp32ConfirmBoardBtn = document.getElementById('esp32ConfirmBoard');
    this.esp32SchemaUploadForm = document.getElementById('esp32SchemaUploadForm');
    this.esp32SchemaUploadFileInput = document.getElementById('esp32SchemaUploadFile');
    this.esp32SchemaUploadNameInput = document.getElementById('esp32SchemaUploadName');
    this.esp32SchemaUploadLabelInput = document.getElementById('esp32SchemaUploadLabel');
    this.esp32SchemaUploadBoardInput = document.getElementById('esp32SchemaUploadBoard');
    this.esp32SchemaUploadDescription = document.getElementById('esp32SchemaUploadDescription');
    this.esp32SchemaUploadFeedback = document.getElementById('esp32SchemaUploadFeedback');
    this.esp32SchemaSource = null;

    this.formatMacInput(this.esp32RegisterMacInput);

    this.schemaLibrary = [];
    this.schemaAssignments = {};
    this.timerPollIntervalId = null;
    this.timerRenderIntervalId = null;
    this.loadAllRequestId = 0;
    this.loadTimersRequestId = 0;
    this.loadLocksRequestId = 0;

    this.init();
  }

  exists(el) { return el !== null && el !== undefined; }

  init() {
    this.loadAll();
    this.loadBackups();
    this.bindGlobalEvents();
    this.connectSSE();
    this.refreshEsp32FirmwareStatus();
    if (this.timerPollIntervalId) clearInterval(this.timerPollIntervalId);
    if (this.timerRenderIntervalId) clearInterval(this.timerRenderIntervalId);
    this.timerPollIntervalId = setInterval(() => {
      this.loadTimers();
      this.loadLocks();
    }, 15000);
    this.timerRenderIntervalId = setInterval(() => {
      if (Object.keys(this.timers || {}).length) this.renderTimers();
      if (Object.keys(this.locks || {}).length) this.renderLocks();
    }, 1000);
  }


  refreshEsp32FirmwareStatus() {
    this.api.getEsp32FirmwareStatus()
      .then((status) => {
        const recover = status?.recover;
        if (!recover || !this.esp32RecoverExpectedBinaries) return;
        const required = (recover.images || []).filter((i) => i.required);
        const summary = required.map((i) => `${i.filename} @ ${i.offset} (${i.exists ? 'present' : 'missing'})`).join(' • ');
        this.esp32RecoverExpectedBinaries.textContent = `Expected recover binaries: ${summary}`;
      })
      .catch(() => {});
  }

  normalizeValue(value) {
    if (value === true) return 1;
    if (value === false) return 0;
    if (value === null || value === undefined) return value;
    const num = Number(value);
    return Number.isNaN(num) ? value : num;
  }

  coerceBoolean(value, fallback = false) {
    if (value === true || value === false) return value;
    if (value === null || value === undefined) return fallback;
    if (typeof value === 'number') return value !== 0;
    if (typeof value === 'string') {
      const token = value.trim().toLowerCase();
      if (['1', 'true', 'yes', 'on', 'enabled'].includes(token)) return true;
      if (['0', 'false', 'no', 'off', 'disabled'].includes(token)) return false;
    }
    return Boolean(value);
  }

  parseBinaryState(value) {
    const normalized = this.normalizeValue(value);
    if (normalized === null || normalized === undefined) return null;
    if (typeof normalized === 'number') return normalized > 0;
    if (typeof normalized === 'string') {
      const token = normalized.trim().toLowerCase();
      if (['1', 'on', 'true', 'active', 'pressed', 'high'].includes(token)) return true;
      if (['0', 'off', 'false', 'inactive', 'released', 'low'].includes(token)) return false;
    }
    return Boolean(normalized);
  }

  getDeviceDisplayState(dev, valueOverride = undefined) {
    if (!dev) return false;
    const rawValue = valueOverride === undefined ? dev.value : valueOverride;
    if (dev.type === 'relay') return this.normalizeValue(rawValue) === 1;
    if ((dev.type === 'sensor' || dev.type === 'touch') && dev.enabled === false) return false;
    return this.parseBinaryState(rawValue);
  }

  normalizeInterfaceType(type) {
    return typeof type === 'string' ? type.toUpperCase() : '';
  }

  getInterfaceType(name) {
    if (!name) return '';
    const cfg = this.interfaces?.[name];
    return this.normalizeInterfaceType(cfg?.type);
  }

  coercePinForApi(pin) {
    const num = Number(pin);
    return Number.isNaN(num) ? pin : num;
  }

  escapeAttr(value) {
    const str = String(value);
    if (window.CSS && typeof window.CSS.escape === 'function') {
      return window.CSS.escape(str);
    }
    return str.replace(/([\\'"\[\]])/g, '\\$1');
  }

  escapeHtml(value) {
    return String(value).replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  normalizeCooldownGroupLabel(value) {
    if (typeof value !== 'string') return '';
    const trimmed = value.trim().replace(/\s+/g, ' ');
    if (!trimmed) return '';
    return trimmed
      .split(' ')
      .map(part => (part ? `${part.charAt(0).toUpperCase()}${part.slice(1).toLowerCase()}` : part))
      .join(' ');
  }

  getCooldownGroupKey(value) {
    return this.normalizeCooldownGroupLabel(value).toLocaleLowerCase();
  }

  refreshCooldownGroupCache(preferred = []) {
    const merged = [];
    const pushGroup = (name) => {
      const normalized = this.normalizeCooldownGroupLabel(name);
      if (!normalized) return;
      const key = normalized.toLocaleLowerCase();
      if (!merged.some(existing => existing.key === key)) {
        merged.push({ key, label: normalized });
      }
    };
    preferred.forEach(pushGroup);
    this.devices.forEach((dev) => {
      if (dev?.cooldown_group) pushGroup(dev.cooldown_group);
    });
    merged.sort((a, b) => a.label.localeCompare(b.label, undefined, { sensitivity: 'base' }));
    this.cache.cooldownGroups = merged.map(item => item.label);
  }

  populateCooldownGroupSelect(selectedValue = '') {
    if (!this.cooldownGroupInput) return;
    const selectedNormalized = this.normalizeCooldownGroupLabel(selectedValue);
    const options = ['<option value="">Select cooldown group</option>'];
    this.cache.cooldownGroups.forEach((name) => {
      options.push(`<option value="${this.escapeHtml(name)}">${this.escapeHtml(name)}</option>`);
    });
    this.cooldownGroupInput.innerHTML = options.join('');
    this.cooldownGroupInput.value = selectedNormalized || '';
  }

  showCooldownGroupCreate(show) {
    if (!this.cooldownGroupCreateWrap) return;
    this.cooldownGroupCreateWrap.classList.toggle('d-none', !show);
    if (!show) {
      if (this.cooldownGroupCreateInput) this.cooldownGroupCreateInput.value = '';
      return;
    }
    this.cooldownGroupCreateInput?.focus();
  }

  createCooldownGroupFromInput() {
    const raw = this.cooldownGroupCreateInput?.value || '';
    const normalized = this.normalizeCooldownGroupLabel(raw);
    if (!normalized) {
      this.showToast('Enter a cooldown group name');
      return;
    }
    const key = this.getCooldownGroupKey(normalized);
    const known = new Set((this.cache.cooldownGroups || []).map(name => this.getCooldownGroupKey(name)));
    if (!known.has(key)) {
      this.cache.cooldownGroups.push(normalized);
      this.cache.cooldownGroups.sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
    }
    this.cooldownGroupCreatedThisEdit = normalized;
    this.populateCooldownGroupSelect(normalized);
    this.showCooldownGroupCreate(false);
  }

  deviceSelector(iface, pin) {
    return `[data-iface='${this.escapeAttr(iface)}'][data-pin='${this.escapeAttr(pin)}']`;
  }

  findDevice(iface, pin) {
    const pinStr = String(pin);
    return this.devices.find(d => d.interface == iface && String(d.pin) === pinStr);
  }

  getDeviceStateKey(iface, pin) {
    return `${iface}:${String(pin)}`;
  }

  markPendingDeviceCommand(iface, pin, value, enabled) {
    const key = this.getDeviceStateKey(iface, pin);
    this.pendingDeviceCommands.set(key, {
      value: this.normalizeValue(value),
      enabled: enabled === undefined ? undefined : this.coerceBoolean(enabled),
      until: Date.now() + COMMAND_RECONCILE_DELAY_MS,
    });
  }

  getPendingDeviceCommand(iface, pin) {
    const key = this.getDeviceStateKey(iface, pin);
    const pending = this.pendingDeviceCommands.get(key);
    if (!pending) return null;
    if (Date.now() > pending.until) {
      this.pendingDeviceCommands.delete(key);
      return null;
    }
    return pending;
  }

  clearPendingDeviceCommand(iface, pin) {
    const key = this.getDeviceStateKey(iface, pin);
    this.pendingDeviceCommands.delete(key);
  }

  parseEventFreshness(payload = {}) {
    const hasSeq = payload && Object.prototype.hasOwnProperty.call(payload, 'seq');
    const seqRaw = hasSeq ? Number(payload.seq) : NaN;
    const seq = Number.isFinite(seqRaw) ? seqRaw : undefined;

    const hasServerTs = payload && Object.prototype.hasOwnProperty.call(payload, 'server_ts');
    const serverTsRaw = hasServerTs ? Date.parse(payload.server_ts) : NaN;
    const serverTs = Number.isFinite(serverTsRaw) ? serverTsRaw : undefined;

    return {
      seq,
      serverTs,
      hasMetadata: seq !== undefined || serverTs !== undefined,
    };
  }

  shouldAcceptIncomingDeviceEvent(iface, pin, payload = {}, opts = {}) {
    const authoritative = opts && opts.authoritative === true;
    const key = this.getDeviceStateKey(iface, pin);
    const incoming = this.parseEventFreshness(payload);
    if (!incoming.hasMetadata) return true;

    const latest = this.latestEventMetaByKey.get(key);
    if (!latest) {
      this.latestEventMetaByKey.set(key, incoming);
      return true;
    }

    if (authoritative) {
      this.latestEventMetaByKey.set(key, incoming);
      return true;
    }

    if (incoming.seq !== undefined && latest.seq !== undefined) {
      if (incoming.seq < latest.seq) return false;
      if (incoming.seq > latest.seq) {
        this.latestEventMetaByKey.set(key, incoming);
        return true;
      }
    }

    if (incoming.serverTs !== undefined && latest.serverTs !== undefined) {
      if (incoming.serverTs < latest.serverTs) return false;
      if (incoming.serverTs > latest.serverTs) {
        this.latestEventMetaByKey.set(key, incoming);
        return true;
      }
    }

    if (incoming.seq === undefined && latest.seq !== undefined) return true;
    if (incoming.serverTs === undefined && latest.serverTs !== undefined) return true;

    if (
      incoming.seq !== latest.seq
      || incoming.serverTs !== latest.serverTs
    ) {
      this.latestEventMetaByKey.set(key, {
        seq: incoming.seq !== undefined ? incoming.seq : latest.seq,
        serverTs: incoming.serverTs !== undefined ? incoming.serverTs : latest.serverTs,
        hasMetadata: true,
      });
    }

    return false;
  }

  shouldDeferRemoteState(iface, pin, value, enabled) {
    const key = this.getDeviceStateKey(iface, pin);
    const pending = this.getPendingDeviceCommand(iface, pin);
    if (!pending) return false;
    const dev = this.findDevice(iface, pin);
    const incomingValue = value === undefined ? undefined : this.normalizeValue(value);
    const incomingEnabled = enabled === undefined ? undefined : this.coerceBoolean(enabled);

    // Relay commands reconcile on value. Sensor/touch commands reconcile on enabled
    // so live trigger values still stream in immediately.
    const valueRelevant = dev?.type === 'relay';
    const enabledRelevant = dev?.type !== 'relay';

    const valueMatches = !valueRelevant
      || incomingValue === undefined
      || incomingValue === pending.value;
    const enabledMatches = !enabledRelevant
      || pending.enabled === undefined
      || incomingEnabled === undefined
      || incomingEnabled === pending.enabled;

    if (valueMatches && enabledMatches) {
      this.pendingDeviceCommands.delete(key);
      return false;
    }

    // If the relevant field(s) conflict with a very recent local command, defer briefly.
    if ((valueRelevant && !valueMatches) || (enabledRelevant && !enabledMatches)) {
      return true;
    }

    return false;
  }

  syncDeviceState(iface, pin, value, opts = {}) {
    const { schedule = true, enabled, remote = false } = opts;
    if (remote && this.shouldDeferRemoteState(iface, pin, value, enabled)) {
      return this.findDevice(iface, pin);
    }
    const hasValue = value !== undefined;
    const normalized = hasValue ? this.normalizeValue(value) : undefined;
    const dev = this.findDevice(iface, pin);
    if (dev) {
      if (hasValue) {
        dev.value = normalized;
      }
      if (enabled !== undefined && dev.type !== 'relay') {
        dev.enabled = this.coerceBoolean(enabled);
      }
      this.updateCatStatsForDevice(dev);
    }
    if (schedule) this.scheduleLiveRender();
    return dev;
  }

  async loadAll() {
    const requestId = ++this.loadAllRequestId;
    const reqs = {
      config: this.api.listDevices(),
      state: this.api.getState(),
      timers: this.api.listTimers(),
      locks: this.api.listLocks(),
      catStats: this.api.categoryStats(),
      audio: this.api.audioTracks(),
      schemas: this.api.listEsp32Schemas(),
    };
    try {
      const names = Object.keys(reqs);
      const results = await Promise.allSettled(Object.values(reqs));
      const data = {};
      results.forEach((res, i) => {
        const name = names[i];
        if (res.status === 'fulfilled') {
          data[name] = res.value;
        } else {
          console.error(`Failed to load ${name}:`, res.reason);
        }
      });
      // Ignore stale responses that completed after a newer refresh already ran.
      if (requestId !== this.loadAllRequestId) return;
      const config = data.config || {};
      const state = data.state || {};
      const timers = data.timers || [];
      const locks = data.locks || {};
      const catStats = data.catStats || {};
      const audio = data.audio || { tracks: [] };
      const schemaBundle = data.schemas || {};
      this.interfaces = config.interfaces || {};
      this.devices = (config.devices || []).map((d) => {
        const device = {
          ...d,
          value: state[`${d.interface}:${d.pin}`] ?? d.value,
          active_low: this.coerceBoolean(d.active_low),
          enabled: this.coerceBoolean(d.enabled, true),
          use_ema: this.coerceBoolean(d.use_ema),
          force_rearm: this.coerceBoolean(d.force_rearm),
          strobe_enabled: this.coerceBoolean(d.strobe_enabled),
          auto_off_enabled: this.coerceBoolean(d.auto_off_enabled),
        };

        const pending = this.getPendingDeviceCommand(device.interface, device.pin);
        if (!pending) return device;

        // Manual refreshes can race with in-flight toggle requests.
        // Preserve the user's latest local intent briefly so the UI doesn't
        // appear to "revert" while the command is still reconciling.
        if (device.type === 'relay' && pending.value !== undefined) {
          device.value = this.normalizeValue(pending.value);
        } else if (device.type !== 'relay' && pending.enabled !== undefined) {
          device.enabled = this.coerceBoolean(pending.enabled, true);
        }
        return device;
      });
      this.refreshCooldownGroupCache(config.cooldown_groups || []);
      this.populateCooldownGroupSelect();
      this.timers = timers;
      this.locks = locks;
      this.cache.settings = config.settings || {};
      this.cache.ipAccess = config.ip_access || { allow: [], block: [] };
      this.schemaLibrary = Array.isArray(schemaBundle.schemas) ? schemaBundle.schemas : [];
      this.schemaAssignments = schemaBundle.assignments || {};
      this.cache.catStats = catStats;
      const sequences = Array.isArray(config.sequences) ? [...config.sequences] : [];
      sequences.sort((a, b) => (a?.name || '').localeCompare(b?.name || '', undefined, { sensitivity: 'base' }));
      this.cache.sequences = sequences;
      const audioTracks = Array.isArray(audio.tracks) ? [...audio.tracks] : [];
      audioTracks.sort((a, b) => (a || '').localeCompare(b || '', undefined, { sensitivity: 'base' }));
      this.cache.audioTracks = audioTracks;
      this.renderAudioLibrary();
      this.applySettings();
      this.loadTimezones();
      this.handleIntroOverlay();
      this.renderControls(config.categories || []);
      this.renderGrid();
      this.populateTimerDevices();
      await this.populateShortSel([], { refresh: false });
      this.renderInterfaces();
      this.renderEsp32Tools();
      this.renderTimers();
      this.renderLocks();
      this.renderScheduleBlocks();
      this.renderLiveLists();
      this.warnUnregisteredEsp32();
    } catch (err) {
      console.error('Error loading data:', err);
    }
  }

  async refreshSequences() {
    try {
      const grouped = await this.api.listSequences();
      if (!grouped || typeof grouped !== 'object') return;
      const seqs = [];
      Object.entries(grouped).forEach(([key, value]) => {
        if (key === 'groups') return;
        if (Array.isArray(value)) seqs.push(...value);
      });
      seqs.sort((a, b) => (a?.name || '').localeCompare(b?.name || '', undefined, { sensitivity: 'base' }));
      this.cache.sequences = seqs;
    } catch (err) {
      console.error('Failed to refresh sequences', err);
    }
  }

  async loadBackups() {
    if (!this.backupSelect) return;
    try {
      const files = await this.api.listBackups();
      this.backupSelect.innerHTML = '';
      files.forEach(f => {
        const opt = document.createElement('option');
        opt.value = f;
        opt.textContent = f;
        this.backupSelect.appendChild(opt);
      });
    } catch (err) {
      console.error('Failed to load backups', err);
    }
  }

  bindGlobalEvents() {
    if (this.exists(this.gridEl)) {
      this.gridEl.addEventListener('click', (e) => {
        const toggleBtn = e.target.closest('.device-toggle');
        if (toggleBtn) {
          const card = toggleBtn.closest('.device-card');
          if (card.dataset.writable === 'true') {
            this.onToggle(toggleBtn);
          }
          return;
        }
        const card = e.target.closest('.device-card');
        if (card && !e.target.closest('.btn-edit')) {
          const btn = card.querySelector('.device-toggle');
          if (btn && card.dataset.writable === 'true') this.onToggle(btn);
        }
      });
    }

    this.searchInput?.addEventListener('input', () => this.renderGrid());
    this.categorySelect?.addEventListener('change', () => this.renderGrid());
    this.sortSelect?.addEventListener('change', () => this.renderGrid());
    ['input', 'keyup'].forEach(evt => {
      this.audioLibrarySearch?.addEventListener(evt, () => this.renderAudioLibrary());
    });

    if (this.sidebarList) {
      this.sidebarList.addEventListener('click', (e) => {
        const cancelBtn = e.target.closest('.timer-cancel');
        if (!cancelBtn) return;
        const li = cancelBtn.closest('li');
        const [iface, pin] = li.dataset.key.split(':');
        cancelBtn.disabled = true;
        this.api.deleteTimer(iface, pin)
          .then(() => {
            delete this.timers[`${iface}:${pin}`];
            this.renderTimers();
          })
          .catch(err => {
            console.error('Timer cancel failed:', err);
            this.showToast('Timer cancel failed: ' + (err?.message || 'request error'));
          })
          .finally(() => {
            this.loadTimers();
            cancelBtn.disabled = false;
          });
      });
    }

    if (this.sidebarLockList) {
      this.sidebarLockList.addEventListener('click', (e) => {
        const cancelBtn = e.target.closest('.lock-cancel');
        if (!cancelBtn) return;
        const li = cancelBtn.closest('li');
        const [iface, pin] = li.dataset.key.split(':');
        cancelBtn.disabled = true;
        this.api.deleteLock(iface, pin)
          .then(() => {
            delete this.locks[`${iface}:${pin}`];
            this.renderLocks();
          })
          .catch(err => {
            console.error('Lock cancel failed:', err);
            this.showToast('Lock cancel failed: ' + (err?.message || 'request error'));
          })
          .finally(() => {
            this.loadLocks();
            cancelBtn.disabled = false;
          });
      });
    }

    if (IS_ADMIN && this.exists(this.gridEl)) {
      this.gridEl.addEventListener('click', (e) => {
        const editButton = e.target.closest('.btn-edit');
        if (editButton) {
          e.preventDefault();
          e.stopPropagation();
          const card = editButton.closest('.device-card');
          if (!card) {
            console.error('[device-edit-debug] Edit button click had no parent .device-card', {
              target: e.target,
              editButton,
            });
            return;
          }
          const pin = card.dataset.pin;
          const iface = card.dataset.iface;
          const dev = this.findDevice(iface, pin);
          console.debug('[device-edit-debug] Edit clicked', {
            iface,
            pin,
            hasDevice: Boolean(dev),
            card,
            device: dev || null,
          });
          if (!dev) {
            console.error('[device-edit-debug] Could not find device for edit button', {
              iface,
              pin,
            });
            return;
          }
          this.openEditor(dev).catch(err => {
            console.error('[device-edit-debug] openEditor failed', {
              iface,
              pin,
              err,
            });
          });
        }
      });
    }

    if (IS_ADMIN) {
      this.newDeviceItem?.addEventListener('click', (e) => {
        e.preventDefault();
        this.openEditor({}, true);
      });
      this.newOledItem?.addEventListener('click', (e) => {
        e.preventDefault();
        this.openOledScreenModal().catch(err => {
          console.error('Failed to open OLED modal', err);
          this.showToast(err.message || 'Unable to open OLED screen editor');
        });
      });
    }

    this.statusSidebar?.addEventListener('shown.bs.offcanvas', () => this.renderLiveLists());

    this.liveRelays?.addEventListener('click', (e) => {
        const timerBtn = e.target.closest('.live-timer');
        if (timerBtn) {
          const li = timerBtn.closest('li');
          const iface = li.dataset.iface;
          const pin = li.dataset.pin;
          this.populateTimerDevices();
          if (this.timerDevice) this.timerDevice.value = `${iface}:${pin}`;
          const sidebar = document.getElementById('timerSidebar');
          if (sidebar) bootstrap.Offcanvas.getOrCreateInstance(sidebar).show();
          return;
        }
        const btn = e.target.closest('.live-toggle');
        if (!btn) return;
        const li = btn.closest('li');
        const iface = li.dataset.iface;
        const pinValue = li.dataset.pin;
        this.toggleDevice(iface, pinValue, btn);
      });

    if (this.timerForm) {
      this.timerForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const [iface, pin] = this.timerDevice.value.split(':');
        const minutes = parseFloat(this.timerMinutes.value);
        const state = parseInt(this.timerState.value, 10);
        if (pin && minutes > 0) {
          this.api.createTimer(iface, pin, minutes, state).then(() => this.loadTimers());
          this.timerMinutes.value = '';
        }
      });
    }

    this.deviceForm?.addEventListener('submit', (e) => {
      e.preventDefault();
      if (this.deviceSaveInFlight) return;
      const originalPinValue = (this.deviceForm.dataset.origPin ?? this.deviceForm.pin.value ?? '').trim();
      const oldPin = originalPinValue !== '' ? parseInt(originalPinValue, 10) : null;
      const isNew = oldPin === null;
      const devType = this.deviceForm.elements.type.value;
      const isMotorBoard = devType === 'motor_board';
      let pin = parseInt(this.deviceForm.pin_disp.value, 10);
      if (isNaN(pin)) { this.showToast('Invalid pin'); return; }
      console.debug('Device save', oldPin, '->', pin);
      const deb = parseFloat(this.deviceForm.debounce.value);
      const sens = parseFloat(this.deviceForm.touch_sensitivity.value);
      const sensorThresh = parseFloat(this.deviceForm.sensor_threshold?.value);
      const touchOn = parseFloat(this.deviceForm.touch_on_threshold?.value);
      const touchOff = parseFloat(this.deviceForm.touch_off_threshold?.value);
      const useEma = this.deviceForm.use_ema?.checked;
      const forceRearm = this.deviceForm.force_rearm?.checked;
      const pull = this.deviceForm.pull ? this.deviceForm.pull.value : null;
      const rawCooldownGroup = this.cooldownGroupInput ? this.cooldownGroupInput.value : '';
      const cooldownGroup = this.normalizeCooldownGroupLabel(rawCooldownGroup);
      const { min: strobeMin, max: strobeMax, minLabel: strobeMinLabel, maxLabel: strobeMaxLabel } = this.getStrobeBounds();
      let strobeRate = null;
      if (this.strobeRateInput) {
        const raw = this.strobeRateInput.value.trim();
        if (raw !== '') {
          strobeRate = Number(raw);
          if (Number.isNaN(strobeRate)) {
            this.showToast('Invalid strobe rate');
            return;
          }
        }
      }
      const strobeEnabled = devType === 'relay' && !!this.strobeToggle?.checked;
      const autoOffEnabled = devType === 'relay' && !!this.autoOffToggle?.checked;
      if (strobeRate !== null && (strobeRate < strobeMin || strobeRate > strobeMax)) {
        this.showToast(`Strobe rate must be between ${strobeMinLabel} and ${strobeMaxLabel} Hz`);
        return;
      }
      if (strobeEnabled && strobeRate === null) {
        this.showToast(`Set a strobe rate between ${strobeMinLabel} and ${strobeMaxLabel} Hz`);
        return;
      }
      let autoOffMs = null;
      if (this.autoOffMsInput) {
        const rawAuto = this.autoOffMsInput.value.trim();
        if (rawAuto !== '') {
          autoOffMs = Number(rawAuto);
          if (Number.isNaN(autoOffMs)) {
            this.showToast('Invalid auto off milliseconds');
            return;
          }
          if (autoOffMs < 500) {
            this.showToast('Auto off must be at least 500ms');
            return;
          }
        }
      }
      if (autoOffEnabled && autoOffMs === null) {
        this.showToast('Set auto off duration (minimum 500ms)');
        return;
      }
      if (devType === 'sensor' || devType === 'touch') {
        const knownGroups = new Set((this.cache.cooldownGroups || []).map(name => this.getCooldownGroupKey(name)));
        const createdKey = this.cooldownGroupCreatedThisEdit ? this.getCooldownGroupKey(this.cooldownGroupCreatedThisEdit) : null;
        const selectedKey = this.getCooldownGroupKey(cooldownGroup);
        if (cooldownGroup && !knownGroups.has(selectedKey) && selectedKey !== createdKey) {
          this.showToast('Select a known cooldown group or create a new one.');
          return;
        }
      }
      const data = {
        interface: this.deviceForm.interface.value,
        pin,
        name: this.deviceForm.name.value,
        type: devType,
        categories: this.deviceForm.categories.value.split(',').map(s => s.trim()).filter(Boolean),
        active_low: this.deviceForm.active_low.value === 'true',
        debounce: isNaN(deb) ? null : deb,
        touch_sensitivity: isNaN(sens) ? null : sens,
        sensor_threshold: isNaN(sensorThresh) ? null : sensorThresh,
        touch_on_threshold: isNaN(touchOn) ? null : touchOn,
        touch_off_threshold: isNaN(touchOff) ? null : touchOff,
        use_ema: !!useEma,
        cooldown_group: cooldownGroup || null,
        schedule: [...this.scheduleRules],
      };
      if (devType === 'relay') {
        data.strobe_enabled = strobeEnabled;
        data.strobe_rate = strobeRate;
        data.auto_off_enabled = autoOffEnabled;
        data.auto_off_ms = autoOffMs;
      }
      const triggerPayload = this.collectTriggerPayload(devType);
      Object.assign(data, triggerPayload);
      if (devType === 'sensor' || devType === 'touch') {
        data.pull = pull;
        data.force_rearm = !!forceRearm;
      } else {
        data.force_rearm = false;
      }
      let extraPins = [];
      if (devType === 'analog') {
        const level = parseFloat(this.deviceForm.analog_level.value);
        if (!isNaN(level)) data.value = level;
      } else if (devType === 'i2c' || devType === 'servo' || isMotorBoard) {
        const sda = pin;
        const scl = parseInt(this.deviceForm.scl.value, 10);
        if (isNaN(scl)) { this.showToast('Invalid I2C pins'); return; }
        data.pin = sda;
        extraPins.push({ pin: scl, label: 'scl' });
        if (devType === 'servo') {
          const ch = parseInt(this.deviceForm.servo_channel.value, 10);
          if (!isNaN(ch)) data.servo_channel = ch;
          const ang = parseFloat(this.deviceForm.servo_angle.value);
          if (!isNaN(ang)) data.servo_angle = ang;
          const duty = parseFloat(this.deviceForm.servo_duty.value);
          if (!isNaN(duty)) data.servo_duty = duty;
        }
      } else if (devType === 'spi') {
        const mosi = pin;
        const miso = parseInt(this.deviceForm.miso.value, 10);
        const sck = parseInt(this.deviceForm.sck.value, 10);
        if ([miso, sck].some(isNaN)) { this.showToast('Invalid SPI pins'); return; }
        data.pin = mosi;
        extraPins.push({ pin: miso, label: 'miso' }, { pin: sck, label: 'sck' });
      }
      if (this.deviceForm.pins && this.deviceForm.pins.selectedOptions.length) {
        const extra = Array.from(this.deviceForm.pins.selectedOptions).map(o => {
          const n = parseInt(o.value, 10);
          if (isNaN(n)) return null;
          return isMotorBoard ? { pin: n, label: 'motor' } : { pin: n };
        }).filter(Boolean);
        extraPins = extraPins.concat(extra);
      }
      if (devType === 'i2c' || devType === 'servo') {
        if (extraPins.length !== 1 || extraPins[0].label !== 'scl') {
          this.showToast('I2C requires SDA and SCL pins');
          return;
        }
      } else if (isMotorBoard) {
        const sclPins = extraPins.filter(p => p.label === 'scl');
        const motorPins = extraPins.filter(p => p.label === 'motor');
        if (sclPins.length !== 1) {
          this.showToast('I2C requires SDA and SCL pins');
          return;
        }
        if (motorPins.length === 0) {
          this.showToast('Select at least one motor channel');
          return;
        }
      } else if (devType === 'spi') {
        const labels = extraPins.map(p => p.label);
        if (extraPins.length !== 2 || !labels.includes('miso') || !labels.includes('sck')) {
          this.showToast('SPI requires MOSI, MISO, and SCK pins');
          return;
        }
      }
      const multiPinCount = extraPins.filter(p => p.label !== 'scl').length;
      if (MULTI_PIN_TYPES.includes(devType) && multiPinCount === 0) {
        this.showToast('Select additional pins');
        return;
      }
      if (extraPins.length) data.pins = extraPins;
      const ifaceType = this.getInterfaceType(data.interface);
      if (data.type === 'rfid' && ifaceType !== 'ESP32') {
        this.showToast('RFID requires ESP32 interface');
        return;
      }
      if (data.type === 'motor_board' && ifaceType !== 'ESP32') {
        this.showToast('Motor board requires ESP32 interface');
        return;
      }
      if (!isNew && (data.pin !== oldPin || this.deviceForm.interface.value !== this.deviceForm.dataset.origInterface)) {
        if (!confirm('Changing pin or interface may affect timers and schedules. Continue?')) return;
      }
      const originalIface = this.deviceForm.dataset.origInterface;
      this.deviceSaveInFlight = true;
      this.setButtonLoading(this.deviceSubmitBtn, true, 'Saving...');
      this.setDeviceModalSecondaryActionsDisabled(true);
      const p = isNew ? this.api.addDevice(data) : this.api.updateDevice(originalIface, oldPin, data);
      p.then(() => {
        if (!isNew && oldPin !== null && originalIface) {
          this.clearPendingDeviceCommand(originalIface, oldPin);
        }
        this.clearPendingDeviceCommand(data.interface, data.pin);
        this.modal.hide();
        this.loadAll();
        this.showToast('Device saved');
      })
       .catch(err => { console.error('Device save failed', err); this.showMessage(err.message); })
       .finally(() => {
         this.deviceSaveInFlight = false;
         this.setButtonLoading(this.deviceSubmitBtn, false);
         this.setDeviceModalSecondaryActionsDisabled(false);
       });
    });

    this.deviceDeleteBtn?.addEventListener('click', () => {
      const pin = parseInt(this.deviceForm.pin.value, 10);
      const iface = this.deviceForm.dataset.origInterface;
      if (pin && confirm('Delete this device?')) {
        this.api.deleteDevice(iface, pin).then(() => { this.modal.hide(); this.loadAll(); });
      }
    });

    this.schedAdd?.addEventListener('click', () => {
      if (!this.schedTime || !this.dayChecks) return;
      const mode = this.schedMode?.value || 'recurring';
      const time = this.schedTime.value;
      if (!time) {
        this.showToast('Select a start time');
        return;
      }
      const [h, m] = time.split(':');
      const hour = parseInt(h, 10);
      const minute = parseInt(m, 10);
      if (Number.isNaN(hour) || Number.isNaN(minute)) {
        this.showToast('Invalid start time');
        return;
      }

      let rule = '';
      if (mode === 'one_time') {
        const date = this.schedDate?.value || '';
        if (!date) {
          this.showToast('Select a date for one-time schedule');
          return;
        }
        const dtstart = `${date.replaceAll('-', '')}T${String(hour).padStart(2, '0')}${String(minute).padStart(2, '0')}00`;
        rule = `RRULE:FREQ=DAILY;COUNT=1;BYHOUR=${hour};BYMINUTE=${minute};DTSTART=${dtstart}`;
      } else {
        const days = Array.from(this.dayChecks.querySelectorAll('input:checked')).map(c => c.value);
        if (!days.length) {
          this.showToast('Select days for recurring schedule');
          return;
        }
        rule = `RRULE:FREQ=WEEKLY;BYDAY=${days.join(',')};BYHOUR=${hour};BYMINUTE=${minute}`;
      }

      let action = this.schedAction ? this.schedAction.value : '';
      if (this.schedPersist?.checked) {
        const end = this.schedEnd ? this.schedEnd.value : '';
        action += end ? `;PERSIST=${end}` : ';PERSIST';
      }
      const delim = this.scheduleRules.some(r => r.includes('|')) ? '|' : '=';
      this.scheduleRules.push(`${rule}${delim}${action}`);
      this.renderSchedules();
    });

    this.schedMode?.addEventListener('change', () => this.updateScheduleModeUi());

    this.schedPersist?.addEventListener('change', () => {
      if (!this.schedEnd) return;
      this.schedEnd.classList.toggle('d-none', !this.schedPersist.checked);
    });

    this.schList?.addEventListener('click', (e) => {
      const deleteButton = e.target.closest('.sch-del');
      if (!deleteButton) return;
      const item = deleteButton.closest('li');
      if (!item) return;
      const idx = parseInt(item.dataset.idx, 10);
      if (Number.isNaN(idx)) return;
      this.scheduleRules.splice(idx, 1);
      this.renderSchedules();
    });

    if (this.deviceForm?.elements?.type) {
      this.deviceForm.elements.type.addEventListener('change', () => {
        const typeSel = this.deviceForm.elements.type;
        const newType = typeSel.value;
        const prevType = this.deviceForm.dataset.triggerType || '';
        if (this.shortSel) {
          const payload = this.collectTriggerPayload(prevType || newType);
          this.populateShortSel({
            base: payload.short_triggers || [],
            on: payload.short_triggers_on,
            off: payload.short_triggers_off,
          }, { refresh: false, deviceType: newType });
        }
        this.deviceForm.dataset.triggerType = newType;
        this.toggleAdvancedFields();
        this.updatePinOptions();
      });
      this.deviceForm.interface.addEventListener('change', () => this.updatePinOptions());
      this.deviceForm.pin_disp.addEventListener('input', () => {
        this.showPinWarn();
        this.updatePinOptions();
      });
      this.i2cSdaSelect?.addEventListener('change', (e) => {
        this.deviceForm.pin_disp.value = e.target.value;
        this.showPinWarn();
        this.updatePinOptions();
      });
      this.i2cSclSelect?.addEventListener('change', () => {
        this.updateI2cOptionsVisibility();
      });
      this.spiMosiSelect?.addEventListener('change', (e) => {
        this.deviceForm.pin_disp.value = e.target.value;
        this.showPinWarn();
        this.updatePinOptions();
      });
      this.cooldownGroupAddBtn?.addEventListener('click', () => this.showCooldownGroupCreate(true));
      this.cooldownGroupCreateCancel?.addEventListener('click', () => this.showCooldownGroupCreate(false));
      this.cooldownGroupCreateConfirm?.addEventListener('click', () => this.createCooldownGroupFromInput());
    }

    this.strobeToggle?.addEventListener('change', () => this.syncStrobeControls());
    this.autoOffToggle?.addEventListener('change', () => this.syncAutoOffControls());
    this.deviceModalEl?.addEventListener('hide.bs.modal', (event) => {
      if (this.shouldWarnStrobeOnClose() && !window.confirm('Strobe mode is enabled. Close the editor without turning it off?')) {
        event.preventDefault();
      }
    });
    if (this.deviceForm) {
      const allowStrobe = this.deviceForm.elements?.type?.value === 'relay';
      this.syncStrobeControls({ allow: allowStrobe });
      this.syncAutoOffControls({ allow: allowStrobe });
    }

    this.oledProfile?.addEventListener('change', () => this.onOledProfileChange());
    this.oledInterface?.addEventListener('change', (e) => {
      const iface = e.target.value;
      const preferredSda = this.oledSda?.value ?? '';
      const preferredScl = this.oledScl?.value ?? '';
      this.onOledInterfaceChange(iface, { preserveBus: false, preferredSda, preferredScl }).catch(err => {
        console.error('Failed to update OLED pins for interface', iface, err);
        this.showToast('Unable to load pins for selected interface');
      });
    });
    this.oledForm?.addEventListener('submit', (e) => {
      e.preventDefault();
      this.submitOledScreen();
    });

    if (IS_ADMIN) {
      this.ifaceCancelBtn?.addEventListener('click', () => this.resetInterfaceEditor());
      this.ifaceForm?.addEventListener('submit', (e) => {
        e.preventDefault();
        const name = this.ifaceForm.name.value.trim();
        if (!name) return;
        const typ = this.ifaceForm.type.value;
        const isEdit = this.ifaceForm.dataset.mode === 'edit';
        const originalName = this.ifaceForm.dataset.originalName || name;
        const payload = { type: typ, name };
        const busVal = this.ifaceForm.bus?.value;
        if (busVal !== undefined && busVal !== '') payload.bus = Number(busVal);
        const addrVal = this.ifaceForm.address?.value?.trim();
        if (addrVal) payload.address = addrVal;
        const muxIfaceVal = this.ifaceForm.mux_interface?.value?.trim();
        if (muxIfaceVal) payload.mux_interface = muxIfaceVal;
        const muxChannelVal = this.ifaceForm.mux_channel?.value;
        if (muxChannelVal !== undefined && muxChannelVal !== '') payload.mux_channel = Number(muxChannelVal);
        const isEsp32 = typ === 'ESP32';
        if (isEsp32) {
          if (this.ifaceForm.ip) payload.ip = this.ifaceForm.ip.value;
          if (this.ifaceForm.token) payload.token = this.ifaceForm.token.value;
        }
        if (isEdit) {
          this.api
            .addInterface(originalName, payload)
            .then(() => { this.resetInterfaceEditor(); this.loadAll(); this.showToast('Interface updated'); })
            .catch(err => { console.error('Interface update failed', err); this.showToast('Interface update failed'); });
          return;
        }
        this.api
          .addInterface(name, payload)
          .then(() => { this.resetInterfaceEditor(); this.loadAll(); this.showToast('Interface saved'); })
          .catch(err => { console.error('Interface save failed', err); this.showToast('Interface save failed'); });
      });
    }

    this.esp32RegisterSelect?.addEventListener('change', () => this.updateEsp32RegisterDetails());
    this.esp32RegisterForm?.addEventListener('submit', (e) => {
      e.preventDefault();
      const name = this.esp32RegisterSelect?.value;
      const token = this.esp32RegisterTokenInput?.value?.trim();
      const ip = this.esp32RegisterIp?.value?.trim();
      const mac = this.esp32RegisterMacInput?.value?.trim();
      const cfg = (this.interfaces || {})[name] || {};
      const requiresMac = Boolean(cfg.mac);
      if (!name) {
        this.showToast('Select an ESP32 interface');
        this.setFeedback(this.esp32RegisterFeedback, 'Select an ESP32 interface to continue.', 'danger');
        return;
      }
      if (!token) {
        this.showToast('Token missing for interface');
        this.setFeedback(this.esp32RegisterFeedback, 'Token missing for selected interface.', 'danger');
        return;
      }
      if (!ip || (requiresMac && !mac)) {
        this.showToast(requiresMac ? 'Enter device IP and MAC' : 'Enter device IP');
        this.setFeedback(
          this.esp32RegisterFeedback,
          requiresMac
            ? 'IP and MAC are required for registration because this interface already has a provisioned MAC.'
            : 'IP is required. MAC can be left blank until first pairing from the terminal provisioning flow.',
          'danger',
        );
        return;
      }
      const btn = this.esp32RegisterForm.querySelector('button[type="submit"]');
      this.setButtonLoading(btn, true, 'Registering...');
      const payload = { name, token, ip };
      if (mac) payload.mac = mac;
      this.api
        .esp32Register(payload)
        .then(() => {
          this.setFeedback(this.esp32RegisterFeedback, 'Registration saved successfully.', 'success');
          this.showToast('Device registration updated');
          this.loadAll();
        })
        .catch(err => {
          console.error('ESP32 registration failed', err);
          this.setFeedback(this.esp32RegisterFeedback, err?.message || 'Registration failed.', 'danger');
          this.showToast('Registration failed: ' + (err?.message || 'Error'));
        })
        .finally(() => {
          this.setButtonLoading(btn, false);
        });
    });

    this.esp32SchemaSelect?.addEventListener('change', () => this.updateEsp32SchemaPrefill());
    this.esp32SchemaInput?.addEventListener('input', () => {
      if (!this.esp32SchemaSource) this.esp32SchemaSource = 'manual';
    });
    this.esp32SchemaFileInput?.addEventListener('change', (e) => this.handleSchemaFileChange(e));
    this.esp32SchemaLibrarySelect?.addEventListener('change', () => {
      const entry = this.findSchemaEntry(this.esp32SchemaLibrarySelect.value);
      this.updateSchemaLibraryMeta(entry || undefined);
    });
    this.esp32SchemaLoadBtn?.addEventListener('click', () => {
      const entry = this.findSchemaEntry(this.esp32SchemaLibrarySelect?.value);
      if (entry) this.applySchemaEntryToEditor(entry);
      else this.showToast('Select a schema to load');
    });
    this.esp32ConfirmBoardBtn?.addEventListener('click', () => this.confirmEsp32BoardSelection());
    this.esp32SchemaUploadForm?.addEventListener('submit', (e) => {
      e.preventDefault();
      const file = this.esp32SchemaUploadFileInput?.files?.[0];
      if (!file) {
        this.setFeedback(this.esp32SchemaUploadFeedback, 'Choose a schema file to upload.', 'danger');
        return;
      }
      const payload = {
        file,
        name: this.esp32SchemaUploadNameInput?.value?.trim(),
        label: this.esp32SchemaUploadLabelInput?.value?.trim(),
        board: this.esp32SchemaUploadBoardInput?.value?.trim(),
        description: this.esp32SchemaUploadDescription?.value?.trim(),
      };
      const btn = this.esp32SchemaUploadForm.querySelector('button[type="submit"]');
      this.setButtonLoading(btn, true, 'Saving...');
      this.api
        .uploadEsp32Schema(payload)
        .then(({ schema }) => {
          this.setFeedback(this.esp32SchemaUploadFeedback, 'Schema saved to library.', 'success');
          this.schemaLibrary = this.schemaLibrary.filter(s => s.name !== schema.name).concat(schema);
          this.renderEsp32SchemaLibrary();
          this.applySchemaEntryToEditor(schema);
          this.esp32SchemaLibrarySelect && (this.esp32SchemaLibrarySelect.value = schema.name);
          if (this.esp32SchemaUploadForm) this.esp32SchemaUploadForm.reset();
        })
        .catch(err => {
          console.error('Schema upload failed', err);
          this.setFeedback(this.esp32SchemaUploadFeedback, err?.message || 'Upload failed.', 'danger');
        })
        .finally(() => this.setButtonLoading(btn, false));
    });
    this.esp32SchemaForm?.addEventListener('submit', (e) => {
      e.preventDefault();
      const name = this.esp32SchemaSelect?.value;
      if (!name) {
        this.showToast('Select an ESP32 interface');
        this.setFeedback(this.esp32SchemaFeedback, 'Select an ESP32 interface to send a schema.', 'danger');
        return;
      }
      const raw = this.esp32SchemaInput?.value?.trim() || '';
      if (!raw) {
        this.showToast('Enter schema JSON');
        this.setFeedback(this.esp32SchemaFeedback, 'Schema JSON is required.', 'danger');
        return;
      }
      let parsed;
      try {
        parsed = JSON.parse(raw);
      } catch (err) {
        console.error('Invalid schema JSON', err);
        this.showToast('Schema JSON invalid');
        this.setFeedback(this.esp32SchemaFeedback, 'Invalid JSON format.', 'danger');
        return;
      }
      const btn = this.esp32SchemaForm.querySelector('button[type="submit"]');
      this.setButtonLoading(btn, true, 'Sending...');
      const schemaName = this.esp32SchemaLibrarySelect?.value || undefined;
      const schemaSource = this.esp32SchemaSource || (schemaName ? 'schema library' : 'manual');
      this.api
        .esp32SendSchema({
          name,
          pin_schema: parsed,
          schema_name: schemaName,
          schema_source: schemaSource,
        })
        .then(() => {
          this.setFeedback(this.esp32SchemaFeedback, 'Schema sent successfully.', 'success');
          this.showToast('Schema sent');
        })
        .catch(err => {
          console.error('Schema send failed', err);
          this.setFeedback(this.esp32SchemaFeedback, err?.message || 'Schema send failed.', 'danger');
          this.showToast('Schema send failed: ' + (err?.message || 'Error'));
        })
        .finally(() => {
          this.setButtonLoading(btn, false);
        });
    });

    this.importBtn?.addEventListener('click', () => {
      if (this.importFile?.files?.length) {
        const file = this.importFile.files[0];
        console.debug('Import button clicked with file', file);
        this.api.importConfig(file)
          .then(() => { this.showToast('Imported'); this.loadAll(); })
          .catch(err => { console.error('Import error', err); this.showToast('Import failed'); });
        this.importFile.value = '';
      }
    });

    this.restoreBackupBtn?.addEventListener('click', () => {
      const name = this.backupSelect?.value;
      if (name && confirm('Restore selected backup?')) {
        this.api.restoreBackup(name)
          .then(() => { this.showToast('Backup restored'); this.loadAll(); this.loadBackups(); })
          .catch(err => { console.error('Restore failed', err); this.showToast('Restore failed'); });
      }
    });

    document.getElementById('collapseImport')?.addEventListener('shown.bs.collapse', () => this.loadBackups());

    this.exportBtn?.addEventListener('click', () => {
      this.api.exportConfig().then(blob => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'homeauto_backup.json';
        a.click();
        URL.revokeObjectURL(url);
      });
    });

    this.autoSetupBtn?.addEventListener('click', () => {
      if (confirm('Auto setup will erase existing configuration. Continue?')) {
        this.api.autoSetup().then(() => { this.showToast('Auto setup complete'); this.loadAll(); });
      }
    });

    this.resetDbBtn?.addEventListener('click', () => {
      if (confirm('Reset database from backup?')) {
        this.api.resetDB().then(() => { this.showToast('Database reset'); this.loadAll(); });
      }
    });

    this.createDbBtn?.addEventListener('click', () => {
      if (confirm('Create missing tables?')) {
        this.api.createDB().then(() => { this.showToast('Tables created'); this.loadAll(); });
      }
    });

    this.resetExtBtn?.addEventListener('click', () => {
      this.api.resetExtenders().then(() => this.showToast('Extenders reset'));
    });

    this.forcePinsBtn?.addEventListener('click', () => {
      this.api.forcePins().then(() => this.showToast('Pins synchronized'));
    });

    this.regenCertBtn?.addEventListener('click', () => {
      this.api.generateSSL()
        .then(d => alert(d.message))
        .catch(e => alert('Failed: ' + e));
    });

    if (this.saveSettingsBtns.length) {
      this.saveSettingsBtns.forEach(btn => {
        btn.addEventListener('click', () => {
          if (this.savingSettings) return;
          const settings = {};
          for (const [key, el] of Object.entries(this.settingInputs)) {
            if (el.type === 'checkbox') {
              settings[key] = el.checked;
            } else if (el.type === 'number' || GLOBAL_SETTING_KEYS.includes(key)) {
              const v = el.value;
              if (v === '') continue;
              const parsed = parseFloat(v);
              if (!Number.isFinite(parsed)) {
                this.showToast(`Invalid value for ${key}`);
                return;
              }
              settings[key] = parsed;
            } else {
              settings[key] = el.value;
            }
          }
          const ip = {
            allow: (this.allowIpsInput.value || '').split(/\n/).filter(Boolean),
            block: (this.blockIpsInput.value || '').split(/\n/).filter(Boolean),
          };
          this.savingSettings = true;
          this.saveSettingsBtns.forEach((buttonEl) => {
            buttonEl.disabled = true;
          });
          this.api.saveSettings(settings, ip)
            .then(() => { this.showToast('Settings saved'); this.loadAll(); })
            .catch(err => {
              console.error('Save failed', err);
              this.showToast('Save failed: ' + err.message);
            })
            .finally(() => {
              this.savingSettings = false;
              this.saveSettingsBtns.forEach((buttonEl) => {
                buttonEl.disabled = false;
              });
            });
        });
      });
    }

      document.body.classList.add('advanced');


    const closeNav = () => this.hideNavbarCollapse();
    this.timerToggle?.addEventListener('click', closeNav);
    this.settingsToggle?.addEventListener('click', closeNav);

    this.catBtn?.addEventListener('click', () => { void this.openCategoryModal(); });
    this.catList?.addEventListener('click', (e) => {
      const li = e.target.closest('li');
      if (!li) return;
      [...this.catList.children].forEach(el => el.classList.remove('active'));
      li.classList.add('active');
      this.catName.value = li.dataset.name;
      this.syncCategoryModalActions(li.dataset.name);
    });
    this.catCreate?.addEventListener('click', () => this.createCategory());
    this.catRename?.addEventListener('click', () => this.renameCategory());
    this.catDelete?.addEventListener('click', () => this.deleteCategory());
    this.catOff?.addEventListener('click', () => this.turnOffCategory());
    this.catTouchOff?.addEventListener('click', () => {
      const sel = this.catList?.querySelector('.active');
      if (!sel) return;
      this.disableTouchCategory(sel.dataset.name);
    });
    this.catTouchOn?.addEventListener('click', () => {
      const sel = this.catList?.querySelector('.active');
      if (!sel) return;
      this.enableTouchCategory(sel.dataset.name);
    });
    this.catStrobeRate?.addEventListener('input', () => this.syncCategoryStrobeRateLabel());
    this.catStrobeOn?.addEventListener('click', () => this.startSelectedCategoryStrobe());
    this.catStrobeOff?.addEventListener('click', () => this.stopSelectedCategoryStrobe());
    this.bindCategoryStrobePresets();
    this.disableTouchBtn?.addEventListener('click', () => this.disableAllTouch());
    this.enableTouchBtn?.addEventListener('click', () => this.enableAllTouch());
    this.relaysOnBtn?.addEventListener('click', () => this.turnOnAllRelays());
    this.relaysOffBtn?.addEventListener('click', () => this.turnOffAllRelays());
    this.touchOffGlobalBtn?.addEventListener('click', () => this.disableAllTouch());
    this.touchOnGlobalBtn?.addEventListener('click', () => this.enableAllTouch());
    this.onRelaysBtnSettings?.addEventListener('click', () => this.turnOnAllRelays());
    this.offRelaysBtnSettings?.addEventListener('click', () => this.turnOffAllRelays());
    this.audioUploadForm?.addEventListener('submit', (e) => {
      e.preventDefault();
      if (!this.audioFileInput?.files?.length) return;
      const file = this.audioFileInput.files[0];
      if (!/\.(mp3|wav|ogg)$/i.test(file.name)) { this.showToast('Invalid file'); return; }
      this.api.audioUpload(file)
        .then((result) => {
          const filename = result?.filename || file.name;
          let message = filename ? `Uploaded ${filename}` : 'Uploaded';
          if (result?.detail) message += ` (${result.detail})`;
          this.showToast(message);
          this.audioFileInput.value = '';
          this.refreshAudioLibrary();
        })
        .catch(err => { console.error('Upload failed', err); this.showToast('Upload failed'); });
    });
    this.audioPlayBtn?.addEventListener('click', () => this.playPlaylist());
    this.audioPauseBtn?.addEventListener('click', () => {
      this.api.audioPause()
        .then(() => this.updateAudioStatus())
        .catch(err => { console.error('Pause failed', err); this.showToast('Pause failed'); });
    });
    this.audioStopBtn?.addEventListener('click', () => {
      this.api.audioStop()
        .then(() => {
          if (this.audioPlaylist) {
            this.audioPlaylist.innerHTML = '';
            this.updatePlaylistEmptyState();
          }
          this.updateAudioStatus();
        })
        .catch(err => { console.error('Stop failed', err); this.showToast('Stop failed'); });
    });
    this.audioSkipBtn?.addEventListener('click', () => {
      this.api.audioSkip()
        .then(() => this.updateAudioStatus())
        .catch(err => { console.error('Skip failed', err); this.showToast('Skip failed'); });
    });
    this.audioClearBtn?.addEventListener('click', () => {
      this.api.audioQueueClear()
        .then(() => { this.showToast('Queue cleared'); this.updateAudioStatus(); })
        .catch(err => { console.error('Clear queue failed', err); this.showToast('Clear failed'); });
    });
    this.audioLoopToggle?.addEventListener('change', () => {
      const checked = this.audioLoopToggle.checked;
      this.api.audioLoop(checked)
        .then(() => this.updateAudioStatus())
        .catch(err => {
          console.error('Loop failed', err);
          this.audioLoopToggle.checked = !checked;
          this.showToast('Loop update failed');
        });
    });
    this.audioSidebar?.addEventListener('show.bs.offcanvas', () => {
      this.refreshAudioLibrary();
      this.refreshUsbDevices({ autoSelect: !this.audioUsbState?.deviceId });
      this.updateAudioStatus();
    });
    this.audioUsbSelect?.addEventListener('change', () => this.onUsbDeviceChange());
    this.audioUsbBreadcrumb?.addEventListener('click', (event) => this.onUsbBreadcrumbClick(event));
    this.audioUsbList?.addEventListener('click', (event) => this.onUsbListClick(event));
    this.micBtn?.addEventListener('click', () => this.toggleMic());
    this.audioUsbState = { deviceId: '', deviceLabel: '', path: '' };
    this.updatePlaylistEmptyState();
  }

  hideNavbarCollapse() {
    if (!this.navbarCollapseEl) return;
    if (this.navbarCollapseEl.classList.contains('show')) {
      bootstrap.Collapse.getOrCreateInstance(this.navbarCollapseEl).hide();
    }
  }

  async closeOpenOffcanvas() {
    if (typeof bootstrap === 'undefined' || !bootstrap?.Offcanvas) return;
    const openCanvases = Array.from(document.querySelectorAll('.offcanvas.show'));
    if (!openCanvases.length) return;
    console.debug('[device-edit-debug] Closing open offcanvas elements before showing modal', {
      count: openCanvases.length,
    });
    await Promise.all(openCanvases.map(canvas => new Promise(resolve => {
      const instance = bootstrap.Offcanvas.getInstance(canvas)
        ?? bootstrap.Offcanvas.getOrCreateInstance(canvas);
      if (!instance) {
        canvas.classList.remove('show');
        canvas.setAttribute('aria-hidden', 'true');
        resolve();
        return;
      }
      const timeoutId = window.setTimeout(() => {
        console.warn('[device-edit-debug] Offcanvas did not emit hidden event before timeout', {
          id: canvas.id || null,
        });
        resolve();
      }, 1000);
      canvas.addEventListener('hidden.bs.offcanvas', () => {
        window.clearTimeout(timeoutId);
        resolve();
      }, { once: true });
      instance.hide();
    })));
  }

  resetModalArtifacts(modalElement) {
    if (!modalElement) return;
    modalElement.classList.remove('show');
    modalElement.setAttribute('aria-hidden', 'true');
    modalElement.style.display = 'none';
    document.body.classList.remove('modal-open');
    document.body.style.removeProperty('padding-right');
    document.querySelectorAll('.modal-backdrop').forEach(backdrop => backdrop.remove());
  }

  getDeviceModalInstance() {
    if (!this.deviceModalEl || !bootstrap?.Modal) return this.modal;
    if (this.deviceModalEl.parentElement !== document.body) {
      document.body.appendChild(this.deviceModalEl);
    }
    this.modal = bootstrap.Modal.getOrCreateInstance(this.deviceModalEl);
    return this.modal;
  }

  async showModalSafely(modalInstance) {
    if (!modalInstance) {
      console.error('[device-edit-debug] showModalSafely called without a modal instance');
      return;
    }
    await this.closeOpenOffcanvas();

    const modalElement = modalInstance._element
      || this.deviceModalEl
      || document.getElementById('deviceModal');

    if (!modalElement) {
      console.error('[device-edit-debug] Could not resolve modal element for show operation');
      modalInstance.show();
      return;
    }

    const waitForShown = (element, timeoutMs = 1200) => new Promise(resolve => {
      if (element.classList.contains('show')) {
        resolve(true);
        return;
      }
      let settled = false;
      const finish = shown => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timerId);
        resolve(shown);
      };
      const onShown = () => finish(true);
      element.addEventListener('shown.bs.modal', onShown, { once: true });
      const timerId = window.setTimeout(() => {
        element.removeEventListener('shown.bs.modal', onShown);
        finish(element.classList.contains('show'));
      }, timeoutMs);
    });

    console.debug('[device-edit-debug] Showing modal instance');
    modalInstance.show();

    const shown = await waitForShown(modalElement);
    if (shown) {
      return;
    }

    console.warn('[device-edit-debug] Modal did not report shown state; retrying with fresh instance', {
      modalId: modalElement.id || null,
    });
    const freshInstance = (() => {
      if (!bootstrap?.Modal) return null;
      const existing = bootstrap.Modal.getInstance(modalElement);
      if (existing) existing.dispose();
      this.resetModalArtifacts(modalElement);
      return bootstrap.Modal.getOrCreateInstance(modalElement);
    })();
    if (!freshInstance) {
      console.error('[device-edit-debug] Bootstrap Modal API unavailable for retry');
      return;
    }
    freshInstance.show();

    const shownAfterRetry = await waitForShown(modalElement, 1500);
    if (!shownAfterRetry) {
      console.error('[device-edit-debug] Modal still not visible after retry', {
        modalId: modalElement.id || null,
        className: modalElement.className,
        ariaHidden: modalElement.getAttribute('aria-hidden'),
      });
    }
  }

  toggleDevice(iface, pinValue, btn = null) {
    const deviceKey = `${iface}:${pinValue}`;
    if (this.pendingToggleRequests.has(deviceKey)) return;
    const dev = this.findDevice(iface, pinValue);
    if (!dev) return;

    const card = this.gridEl ? this.gridEl.querySelector(this.deviceSelector(iface, pinValue)) : null;

    const apiPin = this.coercePinForApi(pinValue);
    const previousValue = this.normalizeValue(dev.value);
    const previousEnabled = dev.enabled;
    this.pendingToggleRequests.add(deviceKey);
    if (btn) {
      btn.disabled = true;
      btn.classList.add('busy');
    }

    if (dev.type === 'relay') {
      const val = dev.value ? 0 : 1;
      this.markPendingDeviceCommand(iface, pinValue, val);
      const synced = this.syncDeviceState(iface, pinValue, val);
      this.applyState(card, val, synced);
      this.renderLiveLists();
      this.api
        .setDevice(iface, apiPin, val)
        .catch(err => {
          console.error('Toggle failed:', err);
          const reverted = this.syncDeviceState(iface, pinValue, previousValue);
          this.applyState(card, previousValue, reverted);
          this.renderLiveLists();
          this.showToast('Toggle failed: ' + (err?.message || 'request error'));
        })
        .finally(() => {
          this.pendingToggleRequests.delete(deviceKey);
          if (btn) {
            btn.disabled = false;
            btn.classList.remove('busy');
          }
        });
    } else {
      const next = dev.enabled === false ? 1 : 0;
      // Sensor/touch toggles change enablement only; keep the live reading
      // value so the UI never pretends a sensor is currently active just
      // because it was enabled.
      this.markPendingDeviceCommand(iface, pinValue, previousValue, next);
      const synced = this.syncDeviceState(iface, pinValue, previousValue, { enabled: next });
      this.applyState(card, previousValue, synced);
      this.renderLiveLists();
      this.api
        .setDevice(iface, apiPin, next)
        .catch(err => {
          console.error('Toggle failed:', err);
          const restoredEnabled = previousEnabled === false ? 0 : 1;
          const reverted = this.syncDeviceState(iface, pinValue, previousValue, { enabled: restoredEnabled });
          this.applyState(card, previousValue, reverted);
          this.renderLiveLists();
          this.showToast('Toggle failed: ' + (err?.message || 'request error'));
        })
        .finally(() => {
          this.pendingToggleRequests.delete(deviceKey);
          if (btn) {
            btn.disabled = false;
            btn.classList.remove('busy');
          }
        });
    }
  }

  onToggle(btn) {
    const card = btn.closest('.device-card');
    if (!card) return;
    this.toggleDevice(card.dataset.iface, card.dataset.pin, btn);
  }

  applyState(card, val, devOverride = null) {
    if (!card) return;
    const iface = card.dataset.iface;
    const pinValue = card.dataset.pin;
    const normalized = this.normalizeValue(val);
    const dev = devOverride || this.findDevice(iface, pinValue);
    const disp = dev ? this.getDeviceDisplayState(dev, normalized) : this.parseBinaryState(normalized);
    const selector = this.deviceSelector(iface, pinValue);
    const cards = [];
    if (this.gridEl) {
      this.gridEl.querySelectorAll(selector).forEach(el => cards.push(el));
    }
    if (!cards.length) cards.push(card);
    cards.forEach(c => {
      c.querySelector('.state-dot')?.classList.toggle('dot-on', !!disp);
      c.querySelector('.state-dot')?.classList.toggle('dot-off', !disp);
      const badge = c.querySelector('.sensor-state');
      if (badge) {
        const disabledSensor = Boolean(dev && dev.type !== 'relay' && dev.enabled === false);
        badge.classList.remove('error');
        badge.classList.toggle('on', !disabledSensor && !!disp);
        badge.classList.toggle('off', !disabledSensor && !disp);
        badge.classList.toggle('disabled', disabledSensor);
        badge.innerHTML = disabledSensor
          ? "<img class='icon' src='/static/icons/do_not_touch.svg'>"
          : `<img class='icon' src='/static/icons/${disp?'toggle_on':'toggle_off'}.svg'>`;
      }
      const label = c.querySelector('.sensor-label');
      if (label && dev) label.textContent = this.sensorLabel(dev, disp);
      const btn = c.querySelector('.btn-icon');
      if (btn) {
        if (dev && dev.type === 'relay') {
          btn.classList.toggle('active', !!disp);
          const icon = btn.querySelector('img.icon');
          if (icon) icon.src = '/static/icons/' + (disp ? 'toggle_on' : 'toggle_off') + '.svg';
        } else if (dev) {
          btn.classList.toggle('active', dev.enabled !== false);
          const icon = btn.querySelector('img.icon');
          if (icon) icon.src = '/static/icons/' + (dev.enabled !== false ? 'toggle_on' : 'toggle_off') + '.svg';
        }
      }
    });
  }

  showSensorError(iface, pin) {
    const cards = this.gridEl ? this.gridEl.querySelectorAll(`.device-card[data-iface='${iface}'][data-pin='${pin}']`) : [];
    cards.forEach(c => {
      const badge = c.querySelector('.sensor-state');
      if (badge) {
        badge.classList.remove('on', 'off');
        badge.classList.add('error');
        badge.innerHTML = "<span class='badge bg-danger'>broken/offline</span>";
      }
    });
  }

  updateCatStatsForDevice(dev) {
    const cats = dev.categories && dev.categories.length ? dev.categories : [];
    cats.forEach(cat => {
      const stat = (this.cache.catStats || []).find(s => s.name === cat);
      if (!stat) return;
      const relays = this.devices.filter(d => d.type === 'relay' && (d.categories || []).includes(cat));
      stat.relay.total = relays.length;
      stat.relay.on = relays.filter(d => d.value).length;
      stat.relay.off = stat.relay.total - stat.relay.on;
      const touches = this.devices.filter(d => (d.type === 'sensor' || d.type === 'touch') && (d.categories || []).includes(cat));
      stat.touch.total = touches.length;
      stat.touch.on = touches.filter(d => d.enabled !== false).length;
      stat.touch.off = stat.touch.total - stat.touch.on;
      this.updateCategoryHeading(cat, stat);
    });
  }

  updateCategoryHeading(cat, stat) {
    const heading = this.gridEl ? this.gridEl.querySelector(`.category-heading[data-cat='${cat}']`) : null;
    if (!heading) return;
    const counts = `<span class='cat-counts'><img class='icon${stat.relay.on ? ' glow' : ''}' src='/static/icons/power_on.svg' alt='relay'><span>${stat.relay.on}/${stat.relay.total}</span><img class='icon ms-2${stat.touch.on ? ' glow' : ''}' src='/static/icons/touch.svg' alt='touch'><span>${stat.touch.on}/${stat.touch.total}</span></span>`;
    const existing = heading.querySelector('.cat-counts');
    if (existing) existing.outerHTML = counts;
    else heading.insertAdjacentHTML('beforeend', counts);
  }


  applySettings() {
    this.populateSettingInputs();
    if (this.allowIpsInput) this.allowIpsInput.value = (this.cache.ipAccess.allow || []).join('\n');
    if (this.blockIpsInput) this.blockIpsInput.value = (this.cache.ipAccess.block || []).join('\n');
  }

  setupSettingInputs() {
    if (!this.settingsForm) return;
    const keys = window.SETTING_INFO ? Object.keys(window.SETTING_INFO) : [];
    const combined = new Set([...GLOBAL_SETTING_KEYS, ...keys]);
    for (const key of combined) {
      const el = this.settingsForm.querySelector(`[data-key="${key}"]`);
      if (el) this.settingInputs[key] = el;
    }
  }

  populateSettingInputs() {
    if (!this.settingInputs) return;
    for (const [key, el] of Object.entries(this.settingInputs)) {
      const def = window.SETTING_INFO[key]?.default;
      const val = this.cache.settings[key];
      if (el.type === 'checkbox') {
        el.checked = val !== undefined
          ? this.coerceBoolean(val)
          : this.coerceBoolean(def);
      } else {
        el.value = val !== undefined ? val : (def ?? '');
      }
    }
  }

  sensorLabel(dev, active) {
    if ((dev.type === 'sensor' || dev.type === 'touch') && dev.enabled === false) return 'Disabled';
    const kind = (dev.sensor_type || '').toLowerCase();
    if (dev.type === 'touch' || kind === 'button') return active ? 'Pressed' : 'Released';
    return active ? 'On' : 'Off';
  }

  getPinPrefix(dev = {}) {
    const iface = dev.interface;
    const ifaceType = this.getInterfaceType(iface);
    if (ifaceType === 'PCA9685') return 'CH';
    if (ifaceType === 'MCP23017' || ifaceType === 'ESP32' || ifaceType === 'GPIO') return 'GPIO';
    if (!ifaceType) {
      if (typeof iface === 'string' && iface.toLowerCase().includes('gpio')) return 'GPIO';
      return 'GPIO';
    }
    return 'GPIO';
  }

  primaryPinLabel(dev = {}) {
    const type = (dev.type || '').toLowerCase();
    if (type === 'i2c' || type === 'servo') return 'SDA';
    if (type === 'spi') return 'MOSI';
    return '';
  }

  formatPinOptionLabel(pin, info = {}) {
    const pinStr = String(pin);
    const rawName = info?.name;
    let displayName = rawName === undefined || rawName === null ? '' : String(rawName).trim();
    if (!displayName) {
      const rawAliases = info?.aliases;
      if (Array.isArray(rawAliases) && rawAliases.length) {
        displayName = String(rawAliases[0] ?? '').trim();
      } else if (rawAliases && typeof rawAliases === 'string') {
        displayName = rawAliases.trim();
      }
    }
    const base = displayName ? `${displayName} (Pin ${pinStr})` : `Pin ${pinStr}`;
    const badges = [];
    if (info?.mode) badges.push(info.mode);
    if (info?.reserved) badges.push('Reserved');
    if (info?.usable === false) badges.push('Blocked');
    return badges.length ? `${base} — ${badges.join(', ')}` : base;
  }

  collectPinEntries(dev = {}) {
    const entries = [];
    const seen = new Set();
    const addEntry = (pin, label) => {
      if (pin === undefined || pin === null) return;
      const pinStr = String(pin).trim();
      if (!pinStr) return;
      const rawLabel = label === undefined || label === null ? '' : String(label).trim();
      const labelStr = rawLabel ? rawLabel.toUpperCase() : '';
      const key = `${pinStr}|${labelStr}`;
      if (seen.has(key)) return;
      seen.add(key);
      entries.push({ pin: pinStr, label: labelStr });
    };

    addEntry(dev.pin, this.primaryPinLabel(dev));
    const extraPins = Array.isArray(dev.pins) ? dev.pins : [];
    extraPins.forEach(p => {
      if (p && typeof p === 'object') addEntry(p.pin, p.label);
      else addEntry(p, '');
    });
    return entries;
  }

  formatDevicePins(dev = {}, { includeInterface = true } = {}) {
    const entries = this.collectPinEntries(dev);
    const isSensorLike = (dev.type === 'sensor' || dev.type === 'touch');
    const forceRearm = isSensorLike && dev.force_rearm;
    const ifaceLabel = includeInterface && dev.interface ? String(dev.interface) : '';
    if (!entries.length) {
      let text = '';
      if (ifaceLabel) text = `(${ifaceLabel})`;
      if (forceRearm) text += `${text ? ' · ' : ''}Force Rearm`;
      return text;
    }
    const prefix = this.getPinPrefix(dev);
    const pinsText = entries.map(e => e.pin).join('/');
    const labelEntries = entries.filter(e => e.label);
    const labelsText = labelEntries.length ? ` (${labelEntries.map(e => e.label).join('/')})` : '';
    let result = `${prefix ? `${prefix} ` : ''}${pinsText}${labelsText}`.trim();
    if (ifaceLabel) {
      result += ` (${ifaceLabel})`;
    }
    if (forceRearm) {
      result += ' · Force Rearm';
    }
    return result;
  }

  handleIntroOverlay() {
    if (!this.introOverlay) return;
    if (this.cache.settings.show_intro === false) {
      this.introOverlay.remove();
    } else {
      setTimeout(() => {
        this.introOverlay.classList.add('hide');
        this.introOverlay.addEventListener('transitionend', () => this.introOverlay.remove(), { once: true });
      }, 2500);
    }
  }

  renderControls(categories) {
    if (!this.categorySelect) return;
    const catSet = new Set(categories.concat(...this.devices.map(d => d.categories || [])));
    const sortedCats = Array.from(catSet).filter(Boolean).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
    const opts = ['<option value="">All</option>'].concat(sortedCats.map(c => `<option>${c}</option>`)).join('');
    this.categorySelect.innerHTML = opts;
  }

  renderGrid() {
    if (!this.gridEl) return;
    const query = (this.searchInput?.value || '').toLowerCase();
    let filtered = this.devices.filter(d => d.name.toLowerCase().includes(query) || (d.categories || []).some(c => c.toLowerCase().includes(query)));
    if (this.categorySelect?.value) filtered = filtered.filter(d => (d.categories || []).includes(this.categorySelect.value));
    filtered.sort((a, b) => (this.sortSelect?.value === 'az') ? a.name.localeCompare(b.name) : a.pin - b.pin);
    console.debug('Rendering', filtered.length, 'devices');

    const groups = {};
    filtered.forEach(d => {
      const cats = (d.categories && d.categories.length) ? d.categories : ['Unused'];
      cats.forEach(c => {
        if (!groups[c]) groups[c] = [];
        groups[c].push(d);
      });
    });

    const frag = document.createDocumentFragment();
    Object.entries(groups).sort(([a],[b]) => a.localeCompare(b)).forEach(([cat, devs]) => {
      const block = document.createElement('div');
      block.className = 'category-block';
      const heading = document.createElement('div');
      const stored = localStorage.getItem('catCollapse_' + cat);
      const collapsed = stored === null ? true : stored === '1';
      heading.className = 'category-heading' + (collapsed ? ' collapsed' : '');
      heading.dataset.cat = cat;
      const stat = (this.cache.catStats || []).find(s => s.name === cat);
      const counts = stat
        ? `<span class='cat-counts'><img class='icon${stat.relay.on ? ' glow' : ''}' src='/static/icons/power_on.svg' alt='relay'><span>${stat.relay.on}/${stat.relay.total}</span><img class='icon ms-2${stat.touch.on ? ' glow' : ''}' src='/static/icons/touch.svg' alt='touch'><span>${stat.touch.on}/${stat.touch.total}</span></span>`
        : '';
      heading.innerHTML =
        `<img class='icon toggle-icon' src='/static/icons/${collapsed?'chevron_right':'expand_more'}.svg'><span>${cat}</span>${counts}<div class='cat-actions ms-auto'><button type='button' class='btn-icon cat-relays-off' title='Relays Off'><img class='icon' src='/static/icons/power_off.svg'></button><button type='button' class='btn-icon cat-relays-on ms-1' title='Relays On'><img class='icon' src='/static/icons/power_on.svg'></button><button type='button' class='btn-icon cat-touch-off ms-1' title='Disable Touch'><img class='icon' src='/static/icons/do_not_touch.svg'></button><button type='button' class='btn-icon cat-touch-on ms-1' title='Enable Touch'><img class='icon' src='/static/icons/touch.svg'></button><button type='button' class='btn-icon cat-strobe ms-1' title='Strobe Relays'><img class='icon' src='/static/icons/bolt.svg'></button></div>`;
      const icon = heading.querySelector('.toggle-icon');
      const relaysBtn = heading.querySelector('.cat-relays-off');
      const relaysOnBtn = heading.querySelector('.cat-relays-on');
      const touchOffBtn = heading.querySelector('.cat-touch-off');
      const touchOnBtn = heading.querySelector('.cat-touch-on');
      const strobeBtn = heading.querySelector('.cat-strobe');
      relaysBtn?.addEventListener('click', (e) => {
        e.stopPropagation();
        this.api.setCategory(cat, 0, false)
          .then(() => { this.showToast('Relays off'); this.loadAll(); });
      });
      relaysOnBtn?.addEventListener('click', (e) => {
        e.stopPropagation();
        this.api.setCategory(cat, 1, false)
          .then(() => { this.showToast('Relays on'); this.loadAll(); });
      });
      touchOffBtn?.addEventListener('click', (e) => {
        e.stopPropagation();
        this.disableTouchCategory(cat);
      });
      touchOnBtn?.addEventListener('click', (e) => {
        e.stopPropagation();
        this.enableTouchCategory(cat);
      });
      strobeBtn?.addEventListener('click', (e) => {
        e.stopPropagation();
        void this.openCategoryModal(cat, { focusStrobe: true });
      });
      heading.addEventListener('click', (e) => {
        if (e.target.closest('.cat-actions')) return;
        const isColl = heading.classList.toggle('collapsed');
        icon.src = '/static/icons/' + (isColl ? 'chevron_right' : 'expand_more') + '.svg';
        grid.classList.toggle('open', !isColl);
        localStorage.setItem('catCollapse_' + cat, isColl ? '1' : '');
        if (!isColl) {
          document.querySelectorAll('.category-heading').forEach(h => {
            if (h !== heading && !h.classList.contains('collapsed')) {
              h.classList.add('collapsed');
              const i = h.querySelector('.toggle-icon');
              if (i) i.src = '/static/icons/chevron_right.svg';
              const g = h.nextElementSibling;
              if (g && g.classList.contains('category-grid')) {
                g.classList.remove('open');
              }
              if (h.dataset.cat) localStorage.setItem('catCollapse_' + h.dataset.cat, '1');
            }
          });
        }
      });
      const grid = document.createElement('div');
      grid.className = 'category-grid' + (collapsed ? '' : ' open');
      devs.forEach(d => {
        const disp = this.getDeviceDisplayState(d);
        const row = document.createElement('div');
        row.className = 'device-card';
        row.dataset.pin = d.pin;
        row.dataset.iface = d.interface;
        row.dataset.type = d.type;
        row.dataset.writable = d.can_write ? 'true' : 'false';
        const label = this.sensorLabel(d, disp);
        const meta = this.formatDevicePins(d);
        const allowToggle = d.can_write;
        const control = allowToggle ?
          (d.type === 'relay'
            ? `<button type='button' class='btn-icon device-toggle ${disp?'active':''}' aria-label='Toggle'><img class='icon' src='/static/icons/${disp?'toggle_on':'toggle_off'}.svg'></button>`
            : d.type === 'sensor' || d.type === 'touch'
              ? `<button type='button' class='btn-icon device-toggle ${d.enabled!==false?'active':''}' aria-label='Enable'><img class='icon' src='/static/icons/${d.enabled!==false?'toggle_on':'toggle_off'}.svg'></button>`
              : `<span class='sensor-state ${d.enabled===false?'disabled':(disp?'on':'off')}'><img class='icon' src='/static/icons/${d.enabled===false?'do_not_touch':(disp?'toggle_on':'toggle_off')}.svg'></span>`)
          : `<span class='sensor-state ${d.enabled===false?'disabled':(disp?'on':'off')}'><img class='icon' src='/static/icons/${d.enabled===false?'do_not_touch':(disp?'toggle_on':'toggle_off')}.svg'></span>`;
        const editBtn = IS_ADMIN ? "<button type='button' class='btn btn-sm btn-primary btn-edit'>Edit</button>" : "";
        const metaHtml = meta ? `<div class='device-meta text-end ms-auto'><small class='device-meta-text text-muted'>${meta}</small></div>` : '';
        row.innerHTML = `
          <div class='card device-layout'>
          <div class='top-row d-flex justify-content-between align-items-start'>
              <h3 class='device-name mb-0'>${d.name}</h3>
              <span class='state-dot ${disp?'dot-on':'dot-off'}'></span>
            </div>
            <div class='middle text-center'>
              ${control}
              <div class='sensor-label'>${label}</div>
            </div>
            <div class='bottom-row d-flex align-items-center gap-2 mt-2'>
              ${editBtn}
              ${metaHtml}
            </div>
          </div>`;
        grid.append(row);
      });
      block.append(heading, grid);
      frag.append(block);
    });

    this.gridEl.innerHTML = '';
    this.gridEl.append(frag);
    console.debug('Grid updated');
  }

  scheduleLiveRender() {
    clearTimeout(this.liveTimer);
    this.liveTimer = setTimeout(() => this.renderLiveLists(), LIVE_RENDER_DEBOUNCE_MS);
  }

  renderLiveLists() {
    if (!this.liveRelays) return;
    const groups = { relay: [], sensor: [], touch: [], rfid: [] };
    this.devices.forEach(d => {
      if (!this.isLiveDeviceActive(d)) return;
      if (d.type === 'relay') groups.relay.push(d);
      else if (d.type === 'sensor') groups.sensor.push(d);
      else if (d.type === 'touch') groups.touch.push(d);
      else if (d.type === 'rfid') groups.rfid.push(d);
    });
    this.renderLiveGroup(this.liveRelays, groups.relay);
    this.renderLiveGroup(this.liveSensors, groups.sensor);
    this.renderLiveGroup(this.liveTouch, groups.touch);
    this.renderLiveGroup(this.liveRFID, groups.rfid);
  }

  isLiveDeviceActive(dev) {
    if (!dev) return false;
    if (dev.enabled === false) return false;
    if (dev.type === 'relay') return this.normalizeValue(dev.value) === 1;
    return this.parseBinaryState(dev.value) === true;
  }

  renderLiveGroup(el, arr) {
    if (!el) return;
    el.innerHTML = '';
    if (!arr.length) {
      const li = document.createElement('li');
      li.className = 'list-group-item small text-muted';
      li.textContent = 'No devices';
      el.appendChild(li);
      return;
    }
    arr.forEach(d => {
      const li = document.createElement('li');
      li.className = 'list-group-item';
      li.dataset.iface = d.interface;
      li.dataset.pin = d.pin;
      const isRelay = d.type === 'relay';
      const isOn = isRelay ? this.normalizeValue(d.value) === 1 : this.parseBinaryState(d.value);
      const statusLabel = this.sensorLabel(d, isOn);
      const statusBadgeClass = isOn ? 'bg-success-subtle text-success-emphasis' : 'bg-secondary-subtle text-secondary-emphasis';
      const statusBadge = `<span class='badge rounded-pill ${statusBadgeClass}'>${statusLabel}</span>`;
      const meta = this.formatDevicePins(d);
      const metaHtml = meta ? `<small class='device-pin-meta text-muted'>${meta}</small>` : '';
      if (isRelay && d.can_write) {
        const toggleIcon = isOn ? 'power_off' : 'power_on';
        const toggleLabel = isOn ? 'Turn off' : 'Turn on';
        li.innerHTML = `
          <div class='live-device-row'>
            <div class='live-device-text'>
              <span class='fw-semibold'>${d.name}</span>
              ${metaHtml}
            </div>
            <div class='live-device-actions'>
              ${statusBadge}
              <button type='button' class='btn-icon live-timer' aria-label='Timer'><img class='icon' src='/static/icons/schedule.svg'></button>
              <button type='button' class='btn-icon live-toggle' aria-label='${toggleLabel}' data-next-state='${isOn ? 0 : 1}'><img class='icon' src='/static/icons/${toggleIcon}.svg'></button>
            </div>
          </div>`;
      } else {
        li.innerHTML = `
          <div class='live-device-row'>
            <div class='live-device-text'>
              <span>${d.name}</span>
              ${metaHtml}
            </div>
            <div class='live-device-actions'>
              ${statusBadge}
            </div>
          </div>`;
      }
      if (meta) li.title = meta;
      el.appendChild(li);
    });
  }

  populateTimerDevices() {
    if (!this.timerDevice) return;
    const relays = this.devices
      .filter(d => d.type === 'relay' && d.can_write)
      .sort((a, b) => a.name.localeCompare(b.name));
    this.timerDevice.innerHTML = relays.map(r => {
      const meta = this.formatDevicePins(r);
      const text = meta ? `${r.name} — ${meta}` : r.name;
      return `<option value="${r.interface}:${r.pin}">${text}</option>`;
    }).join('');
  }

  connectSSE(delay = 0) {
    if (this.sse) this.sse.close();
    const connect = () => {
      //console.debug('Connecting to SSE');
      const src = new EventSource(this.api.endpoints.sse);
      this.sse = src;
      src.onopen = () => {
        console.info('SSE connection established');
        this.sseDelay = 1000;
        this.sseAttempts = 0;
      };
      src.addEventListener('heartbeat', () => {
        //console.debug('SSE heartbeat');
      });
    src.addEventListener('change', e => {
      //console.debug('SSE change', e.data);
      let payload;
      try {
        payload = JSON.parse(e.data);
      } catch (err) {
        console.error('Invalid SSE change payload', err, e.data);
        return;
      }
      const { interface: iface, pin, value, enabled } = payload || {};
      if (!iface || pin === undefined) return;
      if (value === undefined && enabled === undefined) return;
      if (!this.shouldAcceptIncomingDeviceEvent(iface, pin, payload)) return;
      const current = this.findDevice(iface, pin);
      const nextValue = value === undefined ? current?.value : value;
      const dev = this.syncDeviceState(iface, pin, nextValue, { enabled, remote: true });
      const selector = this.deviceSelector(iface, pin);
      const card = this.gridEl ? this.gridEl.querySelector(selector) : null;
      if (card) this.applyState(card, nextValue, dev);
    });
    src.addEventListener('timer', e => {
      //console.debug('SSE timer', e.data);
      try {
        const nextTimers = JSON.parse(e.data);
        this.timers = nextTimers && typeof nextTimers === 'object' ? nextTimers : {};
        this.renderTimers();
      } catch (err) {
        console.error('Invalid SSE timer payload', err, e.data);
      }
    });
    src.addEventListener('lock', e => {
      //console.debug('SSE lock', e.data);
      try {
        const nextLocks = JSON.parse(e.data);
        this.locks = nextLocks && typeof nextLocks === 'object' ? nextLocks : {};
      } catch (err) {
        console.error('Invalid SSE lock payload', err, e.data);
        this.locks = {};
      }
      this.renderLocks();
    });
    src.addEventListener('snapshot', e => {
      //console.debug('SSE snapshot', e.data);
      let snap;
      try {
        snap = JSON.parse(e.data);
      } catch (err) {
        console.error('Invalid SSE snapshot payload', err, e.data);
        return;
      }
      if (!Array.isArray(snap)) return;
      let updated = false;
      snap.forEach((entry) => {
        const { interface: iface, pin, value, enabled } = entry || {};
        if (!iface || pin === undefined) return;
        const authoritative = entry && entry.authoritative === true;
        if (!this.shouldAcceptIncomingDeviceEvent(iface, pin, entry, { authoritative })) return;
        const current = this.findDevice(iface, pin);
        const nextValue = value === undefined ? current?.value : value;
        const dev = this.syncDeviceState(iface, pin, nextValue, { schedule: false, enabled, remote: true });
        if (dev) updated = true;
        const selector = this.deviceSelector(iface, pin);
        const card = this.gridEl ? this.gridEl.querySelector(selector) : null;
        if (card) {
          this.applyState(card, nextValue, dev);
        }
      });
      if (snap.length && !updated) {
        updated = true;
      }
      if (updated) this.scheduleLiveRender();
    });
    src.addEventListener('asr', e => {
      //console.debug('SSE asr', e.data);
      const data = JSON.parse(e.data);
      this.showToast('Heard: ' + data.text);
    });
    src.addEventListener('error', e => {
      if (e.data) {
        try {
          const { interface: iface, pin } = JSON.parse(e.data);
          this.showSensorError(iface, pin);
        } catch (err) {
          console.error('Invalid error event', err);
        }
      }
    });
    src.addEventListener('device_online', () => {
      //console.debug('SSE device_online');
      clearTimeout(this.sseReloadTimer);
      this.sseReloadTimer = setTimeout(() => this.loadAll(), 500);
    });
      src.onerror = () => {
        console.warn('SSE disconnected');
        src.close();
        this.sseAttempts = (this.sseAttempts || 0) + 1;
        this.sseDelay = Math.min((this.sseDelay || 1000) * 2, 30000);
        //console.debug('Reconnecting SSE in', this.sseDelay);
        if (this.sseAttempts > 3) {
          this.showToast('Connection lost, retrying...');
        }
        setTimeout(() => this.connectSSE(this.sseDelay), this.sseDelay);
      };
    };
    if (delay) {
      //console.debug('Delaying SSE connect by', delay);
      setTimeout(connect, delay);
    } else {
      connect();
    }
  }

  async loadTimers() {
    const requestId = ++this.loadTimersRequestId;
    try {
      const timers = await this.api.listTimers();
      if (requestId !== this.loadTimersRequestId) return;
      this.timers = timers;
      this.renderTimers();
    } catch (err) {
      console.error('Timers load failed', err);
    }
  }

  async loadLocks() {
    const requestId = ++this.loadLocksRequestId;
    try {
      const locks = await this.api.listLocks();
      if (requestId !== this.loadLocksRequestId) return;
      this.locks = locks;
      this.renderLocks();
    } catch (err) {
      console.error('Locks load failed', err);
    }
  }

  renderTimers() {
    if (!this.sidebarList) return;
    const now = Date.now() / 1000;
    const activeTimers = Object.fromEntries(
      Object.entries(this.timers || {}).filter(([, t]) => t && Number.isFinite(t.end) && t.end > now),
    );
    this.timers = activeTimers;
    this.sidebarList.innerHTML = '';
    Object.entries(activeTimers).forEach(([key, t]) => {
      const [iface, pin] = key.split(':');
      const rem = Math.max(0, t.end - now);
      const pct = Math.max(0, Math.min(100, ((t.end - now) / (t.duration || 1)) * 100));
      const li = document.createElement('li');
      li.dataset.key = key;
      li.className = 'list-group-item';
      const dev = this.findDevice(iface, pin);
      const name = dev?.name || key;
      const meta = dev ? this.formatDevicePins(dev) : `${iface}:${pin}`;
      const metaHtml = meta ? `<small class='device-pin-meta text-muted'>${meta}</small>` : '';
      li.innerHTML = `
        <div class='d-flex justify-content-between align-items-center gap-2 flex-wrap timer-row-header'>
          <div class='live-device-text flex-grow-1'>
            <strong>${name}</strong>
            ${metaHtml}
          </div>
          <button type='button' class='btn btn-sm btn-outline-danger timer-cancel'>Cancel</button>
        </div>
        <div class='progress my-2'>
          <div class='progress-bar' role='progressbar' style='width:${pct}%'></div>
        </div>
        <small class='text-muted'>${Math.ceil(rem/60)}m left</small>`;
      this.sidebarList.append(li);
    });
    if (!Object.keys(activeTimers).length) this.sidebarList.textContent = 'No active timers';
  }

  renderLocks() {
    if (!this.sidebarLockList) return;
    const now = Date.now() / 1000;
    const activeLocks = Object.fromEntries(
      Object.entries(this.locks || {}).filter(([, l]) => l && Number.isFinite(l.until) && l.until > now),
    );
    this.locks = activeLocks;
    this.sidebarLockList.innerHTML = '';
    Object.entries(activeLocks).forEach(([key, lock]) => {
      const [iface, pin] = key.split(':');
      const rem = Math.max(0, lock.until - now);
      const li = document.createElement('li');
      li.dataset.key = key;
      li.className = 'list-group-item';
      const dev = this.findDevice(iface, pin);
      const name = dev?.name || key;
      const meta = dev ? this.formatDevicePins(dev) : `${iface}:${pin}`;
      const source = String(lock.source || 'schedule');
      const metaHtml = meta ? `<small class='device-pin-meta text-muted'>${meta}</small>` : '';
      li.innerHTML = `
        <div class='d-flex justify-content-between align-items-center gap-2 flex-wrap timer-row-header'>
          <div class='live-device-text flex-grow-1'>
            <strong>${name}</strong>
            ${metaHtml}
          </div>
          <button type='button' class='btn btn-sm btn-outline-danger lock-cancel'>Cancel</button>
        </div>
        <small class='text-muted d-block'>Source: ${source}</small>
        <small class='text-muted'>${Math.ceil(rem / 60)}m left</small>`;
      this.sidebarLockList.append(li);
    });
    if (!Object.keys(activeLocks).length) this.sidebarLockList.textContent = 'No active locks';
  }

  async loadTimezones() {
    try {
      this.timezones = await this.api.listTimezones();
      this.populateTimezones();
    } catch (err) {
      console.error('Timezone load failed', err);
    }
  }

  renderScheduleBlocks() {
    if (!this.scheduleBlocks) return;
    this.scheduleBlocks.innerHTML = '';
    const devs = this.devices.filter(d => (d.schedule || []).length);
    devs.forEach(d => {
      const div = document.createElement('div');
      div.className = 'border rounded p-2';
      const title = document.createElement('strong');
      title.textContent = d.name;
      const list = document.createElement('ul');
      list.className = 'list-unstyled mb-0';
      (d.schedule || []).forEach((rule, idx) => {
        const li = document.createElement('li');
        li.className = 'd-flex justify-content-between align-items-center';
        const span = document.createElement('span');
        span.textContent = this.formatSchedule(rule);
        const del = document.createElement('button');
        del.className = 'btn btn-sm btn-outline-danger ms-2';
        del.textContent = 'Delete';
        del.addEventListener('click', () => {
          const newSched = (d.schedule || []).filter((_, i) => i !== idx);
          this.api
            .updateDevice(d.interface, d.pin, { schedule: newSched })
            .then(() => {
              d.schedule = newSched;
              this.renderScheduleBlocks();
              this.showToast('Schedule deleted');
            })
            .catch(err => {
              console.error('Schedule delete failed', err);
              this.showToast('Schedule delete failed');
            });
        });
        li.append(span, del);
        list.append(li);
      });
      div.append(title, list);
      this.scheduleBlocks.append(div);
    });
    if (!this.scheduleBlocks.childElementCount) this.scheduleBlocks.textContent = 'No schedules';
  }

  renderInterfaces() {
    if (!this.ifaceList) return;
    this.ifaceList.innerHTML = '';
    Object.entries(this.interfaces).forEach(([name, cfg]) => {
      const li = document.createElement('li');
      li.className = 'list-group-item d-flex justify-content-between align-items-center';
      const info = document.createElement('div');
      info.className = 'd-flex flex-column';
      const title = document.createElement('div');
      const board = cfg.board ? ` · ${cfg.board}` : '';
      title.textContent = `${name} (${cfg.type}${board})`;
      info.append(title);
      const busDetails = [];
      if (cfg.bus !== undefined && cfg.bus !== null && cfg.bus !== '') {
        busDetails.push(`Bus ${cfg.bus}`);
      }
      if (cfg.address) {
        busDetails.push(`Address ${cfg.address}`);
      }
      if (busDetails.length) {
        const meta = document.createElement('div');
        meta.className = 'small text-muted';
        meta.textContent = busDetails.join(' · ');
        info.append(meta);
      }
      if (this.normalizeInterfaceType(cfg?.type) === 'ESP32') {
        const details = [];
        if (cfg.detected_board) details.push(`Detected: ${cfg.detected_board}`);
        const schemaName = cfg.schema_name || this.cache?.settings?.esp32_schema_assignments?.[name];
        if (schemaName) details.push(`Schema: ${schemaName}`);
        if (cfg.schema_source) details.push(`Source: ${cfg.schema_source}`);
        if (details.length) {
          const meta = document.createElement('div');
          meta.className = 'small text-muted';
          meta.textContent = details.join(' · ');
          info.append(meta);
        }
      }
      const actions = document.createElement('div');
      actions.className = 'd-flex gap-2';
      if (IS_ADMIN && this.ifaceForm) {
        const edit = document.createElement('button');
        edit.type = 'button';
        edit.className = 'btn btn-sm btn-outline-secondary';
        edit.textContent = 'Edit';
        edit.addEventListener('click', () => this.openInterfaceEditor(name, cfg));
        actions.append(edit);
      }
      const del = document.createElement('button');
      del.className = 'btn btn-sm btn-outline-danger';
      del.textContent = 'Delete';
      del.addEventListener('click', () => {
        if (confirm(`Delete interface ${name}?`)) {
          this.api.deleteInterface(name).then(() => this.loadAll());
        }
      });
      actions.append(del);
      li.append(info, actions);
      this.ifaceList.append(li);
    });
  }

  getEsp32Interfaces() {
    return Object.entries(this.interfaces || {}).filter(([, cfg]) => (
      this.normalizeInterfaceType(cfg?.type) === 'ESP32'
    ));
  }

  renderEsp32Tools() {
    const esp32Pairs = this.getEsp32Interfaces().sort((a, b) => a[0].localeCompare(b[0], undefined, { sensitivity: 'base' }));
    const names = esp32Pairs.map(([name]) => name);
    if (this.esp32SchemaSection) {
      this.esp32SchemaSection.classList.toggle('d-none', names.length === 0);
    }

    if (this.esp32RegisterSelect) {
      this.esp32RegisterSelect.innerHTML = '';
      if (!names.length) {
        const opt = document.createElement('option');
        opt.value = '';
        opt.textContent = 'No ESP32 interfaces';
        this.esp32RegisterSelect.append(opt);
        this.esp32RegisterSelect.disabled = true;
        this.toggleFormDisabled(this.esp32RegisterForm, true);
        if (this.esp32RegisterTokenInput) this.esp32RegisterTokenInput.value = '';
        if (this.esp32RegisterIp) this.esp32RegisterIp.value = '';
        if (this.esp32RegisterMacInput) this.esp32RegisterMacInput.value = '';
        this.applyEsp32Status();
        this.setFeedback(this.esp32RegisterFeedback, 'Add an ESP32 interface to manage registration.', 'muted');
      } else {
        names.forEach(name => {
          const opt = document.createElement('option');
          opt.value = name;
          opt.textContent = name;
          this.esp32RegisterSelect.append(opt);
        });
        if (!names.includes(this.esp32RegisterSelect.value)) {
          this.esp32RegisterSelect.value = names[0];
        }
        this.esp32RegisterSelect.disabled = false;
        this.toggleFormDisabled(this.esp32RegisterForm, false);
      }
    }

    if (this.esp32SchemaSelect) {
      this.esp32SchemaSelect.innerHTML = '';
      if (!names.length) {
        const opt = document.createElement('option');
        opt.value = '';
        opt.textContent = 'No ESP32 interfaces';
        this.esp32SchemaSelect.append(opt);
        this.esp32SchemaSelect.disabled = true;
        this.toggleFormDisabled(this.esp32SchemaForm, true);
        if (this.esp32SchemaInput) this.esp32SchemaInput.value = '';
        if (this.esp32SchemaFileInput) this.esp32SchemaFileInput.value = '';
        if (this.esp32SchemaFileInput) this.esp32SchemaFileInput.disabled = true;
        this.setFeedback(this.esp32SchemaFeedback, 'Add an ESP32 interface to send schemas.', 'muted');
      } else {
        names.forEach(name => {
          const opt = document.createElement('option');
          opt.value = name;
          opt.textContent = name;
          this.esp32SchemaSelect.append(opt);
        });
        if (!names.includes(this.esp32SchemaSelect.value)) {
          this.esp32SchemaSelect.value = names[0];
        }
        this.esp32SchemaSelect.disabled = false;
        this.toggleFormDisabled(this.esp32SchemaForm, false);
        if (this.esp32SchemaFileInput) this.esp32SchemaFileInput.disabled = false;
      }
    }

    this.renderEsp32SchemaLibrary();
    this.updateEsp32RegisterDetails();
    this.updateEsp32SchemaPrefill();
  }

  renderEsp32SchemaLibrary() {
    if (!this.esp32SchemaLibrarySelect) return;
    const select = this.esp32SchemaLibrarySelect;
    select.innerHTML = '';
    const builtIn = (this.schemaLibrary || []).filter(s => s.source === 'built-in');
    const saved = (this.schemaLibrary || []).filter(s => s.source !== 'built-in');

    const addGroup = (label, items) => {
      if (!items.length) return;
      const group = document.createElement('optgroup');
      group.label = label;
      items.forEach(entry => {
        const opt = document.createElement('option');
        opt.value = entry.name;
        const parts = [entry.label || entry.name];
        if (entry.board) parts.push(entry.board);
        opt.textContent = parts.join(' — ');
        group.append(opt);
      });
      select.append(group);
    };

    addGroup('Built-in boards', builtIn);
    addGroup('Saved schemas', saved);

    if (!select.options.length) {
      const opt = document.createElement('option');
      opt.value = '';
      opt.textContent = 'No schemas available';
      select.append(opt);
      select.disabled = true;
      this.updateSchemaLibraryMeta();
      return;
    }

    select.disabled = false;
    this.updateSchemaLibraryMeta();
  }

  updateSchemaLibraryMeta(entry = null) {
    if (!this.esp32SchemaLibraryMeta) return;
    if (!entry) {
      this.esp32SchemaLibraryMeta.textContent = 'Pick a board model or saved schema to prefill the editor.';
      return;
    }
    const bits = [entry.board || entry.label || entry.name];
    if (entry.description) bits.push(entry.description);
    this.esp32SchemaLibraryMeta.textContent = bits.filter(Boolean).join(' • ');
  }

  findSchemaEntry(name) {
    return (this.schemaLibrary || []).find(s => s.name === name);
  }

  applySchemaEntryToEditor(entry) {
    if (!entry || !this.esp32SchemaInput) return;
    try {
      this.esp32SchemaInput.value = JSON.stringify(entry.schema, null, 2);
      this.esp32SchemaSource = 'schema library';
      this.updateSchemaLibraryMeta(entry);
      this.setFeedback(this.esp32SchemaFeedback, 'Schema loaded. Review and send to device.', 'success');
    } catch (err) {
      console.error('Failed to apply schema entry', err);
      this.setFeedback(this.esp32SchemaFeedback, 'Could not load selected schema.', 'danger');
    }
  }

  confirmEsp32BoardSelection() {
    const name = this.esp32SchemaSelect?.value;
    if (!name) {
      this.showToast('Select an ESP32 interface');
      this.setFeedback(this.esp32SchemaFeedback, 'Select an ESP32 interface before confirming a board.', 'danger');
      return;
    }
    const entry = this.findSchemaEntry(this.esp32SchemaLibrarySelect?.value);
    if (!entry) {
      this.showToast('Choose a board or schema first');
      this.setFeedback(this.esp32SchemaFeedback, 'Pick a board model to prefill the schema editor.', 'danger');
      return;
    }
    this.applySchemaEntryToEditor(entry);
    if (!this.schemaAssignments) this.schemaAssignments = {};
    this.schemaAssignments[name] = entry.name;
    const boardLabel = entry.board || entry.label || entry.name;
    this.setFeedback(
      this.esp32SchemaFeedback,
      `Confirmed ${boardLabel} for ${name}. Review the schema and send it to apply the correct layout.`,
      'success',
    );
    this.showToast(`Board confirmed for ${name}`);
  }

  updateEsp32RegisterDetails() {
    if (!this.esp32RegisterSelect) return;
    const name = this.esp32RegisterSelect.value;
    const cfg = (this.interfaces || {})[name];
    if (!cfg || this.normalizeInterfaceType(cfg.type) !== 'ESP32') {
      if (this.esp32RegisterTokenInput) this.esp32RegisterTokenInput.value = '';
      if (this.esp32RegisterIp) this.esp32RegisterIp.value = '';
      if (this.esp32RegisterMacInput) this.esp32RegisterMacInput.value = '';
      this.toggleFormDisabled(this.esp32RegisterForm, true);
      this.applyEsp32Status();
      return;
    }
    this.toggleFormDisabled(this.esp32RegisterForm, false);
    if (this.esp32RegisterTokenInput) this.esp32RegisterTokenInput.value = cfg.token || '';
    if (this.esp32RegisterIp) this.esp32RegisterIp.value = cfg.ip || '';
    if (this.esp32RegisterMacInput) this.esp32RegisterMacInput.value = cfg.mac || '';
    this.applyEsp32Status(cfg);
    if (cfg.ip) {
      this.setFeedback(this.esp32RegisterFeedback, `Last known IP: ${cfg.ip}`, 'success');
    } else if (cfg.mac) {
      this.setFeedback(this.esp32RegisterFeedback, 'Waiting for device to report IP address.', 'muted');
    } else if (cfg.token) {
      this.setFeedback(this.esp32RegisterFeedback, 'Flash complete. Waiting for terminal registration script (IP required, MAC optional on first pairing).', 'muted');
    } else {
      this.setFeedback(this.esp32RegisterFeedback, 'Flash the device to generate registration details.', 'muted');
    }
  }

  getEsp32Status(cfg) {
    if (!cfg || this.normalizeInterfaceType(cfg.type) !== 'ESP32') {
      return { label: 'Unavailable', className: 'bg-secondary' };
    }
    if (cfg.token && !cfg.mac) {
      return { label: 'Awaiting registration', className: 'bg-warning text-dark' };
    }
    if (!cfg.mac) {
      return { label: 'Awaiting flash', className: 'bg-secondary' };
    }
    if (!cfg.ip) {
      return { label: 'Awaiting registration', className: 'bg-warning text-dark' };
    }
    const label = 'Registered';
    return { label, className: 'bg-success', title: cfg.ip };
  }

  applyEsp32Status(cfg = null) {
    if (!this.esp32RegisterStatusBadge) return;
    const status = this.getEsp32Status(cfg || undefined);
    this.esp32RegisterStatusBadge.textContent = status.label;
    this.esp32RegisterStatusBadge.className = `badge ${status.className}`;
    if (status.title) {
      this.esp32RegisterStatusBadge.title = `IP: ${status.title}`;
    } else {
      this.esp32RegisterStatusBadge.removeAttribute('title');
    }
  }

  updateEsp32SchemaPrefill() {
    if (!this.esp32SchemaSelect) return;
    const name = this.esp32SchemaSelect.value;
    this.esp32SchemaSource = null;
    const cfg = (this.interfaces || {})[name];
    if (!cfg || this.normalizeInterfaceType(cfg.type) !== 'ESP32') {
      if (this.esp32SchemaInput) this.esp32SchemaInput.value = '';
      this.toggleFormDisabled(this.esp32SchemaForm, true);
      const hasInterfaces = this.getEsp32Interfaces().length > 0;
      const msg = hasInterfaces ? 'Select an ESP32 interface to send schemas.' : 'Add an ESP32 interface to send schemas.';
      this.setFeedback(this.esp32SchemaFeedback, msg, 'muted');
      return;
    }
    if (!cfg.ip) {
      this.toggleFormDisabled(this.esp32SchemaForm, true);
      this.setFeedback(this.esp32SchemaFeedback, 'Register the device before sending a schema.', 'muted');
      if (this.esp32SchemaInput) this.esp32SchemaInput.value = '';
      return;
    }
    this.toggleFormDisabled(this.esp32SchemaForm, false);
    const assignedKey = this.schemaAssignments?.[name];
    if (this.esp32SchemaLibrarySelect) {
      const options = [...this.esp32SchemaLibrarySelect.options].map(o => o.value);
      if (assignedKey && options.includes(assignedKey)) {
        this.esp32SchemaLibrarySelect.value = assignedKey;
      }
      const currentEntry = this.findSchemaEntry(this.esp32SchemaLibrarySelect.value) || this.findSchemaEntry(assignedKey);
      if (currentEntry) this.applySchemaEntryToEditor(currentEntry);
      else this.updateSchemaLibraryMeta();
    }
    const schema = cfg.pin_schema;
    if (this.esp32SchemaInput && (!this.esp32SchemaInput.value || !this.esp32SchemaInput.value.trim())) {
      if (schema && typeof schema === 'object') {
        this.esp32SchemaInput.value = JSON.stringify(schema, null, 2);
      } else if (typeof schema === 'string' && schema.trim()) {
        try {
          const parsed = JSON.parse(schema);
          this.esp32SchemaInput.value = JSON.stringify(parsed, null, 2);
        } catch (_) {
          this.esp32SchemaInput.value = schema;
        }
      } else {
        this.esp32SchemaInput.value = '';
      }
    }
    this.setFeedback(this.esp32SchemaFeedback, 'Edit schema JSON or load from a file, then send it to the device.', 'muted');
  }

  handleSchemaFileChange(event) {
    const file = event?.target?.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const text = typeof reader.result === 'string' ? reader.result : new TextDecoder().decode(reader.result || new ArrayBuffer(0));
      try {
        const parsed = JSON.parse(text);
        if (this.esp32SchemaInput) {
          this.esp32SchemaInput.value = JSON.stringify(parsed, null, 2);
        }
        this.esp32SchemaSource = 'file upload';
        this.setFeedback(this.esp32SchemaFeedback, `Loaded schema from ${file.name}.`, 'success');
      } catch (err) {
        console.error('Schema file parse failed', err);
        this.setFeedback(this.esp32SchemaFeedback, 'Selected file does not contain valid JSON.', 'danger');
        this.showToast('Invalid schema file');
      }
      if (this.esp32SchemaFileInput) this.esp32SchemaFileInput.value = '';
    };
    reader.onerror = () => {
      console.error('Schema file read failed', reader.error);
      this.setFeedback(this.esp32SchemaFeedback, 'Failed to read schema file.', 'danger');
      this.showToast('Schema file read failed');
      if (this.esp32SchemaFileInput) this.esp32SchemaFileInput.value = '';
    };
    reader.readAsText(file);
  }

  openInterfaceEditor(name, cfg = {}) {
    if (!this.ifaceForm) return;
    this.ifaceForm.dataset.mode = 'edit';
    this.ifaceForm.dataset.originalName = name;
    this.ifaceForm.name.value = name;
    if (this.ifaceForm.type) this.ifaceForm.type.value = cfg.type || this.ifaceForm.type.options[0]?.value || '';
    const assign = (field, value) => {
      const el = this.ifaceForm[field];
      if (!el) return;
      el.value = value ?? '';
    };
    assign('bus', cfg.bus ?? '');
    assign('address', cfg.address ?? '');
    assign('mux_interface', cfg.mux_interface ?? '');
    assign('mux_channel', cfg.mux_channel ?? '');
    assign('serial_port', cfg.serial_port ?? '');
    assign('ip', cfg.ip ?? '');
    assign('token', cfg.token ?? '');
    assign('ssid', cfg.ssid ?? '');
    assign('password', cfg.password ?? '');
    if (this.ifaceSubmitBtn) this.ifaceSubmitBtn.textContent = 'Save Changes';
    this.ifaceCancelBtn?.classList.remove('d-none');
    if (this.ifaceForm.type) {
      this.ifaceForm.type.dispatchEvent(new Event('change', { bubbles: true }));
    }
    this.ifaceForm.name.focus();
    this.ifaceForm.name.select();
  }

  resetInterfaceEditor() {
    if (!this.ifaceForm) return;
    this.ifaceForm.reset();
    delete this.ifaceForm.dataset.mode;
    delete this.ifaceForm.dataset.originalName;
    if (this.ifaceSubmitBtn) this.ifaceSubmitBtn.textContent = this.ifaceSubmitDefaultText;
    this.ifaceCancelBtn?.classList.add('d-none');
    if (this.ifaceForm.type) {
      this.ifaceForm.type.dispatchEvent(new Event('change', { bubbles: true }));
    }
  }

  async openEditor(dev, isNew = false) {
    if (!this.deviceForm || !this.modal) {
      console.error('[device-edit-debug] Cannot open editor: form or modal missing', {
        hasDeviceForm: Boolean(this.deviceForm),
        hasModal: Boolean(this.modal),
      });
      return;
    }
    console.debug('[device-edit-debug] Open editor for', dev.pin, dev);
    this.deviceForm.pin.value = isNew ? '' : dev.pin;
    this.deviceForm.dataset.origPin = isNew ? '' : String(dev.pin ?? '');
    this.deviceForm.pin_disp.value = dev.pin ?? '';
    this.deviceForm.pin_disp.disabled = false;
    this.deviceForm.name.value = dev.name || '';
    this.deviceForm.elements.type.value = dev.type || 'relay';
    this.deviceForm.dataset.triggerType = this.deviceForm.elements.type.value;
    const ifaceNames = Object.keys(this.interfaces || {}).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
    this.deviceForm.interface.innerHTML = ifaceNames.map(n => `<option value="${n}">${n}</option>`).join('');
    this.deviceForm.interface.value = dev.interface || ifaceNames[0] || '';
    this.deviceForm.dataset.origInterface = isNew ? '' : (dev.interface || '');
    this.updatePinOptions(dev.pin);
    this.deviceForm.categories.value = (dev.categories || []).join(', ');
    this.cooldownGroupCreatedThisEdit = null;
    this.showCooldownGroupCreate(false);
    this.populateCooldownGroupSelect(dev.cooldown_group ?? '');
    if (this.categoryOptions) {
      const opts = [...new Set(this.devices.flatMap(d => d.categories || []))]
        .filter(Boolean)
        .sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
      this.categoryOptions.innerHTML = opts.map(c => `<option value="${c}">`).join('');
    }
    this.deviceForm.active_low.value = String(dev.active_low ?? false);
    this.deviceForm.debounce.value = dev.debounce ?? '';
    this.deviceForm.touch_sensitivity.value = dev.touch_sensitivity ?? '';
    if (this.deviceForm.sensor_threshold) this.deviceForm.sensor_threshold.value = dev.sensor_threshold ?? '';
    if (this.deviceForm.touch_on_threshold) this.deviceForm.touch_on_threshold.value = dev.touch_on_threshold ?? '';
    if (this.deviceForm.touch_off_threshold) this.deviceForm.touch_off_threshold.value = dev.touch_off_threshold ?? '';
    if (this.strobeRateInput) {
      const rate = dev.strobe_rate;
      this.strobeRateInput.value = rate ?? '';
    }
    if (this.strobeToggle) {
      this.strobeToggle.checked = !!dev.strobe_enabled;
    }
    if (this.autoOffMsInput) {
      this.autoOffMsInput.value = dev.auto_off_ms ?? '';
    }
    if (this.autoOffToggle) {
      this.autoOffToggle.checked = !!dev.auto_off_enabled;
    }
    if (this.deviceForm.use_ema) this.deviceForm.use_ema.checked = !!dev.use_ema;
    if (this.deviceForm.force_rearm) {
      const enabled = dev.force_rearm ?? false;
      this.deviceForm.force_rearm.checked = !!enabled;
    }
    if (this.deviceForm.pull) this.deviceForm.pull.value = dev.pull ?? 'up';
    if (this.deviceForm.pins) {
      const sel = (dev.pins || []).map(p => String(typeof p === 'object' ? p.pin : p));
      [...this.deviceForm.pins.options].forEach(o => {
        o.selected = sel.includes(o.value);
      });
    }
    this.deviceForm.analog_level && (this.deviceForm.analog_level.value = dev.analog_level ?? dev.value ?? '');
    this.deviceForm.sda && (this.deviceForm.sda.value = (
      dev.type === 'i2c' || dev.type === 'servo' || dev.type === 'motor_board'
    ) ? (dev.pin ?? '') : '');
    this.deviceForm.mosi && (this.deviceForm.mosi.value = dev.type === 'spi' ? (dev.pin ?? '') : '');
    const pinMap = new Map();
    (dev.pins || []).forEach(p => {
      if (p && typeof p === 'object' && p.label) {
        pinMap.set(p.label.toLowerCase(), p.pin);
      }
    });
    if (this.deviceForm.scl) this.deviceForm.scl.value = pinMap.get('scl') ?? '';
    if (this.deviceForm.miso) this.deviceForm.miso.value = pinMap.get('miso') ?? '';
    if (this.deviceForm.sck) this.deviceForm.sck.value = pinMap.get('sck') ?? '';
    if (this.deviceForm.servo_channel) this.deviceForm.servo_channel.value = dev.servo_channel ?? '';
    if (this.deviceForm.servo_angle) this.deviceForm.servo_angle.value = dev.servo_angle ?? '';
    if (this.deviceForm.servo_duty) this.deviceForm.servo_duty.value = dev.servo_duty ?? '';
    this.scheduleRules = isNew ? [] : [...(dev.schedule || [])];
    this.renderSchedules();
    if (this.schedMode) this.schedMode.value = 'recurring';
    if (this.schedDate) this.schedDate.value = '';
    if (this.schedPersist) this.schedPersist.checked = false;
    if (this.schedEnd) { this.schedEnd.value = ''; this.schedEnd.classList.add('d-none'); }
    this.updateScheduleModeUi();
    const shortTriggerPayload = this.getCooldownMirroredTriggerPayload(dev);
    const shortSelPromise = this.populateShortSel(shortTriggerPayload, { refresh: true, deviceType: dev.type }).catch(err => {
      console.error('[device-edit-debug] Failed to load short trigger options', {
        pin: dev.pin,
        interface: dev.interface,
        err,
      });
    });
    this.toggleAdvancedFields();
    this.syncStrobeControls({ allow: (dev.type || 'relay') === 'relay' });
    this.deviceDeleteBtn.classList.toggle('d-none', isNew);
    this.modal = this.getDeviceModalInstance();
    await this.showModalSafely(this.modal);
    await shortSelPromise;
  }

  getCooldownMirroredTriggerPayload(dev) {
    const cloneEntry = (entry) => {
      if (entry && typeof entry === 'object' && !Array.isArray(entry)) {
        return { ...entry };
      }
      return entry;
    };
    const asList = (entries) => (Array.isArray(entries) ? entries.map(cloneEntry) : []);
    const dedupe = (entries) => {
      const out = [];
      const seen = new Set();
      entries.forEach((entry) => {
        const key = typeof entry === 'string'
          ? `str:${entry}`
          : `obj:${JSON.stringify(entry)}`;
        if (seen.has(key)) return;
        seen.add(key);
        out.push(entry);
      });
      return out;
    };

    const payload = {
      base: asList(dev.short_triggers),
      on: Array.isArray(dev.short_triggers_on) ? asList(dev.short_triggers_on) : undefined,
      off: Array.isArray(dev.short_triggers_off) ? asList(dev.short_triggers_off) : undefined,
    };
    const groupKey = this.getCooldownGroupKey(dev.cooldown_group);
    if (!groupKey || !Array.isArray(this.devices) || !this.devices.length) {
      return payload;
    }

    this.devices.forEach((candidate) => {
      if (!candidate || candidate === dev) return;
      if (candidate.type !== 'sensor' && candidate.type !== 'touch') return;
      if (candidate.enabled === false) return;
      if (this.getCooldownGroupKey(candidate.cooldown_group) !== groupKey) return;
      payload.base = payload.base.concat(asList(candidate.short_triggers));
      if (dev.type === 'sensor') {
        payload.on = (Array.isArray(payload.on) ? payload.on : asList(dev.short_triggers)).concat(
          asList(candidate.short_triggers_on)
        );
        payload.off = (Array.isArray(payload.off) ? payload.off : []).concat(asList(candidate.short_triggers_off));
      }
    });

    payload.base = dedupe(payload.base);
    if (Array.isArray(payload.on)) payload.on = dedupe(payload.on);
    if (Array.isArray(payload.off)) payload.off = dedupe(payload.off);
    return payload;
  }

  toggleAdvancedFields() {
    const t = this.deviceForm.elements.type.value;
    const iface = this.deviceForm.interface.value;
    const ifaceData = this.interfaces[iface] || {};
    const ifaceType = this.normalizeInterfaceType(ifaceData?.type);
    const hasI2cPair = Boolean(this.deviceForm.sda?.value && this.deviceForm.scl?.value);
    const showTrig = t !== 'relay' && this.trigWrap;
    const showSensorSettings = (t === 'touch' || t === 'sensor') && this.touchWrap;
    const showPull = (t === 'touch' || t === 'sensor') && this.pullWrap;
    const showCooldown = (t === 'touch' || t === 'sensor') && this.cooldownGroupWrap;
    const showForceRearm = (t === 'touch' || t === 'sensor') && this.forceRearmWrap;
    let showMulti = MULTI_PIN_TYPES.includes(t) && (t !== 'rfid' || ifaceType === 'ESP32') && this.multiPinsWrap;
    if (t === 'motor_board') {
      showMulti = showMulti && hasI2cPair;
    }
    const showAnalog = t === 'analog' && this.analogWrap;
    const showI2c = (t === 'i2c' || t === 'servo' || t === 'motor_board') && this.i2cWrap;
    const showSpi = t === 'spi' && this.spiWrap;
    const showServo = t === 'servo' && this.servoWrap;
    const showStrobe = t === 'relay';
    if (this.trigWrap) this.trigWrap.classList.toggle('d-none', !showTrig);
    if (this.touchWrap) this.touchWrap.classList.toggle('d-none', !showSensorSettings);
    this.updateSensorFieldVisibility(t);
    if (this.pullWrap) this.pullWrap.classList.toggle('d-none', !showPull);
    if (this.cooldownGroupWrap) this.cooldownGroupWrap.classList.toggle('d-none', !showCooldown);
    if (!showCooldown) this.showCooldownGroupCreate(false);
    if (this.forceRearmWrap) this.forceRearmWrap.classList.toggle('d-none', !showForceRearm);
    if (this.multiPinsWrap) this.multiPinsWrap.classList.toggle('d-none', !showMulti);
    if (this.analogWrap) this.analogWrap.classList.toggle('d-none', !showAnalog);
    if (this.i2cWrap) this.i2cWrap.classList.toggle('d-none', !showI2c);
    if (this.spiWrap) this.spiWrap.classList.toggle('d-none', !showSpi);
    if (this.servoWrap) this.servoWrap.classList.toggle('d-none', !showServo);
    if (this.strobeToggleWrap) this.strobeToggleWrap.classList.toggle('d-none', !showStrobe);
    if (this.autoOffWrap) this.autoOffWrap.classList.toggle('d-none', !showStrobe);
    this.syncStrobeControls({ allow: showStrobe });
    this.syncAutoOffControls({ allow: showStrobe });
    this.updateI2cOptionsVisibility();
    if (this.deviceForm.pin_disp) {
      this.deviceForm.pin_disp.readOnly = t === 'motor_board';
    }
  }

  getStrobeBounds() {
    if (!this.deviceForm) {
      return { min: 0, max: Number.POSITIVE_INFINITY, minLabel: '0', maxLabel: '∞' };
    }
    const minAttr = this.deviceForm.dataset?.strobeMin;
    const maxAttr = this.deviceForm.dataset?.strobeMax;
    const parsedMin = parseFloat(minAttr);
    const parsedMax = parseFloat(maxAttr);
    const minValid = Number.isFinite(parsedMin);
    const maxValid = Number.isFinite(parsedMax);
    return {
      min: minValid ? parsedMin : 0,
      max: maxValid ? parsedMax : Number.POSITIVE_INFINITY,
      minLabel: minAttr ?? (minValid ? String(parsedMin) : '0'),
      maxLabel: maxAttr ?? (maxValid ? String(parsedMax) : '∞'),
    };
  }

  syncStrobeControls(options = {}) {
    const allow = options.allow !== undefined ? !!options.allow : true;
    if (!this.strobeToggle || !this.strobeRateInput) return;
    this.strobeToggle.disabled = !allow;
    if (!allow) {
      this.strobeToggle.checked = false;
      this.strobeRateInput.value = '';
    }
    const enabled = allow && this.strobeToggle.checked;
    this.strobeRateInput.disabled = !enabled;
    this.strobeRateInput.required = enabled;
    if (this.strobeRateWrap) {
      const shouldShowRate = enabled && allow;
      this.strobeRateWrap.classList.toggle('d-none', !shouldShowRate);
    }
  }

  syncAutoOffControls(options = {}) {
    const allow = options.allow !== undefined ? !!options.allow : true;
    if (!this.autoOffToggle || !this.autoOffMsInput) return;
    this.autoOffToggle.disabled = !allow;
    if (!allow) {
      this.autoOffToggle.checked = false;
      this.autoOffMsInput.value = '';
    }
    const enabled = allow && this.autoOffToggle.checked;
    this.autoOffMsInput.disabled = !enabled;
    this.autoOffMsInput.required = enabled;
    if (this.autoOffMsWrap) this.autoOffMsWrap.classList.toggle('d-none', !enabled);
  }

  shouldWarnStrobeOnClose() {
    if (!this.strobeToggle || !this.deviceForm) return false;
    if (this.strobeToggleWrap?.classList.contains('d-none')) return false;
    const typeValue = this.deviceForm.elements?.type?.value;
    if (typeValue !== 'relay') return false;
    return !!this.strobeToggle.checked;
  }

  updateSensorFieldVisibility(type) {
    if (!this.sensorFieldGroups?.length) return;
    const activeType = type === 'touch' ? 'touch' : (type === 'sensor' ? 'sensor' : '');
    this.sensorFieldGroups.forEach(el => {
      const types = (el.dataset.sensorTypes || '')
        .split(/\s+/)
        .map(t => t.trim())
        .filter(Boolean);
      const shouldShow = activeType && types.includes(activeType);
      el.classList.toggle('d-none', !shouldShow);
    });
  }

  updateI2cOptionsVisibility() {
    if (!this.deviceForm || !this.i2cOptionsWrap) return;
    const type = this.deviceForm.elements?.type?.value;
    const iface = this.deviceForm.interface?.value || '';
    const sda = this.deviceForm.sda?.value || '';
    const scl = this.deviceForm.scl?.value || '';
    const isMotorBoard = type === 'motor_board';
    const isI2c = type === 'i2c' || isMotorBoard;
    const hasPins = sda !== '' && scl !== '';
    this.i2cOptionsWrap.classList.toggle('d-none', !isI2c);
    if (this.i2cSummary) {
      if (isI2c && hasPins) {
        const pinsSummary = this.formatDevicePins({ interface: iface, type, pin: sda, pins: [{ pin: scl, label: 'scl' }] }, { includeInterface: false });
        const intro = isMotorBoard ? `Motor board bus on ${iface}` : `Interface ${iface}`;
        this.i2cSummary.textContent = pinsSummary ? `${intro} — ${pinsSummary}` : intro;
      } else if (isI2c) {
        const prompt = isMotorBoard
          ? 'Select SDA and SCL before assigning motor channels.'
          : 'Select SDA and SCL pins to update the summary.';
        this.i2cSummary.textContent = prompt;
      } else {
        this.i2cSummary.textContent = '';
      }
    }
  }

  mergeCaps(existingCaps = [], extraCaps = []) {
    const merged = [];
    const seenStrings = new Set();
    const add = (cap) => {
      if (cap === undefined || cap === null) return;
      if (typeof cap === 'string') {
        const trimmed = cap.trim();
        if (!trimmed) return;
        const upper = trimmed.toUpperCase();
        if (seenStrings.has(upper)) return;
        seenStrings.add(upper);
        merged.push(upper);
        return;
      }
      if (typeof cap === 'object') {
        const copy = { ...cap };
        if (copy.name !== undefined) copy.name = String(copy.name).trim();
        if (copy.cap !== undefined) copy.cap = String(copy.cap).trim();
        if (copy.role !== undefined) copy.role = String(copy.role).trim();
        if (copy.type !== undefined) copy.type = String(copy.type).trim();
        merged.push(copy);
        return;
      }
      const str = String(cap).trim();
      if (!str) return;
      const upper = str.toUpperCase();
      if (seenStrings.has(upper)) return;
      seenStrings.add(upper);
      merged.push(upper);
    };
    (Array.isArray(existingCaps) ? existingCaps : [existingCaps]).forEach(add);
    (Array.isArray(extraCaps) ? extraCaps : [extraCaps]).forEach(add);
    return merged;
  }

  clonePinInfo(info = {}) {
    const clone = { ...info };
    if (Array.isArray(info.caps)) {
      clone.caps = this.mergeCaps([], info.caps);
    }
    if (Array.isArray(info.aliases)) {
      clone.aliases = info.aliases.slice();
    }
    return clone;
  }

  normalizeAliasList(values) {
    if (values === undefined || values === null) return [];
    const arr = Array.isArray(values) ? values : [values];
    const seen = new Set();
    const result = [];
    arr.forEach(value => {
      if (value === undefined || value === null) return;
      const str = String(value).trim();
      if (!str || seen.has(str)) return;
      seen.add(str);
      result.push(str);
    });
    return result;
  }

  normalizePinSchema(schema) {
    if (!schema || typeof schema !== 'object') return null;
    const coercePin = (value) => {
      if (value === undefined || value === null) return '';
      if (typeof value === 'number' && Number.isFinite(value)) return String(value);
      const str = String(value).trim();
      if (!str) return '';
      if (/^0x[0-9a-f]+$/i.test(str)) {
        const parsed = Number.parseInt(str, 16);
        if (Number.isFinite(parsed)) return String(parsed);
      }
      return str;
    };
    const toSet = (values) => {
      const set = new Set();
      if (values === undefined || values === null) return set;
      const arr = Array.isArray(values) ? values : [values];
      arr.forEach(value => {
        const pin = coercePin(value);
        if (pin) set.add(pin);
      });
      return set;
    };
    const normalizeEntry = (entry) => {
      if (entry === undefined || entry === null) return {};
      if (typeof entry === 'string') {
        const name = entry.trim();
        return name ? { name } : {};
      }
      if (Array.isArray(entry)) {
        const caps = this.mergeCaps([], entry);
        return caps.length ? { caps } : {};
      }
      if (typeof entry !== 'object') {
        const caps = this.mergeCaps([], [entry]);
        return caps.length ? { caps } : {};
      }
      const copy = { ...entry };
      delete copy.pin;
      delete copy.number;
      delete copy.index;
      delete copy.gpio;
      if ((copy.name === undefined || copy.name === null) && copy.label) {
        copy.name = copy.label;
      }
      if ((copy.name === undefined || copy.name === null) && copy.display_name) {
        copy.name = copy.display_name;
      }
      const aliasesSrc = copy.aliases ?? copy.alias ?? copy.labels;
      const descriptionSrc = copy.description ?? copy.note ?? copy.notes;
      const warnSrc = copy.warn ?? copy.warning;
      const capsSrc = copy.caps ?? copy.capabilities ?? copy.roles;
      const info = {};
      if (capsSrc !== undefined) {
        const capsArr = Array.isArray(capsSrc) ? capsSrc : [capsSrc];
        const caps = this.mergeCaps([], capsArr);
        if (caps.length) info.caps = caps;
      }
      if (copy.name !== undefined) {
        const name = String(copy.name).trim();
        if (name) info.name = name;
      }
      const aliases = this.normalizeAliasList(aliasesSrc);
      if (aliases.length) info.aliases = aliases;
      if (descriptionSrc !== undefined) {
        const desc = String(descriptionSrc).trim();
        if (desc) info.description = desc;
      }
      if (warnSrc !== undefined) {
        const warn = String(warnSrc).trim();
        if (warn) info.warn = warn;
      }
      if (copy.usable !== undefined) info.usable = Boolean(copy.usable);
      if (copy.reserved !== undefined) info.reserved = Boolean(copy.reserved);
      if (copy.output !== undefined) info.output = Boolean(copy.output);
      if (copy.mode !== undefined) {
        const mode = String(copy.mode).trim();
        if (mode) info.mode = mode;
      }
      if (info.caps) {
        const hasInputOnly = info.caps.some(cap => String(cap).toUpperCase() === 'INPUT_ONLY');
        if (hasInputOnly) info.output = false;
      }
      Object.entries(copy).forEach(([key, value]) => {
        if (value === undefined) return;
        if (['caps', 'capabilities', 'roles', 'name', 'label', 'display_name', 'aliases', 'alias', 'labels', 'description', 'note', 'notes', 'warn', 'warning', 'usable', 'reserved', 'output', 'mode'].includes(key)) {
          return;
        }
        info[key] = value;
      });
      if (info.caps) info.caps = this.mergeCaps([], info.caps);
      if (info.aliases) info.aliases = this.normalizeAliasList(info.aliases);
      return info;
    };
    const pins = new Map();
    const usablePins = toSet(schema.usable_pins ?? schema.usablePins ?? schema.allowed_pins ?? schema.allowedPins);
    const forbiddenPins = toSet(schema.forbidden_pins ?? schema.forbiddenPins ?? schema.blocked_pins ?? schema.blockedPins);
    const reservedPins = toSet(schema.reserved_pins ?? schema.reservedPins);
    const rawPins = Array.isArray(schema)
      ? schema
      : (schema.pins ?? schema.pin_map ?? schema.pinMap);
    const addEntry = (pinValue, entry) => {
      const pin = coercePin(pinValue);
      if (!pin) return;
      const info = normalizeEntry(entry);
      if (reservedPins.has(pin) && info.reserved === undefined) info.reserved = true;
      pins.set(pin, info);
    };
    if (Array.isArray(rawPins)) {
      rawPins.forEach(item => {
        if (!item || typeof item !== 'object') return;
        const pinValue = item.pin ?? item.number ?? item.index ?? item.gpio ?? item.id;
        addEntry(pinValue, item);
      });
    } else if (rawPins && typeof rawPins === 'object') {
      Object.entries(rawPins).forEach(([pinValue, entry]) => addEntry(pinValue, entry));
    }
    reservedPins.forEach(pin => {
      if (!pins.has(pin)) pins.set(pin, { reserved: true });
    });
    return { pins, usablePins, forbiddenPins, reservedPins };
  }

  applyPinSchema(ifaceType, ifaceData, baseMap) {
    if (this.normalizeInterfaceType(ifaceType) !== 'ESP32') return baseMap;
    if (!ifaceData || ifaceData.pin_schema === undefined || ifaceData.pin_schema === null) return baseMap;
    let schema = ifaceData.pin_schema;
    if (typeof schema === 'string') {
      try {
        schema = JSON.parse(schema);
      } catch (err) {
        console.warn('Failed to parse pin_schema for interface', ifaceData, err);
        return baseMap;
      }
    }
    const normalized = this.normalizePinSchema(schema);
    if (!normalized) return baseMap;
    const { pins: schemaPins, usablePins, forbiddenPins, reservedPins } = normalized;
    const baseEntries = baseMap && typeof baseMap === 'object' ? baseMap : {};
    const candidatePins = new Set([
      ...Object.keys(baseEntries),
      ...schemaPins.keys(),
      ...usablePins,
      ...forbiddenPins,
      ...reservedPins,
    ]);
    if (!candidatePins.size) return baseMap;
    let changed = false;
    const result = {};
    candidatePins.forEach(pin => {
      if (!pin) return;
      const baseInfo = baseEntries[pin];
      const schemaInfoRaw = schemaPins.get(pin);
      const schemaInfo = schemaInfoRaw ? { ...schemaInfoRaw } : null;
      if (!baseInfo && !schemaInfo) return;
      const merged = baseInfo ? this.clonePinInfo(baseInfo) : {};
      if (schemaInfo) {
        if (schemaInfo.caps) {
          merged.caps = this.mergeCaps(merged.caps, schemaInfo.caps);
          delete schemaInfo.caps;
        }
        if (schemaInfo.name !== undefined) {
          const name = String(schemaInfo.name).trim();
          if (name) merged.name = name;
          else delete merged.name;
          delete schemaInfo.name;
        }
        if (schemaInfo.description !== undefined) {
          const desc = String(schemaInfo.description).trim();
          if (desc) merged.description = desc;
          else delete merged.description;
          delete schemaInfo.description;
        }
        if (schemaInfo.warn !== undefined) {
          const warn = String(schemaInfo.warn).trim();
          if (warn) merged.warn = warn;
          else delete merged.warn;
          delete schemaInfo.warn;
        }
        if (schemaInfo.mode !== undefined) {
          const mode = String(schemaInfo.mode).trim();
          if (mode) merged.mode = mode;
          else delete merged.mode;
          delete schemaInfo.mode;
        }
        if (Object.prototype.hasOwnProperty.call(schemaInfo, 'output')) {
          merged.output = Boolean(schemaInfo.output);
          delete schemaInfo.output;
        }
        if (Object.prototype.hasOwnProperty.call(schemaInfo, 'reserved')) {
          merged.reserved = Boolean(schemaInfo.reserved);
          delete schemaInfo.reserved;
        }
        if (Object.prototype.hasOwnProperty.call(schemaInfo, 'usable')) {
          merged.usable = Boolean(schemaInfo.usable);
          delete schemaInfo.usable;
        }
        if (Object.prototype.hasOwnProperty.call(schemaInfo, 'aliases')) {
          const schemaAliases = this.normalizeAliasList(schemaInfo.aliases);
          if (schemaAliases.length) {
            const baseAliases = Array.isArray(merged.aliases) ? merged.aliases : [];
            merged.aliases = this.normalizeAliasList([...schemaAliases, ...baseAliases]);
          } else {
            delete merged.aliases;
          }
          delete schemaInfo.aliases;
        } else if (Array.isArray(merged.aliases)) {
          const aliases = this.normalizeAliasList(merged.aliases);
          if (aliases.length) merged.aliases = aliases;
          else delete merged.aliases;
        }
        Object.entries(schemaInfo).forEach(([key, value]) => {
          if (value === undefined) return;
          merged[key] = value;
        });
      } else if (Array.isArray(merged.aliases)) {
        const aliases = this.normalizeAliasList(merged.aliases);
        if (aliases.length) merged.aliases = aliases;
        else delete merged.aliases;
      }
      if (reservedPins.has(pin) && merged.reserved === undefined) {
        merged.reserved = true;
      }
      const allowedByUsable = !usablePins.size || usablePins.has(pin);
      const isForbidden = forbiddenPins.has(pin);
      if (merged.usable === undefined && baseInfo && baseInfo.usable !== undefined) {
        merged.usable = baseInfo.usable;
      }
      if (usablePins.size) {
        merged.usable = allowedByUsable;
      }
      if (isForbidden) {
        merged.usable = false;
      }
      if (merged.usable === undefined) merged.usable = true;
      if (merged.output === undefined) {
        if (baseInfo && baseInfo.output !== undefined) {
          merged.output = baseInfo.output;
        } else if (Array.isArray(merged.caps)) {
          const hasInputOnly = merged.caps.some(cap => typeof cap === 'string' && cap.toUpperCase() === 'INPUT_ONLY');
          merged.output = !hasInputOnly;
        }
      } else if (Array.isArray(merged.caps)) {
        const hasInputOnly = merged.caps.some(cap => typeof cap === 'string' && cap.toUpperCase() === 'INPUT_ONLY');
        if (hasInputOnly) merged.output = false;
      }
      result[pin] = merged;
      if (!changed) {
        const baseSerialized = JSON.stringify(baseInfo || {});
        const mergedSerialized = JSON.stringify(merged || {});
        if (baseSerialized !== mergedSerialized) changed = true;
      }
    });
    if (!changed) return baseMap;
    return result;
  }

  async getPinMap(ifaceType, ifaceData = null) {
    const key = this.normalizeInterfaceType(ifaceType);
    if (!key) return null;
    if (!this.pinMaps[key]) {
      try {
        const raw = await this.api.listPins(key);
        this.pinMaps[key] = Object.fromEntries(
          Object.entries(raw || {}).map(([pin, info]) => {
            const rawInfo = Array.isArray(info) ? { caps: info } : (info || {});
            const caps = rawInfo.caps || [];
            const hasInputOnly = caps.some(c => String(c).toUpperCase() === 'INPUT_ONLY');
            const mode = rawInfo.mode;
            const reserved = Boolean(rawInfo.reserved);
            const usable = rawInfo.usable !== undefined
              ? (rawInfo.usable || reserved)
              : true;
            const output = rawInfo.output !== undefined
              ? (!hasInputOnly && rawInfo.output)
              : (ifaceType === 'ESP32' ? !hasInputOnly : caps.includes('OUT'));
            return [
              pin,
              {
                ...rawInfo,
                caps,
                mode,
                usable,
                reserved,
                output,
              },
            ];
          }),
        );
      } catch (e) {
        console.error('Failed to load pin map', key, e);
        return null;
      }
    }
    if (key === 'ESP32') this.pinMaps.ESP32 = this.pinMaps[key];
    const baseMap = this.pinMaps[key];
    const decorated = this.applyPinSchema(key, ifaceData, baseMap);
    return decorated;
  }

  async updatePinOptions(selected) {
    if (!this.deviceForm || !this.pinList) return;
    const iface = this.deviceForm.interface.value;
    const ifaceData = this.interfaces[iface] || {};
    const ifaceType = this.normalizeInterfaceType(ifaceData?.type);
    const typeSel = this.deviceForm.elements.type;
    let devType = typeSel.value;
    let isMotorBoard = devType === 'motor_board';
    const currentType = devType;
    if (!this._baseTypeOpts) {
      this._baseTypeOpts = Array.from(typeSel.options).map(o => ({ value: o.value, text: o.textContent }));
    }
    const outputRequiredTypes = new Set(['relay', 'dht22', 'rfid', 'servo', 'motor_board']);
    const pinMap = await this.getPinMap(ifaceType, ifaceData);
    this.currentPinMapIface = iface;
    this.currentPinMap = pinMap;
    const typeMessages = [];
    const ALWAYS_TYPES = new Set(['in', 'out']);
    let typeOpts = [...this._baseTypeOpts];
    const dropType = (value) => {
      if (ALWAYS_TYPES.has(value)) return false;
      const before = typeOpts.length;
      typeOpts = typeOpts.filter(o => o.value !== value);
      return before !== typeOpts.length;
    };
    const ensureOpt = (value, text) => {
      if (!typeOpts.some(o => o.value === value)) {
        typeOpts.push({ value, text });
      }
    };
    const machine = (this.cache?.settings?.machine || '').toLowerCase();
    if (machine === 'orangepi') {
      if (dropType('dht22')) {
        typeMessages.push('DHT22 sensors are disabled on Orange Pi hardware.');
      }
    }
    if (ifaceType === 'ESP32') {
      ensureOpt('rfid', 'RFID');
      ensureOpt('motor_board', 'Motor board via I²C');
    } else {
      dropType('rfid');
      dropType('motor_board');
    }
    const EXTENDER_TYPES = ['MCP23017']; // other GPIO extenders can be added
    if (EXTENDER_TYPES.includes(ifaceType)) {
      // MCP23017 extenders support relays, sensors, and touch devices
      typeOpts = typeOpts.filter(o => ALWAYS_TYPES.has(o.value) || ['relay', 'sensor', 'touch'].includes(o.value));
    }
    const sortEntries = (arr) => arr.sort((a, b) => {
      const nameA = (a[1]?.name || String(a[0])).toString();
      const nameB = (b[1]?.name || String(b[0])).toString();
      return nameA.localeCompare(nameB, undefined, { sensitivity: 'base', numeric: true });
    });
    const matchesCap = (caps = [], target) => {
      if (!target) return true;
      const normalizeCap = (cap) => {
        if (cap == null) return '';
        if (typeof cap === 'string') return cap;
        if (typeof cap === 'object') {
          return cap.name || cap.cap || cap.role || cap.type || '';
        }
        return String(cap);
      };
      const upperCaps = caps.map(c => normalizeCap(c)).map(c => String(c).toUpperCase());
      const upperTarget = String(target).toUpperCase();
      if (upperCaps.includes(upperTarget)) return true;
      const familyMatch = (prefix, suffix) => upperCaps.some(c => c.startsWith(prefix) && c.endsWith(suffix));
      if (upperTarget.startsWith('I2C_')) {
        const role = upperTarget.split('_').pop();
        return familyMatch('I2C', role);
      }
      if (upperTarget.startsWith('SPI_')) {
        const role = upperTarget.split('_').pop();
        return familyMatch('SPI', role);
      }
      if (upperTarget === 'UART') {
        return upperCaps.some(c => c.startsWith('UART'));
      }
      if (upperTarget.startsWith('UART_')) {
        const role = upperTarget.split('_').pop();
        return upperCaps.some(c => c.startsWith('UART') && c.endsWith(role));
      }
      return false;
    };
    const build = (arr) => arr.map(([pin, info]) => {
      const pinStr = String(pin);
      const label = this.formatPinOptionLabel(pinStr, info);
      return `<option value="${pinStr}">${label}</option>`;
    });
    const hasCap = (info, cap) => matchesCap(info?.caps || [], cap);
    const extraSelected = Array.from(this.deviceForm.pins?.selectedOptions || []).map(o => o.value);
    const pinEntries = pinMap ? sortEntries(Object.entries(pinMap)) : [];
    const pinInfoMap = new Map(pinEntries.map(([pin, info]) => [String(pin), info]));
    const reservedAllow = new Set([
      this.deviceForm.pin_disp?.value,
      this.deviceForm.sda?.value,
      this.deviceForm.scl?.value,
      this.deviceForm.mosi?.value,
      this.deviceForm.miso?.value,
      this.deviceForm.sck?.value,
      ...extraSelected,
    ].filter(Boolean).map(String));
    const isUsable = (pin, info) => Boolean(
      info && info.usable && (!info.reserved || reservedAllow.has(String(pin)))
    );
    if (pinMap) {
      const support = {
        analog: false,
        i2c: false,
        output: false,
        spi: false,
        touch: false,
      };
      pinEntries.forEach(([pin, info]) => {
        if (!isUsable(pin, info)) return;
        const caps = info?.caps || [];
        if (info.output || caps.includes('OUT')) support.output = true;
        if (caps.includes('ADC')) support.analog = true;
        if (caps.includes('TOUCH')) support.touch = true;
        if (caps.some(c => c.startsWith('I2C'))) support.i2c = true;
        if (caps.some(c => c.startsWith('SPI'))) support.spi = true;
      });
      if (ifaceType === 'ESP32') {
        support.i2c = true;
      }
      if (!support.touch) dropType('touch');
      if (!support.analog) dropType('analog');
      if (!support.i2c) {
        dropType('i2c');
        dropType('servo');
        dropType('motor_board');
      }
      if (!support.spi) dropType('spi');
      if (!support.output) {
        dropType('dht22');
        dropType('rfid');
      }
    }
    typeSel.innerHTML = typeOpts.map(o => `<option value="${o.value}">${o.text}</option>`).join('');
    let fallback = currentType;
    if (!typeOpts.some(o => o.value === fallback)) {
      fallback = typeOpts.some(o => o.value === 'relay') ? 'relay' : (typeOpts[0]?.value || '');
    }
    if (fallback) {
      typeSel.value = fallback;
    } else if (typeSel.options.length) {
      typeSel.selectedIndex = 0;
    }
    devType = typeSel.value;
    isMotorBoard = devType === 'motor_board';
    const requiresOutput = outputRequiredTypes.has(devType);
    if (this.typeInfo) {
      if (typeMessages.length) {
        this.typeInfo.textContent = typeMessages.join(' ');
        this.typeInfo.classList.remove('d-none');
      } else {
        this.typeInfo.textContent = '';
        this.typeInfo.classList.add('d-none');
      }
    }
    if (!pinMap) {
      this.pinList.innerHTML = '';
      if (this.i2cSdaSelect) this.i2cSdaSelect.innerHTML = '';
      if (this.i2cSclSelect) this.i2cSclSelect.innerHTML = '';
      if (this.spiMosiSelect) this.spiMosiSelect.innerHTML = '';
      if (this.spiMisoSelect) this.spiMisoSelect.innerHTML = '';
      if (this.spiSckSelect) this.spiSckSelect.innerHTML = '';
      if (this.deviceForm.pins) {
        this.deviceForm.pins.innerHTML = '';
        if (this.multiPinsWarn) {
          const showWarn = MULTI_PIN_TYPES.includes(devType);
          this.multiPinsWarn.classList.toggle('d-none', !showWarn);
          if (showWarn) this.multiPinsWarn.textContent = 'No additional pins available';
        }
      }
      this.showPinWarn();
      this.toggleAdvancedFields();
      return;
    }

    const busShareGroups = new Map([
      ['i2c', 'i2c'],
      ['servo', 'i2c'],
      ['motor_board', 'i2c'],
      ['spi', 'spi'],
    ]);
    const sharedPins = new Map();
    const markShared = (group, pin) => {
      if (!group || pin === undefined || pin === null || pin === '') return;
      const value = String(pin);
      if (!sharedPins.has(group)) sharedPins.set(group, new Set());
      sharedPins.get(group).add(value);
    };

    const used = new Set();
    const origIface = this.deviceForm.dataset.origInterface;
    const origPin = this.deviceForm.dataset.origPin;
    this.devices.forEach(d => {
      if (d.interface !== iface) return;
      const shareGroup = busShareGroups.get(d.type);
      if (shareGroup) {
        markShared(shareGroup, d.pin);
        (d.pins || []).forEach(p => {
          const value = typeof p === 'object' ? p.pin : p;
          markShared(shareGroup, value);
        });
      }
      if (origIface === d.interface && String(d.pin) === origPin) return;
      used.add(String(d.pin));
      (d.pins || []).forEach(p => {
        const v = typeof p === 'object' ? p.pin : p;
        used.add(String(v));
      });
    });
    const primary = this.deviceForm.pin_disp.value;
    const available = (cap, excludePin, current, {
      allowShared = false,
      shareGroup = null,
      fallbackToAny = false,
      filter = null,
      includeAllPins = false,
      requireOutput = false,
    } = {}) => {
      const excludeValue = excludePin === undefined || excludePin === null || excludePin === ''
        ? null
        : String(excludePin);
      const currentValue = current === undefined || current === null || current === ''
        ? null
        : String(current);
      const shared = shareGroup ? sharedPins.get(shareGroup) : null;
      const matches = [];
      const fallback = [];
      pinEntries.forEach(([pin, info]) => {
        const pinValue = String(pin);
        if (!isUsable(pin, info)) return;
        if (requireOutput && info?.output === false && pinValue !== currentValue) return;
        if (excludeValue && pinValue === excludeValue) return;
        if (used.has(pinValue) && pinValue !== currentValue) {
          if (!(allowShared && shared && shared.has(pinValue))) {
            return;
          }
        }
        const passesFilter = typeof filter === 'function'
          ? filter(pin, info, { currentValue, excludeValue })
          : true;
        const includePin = passesFilter || pinValue === currentValue;
        if (!includePin) return;
        const capMatch = !cap || hasCap(info, cap) || (currentValue && pinValue === currentValue);
        if (capMatch) {
          matches.push([pin, info]);
        } else {
          fallback.push([pin, info]);
        }
      });
      const includeFallback = includeAllPins || fallbackToAny;
      const options = includeFallback ? [...matches, ...fallback] : [...matches];
      if (currentValue) {
        const hasCurrent = options.some(([pin]) => String(pin) === currentValue);
        if (!hasCurrent) {
          const currentInfo = pinInfoMap.get(currentValue);
          if (currentInfo) options.push([currentValue, currentInfo]);
        }
      }
      return build(options);
    };
    let opts = [];
    if (devType === 'touch') {
      opts = build(pinEntries.filter(([pin, info]) => isUsable(pin, info) && hasCap(info, 'TOUCH')));
    } else if (['relay', 'dht22', 'rfid'].includes(devType)) {
      opts = build(pinEntries.filter(([pin, info]) => isUsable(pin, info) && (info.output || hasCap(info, 'OUT'))));
    } else if (devType === 'analog') {
      opts = build(pinEntries.filter(([pin, info]) => isUsable(pin, info) && hasCap(info, 'ADC')));
    } else if (devType === 'i2c' || devType === 'servo' || isMotorBoard) {
      const primaryStr = primary === undefined || primary === null || primary === ''
        ? ''
        : String(primary);
      const primaryInfo = primaryStr ? pinInfoMap.get(primaryStr) : null;
      const primaryHasSda = primaryInfo ? hasCap(primaryInfo, 'I2C_SDA') : false;
      const primaryHasScl = primaryInfo ? hasCap(primaryInfo, 'I2C_SCL') : false;
      const allowFlexibleI2c = ifaceType === 'ESP32'
        || (ifaceType === 'GPIO' && machine === 'orangepi');
      let currentSda = this.deviceForm.sda.value || '';
      let currentScl = this.deviceForm.scl.value || '';
      if (!currentSda && primaryHasSda) {
        currentSda = primaryStr;
      }
      if (!currentScl && primaryHasScl && primaryStr !== currentSda) {
        currentScl = primaryStr;
      }
      if (!currentSda && !primaryHasScl && primaryStr) {
        currentSda = primaryStr;
      }
      const parseI2cCapability = (cap) => {
        if (!cap) return null;
        if (typeof cap === 'string') {
          const match = cap.toUpperCase().match(/^I2C([A-Z0-9]*)_(SDA|SCL)$/);
          if (!match) return null;
          return {
            role: match[2],
            interface: null,
            bus: match[1] ? match[1] : 'GENERIC',
          };
        }
        if (typeof cap === 'object') {
          const rawName = String(cap.name || cap.cap || cap.role || '').toUpperCase();
          let role = '';
          const roleMatch = rawName.match(/(SDA|SCL)$/);
          if (roleMatch) role = roleMatch[1];
          const prefixMatch = rawName.match(/^I2C([A-Z0-9]*)_/);
          let bus = prefixMatch ? (prefixMatch[1] || 'GENERIC') : '';
          const explicitRole = cap.role ? String(cap.role).toUpperCase() : '';
          if (!role && (explicitRole === 'SDA' || explicitRole === 'SCL')) role = explicitRole;
          const interfaceId = cap.interface ?? cap.iface ?? cap.controller ?? null;
          const busId = cap.bus ?? cap.bus_id ?? cap.channel ?? null;
          const resolvedBus = busId !== undefined && busId !== null ? String(busId) : (bus || '');
          return {
            role,
            interface: interfaceId !== undefined && interfaceId !== null ? String(interfaceId) : null,
            bus: resolvedBus ? String(resolvedBus) : '',
          };
        }
        return null;
      };
      const collectI2cLinks = (info, role) => {
        const interfaces = new Set();
        const buses = new Set();
        if (!info) return { interfaces, buses };
        (info.caps || []).forEach(cap => {
          const meta = parseI2cCapability(cap);
          if (!meta || !meta.role) return;
          if (role && meta.role !== role) return;
          if (meta.interface) {
            interfaces.add(meta.interface.toUpperCase());
          } else if (meta.bus) {
            buses.add(meta.bus.toUpperCase());
          } else {
            buses.add('GENERIC');
          }
        });
        return { interfaces, buses };
      };
      const sclInfo = currentScl ? pinInfoMap.get(String(currentScl)) : null;
      const sclLinks = collectI2cLinks(sclInfo, 'SCL');
      const i2cRequiresOutput = devType === 'servo' || isMotorBoard;
      const sdaOpts = available('I2C_SDA', null, currentSda, {
        allowShared: true,
        shareGroup: 'i2c',
        fallbackToAny: allowFlexibleI2c,
        includeAllPins: allowFlexibleI2c,
        requireOutput: i2cRequiresOutput,
        filter: (pin, info) => {
          if (allowFlexibleI2c) return true;
          if (!sclLinks.interfaces.size && !sclLinks.buses.size) return true;
          const infoLinks = collectI2cLinks(info, 'SDA');
          if (sclLinks.interfaces.size) {
            if (!infoLinks.interfaces.size) return false;
            for (const ifaceId of sclLinks.interfaces) {
              if (infoLinks.interfaces.has(ifaceId)) return true;
            }
            return false;
          }
          if (!sclLinks.buses.size) return true;
          if (!infoLinks.buses.size) return false;
          if (sclLinks.buses.has('GENERIC') || infoLinks.buses.has('GENERIC')) return true;
          for (const bus of sclLinks.buses) {
            if (infoLinks.buses.has(bus)) return true;
          }
          return false;
        },
      });
      if (this.i2cSdaSelect) {
        this.i2cSdaSelect.innerHTML = sdaOpts.join('');
        const hasCurrentSda = currentSda && this.i2cSdaSelect.querySelector(`option[value="${currentSda}"]`);
        if ((!currentSda || !hasCurrentSda) && this.i2cSdaSelect.options.length) {
          currentSda = this.i2cSdaSelect.options[0].value;
        }
        this.i2cSdaSelect.value = currentSda || '';
      }
      this.deviceForm.pin_disp.value = currentSda || '';
      this.deviceForm.sda.value = currentSda || '';
      const sdaInfo = currentSda ? pinInfoMap.get(String(currentSda)) : null;
      const sdaLinks = collectI2cLinks(sdaInfo, 'SDA');
      const sclOpts = available('I2C_SCL', currentSda || null, currentScl, {
        allowShared: true,
        shareGroup: 'i2c',
        fallbackToAny: allowFlexibleI2c,
        includeAllPins: allowFlexibleI2c,
        requireOutput: i2cRequiresOutput,
        filter: (pin, info) => {
          if (allowFlexibleI2c) return true;
          const infoLinks = collectI2cLinks(info, 'SCL');
          if (sdaLinks.interfaces.size) {
            if (!infoLinks.interfaces.size) return false;
            for (const ifaceId of sdaLinks.interfaces) {
              if (infoLinks.interfaces.has(ifaceId)) return true;
            }
            return false;
          }
          if (!sdaLinks.buses.size) return true;
          if (!infoLinks.buses.size) return false;
          if (sdaLinks.buses.has('GENERIC') || infoLinks.buses.has('GENERIC')) return true;
          for (const bus of sdaLinks.buses) {
            if (infoLinks.buses.has(bus)) return true;
          }
          return false;
        },
      });
      if (this.i2cSclSelect) {
        this.i2cSclSelect.innerHTML = sclOpts.join('');
        const hasCurrentScl = currentScl && this.i2cSclSelect.querySelector(`option[value="${currentScl}"]`);
        if ((!currentScl || !hasCurrentScl) && this.i2cSclSelect.options.length) {
          currentScl = this.i2cSclSelect.options[0].value;
        }
        this.i2cSclSelect.value = currentScl || '';
      }
      if (this.deviceForm.scl) this.deviceForm.scl.value = currentScl || '';
      opts = isMotorBoard ? [] : sdaOpts;
      this.updateI2cOptionsVisibility();
    } else if (devType === 'spi') {
      const currentMosi = this.deviceForm.mosi.value || primary;
      const currentMiso = this.deviceForm.miso.value;
      const currentSck = this.deviceForm.sck.value;
      const mosiOpts = available('SPI_MOSI', null, currentMosi, { allowShared: true, shareGroup: 'spi' });
      const misoOpts = available('SPI_MISO', primary, currentMiso, { allowShared: true, shareGroup: 'spi' });
      const sckOpts = available('SPI_SCK', primary, currentSck, { allowShared: true, shareGroup: 'spi' });
      if (this.spiMosiSelect) {
        this.spiMosiSelect.innerHTML = mosiOpts.join('');
        this.spiMosiSelect.value = currentMosi || '';
      }
      if (this.spiMisoSelect) {
        this.spiMisoSelect.innerHTML = misoOpts.join('');
        this.spiMisoSelect.value = currentMiso || '';
      }
      if (this.spiSckSelect) {
        this.spiSckSelect.innerHTML = sckOpts.join('');
        this.spiSckSelect.value = currentSck || '';
      }
      opts = mosiOpts;
      this.deviceForm.pin_disp.value = this.spiMosiSelect.value;
      this.deviceForm.mosi.value = this.spiMosiSelect.value;
    } else {
      opts = build(pinEntries.filter(([pin, info]) => isUsable(pin, info) && (!used.has(pin) || pin === primary)));
    }
    const datalistEntries = (ifaceType === 'GPIO' && !isMotorBoard)
      ? pinEntries.filter(([pin, info]) => isUsable(pin, info) && (!requiresOutput || info.output))
      : null;
    if (datalistEntries) {
      this.pinList.innerHTML = build(datalistEntries).join('');
    } else {
      this.pinList.innerHTML = opts.join('');
    }
    if (selected !== undefined && selected !== null) {
      this.deviceForm.pin_disp.value = selected;
    }
    if (this.deviceForm.pins) {
      const sclValue = this.deviceForm.scl?.value || '';
      const excludedPins = new Set([primary, sclValue].filter(Boolean).map(String));
      const multiOpts = build(pinEntries.filter(([pin, info]) =>
        isUsable(pin, info)
        && info.output
        && !excludedPins.has(String(pin))
        && (!used.has(pin) || extraSelected.includes(pin))
      ));
      this.deviceForm.pins.innerHTML = multiOpts.join('');
      extraSelected.forEach(v => {
        const opt = this.deviceForm.pins.querySelector(`option[value="${v}"]`);
        if (opt) opt.selected = true;
      });
      if (this.multiPinsWarn) {
        const showWarn = MULTI_PIN_TYPES.includes(devType) && multiOpts.length === 0;
        this.multiPinsWarn.classList.toggle('d-none', !showWarn);
        if (showWarn) {
          this.multiPinsWarn.textContent = isMotorBoard
            ? 'Select motor channels after reserving the I²C bus.'
            : 'No additional pins available';
        }
      }
    }
    this.showPinWarn();
    this.toggleAdvancedFields();
  }

  showPinWarn() {
    if (!this.deviceForm || !this.pinWarn) return;
    const iface = this.deviceForm.interface.value;
    const ifaceType = this.getInterfaceType(iface);
    let info = null;
    if (ifaceType === 'ESP32') {
      const map = (iface && iface === this.currentPinMapIface && this.currentPinMap)
        ? this.currentPinMap
        : this.pinMaps.ESP32;
      info = map ? map[this.deviceForm.pin_disp.value] : null;
    }
    this.pinWarn.textContent = info?.warn || '';
  }

  async populateShortSel(payload = {}, { refresh = false, deviceType = '' } = {}) {
    if (!this.shortSel) return;
    if (refresh) await this.refreshSequences();
    const relays = this.devices
      .filter(d => d.type === 'relay' && d.can_write)
      .sort((a, b) => (a?.name || '').localeCompare(b?.name || '', undefined, { sensitivity: 'base' }));
    const sequences = (this.cache.sequences || []).slice().sort((a, b) => (a?.name || '').localeCompare(b?.name || '', undefined, { sensitivity: 'base' }));
    const audioTracks = [''].concat((this.cache.audioTracks || []).slice().sort((a, b) => (a || '').localeCompare(b || '', undefined, { sensitivity: 'base' })));
    const parseTriggerList = (list) => {
      const trigMap = new Map();
      const seqSet = new Set();
      (list || []).forEach(t => {
        if (typeof t === 'string') {
          if (t.startsWith('seq:')) {
            seqSet.add(t.slice(4));
            return;
          }
          const parts = t.split(':');
          const [iface, pin, act, tim, frc] = parts;
          const timer = tim !== undefined ? parseFloat(tim) : undefined;
          const force = frc !== undefined ? ['1', 'true', 'yes', 'on'].includes(String(frc).toLowerCase()) : false;
          trigMap.set(`${iface}:${pin}`, { action: act || 'toggle', timer, force });
        } else if (t && typeof t === 'object') {
          const action = ('action' in t && t.action !== undefined && t.action !== null) ? t.action : 'toggle';
          const timer = t.timer !== undefined && t.timer !== null ? parseFloat(t.timer) : undefined;
          const force = t.force !== undefined && t.force !== null ? Boolean(t.force) : false;
          const audio_clip = t.audio_clip !== undefined && t.audio_clip !== null ? String(t.audio_clip) : '';
          const interrupt = t.interrupt !== undefined ? Boolean(t.interrupt) : false;
          trigMap.set(`${t.interface}:${t.pin}`, { action, timer, force, audio_clip, interrupt });
        }
      });
      return { trigMap, seqSet };
    };
    const buildRelayRow = (relay, existing = {}, section) => {
      const row = document.createElement('div');
      row.className = 'short-trigger-row short-trigger-grid mb-2';
      row.dataset.section = section;
      const labelCol = document.createElement('div');
      labelCol.className = 'short-trigger-col short-trigger-target';
      labelCol.textContent = relay.name;
      const actionCol = document.createElement('div');
      actionCol.className = 'short-trigger-col';
      const sel = document.createElement('select');
      sel.className = 'form-select form-select-sm';
      sel.dataset.iface = relay.interface;
      sel.dataset.pin = relay.pin;
      [{ v: '', t: 'None' }, { v: 'on', t: 'ON' }, { v: 'off', t: 'OFF' }, { v: 'toggle', t: 'TOGGLE' }].forEach(o => {
        const opt = document.createElement('option');
        opt.value = o.v;
        opt.textContent = o.t;
        sel.append(opt);
      });
      sel.value = existing.action || '';
      const timerCol = document.createElement('div');
      timerCol.className = 'short-trigger-col';
      const timerInput = document.createElement('input');
      timerInput.type = 'number';
      timerInput.className = 'form-control form-control-sm';
      timerInput.value = existing.timer !== undefined && !isNaN(existing.timer) ? existing.timer : '';
      const audioCol = document.createElement('div');
      audioCol.className = 'short-trigger-col';
      const audioSel = document.createElement('select');
      audioSel.className = 'form-select form-select-sm';
      audioSel.dataset.role = 'audio';
      audioTracks.forEach(n => {
        const opt = document.createElement('option');
        opt.value = n;
        opt.textContent = n || 'None';
        audioSel.append(opt);
      });
      audioSel.value = existing.audio_clip || '';
      if (existing.audio_clip) audioSel.dataset.selected = existing.audio_clip;
      audioCol.append(audioSel);
      const forceCol = document.createElement('div');
      forceCol.className = 'short-trigger-col form-check m-0 d-flex align-items-center';
      const forceChk = document.createElement('input');
      forceChk.type = 'checkbox';
      forceChk.className = 'form-check-input';
      forceChk.checked = !!existing.force;
      forceCol.append(forceChk);
      if (existing.interrupt) {
        forceChk.dataset.interrupt = '1';
      }
      actionCol.append(sel);
      timerCol.append(timerInput);
      row.append(labelCol, actionCol, timerCol, audioCol, forceCol);
      return row;
    };
    const buildSequenceRow = (sequence, checked, section) => {
      const row = document.createElement('div');
      row.className = 'short-trigger-row short-trigger-grid short-trigger-grid-sequence mb-2';
      row.dataset.sequence = sequence;
      row.dataset.section = section;
      const labelCol = document.createElement('div');
      labelCol.className = 'short-trigger-col short-trigger-target';
      labelCol.textContent = sequence;
      const actionCol = document.createElement('div');
      actionCol.className = 'short-trigger-col form-check m-0 d-flex align-items-center';
      const chk = document.createElement('input');
      chk.type = 'checkbox';
      chk.className = 'form-check-input';
      chk.checked = checked;
      actionCol.append(chk);
      row.append(labelCol, actionCol);
      return row;
    };
    const baseList = Array.isArray(payload.base) ? payload.base : [];
    const onList = Array.isArray(payload.on) ? payload.on : (deviceType === 'sensor' ? baseList : []);
    const offList = Array.isArray(payload.off) ? payload.off : [];
    const sections = [];
    if (deviceType === 'sensor') {
      sections.push({ key: 'active', label: 'When sensor activates', list: onList });
      sections.push({ key: 'inactive', label: 'When sensor deactivates', list: offList });
    } else {
      sections.push({ key: 'default', label: 'Short triggers', list: baseList });
    }
    const isSensor = deviceType === 'sensor';
    this.shortSel.innerHTML = '';
    if (this.sensorTriggerActivePane) this.sensorTriggerActivePane.innerHTML = '';
    if (this.sensorTriggerInactivePane) this.sensorTriggerInactivePane.innerHTML = '';
    this.shortSel?.classList?.toggle('d-none', isSensor);
    this.sensorTriggerTabs?.classList.toggle('d-none', !isSensor);
    this.sensorTriggerTabContent?.classList.toggle('d-none', !isSensor);
    if (isSensor && this.sensorTriggerTabs) {
      const activeBtn = this.sensorTriggerTabs.querySelector('#sensor-trigger-active-tab');
      if (activeBtn && window.bootstrap?.Tab) {
        window.bootstrap.Tab.getOrCreateInstance(activeBtn).show();
      }
    }
    const getSectionContainer = (sectionKey) => {
      if (!isSensor) return this.shortSel;
      if (sectionKey === 'active') return this.sensorTriggerActivePane || this.shortSel;
      if (sectionKey === 'inactive') return this.sensorTriggerInactivePane || this.shortSel;
      return this.shortSel;
    };
    sections.forEach(section => {
      const wrapper = document.createElement('div');
      wrapper.className = 'mb-3 short-trigger-section';
      wrapper.dataset.section = section.key;
      if (!isSensor) {
        const header = document.createElement('div');
        header.className = 'fw-semibold mb-2';
        header.textContent = section.label;
        wrapper.append(header);
      }
      const { trigMap, seqSet } = parseTriggerList(section.list);
      if (relays.length) {
        relays.forEach(relay => {
          const existing = trigMap.get(`${relay.interface}:${relay.pin}`) || {};
          const row = buildRelayRow(relay, existing, section.key);
          wrapper.append(row);
        });
      } else {
        const empty = document.createElement('div');
        empty.className = 'text-muted small mb-2';
        empty.textContent = 'No writable relays available';
        wrapper.append(empty);
      }
      if (sequences.length) {
        const seqHeader = document.createElement('div');
        seqHeader.className = 'text-muted text-uppercase fw-semibold small mb-1';
        seqHeader.textContent = 'Sequences';
        wrapper.append(seqHeader);
        sequences.forEach(seq => {
          const row = buildSequenceRow(seq.name, seqSet.has(seq.name), section.key);
          wrapper.append(row);
        });
      }
      getSectionContainer(section.key).append(wrapper);
    });
  }

  collectTriggerPayload(deviceType) {
    if (!this.shortSel) return { short_triggers: [] };
    const collectSection = (section) => {
      const sectionRoot = section === 'active'
        ? (this.sensorTriggerActivePane || this.shortSel)
        : section === 'inactive'
          ? (this.sensorTriggerInactivePane || this.shortSel)
          : this.shortSel;
      const rows = Array.from(sectionRoot.querySelectorAll(`.short-trigger-row[data-section="${section}"]`));
      const list = [];
      rows.forEach(row => {
        if (row.dataset.sequence) {
          const chk = row.querySelector('input[type="checkbox"]');
          if (chk && chk.checked) {
            list.push(`seq:${row.dataset.sequence}`);
          }
          return;
        }
        const sel = row.querySelector('select[data-iface]');
        if (!sel || !sel.value) return;
        const timerInput = row.querySelector('input[type="number"]');
        const forceChk = row.querySelector('input[type="checkbox"]');
        const audioSel = row.querySelector('select[data-role="audio"]');
        const trig = {
          interface: sel.dataset.iface,
          pin: parseInt(sel.dataset.pin, 10),
          action: sel.value,
        };
        const tval = parseFloat(timerInput?.value);
        if (!Number.isNaN(tval)) trig.timer = tval;
        if (forceChk?.checked) trig.force = true;
        if (audioSel && audioSel.value) {
          trig.audio_clip = audioSel.value;
          trig.interrupt = true;
        }
        list.push(trig);
      });
      return list;
    };
    if (deviceType === 'sensor') {
      const active = collectSection('active');
      const inactive = collectSection('inactive');
      return {
        short_triggers: active.slice(),
        short_triggers_on: active,
        short_triggers_off: inactive,
      };
    }
    return { short_triggers: collectSection('default') };
  }

  populateTimezones() {
    if (!this.tzInput || !Array.isArray(this.timezones)) return;
    this.tzInput.innerHTML = this.timezones.map(tz => `<option value="${tz}">${tz}</option>`).join('');
    const cur = this.cache.settings.timezone || '';
    if (cur) this.tzInput.value = cur;
  }


  isProtectedCategory(categoryName) {
    return PROTECTED_CATEGORIES.has(String(categoryName || '').trim());
  }

  syncCategoryModalActions(categoryName = null) {
    const selected = String(categoryName || this.catList?.querySelector('.active')?.dataset?.name || '').trim();
    const isProtected = this.isProtectedCategory(selected);
    [this.catRename, this.catDelete].forEach((btn) => {
      if (!btn) return;
      btn.disabled = isProtected;
      btn.hidden = isProtected;
      btn.setAttribute('aria-hidden', isProtected ? 'true' : 'false');
    });
    return isProtected;
  }

  getCategoryModalInstance() {
    if (!this.catModalEl || !bootstrap?.Modal) return this.catModal;
    if (this.catModalEl.parentElement !== document.body) {
      document.body.appendChild(this.catModalEl);
    }
    this.catModal = bootstrap.Modal.getOrCreateInstance(this.catModalEl);
    return this.catModal;
  }

  async openCategoryModal(selectedCategory = null, options = {}) {
    if (!this.catModalEl) return;
    await this.loadCategoryList(selectedCategory);
    this.catName.value = selectedCategory || this.catName.value || '';
    this.syncCategoryStrobeRateLabel();
    this.syncCategoryModalActions(this.catName.value);
    this.catModal = this.getCategoryModalInstance();
    await this.showModalSafely(this.catModal);
    if (options.focusStrobe) {
      requestAnimationFrame(() => this.catStrobeRate?.focus());
    }
  }

  async loadCategoryList(selectedCategory = null) {
    if (!this.catList) return;
    const cats = await this.api.listCategories();
    const sorted = (cats || []).slice().sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
    this.catList.innerHTML = sorted.map(c => `<li class='list-group-item${selectedCategory === c ? ' active' : ''}' data-name="${c}">${c}</li>`).join('');
    if (!selectedCategory) {
      this.syncCategoryModalActions(this.catName.value);
      return;
    }
    const sel = this.catList.querySelector('.active');
    if (sel) this.catName.value = sel.dataset.name;
    this.syncCategoryModalActions(this.catName.value);
  }

  createCategory() {
    const name = this.catName.value.trim();
    if (!name) return;
    this.api.createCategory(name).then(() => { this.loadAll(); this.catName.value=''; });
  }

  renameCategory() {
    const sel = this.catList.querySelector('.active');
    if (!sel) return;
    const newName = this.catName.value.trim();
    if (!newName) return;
    if (this.isProtectedCategory(sel.dataset.name)) return;
    this.api.renameCategory(sel.dataset.name, newName).then(() => { this.loadAll(); });
  }

  deleteCategory() {
    const sel = this.catList.querySelector('.active');
    if (!sel) return;
    if (this.isProtectedCategory(sel.dataset.name)) return;
    if (!confirm(`Delete category ${sel.dataset.name}?`)) return;
    this.api.deleteCategory(sel.dataset.name).then(() => { this.loadAll(); });
  }

  turnOffCategory() {
    const sel = this.catList?.querySelector('.active');
    if (!sel) return;
    this.api.setCategory(sel.dataset.name, 0, false)
      .then(() => { this.showToast('Relays off'); this.loadAll(); });
  }

  disableAllTouch() {
    this.api.disableTouchSensors()
      .then(() => { this.showToast('Touch sensors disabled'); this.loadAll(); });
  }

  enableAllTouch() {
    this.api.enableTouchSensors()
      .then(() => { this.showToast('Touch sensors enabled'); this.loadAll(); });
  }

  turnOnAllRelays() {
    this.api.turnOnRelays()
      .then(() => { this.showToast('All relays on'); this.loadAll(); });
  }

  turnOffAllRelays() {
    this.api.turnOffRelays()
      .then(() => { this.showToast('All relays off'); this.loadAll(); });
  }

  disableTouchCategory(name) {
    this.api.disableTouchCategory(name)
      .then(() => { this.showToast('Touch sensors disabled'); this.loadAll(); });
  }

  enableTouchCategory(name) {
    this.api.enableTouchCategory(name)
      .then(() => { this.showToast('Touch sensors enabled'); this.loadAll(); });
  }

  bindCategoryStrobePresets() {
    const presets = [
      ['catPresetSlow', 1.0],
      ['catPresetSlowMed', 2.5],
      ['catPresetMedium', 5.0],
      ['catPresetFast', 10.0],
      ['catPresetInsanity', 18.0],
    ];
    presets.forEach(([id, rate]) => {
      const btn = document.getElementById(id);
      btn?.addEventListener('click', () => {
        if (!this.catStrobeRate) return;
        this.catStrobeRate.value = String(rate);
        this.syncCategoryStrobeRateLabel();
      });
    });
  }

  getSelectedCategoryName() {
    return this.catList?.querySelector('.active')?.dataset?.name || this.catName?.value?.trim() || '';
  }

  getCategoryStrobeRate() {
    const rate = Number(this.catStrobeRate?.value || '0');
    if (Number.isNaN(rate) || rate < 0.5 || rate > 20) return null;
    return rate;
  }

  syncCategoryStrobeRateLabel() {
    if (!this.catStrobeRateValue) return;
    const rate = this.getCategoryStrobeRate();
    this.catStrobeRateValue.textContent = rate === null ? '—' : rate.toFixed(1);
  }

  startSelectedCategoryStrobe() {
    const category = this.getSelectedCategoryName();
    if (!category) {
      this.showToast('Select a category first');
      return;
    }
    const rate = this.getCategoryStrobeRate();
    if (rate === null) {
      this.showToast('Strobe rate must be 0.5-20Hz');
      return;
    }
    this.api.setCategoryStrobe(category, rate)
      .then(() => { this.showToast('Category strobe started'); this.loadAll(); });
  }

  stopSelectedCategoryStrobe() {
    const category = this.getSelectedCategoryName();
    if (!category) {
      this.showToast('Select a category first');
      return;
    }
    this.api.setCategoryStrobeOff(category)
      .then(() => { this.showToast('Category strobe off'); this.loadAll(); });
  }

  updateScheduleModeUi() {
    const mode = this.schedMode?.value || 'recurring';
    const isOneTime = mode === 'one_time';
    this.schedDateWrap?.classList.toggle('d-none', !isOneTime);
    this.schedDaysWrap?.classList.toggle('d-none', isOneTime);
  }

  formatSchedule(rule) {
    try {
      let idx;
      const m = rule.match(/([=|])(ON|OFF)/i);
      if (m) {
        idx = m.index;
      } else {
        idx = Math.max(rule.lastIndexOf('='), rule.lastIndexOf('|'));
      }
      const rrulePart = idx >= 0 ? rule.slice(0, idx) : rule;
      const actionPart = idx >= 0 ? rule.slice(idx + 1) : '';
      const fields = Object.fromEntries(rrulePart.replace('RRULE:', '').split(';').map(s => s.split('=')));
      const dayNames = { MO: 'Mon', TU: 'Tue', WE: 'Wed', TH: 'Thu', FR: 'Fri', SA: 'Sat', SU: 'Sun' };
      const freq = (fields.FREQ || '').toUpperCase();
      const count = Number.parseInt(fields.COUNT || '', 10);
      const dtstartRaw = fields.DTSTART || '';
      const isOneTime = count === 1 && Boolean(dtstartRaw);
      let days = (fields.BYDAY || '').split(',').filter(Boolean).map(d => dayNames[d] || d).join(' ');
      if (!days) {
        if (isOneTime) {
          const m = dtstartRaw.match(/^(\d{4})(\d{2})(\d{2})T/);
          days = m ? `One-time ${m[1]}-${m[2]}-${m[3]}` : 'One-time';
        } else if (freq === 'DAILY') days = 'Daily';
        else if (freq === 'WEEKLY') days = 'Weekly';
        else if (freq) days = freq.charAt(0) + freq.slice(1).toLowerCase();
      }
      const hh = fields.BYHOUR?.padStart(2, '0') || (dtstartRaw.slice(9, 11) || '00');
      const mm = fields.BYMINUTE?.padStart(2, '0') || (dtstartRaw.slice(11, 13) || '00');
      const actionParts = actionPart.split(';');
      let extra = '';
      for (const p of actionParts.slice(1)) {
        if (p.toUpperCase() === 'PERSIST') extra = ' persist';
        else if (p.toUpperCase().startsWith('PERSIST=')) extra = ` persist until ${p.split('=')[1]}`;
      }
      return `${days} ${hh}:${mm} -> ${actionParts[0]}${extra}`.trim();
    } catch (e) {
      console.error('Invalid schedule', rule, e);
      return rule;
    }
  }

  renderSchedules() {
    if (!this.schList) return;
    this.schList.innerHTML = '';
    this.scheduleRules.forEach((rule, idx) => {
      const li = document.createElement('li');
      li.className = 'list-group-item d-flex justify-content-between align-items-center';
      li.dataset.idx = idx;
      li.innerHTML = `<span>${this.formatSchedule(rule)}</span><button type='button' class='btn btn-sm btn-outline-danger sch-del'>Delete</button>`;
      this.schList.append(li);
    });
  }

  setFeedback(el, message, tone = 'muted') {
    if (!el) return;
    const toneClass = tone.startsWith('text-') ? tone : `text-${tone}`;
    el.className = `small mt-2 ${toneClass}`;
    el.textContent = message;
  }

  formatMacInput(input) {
    if (!input) return;
    input.addEventListener('input', () => {
      const cleaned = input.value.replace(/[^0-9a-fA-F]/g, '').slice(0, 12);
      const pairs = [];
      for (let i = 0; i < cleaned.length; i += 2) pairs.push(cleaned.slice(i, i + 2));
      input.value = pairs.filter(Boolean).join(':').toUpperCase();
    });
  }

  setButtonLoading(button, loading, text = 'Working...') {
    if (!button) return;
    if (loading) {
      if (!button.dataset.originalText) button.dataset.originalText = button.textContent || '';
      button.disabled = true;
      if (text) button.textContent = text;
    } else {
      button.disabled = false;
      if (button.dataset.originalText !== undefined) {
        button.textContent = button.dataset.originalText;
        delete button.dataset.originalText;
      }
    }
  }

  setDeviceModalSecondaryActionsDisabled(disabled) {
    if (!this.deviceModalEl) return;
    const actionButtons = this.deviceModalEl.querySelectorAll(
      '#deviceDelete, .modal-footer button[data-bs-dismiss="modal"], .modal-header button[data-bs-dismiss="modal"]'
    );
    actionButtons.forEach((button) => {
      if (!(button instanceof HTMLButtonElement)) return;
      if (disabled) {
        button.dataset.wasDisabled = button.disabled ? 'true' : 'false';
        button.disabled = true;
      } else {
        const wasDisabled = button.dataset.wasDisabled === 'true';
        button.disabled = wasDisabled;
        delete button.dataset.wasDisabled;
      }
    });
  }

  toggleFormDisabled(form, disabled) {
    if (!form) return;
    const elements = form.elements ? Array.from(form.elements) : [];
    elements.forEach(el => { el.disabled = !!disabled; });
  }

  showToast(msg, opts = {}) {
    if (!this.toastContainer) return;
    const t = document.createElement('div');
    const { html = false } = opts;
    t.className = 'toast';
    if (html) t.innerHTML = msg;
    else t.textContent = msg;
    this.toastContainer.append(t);
    setTimeout(() => t.remove(), 3000);
  }

  warnUnregisteredEsp32() {
    const pending = new Set(
      this.getEsp32Interfaces()
        .filter(([, cfg]) => cfg.token && cfg.mac && !cfg.ip)
        .map(([name]) => name),
    );
    this.pendingRegistrationWarned.forEach((name) => {
      if (!pending.has(name)) this.pendingRegistrationWarned.delete(name);
    });
    pending.forEach((name) => {
      if (this.pendingRegistrationWarned.has(name)) return;
      this.pendingRegistrationWarned.add(name);
      const safeName = this.escapeHtml(name);
      const msg = `ESP32 "${safeName}" reported a token and MAC but no IP. Connect it to Wi‑Fi so <code>/api/esp32/register</code> can succeed. <a href="${ESP32_TROUBLESHOOT_URL}" target="_blank" rel="noreferrer">Troubleshooting steps</a>.`;
      this.showToast(msg, { html: true });
    });
  }

  renderAudioQueue(listEl, items, emptyText) {
    if (!listEl) return;
    listEl.innerHTML = '';
    const queueItems = Array.isArray(items) ? items.slice() : [];
    if (!queueItems.length) {
      const empty = document.createElement('div');
      empty.className = 'list-group-item empty-state small text-muted';
      empty.textContent = emptyText;
      listEl.append(empty);
      return;
    }
    queueItems.forEach((name) => {
      if (name === undefined || name === null) return;
      const item = document.createElement('div');
      item.className = 'list-group-item small';
      item.textContent = name;
      listEl.append(item);
    });
  }

  renderAudioLibrary(sourceTracks = null) {
    if (!this.audioLibrary) return;
    const query = (this.audioLibrarySearch?.value || '').trim().toLowerCase();
    const tracks = Array.isArray(sourceTracks)
      ? sourceTracks.slice()
      : Array.isArray(this.cache.audioTracks)
        ? this.cache.audioTracks.slice()
        : [];
    const filtered = query
      ? tracks.filter(name => (name || '').toString().toLowerCase().includes(query))
      : tracks;
    this.audioLibrary.innerHTML = '';
    if (!filtered.length) {
      const empty = document.createElement('div');
      empty.className = 'list-group-item empty-state small text-muted';
      empty.textContent = query ? 'No matching tracks' : 'Library empty';
      this.audioLibrary.append(empty);
      return;
    }
    filtered.forEach(name => {
      const label = (name || '').toString();
      if (!label) return;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'list-group-item list-group-item-action';
      button.textContent = label;
      button.addEventListener('click', () => this.addTrackToPlaylist({ source: 'library', path: label, label }));
      this.audioLibrary.append(button);
    });
  }

  async refreshAudioLibrary() {
    if (!this.audioLibrary) return;
    try {
      const data = await this.api.audioTracks();
      const tracks = (data.tracks || []).slice().sort((a, b) => (a || '').localeCompare(b || '', undefined, { sensitivity: 'base' }));
      this.cache.audioTracks = tracks;
      this.renderAudioLibrary(tracks);
    } catch (e) {
      console.error('Load tracks failed', e);
    }
  }

  async refreshUsbDevices(options = {}) {
    if (!this.audioUsbSelect) return;
    const autoSelect = options?.autoSelect ?? false;
    try {
      this.audioUsbSelect.disabled = true;
      const data = await this.api.audioUsbDevices();
      const devices = Array.isArray(data.devices) ? data.devices : [];
      this.cache.audioUsbDevices = devices;
      this.audioUsbSelect.innerHTML = '<option value="">Select a device…</option>';
      devices.forEach(device => {
        const opt = document.createElement('option');
        opt.value = device.id;
        opt.textContent = device.label || device.mount_path || device.id;
        opt.dataset.path = device.mount_path || '';
        this.audioUsbSelect.append(opt);
      });
      const current = this.audioUsbState?.deviceId;
      let nextValue = '';
      if (current && devices.some(d => d.id === current)) {
        nextValue = current;
      } else if (autoSelect && devices.length) {
        nextValue = devices[0].id;
      }
      this.audioUsbSelect.value = nextValue;
      this.audioUsbSelect.disabled = !devices.length;
      if (nextValue) {
        await this.loadUsbDirectory('');
      } else {
        const message = devices.length
          ? 'Select a device to browse music.'
          : 'Connect a USB drive to browse music.';
        this.showUsbEmpty(message);
      }
    } catch (e) {
      console.error('USB devices failed', e);
      this.showUsbEmpty('Unable to load USB devices');
    } finally {
      this.audioUsbSelect.disabled = false;
    }
  }

  onUsbDeviceChange() {
    if (!this.audioUsbSelect) return;
    const value = this.audioUsbSelect.value;
    if (!value) {
      this.audioUsbState.deviceId = '';
      this.audioUsbState.deviceLabel = '';
      this.audioUsbState.path = '';
      this.showUsbEmpty('Select a device to browse music.');
      return;
    }
    this.loadUsbDirectory('');
  }

  onUsbBreadcrumbClick(event) {
    const target = event.target.closest('button[data-usb-path]');
    if (!target) return;
    event.preventDefault();
    this.loadUsbDirectory(target.dataset.usbPath || '');
  }

  onUsbListClick(event) {
    const target = event.target.closest('[data-usb-action]');
    if (!target) return;
    event.preventDefault();
    const action = target.dataset.usbAction;
    const path = target.dataset.usbPath || '';
    if (action === 'open') {
      this.loadUsbDirectory(path);
    } else if (action === 'add') {
      if (!path) return;
      const deviceId = this.audioUsbState?.deviceId;
      if (!deviceId) {
        this.showToast('Select a USB device first');
        return;
      }
      const deviceLabel = this.audioUsbState?.deviceLabel || 'USB';
      const label = target.dataset.usbName || path.split('/').pop() || path;
      this.addTrackToPlaylist({
        source: 'usb',
        path,
        label,
        device: deviceId,
        deviceLabel,
      });
    }
  }

  toggleUsbBrowser(show) {
    if (this.audioUsbBrowser) this.audioUsbBrowser.classList.toggle('d-none', !show);
    if (this.audioUsbEmpty) this.audioUsbEmpty.classList.toggle('d-none', show);
  }

  setUsbLoading(isLoading) {
    if (!this.audioUsbLoading) return;
    this.audioUsbLoading.classList.toggle('d-none', !isLoading);
  }

  showUsbEmpty(message) {
    if (this.audioUsbMeta) this.audioUsbMeta.textContent = '';
    if (this.audioUsbList) this.audioUsbList.innerHTML = '';
    if (this.audioUsbEmpty) this.audioUsbEmpty.textContent = message;
    this.toggleUsbBrowser(false);
  }

  async loadUsbDirectory(path = '') {
    if (!this.audioUsbSelect) return;
    const deviceId = this.audioUsbSelect.value;
    if (!deviceId) {
      this.showUsbEmpty('Select a device to browse music.');
      return;
    }
    this.audioUsbState.deviceId = deviceId;
    this.audioUsbState.path = path || '';
    const deviceInfo = (this.cache.audioUsbDevices || []).find(d => d.id === deviceId);
    this.audioUsbState.deviceLabel = deviceInfo?.label || deviceInfo?.mount_path || 'USB';
    this.toggleUsbBrowser(true);
    this.setUsbLoading(true);
    try {
      const data = await this.api.audioUsbBrowse(deviceId, path);
      this.audioUsbState.path = data.path || '';
      this.audioUsbState.deviceLabel = data.device?.label || this.audioUsbState.deviceLabel;
      this.renderUsbBrowser(data);
    } catch (e) {
      console.error('USB browse failed', e);
      this.showUsbEmpty('Unable to browse device');
    } finally {
      this.setUsbLoading(false);
    }
  }

  renderUsbBrowser(data) {
    if (!this.audioUsbBrowser || !this.audioUsbList) return;
    this.toggleUsbBrowser(true);
    this.audioUsbList.innerHTML = '';
    const directories = Array.isArray(data.directories) ? data.directories : [];
    const tracks = Array.isArray(data.tracks) ? data.tracks : [];
    if (!directories.length && !tracks.length) {
      const empty = document.createElement('div');
      empty.className = 'list-group-item empty-state small';
      empty.textContent = 'Folder is empty';
      this.audioUsbList.append(empty);
    } else {
      directories.forEach(dir => {
        if (!dir || !dir.path) return;
        const item = document.createElement('div');
        item.className = 'list-group-item';
        const info = document.createElement('div');
        info.className = 'usb-entry';
        const title = document.createElement('span');
        title.textContent = dir.name || dir.path;
        const sub = document.createElement('span');
        sub.className = 'usb-path';
        sub.textContent = dir.path;
        info.append(title, sub);
        const openBtn = document.createElement('button');
        openBtn.type = 'button';
        openBtn.className = 'btn btn-outline-primary btn-sm btn-add';
        openBtn.dataset.usbAction = 'open';
        openBtn.dataset.usbPath = dir.path;
        openBtn.textContent = 'Open';
        item.append(info, openBtn);
        this.audioUsbList.append(item);
      });
      tracks.forEach(track => {
        if (!track || !track.path) return;
        const item = document.createElement('div');
        item.className = 'list-group-item';
        const info = document.createElement('div');
        info.className = 'usb-entry';
        const title = document.createElement('span');
        title.textContent = track.name || track.path;
        const sub = document.createElement('span');
        sub.className = 'usb-path';
        sub.textContent = track.path;
        info.append(title, sub);
        const addBtn = document.createElement('button');
        addBtn.type = 'button';
        addBtn.className = 'btn btn-outline-light btn-sm btn-add';
        addBtn.dataset.usbAction = 'add';
        addBtn.dataset.usbPath = track.path;
        addBtn.dataset.usbName = track.name || track.path;
        addBtn.textContent = 'Add';
        item.append(info, addBtn);
        this.audioUsbList.append(item);
      });
    }
    if (this.audioUsbBreadcrumb) {
      this.audioUsbBreadcrumb.innerHTML = '';
      const rootBtn = document.createElement('button');
      rootBtn.type = 'button';
      rootBtn.dataset.usbPath = '';
      rootBtn.textContent = data.device?.label || 'Root';
      this.audioUsbBreadcrumb.append(rootBtn);
      const crumbs = Array.isArray(data.breadcrumbs) ? data.breadcrumbs : [];
      crumbs.forEach(crumb => {
        const divider = document.createElement('span');
        divider.className = 'text-muted small';
        divider.textContent = '›';
        this.audioUsbBreadcrumb.append(divider);
        const crumbBtn = document.createElement('button');
        crumbBtn.type = 'button';
        crumbBtn.dataset.usbPath = crumb.path || '';
        crumbBtn.textContent = crumb.name || crumb.path || '';
        this.audioUsbBreadcrumb.append(crumbBtn);
      });
    }
    if (this.audioUsbMeta) {
      const location = data.path ? `/${data.path}` : '/';
      const parts = [];
      parts.push(`${directories.length} folders`);
      parts.push(`${tracks.length} tracks`);
      this.audioUsbMeta.textContent = `${location} • ${parts.join(' • ')}`;
    }
  }

  updateAudioStatus() {
    this.api.audioQueueState().then(d => {
      if (this.audioStatus) this.audioStatus.textContent = `Status: ${d.status || 'unknown'}`;
      if (this.audioCurrent) this.audioCurrent.textContent = d.current || 'Nothing playing';
      this.renderAudioQueue(this.audioQueueStateList, d.queue, 'Queue empty');
      this.renderAudioQueue(this.audioPriorityQueue, d.priority, 'No interrupts queued');
      this.renderAudioQueue(this.audioClipQueue, d.clips, 'No clips queued');
      if (this.audioLoopToggle && typeof d.loop === 'boolean') {
        this.audioLoopToggle.checked = Boolean(d.loop);
      }
    }).catch(e => console.error('Queue status failed', e));
  }

  addTrackToPlaylist(track) {
    if (!this.audioPlaylist) return;
    const item = typeof track === 'string'
      ? { source: 'library', path: track, label: track }
      : { source: 'library', ...track };
    if (!item.path) return;
    const existingEmpty = this.audioPlaylist.querySelector('.empty-state');
    if (existingEmpty) existingEmpty.remove();
    const row = document.createElement('div');
    row.className = 'list-group-item';
    row.dataset.source = item.source || 'library';
    row.dataset.path = item.path;
    row.dataset.label = item.label || item.path;
    if (item.device) row.dataset.device = item.device;
    if (item.deviceLabel) row.dataset.deviceLabel = item.deviceLabel;
    const info = document.createElement('div');
    info.className = 'flex-grow-1';
    const title = document.createElement('div');
    title.className = 'fw-semibold';
    title.textContent = item.label || item.path;
    const meta = document.createElement('div');
    meta.className = 'playlist-meta';
    if ((item.source || 'library') === 'usb') {
      meta.textContent = `${item.deviceLabel || 'USB'} • ${item.path}`;
    } else {
      meta.textContent = 'Library';
    }
    info.append(title, meta);
    const removeBtn = document.createElement('button');
    removeBtn.type = 'button';
    removeBtn.className = 'btn btn-outline-light btn-sm remove-track';
    removeBtn.textContent = 'Remove';
    removeBtn.addEventListener('click', (event) => {
      event.stopPropagation();
      row.remove();
      this.updatePlaylistEmptyState();
    });
    row.append(info, removeBtn);
    this.audioPlaylist.append(row);
    this.updatePlaylistEmptyState();
  }

  updatePlaylistEmptyState() {
    if (!this.audioPlaylist) return;
    const hasItem = this.audioPlaylist.querySelector('[data-source]');
    const empty = this.audioPlaylist.querySelector('.empty-state');
    if (hasItem) {
      if (empty) empty.remove();
      return;
    }
    if (!empty) {
      const placeholder = document.createElement('div');
      placeholder.className = 'list-group-item empty-state small text-muted';
      placeholder.textContent = 'Playlist empty. Tap a track to add it.';
      this.audioPlaylist.append(placeholder);
    }
  }

  async processTrackAction(item, action) {
    if (!item) return;
    if (item.source === 'usb') {
      if (!item.device) throw new Error('Missing USB device');
      return action === 'play'
        ? this.api.audioUsbPlay(item.device, item.path)
        : this.api.audioUsbQueue(item.device, item.path);
    }
    return action === 'play'
      ? this.api.audioPlay(item.path)
      : this.api.audioQueue(item.path);
  }

  async playPlaylist() {
    if (!this.audioPlaylist) return;
    const items = Array.from(this.audioPlaylist.querySelectorAll('[data-source]')).map(el => ({
      source: el.dataset.source,
      path: el.dataset.path,
      device: el.dataset.device,
      deviceLabel: el.dataset.deviceLabel,
      label: el.dataset.label,
    }));
    if (!items.length) { this.showToast('Playlist empty'); return; }
    try {
      await this.processTrackAction(items[0], 'play');
      for (const item of items.slice(1)) {
        await this.processTrackAction(item, 'queue');
      }
      this.updateAudioStatus();
    } catch (e) {
      console.error('Play failed', e);
      this.showToast('Play failed');
    }
  }

  async toggleMic() {
    if (this.recorder && this.recorder.state === 'recording') {
      this.recorder.stop();
      this.micBtn?.classList.remove('recording');
      return;
    }
    try {
      const compatGetUserMedia =
        navigator.mediaDevices?.getUserMedia ??
        navigator.getUserMedia?.bind(navigator) ??
        navigator.webkitGetUserMedia?.bind(navigator) ??
        navigator.mozGetUserMedia?.bind(navigator);

      if (!compatGetUserMedia) {
        throw new Error('getUserMedia unavailable');
      }

      const stream = navigator.mediaDevices?.getUserMedia
        ? await navigator.mediaDevices.getUserMedia({ audio: true })
        : await new Promise((res, rej) =>
            compatGetUserMedia({ audio: true }, res, rej)
          );
      const chunks = [];
      this.recorder = new MediaRecorder(stream);
      this.recorder.ondataavailable = e => chunks.push(e.data);
      this.recorder.onstop = () => {
        const blob = new Blob(chunks, { type: 'audio/webm' });
        this.api.transcribeAudio(blob).catch(err => console.error('ASR failed', err));
        stream.getTracks().forEach(t => t.stop());
        this.recorder = null;
        this.micBtn?.classList.remove('recording');
      };
      this.recorder.start();
      this.micBtn?.classList.add('recording');
      setTimeout(() => this.recorder && this.recorder.stop(), 4000);
    } catch (e) {
      console.error('Microphone error', e);
      let msg;
      if (e.message === 'getUserMedia unavailable') {
        msg = 'Mic unsupported';
      } else if (e.name === 'NotAllowedError' || e.name === 'PermissionDeniedError') {
        msg = 'Mic permission denied';
      } else {
        msg = 'Mic unavailable';
      }
      this.showToast(msg);
    }
  }

  async openOledScreenModal() {
    if (!this.oledModal || !this.oledForm) return;
    const ifaceNames = Object.keys(this.interfaces || {}).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
    if (!ifaceNames.length) {
      this.showToast('Add an interface before configuring an OLED screen');
      return;
    }
    const settings = this.cache?.settings || {};
    const profiles = Array.isArray(settings.i2c_screens) ? settings.i2c_screens : [];
    this.oledProfiles = profiles;
    if (this.oledProfile) {
      const opts = ['<option value="">New profile</option>', ...profiles.map((p) => `<option value="${p.id}">${p.name || p.id}</option>`)];
      this.oledProfile.innerHTML = opts.join('');
      this.oledProfile.value = profiles[0]?.id || '';
    }
    await this.onOledProfileChange();
    await this.showModalSafely(this.oledModal);
  }

  async onOledProfileChange() {
    const settings = this.cache?.settings || {};
    const ifaceNames = Object.keys(this.interfaces || {}).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
    const profiles = Array.isArray(settings.i2c_screens) ? settings.i2c_screens : [];
    const selectedId = this.oledProfile?.value || '';
    const selected = profiles.find((p) => p.id === selectedId) || null;
    const preferredInterface = selected?.interface && ifaceNames.includes(selected.interface)
      ? selected.interface
      : (settings.screen_interface && ifaceNames.includes(settings.screen_interface) ? settings.screen_interface : ifaceNames[0]);

    if (this.oledProfileName) this.oledProfileName.value = selected?.name || '';
    if (this.oledInterface) {
      this.oledInterface.innerHTML = ifaceNames.map(name => `<option value="${name}">${name}</option>`).join('');
      this.oledInterface.value = preferredInterface || '';
    }
    if (this.oledAddress) this.oledAddress.value = selected?.address || '0x3C';
    if (this.oledSlug) this.oledSlug.value = selected?.slug || '';
    if (this.oledMessage) this.oledMessage.value = selected?.message_text || '';
    const preferredSda = selected?.interface === preferredInterface ? selected?.sda ?? '' : '';
    const preferredScl = selected?.interface === preferredInterface ? selected?.scl ?? '' : '';
    const preferredBus = selected?.interface === preferredInterface ? selected?.bus : undefined;
    await this.onOledInterfaceChange(preferredInterface, { preferredSda, preferredScl, bus: preferredBus });
  }

  updateOledInterfaceDetails(ifaceName) {
    if (!this.oledInterfaceDetails) return;
    if (!ifaceName) {
      this.oledInterfaceDetails.textContent = '';
      return;
    }
    const ifaceData = this.interfaces?.[ifaceName] || {};
    const details = [];
    if (ifaceData.bus !== undefined && ifaceData.bus !== null && ifaceData.bus !== '') {
      details.push(`Bus ${ifaceData.bus}`);
    }
    if (ifaceData.address) {
      details.push(`Address ${ifaceData.address}`);
    }
    this.oledInterfaceDetails.textContent = details.length
      ? details.join(' · ')
      : 'No bus or address configured for this interface.';
  }

  setOledPinVisibility(showPins, hasInterface = true) {
    const showAutoNote = hasInterface && !showPins;
    this.oledPinRow?.classList.toggle('d-none', !showPins);
    this.oledPinNote?.classList.toggle('d-none', !showAutoNote);
    const updateSelect = (el, placeholder) => {
      if (!el) return;
      el.required = !!showPins;
      el.disabled = !showPins;
      if (!showPins) {
        el.value = '';
        if (!hasInterface) {
          el.innerHTML = `<option value="">${placeholder}</option>`;
        }
      }
    };
    updateSelect(this.oledSda, 'Select SDA');
    updateSelect(this.oledScl, 'Select SCL');
  }

  async onOledInterfaceChange(ifaceName, options = {}) {
    if (!this.oledForm) return;
    this.updateOledInterfaceDetails(ifaceName);
    const resolveBus = (val) => {
      if (val === null || val === undefined || val === '') return '';
      const num = Number(val);
      return Number.isFinite(num) ? String(num) : String(val);
    };
    if (!ifaceName) {
      this.setOledPinVisibility(false, false);
      if (this.oledBus && !options.preserveBus) this.oledBus.value = '';
      return;
    }
    const ifaceData = this.interfaces?.[ifaceName] || {};
    const ifaceType = this.normalizeInterfaceType(ifaceData?.type);
    const requiresPins = ifaceType === 'ESP32';
    this.setOledPinVisibility(requiresPins, true);
    const applyBus = () => {
      if (!this.oledBus) return;
      const defaultBus = options.preserveBus && this.oledBus.value
        ? this.oledBus.value
        : resolveBus(options.bus ?? ifaceData.bus ?? '');
      if (!options.preserveBus || !this.oledBus.value) {
        this.oledBus.value = defaultBus;
      }
    };
    if (!requiresPins) {
      applyBus();
      return;
    }
    const pinMap = await this.getPinMap(ifaceType, ifaceData);
    const pinEntries = pinMap ? Object.entries(pinMap) : [];
    const pinOptions = pinEntries
      .sort((a, b) => {
        const labelA = (a[1]?.name || String(a[0])).toString();
        const labelB = (b[1]?.name || String(b[0])).toString();
        return labelA.localeCompare(labelB, undefined, { sensitivity: 'base', numeric: true });
      })
      .map(([pin, info]) => ({ value: String(pin), label: this.formatPinOptionLabel(pin, info) }));
    const applyOptions = (selectEl, placeholder, selected) => {
      if (!selectEl) return;
      const current = selected !== undefined && selected !== null ? String(selected) : '';
      const optionsHtml = [`<option value="">${placeholder}</option>`, ...pinOptions.map(opt => `<option value="${opt.value}">${opt.label}</option>`)];
      selectEl.innerHTML = optionsHtml.join('');
      selectEl.disabled = pinOptions.length === 0;
      selectEl.value = current;
      if (current && selectEl.value !== current) {
        selectEl.value = '';
      }
    };
    applyOptions(this.oledSda, 'Select SDA', options.preferredSda ?? '');
    applyOptions(this.oledScl, 'Select SCL', options.preferredScl ?? '');
    if (pinOptions.length === 0) {
      this.showToast('No pins available for this interface');
    }
    applyBus();
  }

  async submitOledScreen() {
    if (!this.oledForm) return;
    const iface = this.oledInterface?.value?.trim();
    const ifaceType = this.getInterfaceType(iface);
    const requiresPins = ifaceType === 'ESP32';
    let sda;
    let scl;
    if (requiresPins) {
      sda = parseInt(this.oledSda?.value ?? '', 10);
      scl = parseInt(this.oledScl?.value ?? '', 10);
    }
    const name = this.oledProfileName?.value?.trim() || '';
    const message_text = this.oledMessage?.value?.trim() || '';
    const slug = this.oledSlug?.value?.trim();
    const address = this.oledAddress?.value?.trim() || '0x3C';
    const busRaw = this.oledBus?.value?.trim() ?? '';
    if (!iface) {
      this.showToast('Select an interface');
      return;
    }
    if (requiresPins && (Number.isNaN(sda) || Number.isNaN(scl))) {
      this.showToast('Choose SDA and SCL pins');
      return;
    }
    if (!message_text) {
      this.showToast('Enter display message text');
      return;
    }
    const payload = { name, interface: iface, message_text, address, render_mode: 'text' };
    if (requiresPins) {
      payload.sda = sda;
      payload.scl = scl;
    }
    if (slug) payload.slug = slug;
    if (busRaw !== '') {
      const busNum = Number(busRaw);
      if (Number.isNaN(busNum)) {
        this.showToast('I2C bus must be numeric');
        return;
      }
      payload.bus = busNum;
    }
    try {
      const selectedId = this.oledProfile?.value || '';
      if (selectedId) {
        await this.api.updateI2cScreen(selectedId, payload);
      } else {
        await this.api.createI2cScreen(payload);
      }
      await this.api.saveOledScreen({ ...payload, id: selectedId || undefined, message: message_text, slug });
      await this.loadAll();
      this.oledModal?.hide();
      this.showToast('OLED screen profile saved');
    } catch (err) {
      console.error('OLED screen save failed', err);
      this.showMessage(err.message || 'Failed to save OLED screen');
    }
  }

  showMessage(msg) {
    if (this.msgModal && this.msgModalBody) {
      this.msgModalBody.textContent = msg;
      this.showModalSafely(this.msgModal);
    } else {
      alert(msg);
    }
  }
}

// ----------- Initialize on DOM Ready -----------
document.addEventListener('DOMContentLoaded', () => {
  const api = new ApiClient();
  new UiController(api);
});
