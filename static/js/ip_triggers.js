const card = document.getElementById('ipTriggersCard');
if (!card) {
  console.warn('IP trigger card not found; skipping init');
}

const bootstrapRef = window.bootstrap;
const devices = (() => {
  try {
    return JSON.parse(card?.dataset.devices ?? '[]');
  } catch (err) {
    console.error('Failed to parse device dataset', err);
    return [];
  }
})();

const sequenceNames = (() => {
  if (!card) return [];
  try {
    const raw = JSON.parse(card.dataset.sequences ?? '[]');
    if (!Array.isArray(raw)) return [];
    const seen = new Set();
    const names = [];
    for (const entry of raw) {
      let value = '';
      if (typeof entry === 'string') {
        value = entry.trim();
      } else if (entry && typeof entry === 'object' && 'name' in entry) {
        value = String(entry.name ?? '').trim();
      }
      if (!value || seen.has(value)) continue;
      seen.add(value);
      names.push(value);
    }
    names.sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
    return names;
  } catch (err) {
    console.error('Failed to parse sequence dataset', err);
    return [];
  }
})();

const profiles = (() => {
  if (!card) return [];
  try {
    const raw = JSON.parse(card.dataset.profiles ?? '[]');
    return Array.isArray(raw) ? raw : [];
  } catch (err) {
    console.error('Failed to parse profile dataset', err);
    return [];
  }
})();

const POLL_INTERVAL_FALLBACK = 5;

const triggerListEl = document.getElementById('ipTriggersList');
const noTriggersEl = document.getElementById('noIpTriggersMessage');
const feedbackEl = document.getElementById('ipTriggerFeedback');
const triggerForm = document.getElementById('triggerForm');
const formAlertEl = document.getElementById('triggerFormAlert');
const triggerModalEl = document.getElementById('triggerModal');
const confirmDeleteModalEl = document.getElementById('confirmDeleteModal');

const triggerModal = triggerModalEl && bootstrapRef ? new bootstrapRef.Modal(triggerModalEl) : null;
const confirmDeleteModal = confirmDeleteModalEl && bootstrapRef ? new bootstrapRef.Modal(confirmDeleteModalEl) : null;

const triggerIdInput = document.getElementById('triggerId');
const triggerNameInput = document.getElementById('triggerName');
const triggerLabelInput = document.getElementById('triggerLabel');
const triggerIpInput = document.getElementById('triggerIp');
const triggerDeviceSelect = document.getElementById('triggerDevice');
const triggerProfilesSelect = document.getElementById('triggerProfiles');
const triggerPollIntervalInput = document.getElementById('triggerPollInterval');
const triggerOfflineGraceInput = document.getElementById('triggerOfflineGrace');
const triggerOnlineGraceInput = document.getElementById('triggerOnlineGrace');
const triggerRespectScheduleInput = document.getElementById('triggerRespectSchedule');
const triggerScheduleInput = document.getElementById('triggerSchedule');
const triggerScheduleList = document.getElementById('triggerScheduleList');
const triggerScheduleEmpty = document.getElementById('triggerScheduleEmpty');
const triggerScheduleTimeInput = document.getElementById('triggerScheduleTime');
const triggerScheduleEndInput = document.getElementById('triggerScheduleEnd');
const triggerScheduleActionSelect = document.getElementById('triggerScheduleAction');
const triggerSchedulePersistInput = document.getElementById('triggerSchedulePersist');
const triggerScheduleAddButton = document.getElementById('triggerScheduleAdd');
const triggerScheduleDaysContainer = document.getElementById('triggerScheduleDays');
const triggerScheduleFeedback = document.getElementById('triggerScheduleFeedback');
const onlineStateSelect = document.getElementById('onlineState');
const onlineSequenceSelect = document.getElementById('onlineSequence');
const onlineCooldownInput = document.getElementById('onlineCooldown');
const onlineTimerInput = document.getElementById('onlineTimer');
const offlineStateSelect = document.getElementById('offlineState');
const offlineSequenceSelect = document.getElementById('offlineSequence');
const offlineCooldownInput = document.getElementById('offlineCooldown');
const offlineTimerInput = document.getElementById('offlineTimer');
const deleteTriggerButton = document.getElementById('deleteTriggerButton');
const triggerRearmInput = document.getElementById('triggerRearmDelay');
const testPingButton = document.getElementById('testPingButton');
const confirmDeleteButton = document.getElementById('confirmDeleteButton');
const confirmDeleteNameEl = document.getElementById('confirmDeleteName');
const createTriggerButton = document.getElementById('createTriggerButton');
const disableAllButton = document.getElementById('disableAllTriggers');
const enableAllButton = document.getElementById('enableAllTriggers');
const individualScheduleSection = document.getElementById('individualScheduleSection');
const masterScheduleToggle = document.getElementById('masterScheduleToggle');
const masterScheduleList = document.getElementById('masterScheduleList');
const masterScheduleEmpty = document.getElementById('masterScheduleEmpty');
const masterScheduleTimeInput = document.getElementById('masterScheduleTime');
const masterScheduleEndInput = document.getElementById('masterScheduleEnd');
const masterScheduleDaysContainer = document.getElementById('masterScheduleDays');
const masterScheduleActionSelect = document.getElementById('masterScheduleAction');
const masterSchedulePersistInput = document.getElementById('masterSchedulePersist');
const masterScheduleAddButton = document.getElementById('masterScheduleAdd');
const masterScheduleFeedback = document.getElementById('masterScheduleFeedback');
const masterScheduleResetButton = document.getElementById('masterScheduleReset');
const masterScheduleSaveButton = document.getElementById('masterScheduleSave');
const masterScheduleValueInput = document.getElementById('masterScheduleValue');
const masterScheduleBuilder = document.getElementById('masterScheduleBuilder');
const rememberedIpList = document.getElementById('rememberedIpList');
const activeProfileIndicator = document.getElementById('activeProfileIndicator');
const profileOverrideIndicator = document.getElementById('profileOverrideIndicator');
const profileQuickSwitch = document.getElementById('profileQuickSwitch');
const profileOverrideUntil = document.getElementById('profileOverrideUntil');
const applyProfileSwitch = document.getElementById('applyProfileSwitch');
const clearProfileOverride = document.getElementById('clearProfileOverride');
const profileSelectionFeedback = document.getElementById('profileSelectionFeedback');

const REMEMBERED_IPS_KEY = 'homeauto.ipTriggers.rememberedIps';
const MAX_REMEMBERED_IPS = 50;

const triggerStore = new Map();
const rememberedIps = new Map();
let scheduleRules = [];
let masterScheduleRules = [];
let masterScheduleEnabled = false;
let profileState = null;

