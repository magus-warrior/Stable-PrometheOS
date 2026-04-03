async function verifySSEPayload(payload, secret) {
  if (!payload || !payload.signature) return false;
  const data = { ...payload };
  delete data.signature;
  const ordered = {};
  Object.keys(data).sort().forEach(k => (ordered[k] = data[k]));
  const body = JSON.stringify(ordered);
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    enc.encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  );
  const mac = await crypto.subtle.sign('HMAC', key, enc.encode(body));
  const expected = Array.from(new Uint8Array(mac))
    .map(b => b.toString(16).padStart(2, '0'))
    .join('');
  return expected === payload.signature;
}

window.verifySSEPayload = verifySSEPayload;

document.addEventListener('DOMContentLoaded', () => {
  const preview = document.getElementById('messagePreview') || document.getElementById('preview');
  const DEFAULT_SLIDE_DURATION_SECONDS = 5;
  let slides = [];
  if (preview) {
    try {
      slides = JSON.parse(preview.dataset.slides || '[]');
    } catch (e) {
      slides = [];
    }
    let idx = 0;
    let timerId = null;
    const getDurationMs = slide => {
      const raw = Number.parseFloat(slide.duration);
      const seconds = Number.isFinite(raw) && raw > 0 ? raw : DEFAULT_SLIDE_DURATION_SECONDS;
      return seconds * 1000;
    };
    const render = () => {
      if (timerId !== null) {
        clearTimeout(timerId);
        timerId = null;
      }
      if (!slides.length) {
        preview.innerHTML = '<em>No messages</em>';
        return;
      }
      const s = slides[idx] || {};
      const color = s.color || '#000';
      preview.innerHTML = `<div class="p-3 text-white" style="background:${color}">${s.text || ''}</div>`;
      timerId = setTimeout(() => {
        idx = (idx + 1) % slides.length;
        render();
      }, getDurationMs(s));
    };
    render();
    const source = new EventSource('/events');
    source.addEventListener('messages', async e => {
      try {
        const payload = JSON.parse(e.data);
        if (payload && payload.signature && window.sseSigningSecret) {
          const ok = await verifySSEPayload(payload, window.sseSigningSecret);
          if (!ok) return;
          slides = payload.slides || [];
        } else {
          slides = payload.slides || payload;
        }
        idx = 0;
        render();
      } catch (_) {}
    });
  }

  const getCsrfToken = () => {
    const m = document.cookie.match(/csrf_token=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  };

  const safeParseJSON = (raw, fallback) => {
    if (!raw) return fallback;
    try {
      return JSON.parse(raw);
    } catch (_) {
      return fallback;
    }
  };

  const resolveEndpoint = input => {
    if (!input) return '';
    const endpointUrl = input.endpoint_url || input.endpoint || '';
    if (!endpointUrl) return '';
    if (/^https?:\/\//i.test(endpointUrl)) {
      return endpointUrl;
    }
    const origin = window.location && window.location.origin ? window.location.origin : '';
    if (!origin) {
      return endpointUrl;
    }
    if (endpointUrl.startsWith('/')) {
      return `${origin}${endpointUrl}`;
    }
    return `${origin}/${endpointUrl}`;
  };

  const uploadSlideMedia = async file => {
    const formData = new FormData();
    formData.append('media', file);
    const response = await fetch('/messages/media', {
      method: 'POST',
      headers: {
        'X-CSRFToken': getCsrfToken(),
      },
      body: formData,
    });
    let payload = null;
    try {
      payload = await response.json();
    } catch (_) {
      payload = null;
    }
    if (!response.ok) {
      const err = payload && payload.error ? payload.error : 'Failed to upload media.';
      throw new Error(err);
    }
    return payload || {};
  };

  const deleteSlideMedia = async id => {
    if (!id) return;
    try {
      await fetch(`/messages/media/${encodeURIComponent(id)}`, {
        method: 'DELETE',
        headers: {
          'X-CSRFToken': getCsrfToken(),
        },
      });
    } catch (err) {
      console.error(err);
    }
  };

  const getSlideMediaId = slide => {
    const input = slide.querySelector('.media-id-input');
    return input ? input.value.trim() : '';
  };

  const setSlideMedia = (slide, id, url) => {
    const mediaInput = slide.querySelector('.media-input');
    const idInput = slide.querySelector('.media-id-input');
    if (mediaInput) {
      try {
        slide.dataset.updatingMediaInput = '1';
        mediaInput.value = url || '';
      } finally {
        delete slide.dataset.updatingMediaInput;
      }
    }
    if (idInput) {
      idInput.value = id || '';
    }
    slide.dataset.mediaId = id || '';
  };

  const clearSlideMediaId = slide => {
    const idInput = slide.querySelector('.media-id-input');
    if (idInput) {
      idInput.value = '';
    }
    slide.dataset.mediaId = '';
  };

  const createSlideRowElement = () => {
    const div = document.createElement('div');
    div.className = 'row g-2 align-items-end mb-1 slide';
    div.innerHTML = `
      <div class="col-md-3">
        <input type="text" class="form-control text-input" placeholder="Slide text">
      </div>
      <div class="col-md-2">
        <input type="color" class="form-control form-control-color color-input" value="#ffffff" aria-label="Slide colour">
      </div>
      <div class="col-md-2">
        <input type="number" min="0" step="0.1" class="form-control duration-input" value="${DEFAULT_SLIDE_DURATION_SECONDS}" aria-label="Slide duration (seconds)">
      </div>
      <div class="col-md-3">
        <input type="text" class="form-control media-input" placeholder="Media URL">
        <input type="file" class="form-control mt-1 media-file-input" accept="image/*,video/*">
        <input type="hidden" class="media-id-input">
      </div>
      <div class="col-md-2 d-flex gap-1">
        <button type="button" class="btn btn-sm btn-secondary move-up" aria-label="Move slide up">↑</button>
        <button type="button" class="btn btn-sm btn-secondary move-down" aria-label="Move slide down">↓</button>
        <button type="button" class="btn btn-sm btn-danger remove" aria-label="Remove slide">✕</button>
      </div>`;
    div.dataset.mediaId = '';
    return div;
  };

  const prepareSlideForBuilder = input => {
    if (!input) return {};
    if (typeof input === 'string') {
      return { text: input };
    }
    if (Array.isArray(input)) {
      return { text: input.join(' ') };
    }
    if (typeof input === 'object') {
      const clone = { ...input };
      if (!clone.text && Array.isArray(clone.lines)) {
        clone.text = clone.lines.join(' ');
      }
      return clone;
    }
    return {};
  };

  const populateSlideRow = (slide, data = {}) => {
    if (!slide) return;
    const prepared = prepareSlideForBuilder(data);
    const textInput = slide.querySelector('.text-input');
    if (textInput) {
      textInput.value = prepared.text ? String(prepared.text) : '';
    }
    const colorInput = slide.querySelector('.color-input');
    if (colorInput) {
      colorInput.value = prepared.color || '#ffffff';
    }
    const durationInput = slide.querySelector('.duration-input');
    if (durationInput) {
      const durationRaw = Number.parseFloat(prepared.duration);
      const duration = Number.isFinite(durationRaw) && durationRaw > 0 ? durationRaw : DEFAULT_SLIDE_DURATION_SECONDS;
      durationInput.value = duration;
    }
    const mediaInput = slide.querySelector('.media-input');
    if (mediaInput) {
      mediaInput.value = prepared.media || '';
    }
    const mediaId = prepared.media_id || prepared.mediaId || null;
    setSlideMedia(slide, mediaId, prepared.media || '');
  };

  const setupSlidesList = slidesList => {
    if (!slidesList) return null;

    const addSlideRow = (data = null) => {
      const slide = createSlideRowElement();
      slidesList.appendChild(slide);
      if (data) {
        populateSlideRow(slide, data);
      }
      return slide;
    };

    const ensureSlideExists = () => {
      if (!slidesList.querySelector('.slide')) {
        addSlideRow();
      }
    };

    const setSlides = slides => {
      slidesList.replaceChildren();
      (slides || []).forEach(slideData => {
        addSlideRow(slideData);
      });
      ensureSlideExists();
    };

    slidesList.querySelectorAll('.slide').forEach(existingSlide => {
      const existingId = getSlideMediaId(existingSlide);
      if (existingId) {
        existingSlide.dataset.mediaId = existingId;
      }
    });

    slidesList.addEventListener('click', async event => {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      const slide = target.closest('.slide');
      if (!slide) return;
      if (target.classList.contains('remove')) {
        const existingId = getSlideMediaId(slide);
        if (existingId) {
          await deleteSlideMedia(existingId);
        }
        slide.remove();
        ensureSlideExists();
      } else if (target.classList.contains('move-up') && slide.previousElementSibling) {
        target.classList.add('clicked');
        setTimeout(() => target.classList.remove('clicked'), 200);
        slide.parentNode.insertBefore(slide, slide.previousElementSibling);
      } else if (target.classList.contains('move-down') && slide.nextElementSibling) {
        target.classList.add('clicked');
        setTimeout(() => target.classList.remove('clicked'), 200);
        slide.parentNode.insertBefore(slide.nextElementSibling, slide);
      }
    });

    slidesList.addEventListener('change', async event => {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      if (!target.classList.contains('media-file-input')) return;
      const fileInput = target;
      const slide = fileInput.closest('.slide');
      if (!slide) return;
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;
      const previousId = getSlideMediaId(slide);
      try {
        const payload = await uploadSlideMedia(file);
        setSlideMedia(slide, payload.id || '', payload.media || '');
        fileInput.value = '';
        if (previousId && previousId !== (payload.id || '')) {
          await deleteSlideMedia(previousId);
        }
      } catch (err) {
        console.error(err);
        alert(err && err.message ? err.message : 'Failed to upload media.');
        fileInput.value = '';
      }
    });

    slidesList.addEventListener('input', async event => {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      if (!target.classList.contains('media-input')) return;
      const slide = target.closest('.slide');
      if (!slide || slide.dataset.updatingMediaInput === '1') return;
      const previousId = getSlideMediaId(slide);
      clearSlideMediaId(slide);
      if (previousId) {
        await deleteSlideMedia(previousId);
      }
    });

    const collectSlides = () => {
      const slides = [];
      slidesList.querySelectorAll('.slide').forEach(slide => {
        if (slide.classList.contains('d-none')) return;
        const textInput = slide.querySelector('.text-input');
        const colorInput = slide.querySelector('.color-input');
        const durationInput = slide.querySelector('.duration-input');
        const mediaInput = slide.querySelector('.media-input');
        const text = textInput ? textInput.value.trim() : '';
        const color = colorInput ? colorInput.value || '#ffffff' : '#ffffff';
        const durationRaw = durationInput ? Number.parseFloat(durationInput.value) : DEFAULT_SLIDE_DURATION_SECONDS;
        const duration = Number.isFinite(durationRaw) && durationRaw > 0 ? durationRaw : DEFAULT_SLIDE_DURATION_SECONDS;
        const media = mediaInput ? mediaInput.value.trim() : '';
        const mediaId = getSlideMediaId(slide) || null;
        if (!text && !media && !mediaId) {
          return;
        }
        const payload = {
          text,
          color,
          duration,
        };
        if (media) {
          payload.media = media;
        }
        if (mediaId) {
          payload.media_id = mediaId;
        }
        slides.push(payload);
      });
      return slides;
    };

    ensureSlideExists();

    return {
      addBlankSlide: () => addSlideRow(),
      collectSlides,
      ensureSlideExists,
      setSlides,
      clear: () => setSlides([]),
    };
  };

  const savedReelsCard = document.getElementById('savedReelsCard');
  const reelsList = document.getElementById('reelsList');
  const noReelsMessage = document.getElementById('noReelsMessage');
  const reelFeedback = document.getElementById('reelFeedback');

  let reelsData = savedReelsCard
    ? safeParseJSON(savedReelsCard.dataset.reels, [])
    : [];

  const pinAssignmentsCard = document.getElementById('pinAssignmentsCard');
  const pinAssignmentsWrapper = document.getElementById('pinAssignmentsTableWrapper');
  const pinAssignmentsBody = document.getElementById('pinAssignmentsTableBody');
  const noPinAssignmentsMessage = document.getElementById('noPinAssignmentsMessage');

  let pinAssignmentsData = pinAssignmentsCard
    ? safeParseJSON(pinAssignmentsCard.dataset.pinAssignments, [])
    : [];

  const stateLabels = {
    0: 'Off',
    1: 'On',
    2: 'Static',
  };

  const buildPinAssignments = data => {
    const map = new Map();
    data.forEach(item => {
      const assignment = item && item.assignment;
      if (!assignment) return;
      const interfaceName = assignment.interface;
      const pinVal = assignment.pin;
      const stateVal = assignment.state;
      if (
        interfaceName === undefined ||
        interfaceName === null ||
        pinVal === undefined ||
        pinVal === null ||
        stateVal === undefined ||
        stateVal === null
      ) {
        return;
      }
      const pinNum = Number(pinVal);
      const stateNum = Number(stateVal);
      if (!Number.isInteger(pinNum) || !Number.isInteger(stateNum)) {
        return;
      }
      const key = `${interfaceName}:${pinNum}`;
      if (!map.has(key)) {
        const interfaceSegment = encodeURIComponent(String(interfaceName));
        const baseEndpoint = `/messages/by-pin/${interfaceSegment}/${pinNum}`;
        const absoluteEndpoint = resolveEndpoint({ endpoint: baseEndpoint }) || '';
        map.set(key, {
          interface: String(interfaceName),
          pin: pinNum,
          states: {},
          endpoint_path: baseEndpoint,
          endpoint_url: absoluteEndpoint,
        });
      }
      const entry = map.get(key);
      const baseEndpoint = entry.endpoint_path;
      entry.states[stateNum] = {
        slug: item.slug,
        endpoint: baseEndpoint,
        endpoint_url: entry.endpoint_url,
        state: stateNum,
      };
    });
    return Array.from(map.values()).sort((a, b) => {
      const ifaceCompare = String(a.interface).localeCompare(String(b.interface));
      if (ifaceCompare !== 0) return ifaceCompare;
      return a.pin - b.pin;
    });
  };

  const normaliseSlide = input => {
    if (!input) return {};
    if (typeof input === 'string') {
      return { text: input };
    }
    if (Array.isArray(input)) {
      return { text: input.join(' ') };
    }
    if (typeof input === 'object') {
      return { ...input };
    }
    return {};
  };

  const renderReels = () => {
    if (!reelsList) return;
    if (!Array.isArray(reelsData) || reelsData.length === 0) {
      reelsList.replaceChildren();
      reelsList.classList.add('d-none');
      if (noReelsMessage) noReelsMessage.classList.remove('d-none');
      return;
    }
    const fragment = document.createDocumentFragment();
    reelsData.forEach(reel => {
      const item = document.createElement('div');
      item.className = 'list-group-item';

      const header = document.createElement('div');
      header.className = 'd-flex flex-column flex-lg-row align-items-lg-start align-items-stretch gap-3 justify-content-lg-between';

      const info = document.createElement('div');
      info.className = 'flex-grow-1';

      const titleRow = document.createElement('div');
      titleRow.className = 'd-flex align-items-center flex-wrap gap-2';

      const slugLabel = document.createElement('span');
      slugLabel.className = 'fw-semibold';
      slugLabel.textContent = reel && reel.slug ? reel.slug : '';
      titleRow.appendChild(slugLabel);

      const slidesArray = Array.isArray(reel && reel.slides) ? reel.slides : [];
      if (slidesArray.length > 0) {
        const countBadge = document.createElement('span');
        countBadge.className = 'badge text-bg-light border';
        countBadge.textContent = `${slidesArray.length} ${slidesArray.length === 1 ? 'slide' : 'slides'}`;
        titleRow.appendChild(countBadge);
      }

      info.appendChild(titleRow);

      const assignmentNote = document.createElement('div');
      assignmentNote.className = 'small text-muted mt-1';
      const assignment = reel ? reel.assignment : null;
      if (
        assignment &&
        assignment.interface !== undefined &&
        assignment.interface !== null &&
        assignment.pin !== undefined &&
        assignment.pin !== null
      ) {
        const stateNum = Number(assignment.state);
        const stateLabel = stateLabels[stateNum] || `State ${assignment.state}`;
        assignmentNote.textContent = `${assignment.interface} · Pin ${assignment.pin} · ${stateLabel}`;
      } else {
        assignmentNote.textContent = 'Not assigned';
      }
      info.appendChild(assignmentNote);

      header.appendChild(info);

      const endpointWrapper = document.createElement('div');
      endpointWrapper.className = 'd-flex align-items-center gap-2 flex-wrap';
      const endpointCode = document.createElement('code');
      endpointCode.className = 'mb-0 small text-break';
      const rawEndpoint = reel && reel.endpoint ? reel.endpoint : '';
      const absoluteEndpoint = resolveEndpoint(reel) || rawEndpoint;
      endpointCode.textContent = absoluteEndpoint;
      endpointWrapper.appendChild(endpointCode);
      const copyButton = document.createElement('button');
      copyButton.type = 'button';
      copyButton.className = 'btn btn-sm btn-outline-secondary copy-endpoint';
      copyButton.dataset.endpoint = absoluteEndpoint;
      copyButton.setAttribute(
        'aria-label',
        `Copy endpoint for ${reel && reel.slug ? reel.slug : 'reel'}`,
      );
      copyButton.textContent = 'Copy link';
      endpointWrapper.appendChild(copyButton);

      const editButton = document.createElement('button');
      editButton.type = 'button';
      editButton.className = 'btn btn-sm btn-outline-primary edit-reel';
      editButton.dataset.slug = reel && reel.slug ? reel.slug : '';
      editButton.setAttribute(
        'aria-label',
        `Edit ${reel && reel.slug ? reel.slug : 'reel'}`,
      );
      editButton.textContent = 'Edit';
      endpointWrapper.appendChild(editButton);
      header.appendChild(endpointWrapper);

      item.appendChild(header);

      const body = document.createElement('div');
      body.className = 'mt-3';
      if (slidesArray.length > 0) {
        const list = document.createElement('ul');
        list.className = 'list-unstyled mb-0 small text-muted';
        slidesArray.forEach(slideInput => {
          const slide = normaliseSlide(slideInput);
          const listItem = document.createElement('li');
          listItem.className = 'd-flex align-items-center gap-2';
          if (slide.color) {
            const swatch = document.createElement('span');
            swatch.className = 'rounded-circle d-inline-block border';
            swatch.style.width = '0.75rem';
            swatch.style.height = '0.75rem';
            swatch.style.backgroundColor = slide.color;
            listItem.appendChild(swatch);
          }
          const textSpan = document.createElement('span');
          textSpan.className = 'text-body';
          textSpan.textContent = slide.text || '—';
          listItem.appendChild(textSpan);
          list.appendChild(listItem);
        });
        body.appendChild(list);
      } else {
        const empty = document.createElement('p');
        empty.className = 'mb-0 small text-muted fst-italic';
        empty.textContent = 'No slides defined yet.';
        body.appendChild(empty);
      }
      item.appendChild(body);

      fragment.appendChild(item);
    });
    reelsList.replaceChildren(fragment);
    reelsList.classList.remove('d-none');
    if (noReelsMessage) noReelsMessage.classList.add('d-none');
  };

  const renderPinAssignments = () => {
    if (!pinAssignmentsBody) return;
    if (!Array.isArray(pinAssignmentsData) || pinAssignmentsData.length === 0) {
      pinAssignmentsBody.replaceChildren();
      if (pinAssignmentsWrapper) pinAssignmentsWrapper.classList.add('d-none');
      if (noPinAssignmentsMessage) noPinAssignmentsMessage.classList.remove('d-none');
      return;
    }
    const fragment = document.createDocumentFragment();
    pinAssignmentsData.forEach(entry => {
      const row = document.createElement('tr');
      const ifaceCell = document.createElement('td');
      ifaceCell.textContent = entry && entry.interface ? entry.interface : '';
      row.appendChild(ifaceCell);

      const pinCell = document.createElement('td');
      pinCell.textContent = entry && entry.pin !== undefined ? entry.pin : '';
      row.appendChild(pinCell);

      let buttonRendered = false;
      [0, 1, 2].forEach(stateNum => {
        const cell = document.createElement('td');
        const mapping = entry && entry.states ? entry.states[stateNum] : null;
        if (mapping) {
          const container = document.createElement('div');
          container.className = 'd-flex flex-column gap-1';
          const slugLabel = document.createElement('span');
          slugLabel.className = 'fw-semibold';
          slugLabel.textContent = mapping.slug || '';
          container.appendChild(slugLabel);
          if (!buttonRendered) {
            const endpointValue =
              (entry && entry.endpoint_url) ||
              (entry && entry.endpoint_path
                ? resolveEndpoint({ endpoint: entry.endpoint_path }) || entry.endpoint_path
                : resolveEndpoint(mapping) || mapping.endpoint || '');
            if (endpointValue) {
              const button = document.createElement('button');
              button.type = 'button';
              button.className = 'btn btn-sm btn-outline-secondary copy-endpoint';
              button.dataset.endpoint = endpointValue;
              const labelSegments = [];
              if (entry && entry.interface) labelSegments.push(String(entry.interface));
              if (entry && entry.pin !== undefined && entry.pin !== null) {
                labelSegments.push(`pin ${entry.pin}`);
              }
              const labelDetail = labelSegments.length ? labelSegments.join(' ') : 'assigned pin';
              button.setAttribute('aria-label', `Copy endpoint for ${labelDetail}`);
              button.textContent = 'Copy link';
              container.appendChild(button);
              buttonRendered = true;
            }
          }
          cell.appendChild(container);
        } else {
          const placeholder = document.createElement('span');
          placeholder.className = 'text-muted small';
          placeholder.textContent = 'Unassigned';
          cell.appendChild(placeholder);
        }
        row.appendChild(cell);
      });
      fragment.appendChild(row);
    });
    pinAssignmentsBody.replaceChildren(fragment);
    if (pinAssignmentsWrapper) pinAssignmentsWrapper.classList.remove('d-none');
    if (noPinAssignmentsMessage) noPinAssignmentsMessage.classList.add('d-none');
  };

  const populateCloneOptions = () => {
    const cloneSelect = document.getElementById('reelClone');
    if (!cloneSelect) return;
    const previous = cloneSelect.value;
    const options = [
      { value: '', label: 'Do not clone' },
      ...reelsData
        .slice()
        .sort((a, b) => {
          const left = (a && a.slug ? a.slug : '').toLowerCase();
          const right = (b && b.slug ? b.slug : '').toLowerCase();
          return left.localeCompare(right);
        })
        .map(reel => ({ value: reel.slug || '', label: reel.slug || '' })),
    ];
    cloneSelect.replaceChildren(
      ...options.map(opt => {
        const option = document.createElement('option');
        option.value = opt.value;
        option.textContent = opt.label;
        return option;
      }),
    );
    if (previous && reelsData.some(reel => reel.slug === previous)) {
      cloneSelect.value = previous;
    }
  };

  const showFeedback = (message, type = 'success') => {
    if (!reelFeedback) return;
    if (!message) {
      reelFeedback.classList.add('d-none');
      reelFeedback.textContent = '';
      return;
    }
    reelFeedback.textContent = message;
    reelFeedback.className = `alert alert-${type} mt-3`;
  };

  if (savedReelsCard) {
    renderReels();
    populateCloneOptions();
  }
  if (pinAssignmentsCard) {
    if (!pinAssignmentsData.length && reelsData.length) {
      pinAssignmentsData = buildPinAssignments(reelsData);
    }
    renderPinAssignments();
  }

  const createReelForm = document.getElementById('createReelForm');
  if (createReelForm) {
    const modalElement = document.getElementById('createReelModal');
    const modalInstance =
      modalElement && window.bootstrap
        ? window.bootstrap.Modal.getOrCreateInstance(modalElement)
        : null;
    const slugInput = document.getElementById('reelSlug');
    const slideBuilderSection = document.getElementById('createReelSlidesBuilder');
    const slidesList = document.getElementById('createReelSlidesList');
    const slidesBuilder = setupSlidesList(slidesList);
    const addSlideButton = document.getElementById('createReelAddSlide');
    const slidesHelp = document.getElementById('createReelSlidesHelp');
    const cloneHelp = document.getElementById('createReelSlidesCloneHelp');
    const cloneSelect = document.getElementById('reelClone');
    const assignmentPinSelect = document.getElementById('reelAssignmentPin');
    const assignmentState = document.getElementById('reelAssignmentState');
    const alertBox = document.getElementById('createReelAlert');

    const resetAlert = () => {
      if (!alertBox) return;
      alertBox.textContent = '';
      alertBox.className = 'alert d-none';
    };

    const showAlert = (message, type = 'danger') => {
      if (!alertBox) return;
      alertBox.textContent = message;
      alertBox.className = `alert alert-${type}`;
    };

    const resetSlidesBuilder = () => {
      if (slidesBuilder) {
        slidesBuilder.clear();
      }
    };

    const ensureSlideRowExists = () => {
      if (slidesBuilder) {
        slidesBuilder.ensureSlideExists();
      }
    };

    const toggleSlidesBuilder = () => {
      if (!cloneSelect || !slidesList) return;
      const disable = Boolean(cloneSelect.value);
      if (slideBuilderSection) {
        slideBuilderSection.classList.toggle('d-none', disable);
      }
      if (addSlideButton) {
        addSlideButton.disabled = disable;
      }
      if (slidesHelp) {
        slidesHelp.classList.toggle('d-none', disable);
      }
      if (cloneHelp) {
        cloneHelp.classList.toggle('d-none', !disable);
      }
      slidesList.querySelectorAll('input, button').forEach(el => {
        if (disable) {
          el.disabled = true;
          if (el.type === 'file') {
            el.value = '';
          }
        } else {
          el.disabled = false;
        }
      });
      if (disable) {
        resetSlidesBuilder();
      } else {
        ensureSlideRowExists();
      }
    };

    const collectSlidesFromBuilder = () => {
      if (!slidesBuilder) return [];
      return slidesBuilder.collectSlides();
    };

    ensureSlideRowExists();

    if (addSlideButton && slidesBuilder) {
      addSlideButton.addEventListener('click', () => {
        slidesBuilder.addBlankSlide();
      });
    }

    if (cloneSelect) {
      cloneSelect.addEventListener('change', () => {
        toggleSlidesBuilder();
      });
      toggleSlidesBuilder();
    }

    createReelForm.addEventListener('reset', () => {
      resetSlidesBuilder();
      toggleSlidesBuilder();
    });

    createReelForm.addEventListener('submit', async event => {
      event.preventDefault();
      resetAlert();

      const submitButton = createReelForm.querySelector('[type="submit"]');
      const originalLabel = submitButton ? submitButton.textContent : '';
      if (submitButton) {
        submitButton.disabled = true;
        submitButton.textContent = 'Saving…';
      }

      try {
        const slug = slugInput ? slugInput.value.trim() : '';
        const cloneValue = cloneSelect ? cloneSelect.value : '';
        if (!slug) {
          showAlert('Please provide a slug for the reel.');
          return;
        }
        const payload = { slug };
        if (cloneValue) {
          payload.clone = cloneValue;
        } else {
          const slidesPayload = collectSlidesFromBuilder();
          if (!slidesPayload.length) {
            showAlert('Add at least one slide or choose a reel to clone.');
            return;
          }
          payload.slides = slidesPayload;
        }

        const stateValue = assignmentState ? assignmentState.value : '';
        const selectedOption =
          assignmentPinSelect && assignmentPinSelect.selectedIndex >= 0
            ? assignmentPinSelect.options[assignmentPinSelect.selectedIndex]
            : null;
        const assignmentSelected = Boolean(selectedOption && selectedOption.value);
        if (assignmentSelected) {
          const interfaceValue = selectedOption.dataset.interface || '';
          const pinValue = selectedOption.dataset.pin;
          if (!stateValue) {
            showAlert('Select a state for the assignment.');
            return;
          }
          if (!interfaceValue || pinValue === undefined) {
            showAlert('Selected pin is missing interface details.');
            return;
          }
          const parsedPin = Number(pinValue);
          if (!Number.isInteger(parsedPin) || parsedPin < 0) {
            showAlert('Selected pin is invalid.');
            return;
          }
          payload.assignment = {
            interface: interfaceValue,
            pin: parsedPin,
            state: Number(stateValue),
          };
        } else if (stateValue) {
          showAlert('Choose a pin before selecting a state.');
          return;
        }

        const csrfToken = getCsrfToken();
        if (!csrfToken) {
          showAlert('Your session has expired. Reload the page and try again.');
          return;
        }

        const response = await fetch('/messages', {
          method: 'POST',
          credentials: 'same-origin',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken,
            Accept: 'application/json',
          },
          body: JSON.stringify(payload),
        });

        let data;
        try {
          data = await response.json();
        } catch (_) {
          data = null;
        }

        if (!response.ok) {
          const message = data && data.error ? data.error : 'Failed to create reel.';
          showAlert(message);
          return;
        }

        if (modalInstance) {
          modalInstance.hide();
        }
        createReelForm.reset();

        const newReel = data || {};
        const existingIndex = reelsData.findIndex(item => item && item.slug === newReel.slug);
        if (existingIndex >= 0) {
          reelsData[existingIndex] = newReel;
        } else {
          reelsData.push(newReel);
        }
        reelsData = reelsData
          .slice()
          .sort((a, b) => {
            const left = (a && a.slug ? a.slug : '').toLowerCase();
            const right = (b && b.slug ? b.slug : '').toLowerCase();
            return left.localeCompare(right);
          });

        pinAssignmentsData = buildPinAssignments(reelsData);
        renderReels();
        renderPinAssignments();
        populateCloneOptions();
        showFeedback(`Created reel "${newReel.slug}".`, 'success');
      } catch (error) {
        console.error('Failed to create reel', error);
        showAlert('Unexpected error while creating the reel.');
      } finally {
        if (submitButton) {
          submitButton.disabled = false;
          submitButton.textContent = originalLabel;
        }
      }
    });
  }

  const editReelModalElement = document.getElementById('editReelModal');
  const editReelForm = document.getElementById('editReelForm');
  const editSlidesList = document.getElementById('editReelSlidesList');
  const editSlidesBuilder = setupSlidesList(editSlidesList);
  const editAddSlideButton = document.getElementById('editReelAddSlide');
  const editPinSelect = document.getElementById('editReelAssignmentPin');
  const editStateSelect = document.getElementById('editReelAssignmentState');
  const editAlert = document.getElementById('editReelAlert');
  const editSlugHidden = document.getElementById('editReelSlug');
  const editSlugDisplay = document.getElementById('editReelSlugDisplay');
  let editModalInstance = null;

  console.debug('[messages-edit-debug] Edit modal elements', {
    hasModalElement: Boolean(editReelModalElement),
    hasForm: Boolean(editReelForm),
    hasSlidesList: Boolean(editSlidesList),
    hasPinSelect: Boolean(editPinSelect),
    hasStateSelect: Boolean(editStateSelect),
    hasBootstrap: Boolean(window.bootstrap),
  });

  const getEditModalInstance = () => {
    console.debug('[messages-edit-debug] getEditModalInstance invoked', {
      hasModalElement: Boolean(editReelModalElement),
      hasBootstrap: Boolean(window.bootstrap),
    });
    if (!editReelModalElement || !window.bootstrap) {
      console.error(
        '[messages-edit-debug] Unable to create edit modal instance',
        {
          hasModalElement: Boolean(editReelModalElement),
          hasBootstrap: Boolean(window.bootstrap),
        }
      );
      return null;
    }
    if (editReelModalElement.parentElement !== document.body) {
      document.body.appendChild(editReelModalElement);
    }
    editModalInstance =
      editModalInstance || window.bootstrap.Modal.getOrCreateInstance(editReelModalElement);
    return editModalInstance;
  };

  const resetEditAlert = () => {
    if (!editAlert) return;
    editAlert.textContent = '';
    editAlert.className = 'alert d-none';
  };

  const showEditAlert = (message, type = 'danger') => {
    if (!editAlert) return;
    editAlert.textContent = message;
    editAlert.className = `alert alert-${type}`;
  };

  const populateAssignmentFields = assignment => {
    if (editPinSelect) {
      let matched = false;
      const options = Array.from(editPinSelect.options || []);
      if (
        assignment &&
        assignment.interface !== undefined &&
        assignment.interface !== null &&
        assignment.pin !== undefined &&
        assignment.pin !== null
      ) {
        const iface = String(assignment.interface);
        const pinNumber = Number(assignment.pin);
        options.forEach(option => {
          if (!option || !option.dataset) return;
          const optionInterface = option.dataset.interface;
          const optionPin = Number(option.dataset.pin);
          if (
            option.value &&
            optionInterface === iface &&
            Number.isInteger(optionPin) &&
            optionPin === pinNumber
          ) {
            editPinSelect.value = option.value;
            matched = true;
          }
        });
      }
      if (!matched) {
        editPinSelect.value = '';
      }
    }
    if (editStateSelect) {
      if (assignment && assignment.state !== undefined && assignment.state !== null) {
        editStateSelect.value = String(assignment.state);
      } else {
        editStateSelect.value = '';
      }
    }
    if (editPinSelect && !editPinSelect.value && editStateSelect) {
      editStateSelect.value = '';
    }
  };

  const populateEditForm = reel => {
    const slug = reel && reel.slug ? reel.slug : '';
    if (editSlugHidden) {
      editSlugHidden.value = slug;
    }
    if (editSlugDisplay) {
      editSlugDisplay.value = slug;
    }
    if (editSlidesBuilder) {
      editSlidesBuilder.setSlides((reel && reel.slides) || []);
    }
    populateAssignmentFields(reel ? reel.assignment : null);
    resetEditAlert();
  };

  const openEditModal = reel => {
    console.debug('[messages-edit-debug] openEditModal called', {
      slug: reel && reel.slug ? reel.slug : '',
      reel,
    });
    populateEditForm(reel);
    const modal = getEditModalInstance();
    if (modal) {
      console.debug('[messages-edit-debug] Showing edit modal', {
        slug: reel && reel.slug ? reel.slug : '',
      });
      modal.show();
    } else {
      console.error('[messages-edit-debug] Edit modal instance was null; modal not shown', {
        slug: reel && reel.slug ? reel.slug : '',
      });
    }
  };

  if (editAddSlideButton && editSlidesBuilder) {
    editAddSlideButton.addEventListener('click', () => {
      editSlidesBuilder.addBlankSlide();
    });
  }

  if (editPinSelect && editStateSelect) {
    editPinSelect.addEventListener('change', () => {
      if (!editPinSelect.value) {
        editStateSelect.value = '';
      }
    });
  }

  if (editReelModalElement) {
    editReelModalElement.addEventListener('hidden.bs.modal', () => {
      if (editReelForm) {
        editReelForm.reset();
      }
      if (editSlidesBuilder) {
        editSlidesBuilder.clear();
      }
      if (editSlugHidden) {
        editSlugHidden.value = '';
      }
      if (editSlugDisplay) {
        editSlugDisplay.value = '';
      }
      if (editPinSelect) {
        editPinSelect.value = '';
      }
      if (editStateSelect) {
        editStateSelect.value = '';
      }
      resetEditAlert();
    });
  }

  if (editReelForm) {
    editReelForm.addEventListener('reset', () => {
      if (editSlidesBuilder) {
        editSlidesBuilder.clear();
      }
      if (editPinSelect) {
        editPinSelect.value = '';
      }
      if (editStateSelect) {
        editStateSelect.value = '';
      }
      if (editSlugHidden) {
        editSlugHidden.value = '';
      }
      if (editSlugDisplay) {
        editSlugDisplay.value = '';
      }
      resetEditAlert();
    });

    editReelForm.addEventListener('submit', async event => {
      event.preventDefault();
      resetEditAlert();

      const slug = editSlugHidden ? editSlugHidden.value.trim() : '';
      if (!slug) {
        showEditAlert('Unable to determine which reel to update.');
        return;
      }

      const slidesPayload = editSlidesBuilder ? editSlidesBuilder.collectSlides() : [];
      if (!slidesPayload.length) {
        showEditAlert('Add at least one slide before saving.');
        return;
      }

      const payload = { slides: slidesPayload };
      const selectedOption =
        editPinSelect && editPinSelect.selectedIndex >= 0
          ? editPinSelect.options[editPinSelect.selectedIndex]
          : null;
      const stateValue = editStateSelect ? editStateSelect.value : '';
      const assignmentSelected = Boolean(selectedOption && selectedOption.value);
      if (assignmentSelected) {
        const interfaceValue = selectedOption.dataset.interface || '';
        const pinRaw = selectedOption.dataset.pin;
        const pinNumber = Number(pinRaw);
        if (!Number.isInteger(pinNumber)) {
          showEditAlert('Selected pin is invalid.');
          return;
        }
        if (!stateValue) {
          showEditAlert('Select a state for the assignment.');
          return;
        }
        payload.assignment = {
          interface: interfaceValue,
          pin: pinNumber,
          state: Number(stateValue),
        };
      } else if (stateValue) {
        showEditAlert('Choose a pin before selecting a state.');
        return;
      } else {
        payload.assignment = null;
      }

      const csrfToken = getCsrfToken();
      if (!csrfToken) {
        showEditAlert('Your session has expired. Reload the page and try again.');
        return;
      }

      const response = await fetch(`/messages/${encodeURIComponent(slug)}`, {
        method: 'PATCH',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken,
          Accept: 'application/json',
        },
        body: JSON.stringify(payload),
      });

      let data = null;
      try {
        data = await response.json();
      } catch (_) {
        data = null;
      }

      if (!response.ok) {
        const message = data && data.error ? data.error : 'Failed to update reel.';
        showEditAlert(message);
        return;
      }

      const modal = getEditModalInstance();
      if (modal) {
        modal.hide();
      }

      if (data) {
        const existingIndex = reelsData.findIndex(item => item && item.slug === data.slug);
        if (existingIndex >= 0) {
          reelsData[existingIndex] = data;
        } else {
          reelsData.push(data);
        }
      }

      pinAssignmentsData = buildPinAssignments(reelsData);
      renderReels();
      renderPinAssignments();
      populateCloneOptions();
      const updatedSlug = data && data.slug ? data.slug : slug;
      showFeedback(`Updated reel "${updatedSlug}".`, 'success');
    });
  }

  if (reelsList) {
    reelsList.addEventListener('click', event => {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      if (target.classList.contains('edit-reel')) {
        event.preventDefault();
        const slug = target.dataset.slug || '';
        console.debug('[messages-edit-debug] Edit button clicked', {
          slug,
          target,
        });
        if (!slug) return;
        const reel = reelsData.find(item => item && item.slug === slug);
        console.debug('[messages-edit-debug] Reel lookup result', {
          slug,
          found: Boolean(reel),
          reelsCount: reelsData.length,
        });
        if (!reel) {
          showFeedback('Reel details could not be loaded for editing.', 'danger');
          return;
        }
        openEditModal(reel);
      }
    });
  }

  const copyTextToClipboard = async text => {
    if (!text) return false;

    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (clipboardError) {
        console.error('navigator.clipboard.writeText rejected; attempting fallback copy', clipboardError);
      }
    } else {
      console.warn('navigator.clipboard.writeText is unavailable; attempting fallback copy');
    }

    let tempInput = null;
    let selection = null;
    let previousSelection = null;
    try {
      tempInput = document.createElement('input');
      tempInput.type = 'text';
      tempInput.value = text;
      tempInput.setAttribute('readonly', '');
      tempInput.style.position = 'fixed';
      tempInput.style.opacity = '0';
      tempInput.style.pointerEvents = 'none';
      document.body.appendChild(tempInput);

      selection = document.getSelection();
      previousSelection = selection && selection.rangeCount ? selection.getRangeAt(0) : null;

      tempInput.select();
      tempInput.setSelectionRange(0, tempInput.value.length);

      let succeeded = false;
      try {
        succeeded = document.execCommand('copy');
      } catch (execCommandError) {
        console.error('document.execCommand("copy") threw an error', execCommandError);
        succeeded = false;
      }

      if (!succeeded) {
        console.error('document.execCommand("copy") returned false');
      }

      return succeeded;
    } catch (fallbackError) {
      console.error('Fallback copy via temporary input failed', fallbackError);
      return false;
    } finally {
      if (selection) {
        try {
          selection.removeAllRanges();
          if (previousSelection) {
            selection.addRange(previousSelection);
          }
        } catch (restoreError) {
          console.warn('Failed to restore previous selection after fallback copy', restoreError);
        }
      }
      if (tempInput && tempInput.parentNode) {
        tempInput.parentNode.removeChild(tempInput);
      }
    }
  };

  document.addEventListener('click', async event => {
    const button = event.target.closest('.copy-endpoint');
    if (!button) return;
    const endpoint = button.dataset.endpoint;
    if (!endpoint) return;
    const original = button.textContent;
    try {
      const copied = await copyTextToClipboard(endpoint);
      if (copied) {
        button.textContent = 'Copied!';
        button.classList.remove('btn-outline-secondary');
        button.classList.add('btn-success');
      } else {
        throw new Error('Clipboard copy returned false');
      }
    } catch (err) {
      console.error('Failed to copy endpoint', err);
      button.textContent = 'Copy failed';
      button.classList.remove('btn-outline-secondary');
      button.classList.add('btn-danger');
    }
    setTimeout(() => {
      button.textContent = original;
      button.classList.remove('btn-success', 'btn-danger');
      button.classList.add('btn-outline-secondary');
    }, 2000);
  });
});
