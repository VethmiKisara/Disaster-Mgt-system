// Dashboard alert logs behavior for the "Disaster Watch" UI.
// Polls /events and renders a detailed log list with date/time and optional image.

(function () {
  const state = {
    pollHandle: null,
    lastRenderedCount: 0,
    lastHash: null,
  };

  function escapeHtml(str) {
    return (str || '')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#039;');
  }

  function fmtDateTime(ts) {
    const s = (ts || '').toString().trim();
    if (!s) return '';
    try {
      const d = new Date(s);
      if (Number.isNaN(d.getTime())) return s;
      return d.toLocaleString();
    } catch (e) {
      return s;
    }
  }

  function credibilityLabel(cred) {
    const v = Number(cred ?? 0);
    if (v >= 0.75) return 'High';
    if (v >= 0.45) return 'Medium';
    return 'Low';
  }

  function renderEvents(events) {
    const wrap = document.getElementById('alert-logs');
    if (!wrap) return;

    const list = (events || []).slice().reverse();

    wrap.innerHTML = '';

    if (!list.length) {
      const empty = document.createElement('div');
      empty.className = 'alert-log-empty';
      empty.textContent = 'No alerts yet.';
      wrap.appendChild(empty);
      return;
    }

    for (const evt of list) {
      const titleParts = [];
      if (evt.disaster_type) titleParts.push(evt.disaster_type);
      if (evt.location) titleParts.push(evt.location);
      const title = titleParts.length ? titleParts.join(' - ') : 'disaster';

      const dt = fmtDateTime(evt.timestamp);
      const conf = Number(evt.confidence ?? 0);
      const cred = Number(evt.credibility ?? 0);
      const lat = evt.lat != null ? Number(evt.lat).toFixed(5) : '';
      const lon = evt.lon != null ? Number(evt.lon).toFixed(5) : '';

      const imgUrl = (evt.image_url || '').toString().trim();
      const fallback = `/media/placeholder?text=${encodeURIComponent((evt.disaster_type || 'Disaster').toString())}`;

      const text = (evt.text || '').toString();

      const card = document.createElement('div');
      card.className = 'alert-log-item';
      card.innerHTML = `
        <div class="alert-log-head">
          <div class="alert-log-title">${escapeHtml(title)}</div>
          <div class="alert-log-dt">${escapeHtml(dt)}</div>
        </div>

        <div class="alert-log-meta">
          <div><b>Confidence :</b> ${escapeHtml(conf.toFixed(2))}</div>
          <div><b>Credibility :</b> ${escapeHtml(credibilityLabel(cred))} (${escapeHtml(cred.toFixed(2))})</div>
          <div><b>Coordinates :</b> ${escapeHtml(lat)} ${lat && lon ? ',' : ''} ${escapeHtml(lon)}</div>
          <div><b>Source Post :</b> ${escapeHtml((evt.source_post_id || '').toString())}</div>
        </div>

        <div class="alert-log-text">${escapeHtml(text)}</div>
      `;

      const img = document.createElement('img');
      img.className = 'alert-log-img';
      img.alt = '';
      img.src = imgUrl || fallback;
      img.onerror = function () {
        try {
          img.onerror = null;
          img.src = fallback;
        } catch (e) {
          // ignore
        }
      };
      // Insert after header (before meta)
      const head = card.querySelector('.alert-log-head');
      if (head && head.parentNode) {
        head.parentNode.insertBefore(img, head.nextSibling);
      } else {
        card.insertBefore(img, card.firstChild);
      }

      wrap.appendChild(card);
    }
  }

  async function refresh() {
    try {
      const res = await fetch('/events?limit=500', { cache: 'no-store' });
      const data = await res.json();
      const events = data.events || [];
      renderEvents(events);
      state.lastRenderedCount = events.length;
    } catch (e) {
      // keep UI resilient
    }
  }

  function startPolling() {
    if (state.pollHandle) return;
    refresh();
    state.pollHandle = setInterval(refresh, 3000);
  }

  function stopPolling() {
    if (!state.pollHandle) return;
    clearInterval(state.pollHandle);
    state.pollHandle = null;
  }

  function syncToRoute() {
    const raw = (location.hash || '').replace('#', '').trim();
    const isAlerts = raw === 'alerts';
    if (isAlerts) startPolling();
    else stopPolling();
  }

  function ensureInit() {
    syncToRoute();
  }

  window.DWAlerts = {
    ensureInit,
  };

  window.addEventListener('hashchange', syncToRoute);
  window.addEventListener('DOMContentLoaded', syncToRoute);
})();