function getCsrfToken() {
  const match = document.cookie.match(/csrf_token=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

function showAlert(el, message, type = 'success') {
  if (!el) return;
  el.classList.remove('d-none', 'alert-success', 'alert-danger', 'alert-warning', 'alert-info');
  el.classList.add(`alert-${type}`);
  el.textContent = message;
}

function hideAlert(el) {
  if (!el) return;
  el.classList.add('d-none');
  el.classList.remove('alert-success', 'alert-danger', 'alert-warning', 'alert-info');
  el.textContent = '';
}

function setProfileFeedback(message, type = 'muted') {
  if (!profileSelectionFeedback) return;
  profileSelectionFeedback.className = 'form-text mt-2';
  if (type === 'danger') profileSelectionFeedback.classList.add('text-danger');
  if (type === 'success') profileSelectionFeedback.classList.add('text-success');
  if (type === 'warning') profileSelectionFeedback.classList.add('text-warning');
  if (type === 'muted') profileSelectionFeedback.classList.add('text-muted');
  profileSelectionFeedback.textContent = message || '';
}

function formatDateTime(value) {
  if (!value) return '';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return parsed.toLocaleString();
}

function renderProfileState() {
  if (!profileState) return;
  const active = profileState.effective_profile || profileState.active_profile;
  if (activeProfileIndicator) {
    activeProfileIndicator.textContent = active
      ? `Current profile: ${active}`
      : 'No active profile selected';
  }

  if (profileOverrideIndicator) {
    const override = profileState.override || {};
    if (override.active) {
      const untilText = override.expires_at ? ` until ${formatDateTime(override.expires_at)}` : '';
      profileOverrideIndicator.textContent = `Temporary override: ${override.profile || active}${untilText}`;
      profileOverrideIndicator.classList.remove('d-none');
    } else {
      profileOverrideIndicator.textContent = '';
      profileOverrideIndicator.classList.add('d-none');
    }
  }

  if (profileQuickSwitch) {
    profileQuickSwitch.innerHTML = '';
    const rows = Array.isArray(profileState.profiles) ? profileState.profiles : [];
    for (const row of rows) {
      if (!row?.enabled) continue;
      const option = document.createElement('option');
      option.value = row.name;
      option.textContent = row.label || row.name;
      option.selected = Boolean(row.active);
      profileQuickSwitch.appendChild(option);
    }
  }
}

async function loadProfileState() {
  try {
    const response = await fetch('/api/ip-triggers/profile-selection');
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || 'Failed to load profile selection');
    }
    profileState = data;
    renderProfileState();
    setProfileFeedback('');
  } catch (error) {
    console.error(error);
    setProfileFeedback(error.message || 'Failed to load profile state', 'danger');
  }
}

async function applyProfileSelection({ clearOverride = false } = {}) {
  const csrfToken = getCsrfToken();
  if (!csrfToken) {
    setProfileFeedback('Unable to locate CSRF token', 'danger');
    return;
  }
  const selected = profileQuickSwitch?.value;
  if (!selected && !clearOverride) {
    setProfileFeedback('Select a profile first', 'warning');
    return;
  }
  const untilText = (profileOverrideUntil?.value || '').trim();
  const override = Boolean(untilText) && !clearOverride;
  const payload = {
    profile: selected,
    override,
    clear_override: clearOverride,
  };
  if (untilText && !clearOverride) {
    payload.override_until = new Date(untilText).toISOString();
  }

  try {
    const response = await fetch('/api/ip-triggers/profile-selection', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken,
      },
      body: JSON.stringify(payload),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      setProfileFeedback(data.error || 'Failed to apply profile', 'danger');
      return;
    }
    profileState = data;
    renderProfileState();
    setProfileFeedback(clearOverride ? 'Temporary override cleared' : 'Profile updated', 'success');
    await loadTriggers();
  } catch (error) {
    console.error(error);
    setProfileFeedback(error.message || 'Failed to apply profile', 'danger');
  }
}


function normalizeIpKey(value) {
  if (typeof value !== 'string') return '';
  return value.trim().toLowerCase();
}

function renderRememberedIps() {
  if (!rememberedIpList) return;
  rememberedIpList.innerHTML = '';
  for (const entry of rememberedIps.values()) {
    const option = document.createElement('option');
    option.value = entry.ip_address;
    option.label = entry.label ? `${entry.label} (${entry.ip_address})` : entry.ip_address;
    rememberedIpList.appendChild(option);
  }
}

function persistRememberedIps() {
  try {
    const payload = Array.from(rememberedIps.values()).slice(0, MAX_REMEMBERED_IPS);
    window.localStorage.setItem(REMEMBERED_IPS_KEY, JSON.stringify(payload));
  } catch (error) {
    console.warn('Failed to persist remembered IPs', error);
  }
}

function rememberIp(ipAddress, label = '') {
  if (typeof ipAddress !== 'string') return;
  const ip = ipAddress.trim();
  if (!ip) return;
  const key = normalizeIpKey(ip);
  const labelText = typeof label === 'string' ? label.trim() : '';
  const current = rememberedIps.get(key);
  rememberedIps.delete(key);
  rememberedIps.set(key, {
    ip_address: ip,
    label: labelText || current?.label || '',
  });
  while (rememberedIps.size > MAX_REMEMBERED_IPS) {
    const oldestKey = rememberedIps.keys().next().value;
    rememberedIps.delete(oldestKey);
  }
  renderRememberedIps();
  persistRememberedIps();
}

function loadRememberedIps() {
  rememberedIps.clear();
  try {
    const raw = window.localStorage.getItem(REMEMBERED_IPS_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        for (const item of parsed) {
          if (!item || typeof item !== 'object') continue;
          rememberIp(item.ip_address, item.label);
        }
      }
    }
  } catch (error) {
    console.warn('Failed to load remembered IPs', error);
  }
}

function rememberIpsFromTriggers(triggers) {
  if (!Array.isArray(triggers)) return;
  for (const trigger of triggers) {
    rememberIp(trigger?.ip_address, trigger?.label || trigger?.name || '');
  }
}

function applyRememberedLabelForIp() {
  if (!triggerIpInput || !triggerLabelInput) return;
  const key = normalizeIpKey(triggerIpInput.value);
  if (!key) return;
  const remembered = rememberedIps.get(key);
  if (!remembered?.label) return;
  if ((triggerLabelInput.value || '').trim()) return;
  triggerLabelInput.value = remembered.label;
}

function formatNumber(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '';
  if (Math.abs(num - Math.round(num)) < 1e-6) {
    return String(Math.round(num));
  }
  return num.toFixed(1).replace(/\.0$/, '');
}

