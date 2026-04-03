(() => {
  const root = document.body;
  if (!root || !root.classList.contains('ip-monitor')) {
    return;
  }

  const listEl = document.getElementById('ipMonitorList');
  const template = document.getElementById('ipRowTemplate');
  const timestampEl = document.getElementById('ipMonitorTimestamp');
  const bootstrapEl = document.getElementById('ipMonitorBootstrap');
  const announcementLayer = document.getElementById('monitorAnnouncement');
  const announcementCard = announcementLayer?.querySelector('.announcement-card');
  const announcementTitle = announcementLayer?.querySelector('.announcement-title');
  const announcementBody = announcementLayer?.querySelector('.announcement-body');

  const feedUrl = root.dataset.feedUrl || '';
  const jsonUrl = root.dataset.jsonUrl || '';

  let eventSource = null;
  let pollTimer = null;
  let pollingActive = false;
  let hideAnnouncementTimer = null;
  let announcementVisible = false;
  const announcementQueue = [];
  let presenceInitialized = false;
  let lastPresenceSnapshot = new Map();
  const detailModal = document.getElementById('ipDetailModal');
  const detailChart = document.getElementById('ipDetailChart');
  const detailTitle = document.getElementById('ipDetailTitle');
  const detailIp = document.getElementById('ipDetailIp');
  const detailSubtitle = document.getElementById('ipDetailSubtitle');
  const detailSummary = document.getElementById('ipDetailSummary');

  function parseBootstrap() {
    if (!bootstrapEl) {
      return null;
    }
    try {
      return JSON.parse(bootstrapEl.textContent || 'null');
    } catch (error) {
      console.warn('ip-monitor bootstrap parse failed', error); // eslint-disable-line no-console
      return null;
    }
  }

  function updateTimestamp(isoValue) {
    if (!timestampEl) {
      return;
    }
    const date = isoValue ? new Date(isoValue) : new Date();
    if (Number.isNaN(date.getTime())) {
      timestampEl.textContent = '';
      return;
    }
    const formatted = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    timestampEl.textContent = `Updated ${formatted}`;
  }

  function statusLabel(status) {
    switch (status) {
      case 'online':
        return 'Online';
      case 'offline':
        return 'Offline';
      default:
        return 'Calibrating';
    }
  }

  function formatRelativeTime(isoValue) {
    if (!isoValue) {
      return 'moments ago';
    }
    const date = new Date(isoValue);
    if (Number.isNaN(date.getTime())) {
      return 'moments ago';
    }
    const diffMs = Date.now() - date.getTime();
    const diffSeconds = Math.max(0, Math.round(diffMs / 1000));
    if (diffSeconds < 45) {
      return 'moments ago';
    }
    if (diffSeconds < 90) {
      return '1 min ago';
    }
    const diffMinutes = Math.round(diffSeconds / 60);
    if (diffMinutes < 60) {
      return `${diffMinutes} min${diffMinutes === 1 ? '' : 's'} ago`;
    }
    const diffHours = Math.round(diffMinutes / 60);
    if (diffHours < 24) {
      return `${diffHours} hr${diffHours === 1 ? '' : 's'} ago`;
    }
    const diffDays = Math.round(diffHours / 24);
    return `${diffDays} day${diffDays === 1 ? '' : 's'} ago`;
  }

  function formatHour(hour) {
    const h = Number(hour) || 0;
    const label = h % 24;
    const suffix = label >= 12 ? 'PM' : 'AM';
    const normalized = label % 12 === 0 ? 12 : label % 12;
    return `${normalized}${suffix}`;
  }

  function closeDetailModal() {
    if (!detailModal) return;
    detailModal.setAttribute('aria-hidden', 'true');
  }

  function drawPresenceChart(events, presence) {
    if (!detailChart || !(detailChart instanceof HTMLCanvasElement)) {
      return;
    }
    const ctx = detailChart.getContext('2d');
    if (!ctx) return;
    const width = detailChart.width;
    const height = detailChart.height;
    ctx.clearRect(0, 0, width, height);

    const padding = 40;
    const axisYOnline = padding;
    const axisYOffline = height - padding * 1.5;

    ctx.strokeStyle = '#1f2a3d';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padding, axisYOnline);
    ctx.lineTo(width - padding, axisYOnline);
    ctx.moveTo(padding, axisYOffline);
    ctx.lineTo(width - padding, axisYOffline);
    ctx.stroke();

    ctx.fillStyle = '#94a3b8';
    ctx.font = '12px "Space Grotesk", sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText('Online', padding / 2, axisYOnline + 4);
    ctx.fillText('Offline', padding / 2, axisYOffline + 4);

    const hours = [...Array(25).keys()];
    ctx.strokeStyle = 'rgba(148,163,184,0.2)';
    hours.forEach((h) => {
      const x = padding + ((width - padding * 2) * h) / 24;
      ctx.beginPath();
      ctx.moveTo(x, axisYOnline - 12);
      ctx.lineTo(x, axisYOffline + 12);
      ctx.stroke();
      if (h % 6 === 0) {
        ctx.fillStyle = '#94a3b8';
        ctx.fillText(formatHour(h), x, axisYOffline + 28);
      }
    });

    const xForDate = (dateObj) => {
      const minutes = dateObj.getHours() * 60 + dateObj.getMinutes();
      return padding + ((width - padding * 2) * minutes) / (24 * 60);
    };

    events.forEach((event) => {
      const date = new Date(event.ts);
      if (Number.isNaN(date.getTime())) return;
      const x = xForDate(date);
      const y = event.online ? axisYOnline : axisYOffline;
      ctx.beginPath();
      ctx.fillStyle = event.online ? '#4ade80' : '#f87171';
      ctx.arc(x, y, 5, 0, Math.PI * 2);
      ctx.fill();
    });

    const highlight = (hoursList, color, yBase) => {
      if (!Array.isArray(hoursList) || !hoursList.length) return;
      ctx.fillStyle = color;
      hoursList.forEach((hour) => {
        const startX = padding + ((width - padding * 2) * hour) / 24;
        const endX = padding + ((width - padding * 2) * (hour + 1)) / 24;
        ctx.fillRect(startX, yBase - 6, endX - startX, 12);
      });
    };

    highlight(presence?.likely_online_hours, 'rgba(74, 222, 128, 0.2)', axisYOnline);
    highlight(presence?.likely_offline_hours, 'rgba(248, 113, 113, 0.2)', axisYOffline);
  }

  function describeTiming(entry) {
    if (entry.online === true) {
      return entry.last_change ? `Online ${formatRelativeTime(entry.last_change)}` : 'Online now';
    }
    if (entry.online === false) {
      return entry.last_change ? `Offline ${formatRelativeTime(entry.last_change)}` : 'Offline just now';
    }
    return entry.last_seen ? `Last seen ${formatRelativeTime(entry.last_seen)}` : 'Awaiting first check';
  }

  function normalizePresenceRows(payload) {
    const rows = [];
    if (payload && Array.isArray(payload.ip_triggers) && payload.ip_triggers.length) {
      payload.ip_triggers.forEach((entry, index) => {
        const normalized = {
          id: entry && entry.id != null ? String(entry.id) : `trigger-${index}`,
          name: entry && entry.name ? String(entry.name) : '',
          label: entry && entry.label ? String(entry.label) : '',
          displayName: entry && entry.display_name ? String(entry.display_name) : '',
          ip_address: entry && entry.ip_address ? String(entry.ip_address) : '',
          online: entry ? entry.online : null,
          last_seen: entry && entry.last_seen ? String(entry.last_seen) : null,
          last_change: entry && entry.last_change ? String(entry.last_change) : null,
        };
        if (!normalized.displayName) {
          normalized.displayName = normalized.label || normalized.name || normalized.ip_address || 'Unnamed trigger';
        }
        rows.push(normalized);
      });
      return rows;
    }

    const fallback = payload && Array.isArray(payload.interfaces) ? payload.interfaces : [];
    fallback.forEach((entry, index) => {
      const name = entry && entry.name ? String(entry.name) : '';
      const ip = entry && entry.ip ? String(entry.ip) : '';
      rows.push({
        id: name || `iface-${index}`,
        name,
        label: entry && entry.details ? String(entry.details) : '',
        displayName: name || ip || 'Interface',
        ip_address: ip,
        online: Boolean(ip),
        last_seen: payload && payload.generated_at ? String(payload.generated_at) : null,
        last_change: ip && payload && payload.generated_at ? String(payload.generated_at) : null,
      });
    });
    return rows;
  }

  function renderPresence(rows) {
    if (!listEl || !template) {
      return;
    }
    if (!rows || rows.length === 0) {
      listEl.innerHTML = '<p class="ip-empty">No IP triggers are active yet.</p>';
      return;
    }
    const fragment = document.createDocumentFragment();
    rows.forEach(entry => {
      const item = template.content.firstElementChild.cloneNode(true);
      const status = entry.online === true ? 'online' : entry.online === false ? 'offline' : 'unknown';
      item.dataset.status = status;
      item.dataset.triggerId = entry.id || '';

      const labelEl = item.querySelector('.ip-label');
      if (labelEl) {
        labelEl.textContent = entry.displayName || entry.label || entry.name || 'Presence';
      }

      const nameEl = item.querySelector('.ip-name');
      if (nameEl) {
        const secondary = entry.label && entry.name && entry.label !== entry.name ? entry.name : '';
        nameEl.textContent = secondary || (entry.label && entry.label !== entry.displayName ? entry.label : entry.name || '');
      }

      const statusEl = item.querySelector('.ip-status-pill');
      if (statusEl) {
        statusEl.textContent = statusLabel(status);
        statusEl.dataset.tone = status;
      }

      const ipEl = item.querySelector('.ip-address');
      if (ipEl) {
        ipEl.textContent = entry.ip_address ? entry.ip_address : 'No address detected';
        ipEl.classList.toggle('is-missing', !entry.ip_address);
      }

      const metaEl = item.querySelector('.ip-meta');
      if (metaEl) {
        metaEl.textContent = describeTiming(entry);
      }

      item.tabIndex = 0;
      item.addEventListener('click', () => {
        if (entry.id) {
          showDetailModal(entry.id, entry);
        }
      });
      item.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          if (entry.id) {
            showDetailModal(entry.id, entry);
          }
        }
      });

      fragment.appendChild(item);
    });
    listEl.replaceChildren(fragment);
  }

  function applyPayload(payload) {
    if (!payload || typeof payload !== 'object') {
      return;
    }
    const rows = normalizePresenceRows(payload);
    renderPresence(rows);
    updateTimestamp(payload.generated_at);
    monitorPresence(rows);
  }

  async function showDetailModal(triggerId, entry) {
    if (!detailModal) return;
    try {
      const response = await fetch(`/api/ip-triggers/${triggerId}/presence`);
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'Unable to load presence history');
      }
      const presence = data.presence || { events: [] };
      const meta = data.trigger || entry || {};
      if (detailTitle) detailTitle.textContent = meta.label || meta.name || 'IP trigger';
      if (detailIp) detailIp.textContent = meta.ip_address || '';
      if (detailSubtitle) {
        const onlineHours = presence.likely_online_hours || [];
        const offlineHours = presence.likely_offline_hours || [];
        const predictions = [];
        if (onlineHours.length) {
          predictions.push(`Likely home around ${onlineHours.map(formatHour).join(', ')}`);
        }
        if (offlineHours.length) {
          predictions.push(`Often away around ${offlineHours.map(formatHour).join(', ')}`);
        }
        detailSubtitle.textContent = predictions.join(' • ') || 'Recent presence activity';
      }
      if (detailSummary) {
        const totalOnline = Array.isArray(presence.hourly_online)
          ? presence.hourly_online.reduce((sum, val) => sum + Number(val || 0), 0)
          : 0;
        const totalOffline = Array.isArray(presence.hourly_offline)
          ? presence.hourly_offline.reduce((sum, val) => sum + Number(val || 0), 0)
          : 0;
        detailSummary.textContent = `Online pings: ${totalOnline} · Offline pings: ${totalOffline} · Last 24h samples: ${
          presence.events?.length || 0
        }`;
      }
      drawPresenceChart(presence.events || [], presence);
      detailModal.setAttribute('aria-hidden', 'false');
    } catch (error) {
      console.warn(error); // eslint-disable-line no-console
    }
  }

  function safeJsonParse(value) {
    try {
      return JSON.parse(value);
    } catch (error) {
      console.warn('ip-monitor SSE parse failed', error); // eslint-disable-line no-console
      return null;
    }
  }

  function connectEventStream() {
    if (!window.EventSource || !feedUrl) {
      beginFallback();
      return;
    }
    const url = new URL(feedUrl, window.location.href);
    url.searchParams.set('stream', '1');
    eventSource = new EventSource(url.toString());
    stopPolling();
    eventSource.onmessage = event => {
      const data = safeJsonParse(event.data);
      if (data) {
        applyPayload(data);
      }
    };
    eventSource.onerror = () => {
      if (eventSource) {
        eventSource.close();
        eventSource = null;
      }
      beginFallback();
    };
  }

  function stopPolling() {
    pollingActive = false;
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function schedulePoll(delay = 15000) {
    if (!pollingActive) {
      return;
    }
    if (pollTimer) {
      clearTimeout(pollTimer);
    }
    pollTimer = window.setTimeout(() => {
      pollTimer = null;
      pollOnce();
    }, delay);
  }

  function beginFallback() {
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
    if (!pollingActive) {
      pollingActive = true;
      pollOnce();
    }
    window.setTimeout(() => {
      if (!eventSource) {
        connectEventStream();
      }
    }, 5000);
  }

  async function pollOnce() {
    const target = jsonUrl || (feedUrl ? `${feedUrl}?format=json` : '');
    if (!target) {
      stopPolling();
      return;
    }
    try {
      const response = await fetch(target, { headers: { Accept: 'application/json' } });
      if (!response.ok) {
        throw new Error(`Status ${response.status}`);
      }
      const payload = await response.json();
      applyPayload(payload);
    } catch (error) {
      console.warn('ip-monitor poll failed', error); // eslint-disable-line no-console
    } finally {
      schedulePoll();
    }
  }

  function enqueueAnnouncement(slide, options = {}) {
    if (!announcementLayer || !announcementCard || !announcementTitle || !announcementBody) {
      return;
    }
    if (!slide || typeof slide !== 'object') {
      return;
    }
    const payload = {
      title: slide.title || 'Signal incoming',
      body: slide.body || 'Fresh intel received.',
      tone: slide.tone || 'arrival',
      duration: typeof slide.duration === 'number' ? Math.max(2000, slide.duration) : 6000,
    };
    if (options.prepend) {
      announcementQueue.unshift(payload);
    } else {
      announcementQueue.push(payload);
    }
    processAnnouncementQueue();
  }

  function processAnnouncementQueue() {
    if (announcementVisible) {
      return;
    }
    const nextSlide = announcementQueue.shift();
    if (!nextSlide) {
      hideAnnouncementLayer();
      return;
    }
    announcementVisible = true;
    displayAnnouncement(nextSlide);
    if (hideAnnouncementTimer) {
      clearTimeout(hideAnnouncementTimer);
    }
    hideAnnouncementTimer = window.setTimeout(() => {
      announcementVisible = false;
      hideAnnouncementLayer();
      processAnnouncementQueue();
    }, nextSlide.duration);
  }

  function displayAnnouncement(slide) {
    announcementTitle.textContent = slide.title;
    announcementBody.textContent = slide.body;
    announcementCard.dataset.tone = slide.tone || 'arrival';
    announcementLayer.classList.add('is-visible');
    announcementLayer.setAttribute('aria-hidden', 'false');
  }

  function hideAnnouncementLayer() {
    if (!announcementLayer) {
      return;
    }
    if (hideAnnouncementTimer) {
      clearTimeout(hideAnnouncementTimer);
      hideAnnouncementTimer = null;
    }
    announcementLayer.classList.remove('is-visible');
    announcementLayer.setAttribute('aria-hidden', 'true');
  }

  function announcePresenceChange(entry, eventName) {
    const tone = eventName === 'departure' ? 'departure' : 'arrival';
    const displayName = entry.displayName || entry.label || entry.name || entry.ip || 'Guest';
    const ipSuffix = entry.ip ? ` (${entry.ip})` : '';
    const title = tone === 'arrival' ? `Welcome ${displayName}` : `Goodbye ${displayName}`;
    const body =
      tone === 'arrival'
        ? `${displayName}${ipSuffix} is now online.`
        : `${displayName}${ipSuffix} has gone offline.`;
    enqueueAnnouncement({ title, body, tone }, { prepend: true });
  }

  function monitorPresence(rows) {
    const snapshot = new Map();
    rows.forEach(entry => {
      const key = entry && entry.id ? String(entry.id) : entry.displayName || entry.ip_address;
      if (!key) {
        return;
      }
      snapshot.set(key, {
        id: key,
        name: entry.name || '',
        label: entry.label || '',
        displayName: entry.displayName || entry.label || entry.name || entry.ip_address || 'Guest',
        ip: entry.ip_address || '',
        online: entry.online === true,
      });
    });

    if (!presenceInitialized) {
      lastPresenceSnapshot = snapshot;
      presenceInitialized = true;
      return;
    }

    snapshot.forEach((current, key) => {
      const previous = lastPresenceSnapshot.get(key);
      const arrival = current.online && (!previous || !previous.online || previous.ip !== current.ip);
      if (arrival) {
        announcePresenceChange(current, 'arrival');
      }
    });

    lastPresenceSnapshot.forEach((previous, key) => {
      const current = snapshot.get(key);
      const departure = previous.online && (!current || !current.online);
      if (departure) {
        announcePresenceChange(previous, 'departure');
      }
    });

    lastPresenceSnapshot = snapshot;
  }

  window.addEventListener('beforeunload', () => {
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
    stopPolling();
    announcementQueue.length = 0;
    announcementVisible = false;
    hideAnnouncementLayer();
  });

  const bootstrapPayload = parseBootstrap();
  if (bootstrapPayload) {
    applyPayload(bootstrapPayload);
  }
  if (detailModal) {
    detailModal.addEventListener('click', (event) => {
      const closeTarget = event.target?.closest('[data-action="close-detail"]');
      if (closeTarget) {
        closeDetailModal();
      }
    });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && detailModal.getAttribute('aria-hidden') === 'false') {
        closeDetailModal();
      }
    });
  }
  connectEventStream();
  if (!window.EventSource) {
    beginFallback();
  }
})();
