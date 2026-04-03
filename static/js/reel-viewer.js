const DEFAULT_SLIDE_DURATION = 5;

async function verifyReelPayload(payload, secret) {
  if (!payload || !payload.signature || !secret) return true;
  const data = { ...payload };
  delete data.signature;
  const ordered = {};
  Object.keys(data)
    .sort()
    .forEach(key => {
      ordered[key] = data[key];
    });
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    encoder.encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  );
  const mac = await crypto.subtle.sign('HMAC', key, encoder.encode(JSON.stringify(ordered)));
  const expected = Array.from(new Uint8Array(mac))
    .map(b => b.toString(16).padStart(2, '0'))
    .join('');
  return expected === payload.signature;
}

function normaliseColor(value, fallback = '#000000') {
  if (!value || typeof value !== 'string') return fallback;
  const trimmed = value.trim();
  if (/^#?[0-9a-fA-F]{3,8}$/.test(trimmed)) {
    return trimmed.startsWith('#') ? trimmed : `#${trimmed}`;
  }
  return fallback;
}

function parseDuration(raw, fallback) {
  const value = Number.parseFloat(raw);
  if (Number.isFinite(value) && value > 0) {
    return value;
  }
  return fallback;
}

function chooseTextColor(background) {
  const hex = normaliseColor(background, '#000000').replace('#', '');
  const expanded = hex.length === 3
    ? hex.split('').map(ch => ch + ch).join('')
    : hex.padEnd(6, '0').slice(0, 6);
  const r = Number.parseInt(expanded.slice(0, 2), 16);
  const g = Number.parseInt(expanded.slice(2, 4), 16);
  const b = Number.parseInt(expanded.slice(4, 6), 16);
  const luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
  return luminance > 0.6 ? '#111111' : '#ffffff';
}

function guessMediaKind(slide) {
  if (slide.media_type && typeof slide.media_type === 'string') {
    if (slide.media_type.startsWith('video')) return 'video';
    if (slide.media_type.startsWith('image')) return 'image';
  }
  if (!slide.media || typeof slide.media !== 'string') return null;
  const url = slide.media.split('?')[0].split('#')[0];
  const ext = url.split('.').pop();
  if (!ext) return null;
  const lowered = ext.toLowerCase();
  if (['mp4', 'webm', 'mov', 'm4v', 'ogg'].includes(lowered)) return 'video';
  if (['jpg', 'jpeg', 'png', 'gif', 'webp', 'svg', 'bmp'].includes(lowered)) return 'image';
  return null;
}

function normaliseSlide(raw, fallbackDuration) {
  if (!raw || typeof raw !== 'object') {
    return {
      text: '',
      lines: [],
      background: '#000000',
      duration: fallbackDuration,
      media: '',
      mediaType: null,
      textColor: '#ffffff',
      layout: '',
    };
  }
  const background = normaliseColor(raw.background || raw.color || '#000000');
  const duration = parseDuration(raw.duration, fallbackDuration);
  const lines = Array.isArray(raw.lines)
    ? raw.lines.map(item => String(item)).filter(Boolean)
    : null;
  const media = typeof raw.media === 'string' ? raw.media : '';
  const mediaType = guessMediaKind({ media, media_type: raw.media_type });
  const text = typeof raw.text === 'string' ? raw.text : '';
  return {
    text,
    lines,
    background,
    duration,
    media,
    mediaType,
    textColor: chooseTextColor(background),
    layout: typeof raw.layout === 'string' ? raw.layout : '',
  };
}

function normaliseSlides(slides, fallbackDuration) {
  if (!Array.isArray(slides)) return [];
  return slides.map(item => normaliseSlide(item, fallbackDuration));
}