function buildActionSummary(action) {
  if (!action || typeof action !== 'object') {
    return 'No action';
  }
  const parts = [];
  if ('state' in action && action.state !== undefined && action.state !== null) {
    const numericState = Number(action.state);
    if (Number.isNaN(numericState)) {
      parts.push(String(action.state) === '1' ? 'Turn on' : 'Turn off');
    } else {
      parts.push(numericState === 1 ? 'Turn on' : 'Turn off');
    }
  }
  if (action.sequence) {
    parts.push(`Sequence: ${action.sequence}`);
  }
  const cooldownSeconds = Number(action.cooldown_seconds ?? action.cooldown);
  if (Number.isFinite(cooldownSeconds) && cooldownSeconds > 0) {
    parts.push(`cooldown ${formatNumber(cooldownSeconds)}s`);
  }
  const holdMinutes = Number(action.hold_minutes ?? action.timer_minutes);
  if (Number.isFinite(holdMinutes) && holdMinutes > 0) {
    parts.push(`timer ${formatNumber(holdMinutes)}m`);
  }
  if (!parts.length) {
    return 'No action';
  }
  return parts.join(' · ');
}

function scheduleEntryToRule(entry) {
  if (typeof entry === 'string') {
    return entry.trim();
  }
  if (!entry || typeof entry !== 'object') return '';
  const rawRule = typeof entry.rrule === 'string' ? entry.rrule.trim() : '';
  if (!rawRule) return '';
  const rulePart = rawRule.toUpperCase().startsWith('RRULE') ? rawRule : `RRULE:${rawRule}`;
  const stateRaw = entry.state;
  let stateText = '';
  if (typeof stateRaw === 'string') {
    stateText = stateRaw.trim().toUpperCase() === 'OFF' ? 'OFF' : 'ON';
  } else {
    stateText = Number(stateRaw) === 0 ? 'OFF' : 'ON';
  }
  let action = stateText || 'ON';
  if (entry.persist) {
    if (entry.until) {
      action += `;PERSIST=${entry.until}`;
    } else {
      action += ';PERSIST';
    }
  }
  return `${rulePart}=${action}`;
}

function scheduleListToRules(schedule) {
  if (!Array.isArray(schedule)) return [];
  const rules = [];
  for (const entry of schedule) {
    const rule = scheduleEntryToRule(entry);
    if (rule) rules.push(rule);
  }
  return rules;
}

function formatScheduleSummary(schedule) {
  const rules = scheduleListToRules(schedule);
  if (!rules.length) return '';
  const preview = rules.slice(0, 2);
  if (rules.length > 2) {
    preview.push(`+${rules.length - 2} more`);
  }
  return preview.join('; ');
}

function describeScheduleRule(rule) {
  if (typeof rule !== 'string') return '';
  const trimmed = rule.trim();
  if (!trimmed) return '';

  // Split from the *final* rule/action separator so RRULE params like
  // FREQ=WEEKLY;BYHOUR=14 are never mistaken for the action payload.
  const splitMatch = trimmed.match(/^(.*)([=|])(ON|OFF|0|1)([;|].*)?$/i);
  const rulePart = splitMatch ? splitMatch[1].trim() : trimmed;
  const actionPart = splitMatch
    ? `${splitMatch[3]}${splitMatch[4] || ''}`
    : 'ON';

  try {
    const normalized = rulePart.replace(/^RRULE:?/i, '');
    const params = new URLSearchParams(normalized.replace(/;/g, '&'));
    const freq = (params.get('FREQ') || '').toUpperCase();
    const daysRaw = (params.get('BYDAY') || '').split(',').filter(Boolean);
    const dayText = daysRaw.length ? daysRaw.join(', ') : freq === 'DAILY' ? 'Daily' : freq || '';
    const hourRaw = params.get('BYHOUR');
    const minuteRaw = params.get('BYMINUTE');
    const hour = hourRaw !== null && hourRaw !== '' ? String(Number.parseInt(hourRaw, 10)).padStart(2, '0') : '00';
    const minute = minuteRaw !== null && minuteRaw !== '' ? String(Number.parseInt(minuteRaw, 10)).padStart(2, '0') : '00';
    const actionParts = actionPart.split(';').filter(Boolean);
    let baseAction = actionParts.shift() || '';
    if (baseAction === '1') {
      baseAction = 'ON';
    } else if (baseAction === '0') {
      baseAction = 'OFF';
    }
    let text = `${dayText} ${hour}:${minute} -> ${baseAction}`.trim();
    for (const extra of actionParts) {
      const upper = extra.toUpperCase();
      if (upper === 'PERSIST') {
        text += ' persist';
      } else if (upper.startsWith('PERSIST=')) {
        text += ` persist until ${extra.split('=')[1]}`;
      }
    }
    return text.trim();
  } catch (error) {
    console.error('Failed to describe schedule rule', rule, error);
    return trimmed;
  }
}

function setScheduleFeedback(message) {
  if (!triggerScheduleFeedback) return;
  if (!message) {
    triggerScheduleFeedback.classList.add('d-none');
    triggerScheduleFeedback.textContent = '';
    return;
  }
  triggerScheduleFeedback.textContent = message;
  triggerScheduleFeedback.classList.remove('d-none');
}

function updateScheduleHiddenInput() {
  if (!triggerScheduleInput) return;
  triggerScheduleInput.value = scheduleRules.join('\n');
}

function renderScheduleRules() {
  if (!triggerScheduleList) return;
  triggerScheduleList.innerHTML = '';
  if (!scheduleRules.length) {
    triggerScheduleList.classList.add('d-none');
    if (triggerScheduleEmpty) triggerScheduleEmpty.classList.remove('d-none');
    updateScheduleHiddenInput();
    return;
  }
  triggerScheduleList.classList.remove('d-none');
  if (triggerScheduleEmpty) triggerScheduleEmpty.classList.add('d-none');
  scheduleRules.forEach((rule, index) => {
    const item = document.createElement('li');
    item.className = 'list-group-item d-flex justify-content-between align-items-center';
    item.dataset.index = String(index);
    const label = document.createElement('span');
    label.textContent = describeScheduleRule(rule) || rule;
    item.appendChild(label);
    const removeButton = document.createElement('button');
    removeButton.type = 'button';
    removeButton.className = 'btn btn-sm btn-outline-danger';
    removeButton.dataset.action = 'remove-schedule';
    removeButton.textContent = 'Remove';
    item.appendChild(removeButton);
    triggerScheduleList.appendChild(item);
  });
  updateScheduleHiddenInput();
}

function setScheduleRules(rules) {
  scheduleRules = [];
  if (Array.isArray(rules)) {
    for (const entry of rules) {
      const rule = scheduleEntryToRule(entry);
      if (rule) scheduleRules.push(rule);
    }
  }
  renderScheduleRules();
  setScheduleFeedback('');
}

function resetScheduleInputs() {
  if (triggerScheduleTimeInput) triggerScheduleTimeInput.value = '';
  if (triggerScheduleActionSelect) triggerScheduleActionSelect.value = 'ON';
  if (triggerSchedulePersistInput) triggerSchedulePersistInput.checked = false;
  if (triggerScheduleEndInput) {
    triggerScheduleEndInput.value = '';
    triggerScheduleEndInput.classList.add('d-none');
  }
  if (triggerScheduleDaysContainer) {
    triggerScheduleDaysContainer
      .querySelectorAll('input[type="checkbox"]')
      .forEach((input) => {
        input.checked = false;
      });
  }
  setScheduleFeedback('');
}

function collectScheduleDays(container) {
  if (!container) return [];
  return Array.from(
    container.querySelectorAll('input[type="checkbox"]:checked'),
  )
    .map((input) => input.value)
    .filter((value) => typeof value === 'string' && value.trim().length > 0);
}

function addScheduleRule() {
  if (!triggerScheduleTimeInput || !triggerScheduleDaysContainer) return;
  setScheduleFeedback('');
  const timeValue = triggerScheduleTimeInput.value;
  const days = collectScheduleDays(triggerScheduleDaysContainer);
  if (!timeValue || !days.length) {
    setScheduleFeedback('Select a start time and at least one day.');
    return;
  }
  const [hourStr, minuteStr] = timeValue.split(':');
  const hour = Number.parseInt(hourStr, 10);
  const minute = Number.parseInt(minuteStr, 10);
  if (Number.isNaN(hour) || Number.isNaN(minute)) {
    setScheduleFeedback('Enter a valid start time.');
    return;
  }
  const rule = `RRULE:FREQ=WEEKLY;BYDAY=${days.join(',')};BYHOUR=${hour};BYMINUTE=${minute}`;
  let action = triggerScheduleActionSelect?.value || 'ON';
  if (triggerSchedulePersistInput?.checked) {
    const endValue = triggerScheduleEndInput?.value;
    action += endValue ? `;PERSIST=${endValue}` : ';PERSIST';
  }
  const delimiter = scheduleRules.some((existing) => existing.includes('|')) ? '|' : '=';
  scheduleRules.push(`${rule}${delimiter}${action}`);
  renderScheduleRules();
}

function setMasterScheduleFeedback(message) {
  if (!masterScheduleFeedback) return;
  if (!message) {
    masterScheduleFeedback.classList.add('d-none');
    masterScheduleFeedback.textContent = '';
    return;
  }
  masterScheduleFeedback.classList.remove('d-none');
  masterScheduleFeedback.textContent = message;
}

function updateMasterScheduleHiddenInput() {
  if (!masterScheduleValueInput) return;
  masterScheduleValueInput.value = masterScheduleRules.join('\n');
}

function renderMasterScheduleRules() {
  if (!masterScheduleList) return;
  masterScheduleList.innerHTML = '';
  if (!masterScheduleRules.length) {
    masterScheduleList.classList.add('d-none');
    if (masterScheduleEmpty) masterScheduleEmpty.classList.remove('d-none');
    updateMasterScheduleHiddenInput();
    return;
  }
  masterScheduleList.classList.remove('d-none');
  if (masterScheduleEmpty) masterScheduleEmpty.classList.add('d-none');
  masterScheduleRules.forEach((rule, index) => {
    const item = document.createElement('li');
    item.className = 'list-group-item d-flex justify-content-between align-items-center';
    item.dataset.index = String(index);
    const label = document.createElement('span');
    label.textContent = describeScheduleRule(rule) || rule;
    item.appendChild(label);
    const removeButton = document.createElement('button');
    removeButton.type = 'button';
    removeButton.className = 'btn btn-sm btn-outline-danger';
    removeButton.dataset.action = 'remove-master-schedule';
    removeButton.textContent = 'Remove';
    item.appendChild(removeButton);
    masterScheduleList.appendChild(item);
  });
  updateMasterScheduleHiddenInput();
}

function setMasterScheduleRules(rules) {
  masterScheduleRules = [];
  if (Array.isArray(rules)) {
    for (const entry of rules) {
      const rule = scheduleEntryToRule(entry);
      if (rule) masterScheduleRules.push(rule);
    }
  }
  renderMasterScheduleRules();
  setMasterScheduleFeedback('');
}

function resetMasterScheduleInputs() {
  if (masterScheduleTimeInput) masterScheduleTimeInput.value = '';
  if (masterSchedulePersistInput) masterSchedulePersistInput.checked = false;
  if (masterScheduleEndInput) {
    masterScheduleEndInput.value = '';
    masterScheduleEndInput.classList.add('d-none');
  }
  if (masterScheduleDaysContainer) {
    masterScheduleDaysContainer
      .querySelectorAll('input[type="checkbox"]')
      .forEach((input) => {
        input.checked = false;
      });
  }
  setMasterScheduleFeedback('');
}

function addMasterScheduleRule() {
  if (!masterScheduleTimeInput || !masterScheduleDaysContainer) return;
  setMasterScheduleFeedback('');
  const timeValue = masterScheduleTimeInput.value;
  const days = collectScheduleDays(masterScheduleDaysContainer);
  if (!timeValue || !days.length) {
    setMasterScheduleFeedback('Select a start time and at least one day.');
    return;
  }
  const [hourStr, minuteStr] = timeValue.split(':');
  const hour = Number.parseInt(hourStr, 10);
  const minute = Number.parseInt(minuteStr, 10);
  if (Number.isNaN(hour) || Number.isNaN(minute)) {
    setMasterScheduleFeedback('Enter a valid start time.');
    return;
  }
  const rule = `RRULE:FREQ=WEEKLY;BYDAY=${days.join(',')};BYHOUR=${hour};BYMINUTE=${minute}`;
  let action = masterScheduleActionSelect?.value || 'ON';
  if (masterSchedulePersistInput?.checked) {
    const endValue = masterScheduleEndInput?.value;
    action += endValue ? `;PERSIST=${endValue}` : ';PERSIST';
  }
  const delimiter = masterScheduleRules.some((existing) => existing.includes('|')) ? '|' : '=';
  masterScheduleRules.push(`${rule}${delimiter}${action}`);
  renderMasterScheduleRules();
  resetMasterScheduleInputs();
}

function toggleScheduleInputs() {
  if (!individualScheduleSection) return;
  if (masterScheduleEnabled) {
    individualScheduleSection.classList.add('d-none');
  } else {
    individualScheduleSection.classList.remove('d-none');
  }
}