document.addEventListener('DOMContentLoaded', () => {
  const root = document.getElementById('reelRoot');
  if (!root) return;

  const slideContainer = document.getElementById('reelSlide');
  const textContainer = document.getElementById('reelText');
  const mediaContainer = document.getElementById('reelMedia');
  const errorBox = document.getElementById('reelError');
  const statusSlug = root.querySelector('.reel-status-slug');
  const statusDetail = document.getElementById('reelStatusDetail');
  const statusUpdated = document.getElementById('reelStatusUpdated');
  const defaultDuration = parseDuration(root.dataset.defaultDuration, DEFAULT_SLIDE_DURATION);
  const signingSecret = root.dataset.signingSecret || window.sseSigningSecret || '';
  const sseUrlTemplate = root.dataset.sseUrlTemplate || '';
  const pinEndpoint = root.dataset.pinEndpoint || '';
  const parsedRefresh = Number.parseFloat(root.dataset.pinRefresh || '');
  const pinRefreshMs = Number.isFinite(parsedRefresh) && parsedRefresh > 0
    ? parsedRefresh * 1000
    : 2000;

  const parseReel = () => {
    if (!root.dataset.reel) return null;
    try {
      return JSON.parse(root.dataset.reel);
    } catch (err) {
      console.warn('Failed to parse reel payload', err);
      return null;
    }
  };

  const showError = message => {
    if (!message) {
      errorBox.hidden = true;
      errorBox.textContent = '';
      slideContainer.classList.remove('reel-slide--empty');
    } else {
      errorBox.hidden = false;
      errorBox.textContent = message;
      slideContainer.classList.add('reel-slide--empty');
    }
  };

  const updateStatus = (current, total) => {
    if (!total) {
      statusDetail.textContent = 'No slides configured';
    } else {
      statusDetail.textContent = `Slide ${current + 1} of ${total}`;
    }
  };

  const updateTimestamp = () => {
    const now = new Date();
    statusUpdated.textContent = `Updated ${now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
  };

  const updateSlugDisplay = slugValue => {
    if (!statusSlug) return;
    statusSlug.textContent = slugValue || '—';
  };

  let slides = [];
  let timerId = null;
  let currentIndex = 0;
  let eventSource = null;
  let pinPollTimer = null;
  let currentSlug = root.dataset.slug || '';
  let currentResolvedState = null;
  let currentDetectedState = null;

  const clearTimer = () => {
    if (timerId !== null) {
      clearTimeout(timerId);
      timerId = null;
    }
  };

  const renderSlide = slide => {
    slideContainer.style.backgroundColor = slide.background;
    slideContainer.style.color = slide.textColor;

    textContainer.innerHTML = '';
    textContainer.style.color = slide.textColor;

    if (slide.lines && slide.lines.length) {
      const list = document.createElement('ul');
      slide.lines.forEach(line => {
        const li = document.createElement('li');
        li.textContent = line;
        list.appendChild(li);
      });
      textContainer.appendChild(list);
    } else if (slide.text) {
      const paragraph = document.createElement('p');
      paragraph.textContent = slide.text;
      textContainer.appendChild(paragraph);
    }

    mediaContainer.innerHTML = '';
    if (slide.media) {
      let element;
      const kind = slide.mediaType || guessMediaKind(slide) || 'image';
      if (kind === 'video') {
        element = document.createElement('video');
        element.src = slide.media;
        element.autoplay = true;
        element.loop = true;
        element.muted = true;
        element.playsInline = true;
        element.className = 'reel-media-element';
        element.setAttribute('aria-hidden', 'true');
      } else {
        element = document.createElement('img');
        element.src = slide.media;
        element.alt = slide.text || (slide.lines || []).join(' ') || 'Slide media';
        element.className = 'reel-media-element';
      }
      mediaContainer.appendChild(element);
      mediaContainer.hidden = false;
    } else {
      mediaContainer.hidden = true;
    }
  };

  const scheduleNext = () => {
    clearTimer();
    if (!slides.length) return;
    const current = slides[currentIndex];
    const durationMs = Math.max(1, parseDuration(current.duration, defaultDuration)) * 1000;
    timerId = window.setTimeout(() => {
      currentIndex = (currentIndex + 1) % slides.length;
      showCurrentSlide();
    }, durationMs);
  };

  const showCurrentSlide = () => {
    if (!slides.length) {
      showError(root.dataset.error || 'No slides configured for this reel.');
      updateStatus(0, 0);
      clearTimer();
      return;
    }
    const slide = slides[currentIndex];
    renderSlide(slide);
    showError('');
    updateStatus(currentIndex, slides.length);
    scheduleNext();
  };

  const setSlides = (items, { resetIndex = true } = {}) => {
    slides = normaliseSlides(items, defaultDuration);
    if (!slides.length) {
      currentIndex = 0;
      showCurrentSlide();
      return;
    }
    if (resetIndex || currentIndex >= slides.length) {
      currentIndex = 0;
    }
    showCurrentSlide();
    updateTimestamp();
  };

  const updateSlideAt = (index, slideData) => {
    if (typeof index !== 'number' || index < 0) return;
    const normalised = normaliseSlide(slideData, defaultDuration);
    if (index >= slides.length) {
      const gap = index - slides.length;
      for (let i = 0; i <= gap; i += 1) {
        slides.push(normaliseSlide({}, defaultDuration));
      }
    }
    slides[index] = normalised;
    if (!slides.length) {
      showCurrentSlide();
      return;
    }
    if (currentIndex === index) {
      renderSlide(slides[currentIndex]);
      updateStatus(currentIndex, slides.length);
      scheduleNext();
    }
    updateTimestamp();
  };

  const closeStream = () => {
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
  };

  const getSseUrlForSlug = slugValue => {
    if (!slugValue) return '';
    if (sseUrlTemplate && sseUrlTemplate.includes('__slug__')) {
      return sseUrlTemplate.replace('__slug__', encodeURIComponent(slugValue));
    }
    const currentUrl = root.dataset.sseUrl || '';
    if (!currentUrl) return '';
    const parts = currentUrl.split('/');
    parts[parts.length - 1] = encodeURIComponent(slugValue);
    return parts.join('/');
  };

  const handleSseMessage = async event => {
    let payload;
    try {
      payload = JSON.parse(event.data);
    } catch (err) {
      return;
    }
    if (payload && payload.signature) {
      const ok = await verifyReelPayload(payload, signingSecret);
      if (!ok) return;
      delete payload.signature;
    }
    if (Array.isArray(payload)) {
      setSlides(payload);
      return;
    }
    if (payload && Array.isArray(payload.slides)) {
      setSlides(payload.slides);
      return;
    }
    if (payload && typeof payload.index === 'number') {
      updateSlideAt(payload.index, payload);
    }
  };

  const connectStream = slugValue => {
    closeStream();
    if (!slugValue || root.dataset.error) return;
    const url = getSseUrlForSlug(slugValue);
    if (!url) return;
    try {
      const source = new EventSource(url);
      source.onmessage = handleSseMessage;
      source.onerror = () => {
        statusUpdated.textContent = 'Live connection unavailable';
      };
      eventSource = source;
      root.dataset.sseUrl = url;
    } catch (err) {
      console.warn('Failed to initialise live updates', err);
    }
  };

  const applyPinPayload = (payload, { slugChanged = false } = {}) => {
    if (!payload || typeof payload !== 'object') return;
    try {
      root.dataset.reel = JSON.stringify(payload);
    } catch (err) {
      // Ignore serialization failures but continue with the payload.
    }
    root.dataset.error = '';
    if (typeof payload.slug === 'string') {
      currentSlug = payload.slug;
      root.dataset.slug = currentSlug;
    }
    updateSlugDisplay(currentSlug);
    if (typeof payload.resolved_state === 'number') {
      currentResolvedState = payload.resolved_state;
    }
    if (typeof payload.detected_state === 'number') {
      currentDetectedState = payload.detected_state;
    }
    const slidesData = Array.isArray(payload.slides) ? payload.slides : [];
    if (slugChanged || !eventSource) {
      setSlides(slidesData, { resetIndex: true });
    } else {
      updateTimestamp();
    }
    showError('');
  };

  const handlePinError = message => {
    closeStream();
    clearTimer();
    slides = [];
    currentIndex = 0;
    currentSlug = '';
    root.dataset.slug = '';
    root.dataset.reel = '';
    root.dataset.error = message;
    currentResolvedState = null;
    currentDetectedState = null;
    textContainer.innerHTML = '';
    mediaContainer.innerHTML = '';
    mediaContainer.hidden = true;
    updateSlugDisplay('');
    showError(message);
    updateStatus(0, 0);
    statusUpdated.textContent = '';
  };

  const refreshPinState = async () => {
    if (!pinEndpoint) return;
    try {
      const response = await fetch(pinEndpoint, {
        headers: { Accept: 'application/json' },
        cache: 'no-store',
      });
      if (!response.ok) {
        if (response.status === 404) {
          handlePinError('No message assigned for this pin or state.');
        }
        return;
      }
      const data = await response.json();
      if (!data || data.error) {
        handlePinError(
          data && data.error
            ? String(data.error)
            : 'No message assigned for this pin or state.',
        );
        return;
      }
      const slugValue = typeof data.slug === 'string' ? data.slug : '';
      const slugChanged = Boolean(slugValue && slugValue !== currentSlug);
      const resolvedState =
        typeof data.resolved_state === 'number'
          ? data.resolved_state
          : currentResolvedState;
      const detectedState =
        typeof data.detected_state === 'number'
          ? data.detected_state
          : currentDetectedState;
      const stateChanged =
        slugChanged ||
        resolvedState !== currentResolvedState ||
        detectedState !== currentDetectedState;

      currentResolvedState = resolvedState;
      currentDetectedState = detectedState;

      if (!stateChanged) {
        return;
      }

      applyPinPayload(data, { slugChanged });
      if (slugChanged) {
        connectStream(slugValue);
      }
    } catch (err) {
      console.warn('Failed to refresh message assignment', err);
    }
  };

  const schedulePinRefresh = () => {
    if (!pinEndpoint) return;
    if (pinPollTimer) {
      window.clearTimeout(pinPollTimer);
    }
    pinPollTimer = window.setTimeout(async () => {
      await refreshPinState();
      schedulePinRefresh();
    }, pinRefreshMs);
  };

  updateSlugDisplay(currentSlug);

  const initial = parseReel();
  if (initial && Array.isArray(initial.slides)) {
    if (typeof initial.slug === 'string') {
      currentSlug = initial.slug;
      root.dataset.slug = currentSlug;
    }
    if (typeof initial.resolved_state === 'number') {
      currentResolvedState = initial.resolved_state;
    }
    if (typeof initial.detected_state === 'number') {
      currentDetectedState = initial.detected_state;
    }
    setSlides(initial.slides);
  } else if (root.dataset.error) {
    showError(root.dataset.error);
  } else {
    showCurrentSlide();
  }

  updateSlugDisplay(currentSlug);

  if (!root.dataset.error && currentSlug) {
    connectStream(currentSlug);
  }

  if (!root.dataset.error && pinEndpoint) {
    schedulePinRefresh();
  }

  const initialError = root.dataset.error;
  if (initialError) {
    showError(initialError);
  }

  window.addEventListener('beforeunload', () => {
    closeStream();
    if (pinPollTimer) {
      window.clearTimeout(pinPollTimer);
    }
  });
});