function populateDeviceOptions() {
  if (!triggerDeviceSelect) return;
  triggerDeviceSelect.innerHTML = '<option value="">Choose device…</option>';
  const sorted = [...devices].sort((a, b) => {
    const nameA = (a.name || '').toLowerCase();
    const nameB = (b.name || '').toLowerCase();
    if (nameA < nameB) return -1;
    if (nameA > nameB) return 1;
    return 0;
  });
  for (const device of sorted) {
    const option = document.createElement('option');
    option.value = device.id;
    option.textContent = `${device.name} (${device.type} – ${device.interface}:${device.pin})`;
    triggerDeviceSelect.appendChild(option);
  }
}

function populateProfileOptions() {
  if (!triggerProfilesSelect) return;
  const selected = new Set(Array.from(triggerProfilesSelect.selectedOptions).map((opt) => String(opt.value)));
  triggerProfilesSelect.innerHTML = '';
  for (const profile of profiles) {
    if (!profile || profile.id === undefined || profile.id === null) continue;
    const option = document.createElement('option');
    option.value = String(profile.id);
    option.textContent = profile.label ? `${profile.label} (${profile.name})` : profile.name;
    if (selected.has(option.value)) option.selected = true;
    triggerProfilesSelect.appendChild(option);
  }
}

function populateSequenceOptions() {
  const selects = [onlineSequenceSelect, offlineSequenceSelect];
  for (const select of selects) {
    if (!select) continue;
    const previous = select.value;
    select.innerHTML = '<option value="">No sequence</option>';
    for (const name of sequenceNames) {
      const option = document.createElement('option');
      option.value = name;
      option.textContent = name;
      select.appendChild(option);
    }
    if (previous && sequenceNames.includes(previous)) {
      select.value = previous;
    }
  }
}

function setSequenceValue(select, value) {
  if (!select) return;
  const trimmed = typeof value === 'string' ? value.trim() : '';
  if (!trimmed) {
    select.value = '';
    return;
  }
  const hasOption = Array.from(select.options).some((option) => option.value === trimmed);
  if (!hasOption) {
    const option = document.createElement('option');
    option.value = trimmed;
    option.textContent = `${trimmed} (missing)`;
    option.dataset.missing = 'true';
    select.appendChild(option);
  }
  select.value = trimmed;
}

function isActionEmpty(action) {
  return !action || Object.keys(action).length === 0;
}

function actionPayload(prefix) {
  const stateEl = prefix === 'online' ? onlineStateSelect : offlineStateSelect;
  const sequenceEl = prefix === 'online' ? onlineSequenceSelect : offlineSequenceSelect;
  const cooldownEl = prefix === 'online' ? onlineCooldownInput : offlineCooldownInput;
  const timerEl = prefix === 'online' ? onlineTimerInput : offlineTimerInput;
  const payload = {};
  const stateVal = stateEl?.value;
  if (stateVal !== undefined && stateVal !== null && stateVal !== '') {
    payload.state = stateVal;
  }
  const sequenceVal = sequenceEl?.value ?? '';
  const trimmedSequence = typeof sequenceVal === 'string' ? sequenceVal.trim() : '';
  if (trimmedSequence) {
    payload.sequence = trimmedSequence;
  }
  if (Object.keys(payload).length === 0) {
    return {};
  }
  const cooldownVal = cooldownEl?.value;
  if (cooldownVal !== undefined && cooldownVal !== '') {
    payload.cooldown_seconds = cooldownVal;
  }
  const timerVal = timerEl?.value;
  if (timerVal !== undefined && timerVal !== '') {
    payload.hold_minutes = timerVal;
  }
  return payload;
}

async function loadMasterSchedule() {
  try {
    const response = await fetch('/api/ip-triggers/settings');
    if (!response.ok) {
      throw new Error('Failed to load master schedule');
    }
    const data = await response.json();
    masterScheduleEnabled = Boolean(data.master_schedule_enabled);
    setMasterScheduleRules(data.master_schedule || []);
    if (masterScheduleToggle) masterScheduleToggle.checked = masterScheduleEnabled;
    toggleScheduleInputs();
  } catch (error) {
    console.error(error);
    setMasterScheduleFeedback(error.message || 'Failed to load master schedule');
  }
}

async function saveMasterScheduleSettings() {
  const csrfToken = getCsrfToken();
  if (!csrfToken) {
    setMasterScheduleFeedback('Unable to locate CSRF token');
    return;
  }
  try {
    const response = await fetch('/api/ip-triggers/settings', {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken,
      },
      body: JSON.stringify({
        master_schedule_enabled: masterScheduleToggle?.checked ?? masterScheduleEnabled,
        master_schedule: masterScheduleRules,
      }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = data.error || 'Failed to save master schedule';
      setMasterScheduleFeedback(message);
      return;
    }
    masterScheduleEnabled = Boolean(data.master_schedule_enabled);
    setMasterScheduleRules(data.master_schedule || []);
    if (masterScheduleToggle) masterScheduleToggle.checked = masterScheduleEnabled;
    toggleScheduleInputs();
    setMasterScheduleFeedback('Saved');
    await loadTriggers();
  } catch (error) {
    console.error(error);
    setMasterScheduleFeedback(error.message || 'Failed to save master schedule');
  }
}

async function loadTriggers() {
  if (!triggerListEl) return;
  try {
    const response = await fetch('/api/ip-triggers');
    if (!response.ok) {
      throw new Error(`Failed to load triggers (${response.status})`);
    }
    const triggers = await response.json();
    const normalizedTriggers = Array.isArray(triggers) ? triggers : [];
    rememberIpsFromTriggers(normalizedTriggers);
    renderTriggers(normalizedTriggers);
  } catch (error) {
    console.error(error);
    showAlert(feedbackEl, error.message || 'Failed to load triggers', 'danger');
  }
}

async function setTriggerEnabled(triggerId, enabled) {
  hideAlert(feedbackEl);
  const csrfToken = getCsrfToken();
  if (!csrfToken) {
    showAlert(feedbackEl, 'Unable to locate CSRF token', 'danger');
    return;
  }
  try {
    const response = await fetch(`/api/ip-triggers/${triggerId}/enabled`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken,
      },
      body: JSON.stringify({ enabled }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      showAlert(feedbackEl, data.error || 'Failed to update trigger', 'danger');
      return;
    }
    triggerStore.set(data.id, data);
    await loadTriggers();
  } catch (error) {
    console.error(error);
    showAlert(feedbackEl, error.message || 'Unexpected error', 'danger');
  }
}

async function setAllTriggersEnabled(enabled) {
  hideAlert(feedbackEl);
  const csrfToken = getCsrfToken();
  if (!csrfToken) {
    showAlert(feedbackEl, 'Unable to locate CSRF token', 'danger');
    return;
  }
  try {
    const response = await fetch('/api/ip-triggers/bulk-enabled', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken,
      },
      body: JSON.stringify({ enabled }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      showAlert(feedbackEl, data.error || 'Failed to update triggers', 'danger');
      return;
    }
    showAlert(
      feedbackEl,
      data.updated
        ? `${data.updated} trigger${data.updated === 1 ? '' : 's'} ${enabled ? 'enabled' : 'disabled'}`
        : 'No triggers changed',
      data.updated ? 'success' : 'info',
    );
    await loadTriggers();
  } catch (error) {
    console.error(error);
    showAlert(feedbackEl, error.message || 'Unexpected error', 'danger');
  }
}

function renderTriggers(triggers) {
  triggerStore.clear();
  triggerListEl.innerHTML = '';
  if (!triggers.length) {
    triggerListEl.classList.add('d-none');
    if (noTriggersEl) noTriggersEl.classList.remove('d-none');
    return;
  }
  triggerListEl.classList.remove('d-none');
  if (noTriggersEl) noTriggersEl.classList.add('d-none');

  for (const trigger of triggers) {
    triggerStore.set(trigger.id, trigger);
    const item = document.createElement('div');
    item.className = 'list-group-item';
    item.classList.toggle('opacity-50', trigger.enabled === false);

    const header = document.createElement('div');
    header.className = 'd-flex flex-column flex-lg-row align-items-lg-center justify-content-lg-between gap-2';

    const info = document.createElement('div');
    const nameEl = document.createElement('div');
    nameEl.className = 'd-flex align-items-center gap-2 flex-wrap';
    const nameSpan = document.createElement('span');
    nameSpan.className = 'fw-semibold';
    nameSpan.textContent = trigger.name;
    nameEl.appendChild(nameSpan);
    const ipBadge = document.createElement('span');
    ipBadge.className = 'badge text-bg-light border';
    ipBadge.textContent = trigger.ip_address;
    nameEl.appendChild(ipBadge);
    info.appendChild(nameEl);

    const deviceLine = document.createElement('div');
    deviceLine.className = 'small text-muted mt-1';
    const device = trigger.device;
    if (device) {
      deviceLine.textContent = `${device.name} • ${device.type} • ${device.interface}:${device.pin}`;
    } else {
      deviceLine.textContent = 'Device unavailable';
    }
    info.appendChild(deviceLine);

    const pollSeconds = trigger.poll_interval_seconds ?? POLL_INTERVAL_FALLBACK;
    const offlineGrace = trigger.offline_grace_checks ?? 1;
    const onlineGrace = trigger.online_grace_checks ?? offlineGrace;
    const scheduleText = trigger.respect_schedule === false ? 'Ignores schedule locks' : 'Respects schedule';
    const metaLine = document.createElement('div');
    metaLine.className = 'small text-muted';
    const rearmText = trigger.rearm_seconds ? ` · Rearm ${formatNumber(trigger.rearm_seconds)}s` : '';
    metaLine.textContent = `Poll ${formatNumber(pollSeconds)}s · Offline after ${offlineGrace} checks · Online after ${onlineGrace} checks · ${scheduleText}${rearmText}`;
    info.appendChild(metaLine);

    const schedulePreview = masterScheduleEnabled
      ? formatScheduleSummary(masterScheduleRules)
      : formatScheduleSummary(trigger.schedule);
    if (schedulePreview) {
      const scheduleLine = document.createElement('div');
      scheduleLine.className = 'small text-muted';
      const prefix = masterScheduleEnabled ? 'Master schedule' : 'Trigger schedule';
      scheduleLine.textContent = `${prefix}: ${schedulePreview}`;
      info.appendChild(scheduleLine);
    }

    const actionSummary = document.createElement('div');
    actionSummary.className = 'small text-muted';
    const profileNames = Array.isArray(trigger.profile_actions) ? trigger.profile_actions.map((m) => m?.profile?.label || m?.profile?.name).filter(Boolean) : [];
    const profileSummary = profileNames.length ? `<br><strong>Profiles:</strong> ${profileNames.join(', ')}` : '';
    actionSummary.innerHTML = `<strong>Online:</strong> ${buildActionSummary(trigger.online_action)}<br><strong>Offline:</strong> ${buildActionSummary(trigger.offline_action)}${profileSummary}`;
    info.appendChild(actionSummary);

    const lastDecision = trigger?.presence?.last_decision;
    if (lastDecision && !lastDecision.executed) {
      const blockLine = document.createElement('div');
      blockLine.className = 'small text-warning mt-1';
      const reason = String(lastDecision.reason || '').trim() || 'Action blocked by scheduling rules';
      if (String(lastDecision.reason_code || '').includes('schedule')) {
        blockLine.textContent = `Blocked: ${reason}`;
      } else {
        blockLine.textContent = `Last skip: ${reason}`;
      }
      info.appendChild(blockLine);
    }

    const controls = document.createElement('div');
    controls.className = 'd-flex flex-wrap gap-2';

    const toggleWrapper = document.createElement('div');
    toggleWrapper.className = 'form-check form-switch m-0 d-flex align-items-center gap-2';
    const toggleInput = document.createElement('input');
    toggleInput.type = 'checkbox';
    toggleInput.className = 'form-check-input';
    toggleInput.role = 'switch';
    toggleInput.checked = trigger.enabled !== false;
    toggleInput.addEventListener('change', () => {
      setTriggerEnabled(trigger.id, toggleInput.checked);
    });
    const toggleLabel = document.createElement('label');
    toggleLabel.className = 'form-check-label small';
    toggleLabel.textContent = toggleInput.checked ? 'Enabled' : 'Disabled';
    toggleInput.addEventListener('change', () => {
      toggleLabel.textContent = toggleInput.checked ? 'Enabled' : 'Disabled';
    });
    toggleWrapper.appendChild(toggleInput);
    toggleWrapper.appendChild(toggleLabel);
    controls.appendChild(toggleWrapper);

    const editButton = document.createElement('button');
    editButton.className = 'btn btn-sm btn-outline-secondary';
    editButton.type = 'button';
    editButton.textContent = 'Edit';
    editButton.addEventListener('click', () => openModalFor(trigger.id));
    controls.appendChild(editButton);

    const pingButton = document.createElement('button');
    pingButton.className = 'btn btn-sm btn-outline-primary';
    pingButton.type = 'button';
    pingButton.textContent = 'Ping';
    pingButton.addEventListener('click', () => pingTrigger(trigger.ip_address));
    controls.appendChild(pingButton);

    header.appendChild(info);
    header.appendChild(controls);

    item.appendChild(header);
    triggerListEl.appendChild(item);
  }
}

function resetForm() {
  if (!triggerForm) return;
  triggerForm.reset();
  populateSequenceOptions();
  triggerIdInput.value = '';
  if (triggerPollIntervalInput) {
    triggerPollIntervalInput.value = triggerPollIntervalInput.getAttribute('value') ?? String(POLL_INTERVAL_FALLBACK);
  }
  if (triggerOfflineGraceInput) {
    triggerOfflineGraceInput.value = triggerOfflineGraceInput.getAttribute('value') ?? '1';
  }
  if (triggerOnlineGraceInput) triggerOnlineGraceInput.value = '';
  if (triggerRespectScheduleInput) triggerRespectScheduleInput.checked = true;
  if (triggerRearmInput) triggerRearmInput.value = '';
  setScheduleRules([]);
  resetScheduleInputs();
  setSequenceValue(onlineSequenceSelect, '');
  setSequenceValue(offlineSequenceSelect, '');
  if (triggerProfilesSelect) {
    for (const option of triggerProfilesSelect.options) option.selected = false;
  }
  hideAlert(formAlertEl);
  if (deleteTriggerButton) deleteTriggerButton.classList.add('d-none');
  if (triggerModalEl) triggerModalEl.querySelector('.modal-title').textContent = 'Create IP trigger';
}

function fillForm(trigger) {
  resetForm();
  if (!trigger) return;
  triggerIdInput.value = trigger.id;
  triggerNameInput.value = trigger.name || '';
  triggerLabelInput.value = trigger.label || '';
  triggerIpInput.value = trigger.ip_address || '';
  triggerDeviceSelect.value = trigger.device_id ?? '';
  if (triggerPollIntervalInput) {
    triggerPollIntervalInput.value = trigger.poll_interval_seconds ?? POLL_INTERVAL_FALLBACK;
  }
  if (triggerOfflineGraceInput) {
    triggerOfflineGraceInput.value = trigger.offline_grace_checks ?? 1;
  }
  if (triggerOnlineGraceInput) {
    triggerOnlineGraceInput.value = trigger.online_grace_checks ?? '';
  }
  if (triggerRespectScheduleInput) {
    triggerRespectScheduleInput.checked = trigger.respect_schedule !== false;
  }
  if (triggerRearmInput) {
    triggerRearmInput.value = trigger.rearm_seconds ?? '';
  }
  setScheduleRules(scheduleListToRules(trigger.schedule));
  if (trigger.online_action) {
    onlineStateSelect.value = trigger.online_action.state ?? '';
    onlineCooldownInput.value = trigger.online_action.cooldown_seconds ?? '';
    onlineTimerInput.value = trigger.online_action.hold_minutes ?? '';
    setSequenceValue(onlineSequenceSelect, trigger.online_action.sequence ?? '');
  }
  if (triggerProfilesSelect && Array.isArray(trigger.profile_actions)) {
    const selected = new Set(trigger.profile_actions.map((m) => String(m.profile_id)));
    for (const option of triggerProfilesSelect.options) {
      option.selected = selected.has(String(option.value));
    }
  }
  if (trigger.offline_action) {
    offlineStateSelect.value = trigger.offline_action.state ?? '';
    offlineCooldownInput.value = trigger.offline_action.cooldown_seconds ?? '';
    offlineTimerInput.value = trigger.offline_action.hold_minutes ?? '';
    setSequenceValue(offlineSequenceSelect, trigger.offline_action.sequence ?? '');
  }
  if (deleteTriggerButton) deleteTriggerButton.classList.remove('d-none');
  if (triggerModalEl) triggerModalEl.querySelector('.modal-title').textContent = 'Edit IP trigger';
}

function openModalFor(triggerId) {
  hideAlert(formAlertEl);
  if (!triggerModal) return;
  if (!triggerId) {
    resetForm();
  } else {
    const trigger = triggerStore.get(triggerId);
    if (!trigger) {
      showAlert(formAlertEl, 'Trigger could not be loaded', 'danger');
      return;
    }
    fillForm(trigger);
  }
  triggerModal.show();
}

async function submitForm(event) {
  event.preventDefault();
  hideAlert(formAlertEl);
  const csrfToken = getCsrfToken();
  if (!csrfToken) {
    showAlert(formAlertEl, 'Unable to locate CSRF token', 'danger');
    return;
  }
  const id = triggerIdInput.value;
  const url = id ? `/api/ip-triggers/${id}` : '/api/ip-triggers';
  const method = id ? 'PUT' : 'POST';
  const onlineAction = actionPayload('online');
  const offlineAction = actionPayload('offline');
  if (isActionEmpty(onlineAction) && isActionEmpty(offlineAction)) {
    showAlert(formAlertEl, 'Configure at least one action or sequence before saving.', 'warning');
    return;
  }
  const payload = {
    name: triggerNameInput.value,
    label: triggerLabelInput.value,
    ip_address: triggerIpInput.value,
    device_id: triggerDeviceSelect.value,
    online_action: onlineAction,
    offline_action: offlineAction,
    enabled: id ? triggerStore.get(id)?.enabled !== false : true,
  };

  if (triggerPollIntervalInput) {
    const pollVal = Number.parseFloat(triggerPollIntervalInput.value);
    if (!Number.isNaN(pollVal)) {
      payload.poll_interval_seconds = pollVal;
    }
  }
  if (triggerOfflineGraceInput) {
    const offlineVal = Number.parseInt(triggerOfflineGraceInput.value, 10);
    if (!Number.isNaN(offlineVal)) {
      payload.offline_grace_checks = offlineVal;
    }
  }
  if (triggerOnlineGraceInput) {
    const onlineVal = Number.parseInt(triggerOnlineGraceInput.value, 10);
    payload.online_grace_checks = Number.isNaN(onlineVal) ? null : onlineVal;
  }
  if (triggerRespectScheduleInput) {
    payload.respect_schedule = triggerRespectScheduleInput.checked;
  }
  if (triggerRearmInput) {
    const rearmVal = Number.parseFloat(triggerRearmInput.value);
    if (!Number.isNaN(rearmVal)) {
      payload.rearm_seconds = rearmVal;
    }
  }
  payload.schedule = scheduleRules.length > 0 ? [...scheduleRules] : [];
  const selectedProfileIds = triggerProfilesSelect
    ? Array.from(triggerProfilesSelect.selectedOptions).map((option) => Number.parseInt(option.value, 10)).filter((v) => !Number.isNaN(v))
    : [];
  payload.profile_ids = selectedProfileIds;
  payload.profile_actions = selectedProfileIds.map((profileId) => ({
    profile_id: profileId,
    device_id: Number.parseInt(triggerDeviceSelect.value, 10),
    online_action: onlineAction,
    offline_action: offlineAction,
  }));

  try {
    const response = await fetch(url, {
      method,
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken,
      },
      body: JSON.stringify(payload),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = data.error || 'Failed to save trigger';
      showAlert(formAlertEl, message, 'danger');
      return;
    }
    rememberIp(data.ip_address || payload.ip_address, data.label || payload.label || payload.name);
    if (triggerModal) triggerModal.hide();
    showAlert(feedbackEl, id ? 'Trigger updated' : 'Trigger created', 'success');
    await loadTriggers();
  } catch (error) {
    console.error(error);
    showAlert(formAlertEl, error.message || 'Unexpected error', 'danger');
  }
}

async function deleteTrigger() {
  const id = triggerIdInput.value;
  if (!id) return;
  confirmDeleteNameEl.textContent = triggerNameInput.value || 'this trigger';
  confirmDeleteButton.dataset.id = id;
  if (confirmDeleteModal) confirmDeleteModal.show();
}

async function confirmDelete() {
  const id = confirmDeleteButton.dataset.id;
  if (!id) return;
  const csrfToken = getCsrfToken();
  if (!csrfToken) {
    showAlert(feedbackEl, 'Unable to locate CSRF token', 'danger');
    return;
  }
  try {
    const response = await fetch(`/api/ip-triggers/${id}`, {
      method: 'DELETE',
      headers: {
        'X-CSRFToken': csrfToken,
      },
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = data.error || 'Failed to delete trigger';
      showAlert(feedbackEl, message, 'danger');
      return;
    }
    if (confirmDeleteModal) confirmDeleteModal.hide();
    if (triggerModal) triggerModal.hide();
    showAlert(feedbackEl, 'Trigger deleted', 'success');
    await loadTriggers();
  } catch (error) {
    console.error(error);
    showAlert(feedbackEl, error.message || 'Unexpected error', 'danger');
  }
}

async function pingTrigger(ipAddress) {
  hideAlert(feedbackEl);
  if (!ipAddress) {
    showAlert(feedbackEl, 'IP address is required for ping test', 'warning');
    return;
  }
  const csrfToken = getCsrfToken();
  if (!csrfToken) {
    showAlert(feedbackEl, 'Unable to locate CSRF token', 'danger');
    return;
  }
  try {
    const response = await fetch('/api/ip-triggers/test', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken,
      },
      body: JSON.stringify({ ip_address: ipAddress }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = data.error || 'Ping failed';
      showAlert(feedbackEl, message, 'danger');
      return;
    }
    showAlert(
      feedbackEl,
      data.online
        ? `${data.ip_address} responded to ping`
        : `${data.ip_address} did not respond to ping`,
      data.online ? 'success' : 'warning',
    );
  } catch (error) {
    console.error(error);
    showAlert(feedbackEl, error.message || 'Ping request failed', 'danger');
  }
}

if (card) {
  populateDeviceOptions();
  populateProfileOptions();
  populateSequenceOptions();
  loadRememberedIps();
  loadMasterSchedule().then(async () => {
    await loadProfileState();
    await loadTriggers();
  });

  if (applyProfileSwitch) {
    applyProfileSwitch.addEventListener('click', () => applyProfileSelection({ clearOverride: false }));
  }
  if (clearProfileOverride) {
    clearProfileOverride.addEventListener('click', () => applyProfileSelection({ clearOverride: true }));
  }

  if (createTriggerButton) {
    createTriggerButton.addEventListener('click', () => {
      resetForm();
      hideAlert(feedbackEl);
    });
  }

  if (disableAllButton) {
    disableAllButton.addEventListener('click', () => setAllTriggersEnabled(false));
  }

  if (enableAllButton) {
    enableAllButton.addEventListener('click', () => setAllTriggersEnabled(true));
  }

  if (triggerForm) {
    triggerForm.addEventListener('submit', submitForm);
  }

  if (deleteTriggerButton) {
    deleteTriggerButton.addEventListener('click', deleteTrigger);
  }

  if (confirmDeleteButton) {
    confirmDeleteButton.addEventListener('click', confirmDelete);
  }

  if (triggerIpInput) {
    triggerIpInput.addEventListener('change', applyRememberedLabelForIp);
    triggerIpInput.addEventListener('blur', applyRememberedLabelForIp);
  }

  if (testPingButton) {
    testPingButton.addEventListener('click', () => {
      hideAlert(formAlertEl);
      pingTrigger(triggerIpInput.value);
    });
  }

  if (triggerScheduleAddButton) {
    triggerScheduleAddButton.addEventListener('click', addScheduleRule);
  }

  if (triggerSchedulePersistInput && triggerScheduleEndInput) {
    triggerSchedulePersistInput.addEventListener('change', () => {
      const shouldShowEnd = triggerSchedulePersistInput.checked;
      triggerScheduleEndInput.classList.toggle('d-none', !shouldShowEnd);
      if (!shouldShowEnd) {
        triggerScheduleEndInput.value = '';
      }
    });
  }

  if (triggerScheduleList) {
    triggerScheduleList.addEventListener('click', (event) => {
      const removeButton = event.target.closest('[data-action="remove-schedule"]');
      if (!removeButton) return;
      const item = removeButton.closest('li');
      if (!item) return;
      const index = Number.parseInt(item.dataset.index, 10);
      if (Number.isNaN(index)) return;
      scheduleRules.splice(index, 1);
      renderScheduleRules();
    });
  }

  if (masterSchedulePersistInput && masterScheduleEndInput) {
    masterSchedulePersistInput.addEventListener('change', () => {
      const shouldShowEnd = masterSchedulePersistInput.checked;
      masterScheduleEndInput.classList.toggle('d-none', !shouldShowEnd);
      if (!shouldShowEnd) {
        masterScheduleEndInput.value = '';
      }
    });
  }

  if (masterScheduleAddButton) {
    masterScheduleAddButton.addEventListener('click', addMasterScheduleRule);
  }

  if (masterScheduleList) {
    masterScheduleList.addEventListener('click', (event) => {
      const removeButton = event.target.closest('[data-action="remove-master-schedule"]');
      if (!removeButton) return;
      const item = removeButton.closest('li');
      if (!item) return;
      const index = Number.parseInt(item.dataset.index, 10);
      if (Number.isNaN(index)) return;
      masterScheduleRules.splice(index, 1);
      renderMasterScheduleRules();
    });
  }

  if (masterScheduleResetButton) {
    masterScheduleResetButton.addEventListener('click', () => {
      masterScheduleRules = [];
      renderMasterScheduleRules();
      resetMasterScheduleInputs();
    });
  }

  if (masterScheduleSaveButton) {
    masterScheduleSaveButton.addEventListener('click', saveMasterScheduleSettings);
  }

  if (masterScheduleToggle) {
    masterScheduleToggle.addEventListener('change', () => {
      masterScheduleEnabled = masterScheduleToggle.checked;
      toggleScheduleInputs();
      saveMasterScheduleSettings();
    });
  }
}
