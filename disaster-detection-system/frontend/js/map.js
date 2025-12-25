// Dashboard map + alerts behavior for the "Disaster Watch" UI.
// Initialized lazily when the dashboard view is shown.

(function () {
  const state = {
    map: null,
    mapKind: null,
    markers: new Map(),
    lastEvents: [],
    pollHandle: null,
    historicalLoaded: false,
  };

  let googleMapsLoadPromise = null;

  function getGoogleMapsApiKey() {
    try {
      const cfg = window.__DW_CONFIG__ || {};
      return (cfg.googleMapsApiKey || '').toString().trim();
    } catch (e) {
      return '';
    }
  }

  function loadGoogleMapsIfConfigured() {
    const key = getGoogleMapsApiKey();
    if (!key) return Promise.resolve(false);
    if (window.google && window.google.maps) return Promise.resolve(true);
    if (googleMapsLoadPromise) return googleMapsLoadPromise;

    googleMapsLoadPromise = new Promise(function (resolve) {
      const cbName = '__dwGmapsReady';
      window[cbName] = function () {
        resolve(true);
      };

      const script = document.createElement('script');
      script.async = true;
      script.defer = true;
      script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(key)}&v=weekly&callback=${cbName}`;
      script.onerror = function () {
        resolve(false);
      };
      document.head.appendChild(script);
    });

    return googleMapsLoadPromise;
  }

  function escapeHtml(str) {
    return (str || '')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#039;');
  }

  function confidenceBadge(conf) {
    const v = Number(conf ?? 0);
    if (v >= 0.8) return { text: `Confidence : ${v.toFixed(2)}`, className: 'badge' };
    if (v >= 0.65) return { text: `Confidence : ${v.toFixed(2)}`, className: 'badge' };
    return { text: `Confidence : ${v.toFixed(2)}`, className: 'badge' };
  }

  function credibilityLabel(cred) {
    const v = Number(cred ?? 0);
    if (v >= 0.75) return 'High';
    if (v >= 0.45) return 'Medium';
    return 'Low';
  }

  function eventTitle(evt) {
    const t = (evt.disaster_type || 'disaster').toString();
    const place = (evt.location || '').toString().trim();
    return place ? `${t} - ${place}` : t;
  }

  function popupHtml(evt) {
    const title = escapeHtml(eventTitle(evt));
    const conf = Number(evt.confidence ?? 0).toFixed(2);
    const cred = escapeHtml(credibilityLabel(evt.credibility));
    const txt = escapeHtml((evt.text || '').slice(0, 240));
    const imgUrl = (evt.image_url || '').toString().trim();
    const fallback = `/media/placeholder?text=${encodeURIComponent((evt.disaster_type || 'Disaster').toString())}`;
    const img = imgUrl
      ? `<img src="${escapeHtml(imgUrl)}" alt="" style="width:100%;max-width:260px;border-radius:8px;margin:8px 0;display:block;" onerror="this.onerror=null;this.src='${escapeHtml(fallback)}';" />`
      : `<img src="${escapeHtml(fallback)}" alt="" style="width:100%;max-width:260px;border-radius:8px;margin:8px 0;display:block;" />`;
    return `
      <div style="min-width:240px;max-width:280px">
        <div style="font-weight:800;margin-bottom:6px;">${title}</div>
        ${img}
        <div style="font-size:12px;"><b>Confidence :</b> ${conf}</div>
        <div style="font-size:12px;"><b>Credibility :</b> ${cred}</div>
        <div style="margin-top:6px;color:#444;font-size:12px;">${txt}</div>
      </div>
    `;
  }

  function historicalPopupHtml(row) {
    const loc = escapeHtml(row.location || row.adm3 || row.adm2 || row.adm1 || '');
    const year = row.year == null ? '' : String(row.year);
    const dtype = escapeHtml(row.disaster_type || 'disaster');
    const imgUrl = (row.image_url || (Array.isArray(row.image_urls) ? row.image_urls[0] : '') || '').toString().trim();
    const img = imgUrl
      ? `<img src="${escapeHtml(imgUrl)}" alt="" style="width:100%;max-width:260px;border-radius:8px;margin:8px 0;display:block;" />`
      : '';
    const imgCount = Array.isArray(row.image_urls) ? row.image_urls.length : imgUrl ? 1 : 0;
    return `
      <div style="min-width:240px">
        <div style="font-weight:800;margin-bottom:6px;">${dtype}${loc ? ` - ${loc}` : ''}</div>
        ${img}
        <div style="font-size:12px;"><b>Historical :</b> yes</div>
        ${imgCount ? `<div style="font-size:12px;"><b>Images :</b> ${escapeHtml(String(imgCount))}</div>` : ''}
        ${year ? `<div style="font-size:12px;"><b>Year :</b> ${escapeHtml(year)}</div>` : ''}
      </div>
    `;
  }

  function getFilters() {
    const type = (document.getElementById('filter-type') || {}).value || '';
    const conf = (document.getElementById('filter-confidence') || {}).value || '';
    const loc = (document.getElementById('filter-location') || {}).value || '';
    return {
      type: type.trim().toLowerCase(),
      minConfidence: conf ? Number(conf) : null,
      location: loc.trim().toLowerCase(),
    };
  }

  function passesFilters(evt, filters) {
    if (!evt) return false;
    if (filters.type) {
      const t = (evt.disaster_type || '').toString().toLowerCase();
      if (t !== filters.type) return false;
    }
    if (filters.minConfidence != null) {
      const c = Number(evt.confidence ?? 0);
      if (c < filters.minConfidence) return false;
    }
    if (filters.location) {
      const p = (evt.location || '').toString().toLowerCase();
      if (p !== filters.location) return false;
    }
    return true;
  }

  function rebuildFilterOptions(events) {
    const typeEl = document.getElementById('filter-type');
    const locEl = document.getElementById('filter-location');
    if (!typeEl || !locEl) return;

    const currentType = typeEl.value;
    const currentLoc = locEl.value;

    const types = Array.from(
      new Set((events || []).map((e) => (e.disaster_type || '').toString().trim()).filter(Boolean))
    ).sort((a, b) => a.localeCompare(b));
    const locs = Array.from(new Set((events || []).map((e) => (e.location || '').toString().trim()).filter(Boolean))).sort(
      (a, b) => a.localeCompare(b)
    );

    typeEl.innerHTML = '<option value=""> </option>' + types.map((t) => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join('');
    locEl.innerHTML = '<option value=""> </option>' + locs.map((l) => `<option value="${escapeHtml(l)}">${escapeHtml(l)}</option>`).join('');

    if (types.includes(currentType)) typeEl.value = currentType;
    if (locs.includes(currentLoc)) locEl.value = currentLoc;
  }

  function renderActiveAlerts(events) {
    const wrap = document.getElementById('active-alerts');
    if (!wrap) return;

    const filters = getFilters();
    const filtered = (events || []).filter((e) => passesFilters(e, filters));
    const list = filtered.slice(-10).reverse();

    wrap.innerHTML = '';
    for (const evt of list) {
      const title = escapeHtml(eventTitle(evt));
      const badge = confidenceBadge(evt.confidence);
      const desc = escapeHtml(((evt.text || '') + '').slice(0, 60));

      const imgUrl = (evt.image_url || '').toString().trim();
      const fallback = `/media/placeholder?text=${encodeURIComponent((evt.disaster_type || 'Disaster').toString())}`;
      const thumbSrc = imgUrl || fallback;

      const el = document.createElement('div');
      el.className = 'alert-item';
      el.innerHTML = `
        <img class="alert-thumb" src="${escapeHtml(thumbSrc)}" alt="" onerror="this.onerror=null;this.src='${escapeHtml(fallback)}';" />
        <div class="alert-title">${title}</div>
        <div class="${badge.className}">${escapeHtml(badge.text)}</div>
        <div class="alert-desc">Description : ${desc}</div>
      `;
      el.addEventListener('click', function () {
        if (!state.map || evt.lat == null || evt.lon == null) return;
        const m = state.markers.get(evt.id);
        if (state.mapKind === 'google') {
          try {
            const pos = { lat: Number(evt.lat), lng: Number(evt.lon) };
            state.map.panTo(pos);
            const z = Math.max(Number(state.map.getZoom() || 0), 9);
            state.map.setZoom(z);
            if (m && m.__infoWindow) {
              m.__infoWindow.open({ map: state.map, anchor: m });
            }
          } catch (e) {
            // ignore
          }
          return;
        }

        if (state.mapKind === 'leaflet') {
          try {
            state.map.setView([evt.lat, evt.lon], Math.max(state.map.getZoom(), 9));
            if (m && typeof m.openPopup === 'function') m.openPopup();
          } catch (e) {
            // ignore
          }
        }
      });
      wrap.appendChild(el);
    }
  }

  function applyMarkerVisibility() {
    const filters = getFilters();
    for (const evt of state.lastEvents) {
      const marker = state.markers.get(evt.id);
      if (!marker) continue;
      const visible = passesFilters(evt, filters);

      if (state.mapKind === 'google') {
        try {
          marker.setVisible(!!visible);
        } catch (e) {
          // ignore
        }
        continue;
      }

      if (state.mapKind === 'leaflet') {
        try {
          marker.setOpacity(visible ? 1 : 0);
        } catch (e) {
          // ignore
        }
      }
    }
  }

  async function refresh() {
    try {
      const res = await fetch('/events?limit=200&since_days=7', { cache: 'no-store' });
      const data = await res.json();
      const events = data.events || [];
      state.lastEvents = events;

      rebuildFilterOptions(events);
      renderActiveAlerts(events);

      for (const evt of events) {
        if (!evt || evt.lat == null || evt.lon == null) continue;
        if (state.markers.has(evt.id)) continue;

        if (state.mapKind === 'google') {
          const marker = new google.maps.Marker({
            position: { lat: Number(evt.lat), lng: Number(evt.lon) },
            map: state.map,
          });
          const info = new google.maps.InfoWindow({ content: popupHtml(evt) });
          marker.__infoWindow = info;
          marker.addListener('click', function () {
            info.open({ map: state.map, anchor: marker });
          });
          state.markers.set(evt.id, marker);
          continue;
        }

        if (state.mapKind === 'leaflet') {
          const marker = L.marker([evt.lat, evt.lon]).addTo(state.map);
          marker.bindPopup(popupHtml(evt));
          state.markers.set(evt.id, marker);
        }
      }

      applyMarkerVisibility();
    } catch (e) {
      // keep UI resilient
    }
  }

  async function loadHistorical() {
    if (state.historicalLoaded) return;
    state.historicalLoaded = true;
    try {
      const res = await fetch('/historical?limit=2000', { cache: 'no-store' });
      const data = await res.json();
      const rows = data.locations || [];
      for (const row of rows) {
        if (!row || row.lat == null || row.lon == null) continue;
        const key =
          'hist:' +
          String(row.id || `${row.location || ''}:${row.year || ''}:${row.disaster_type || ''}:${row.lat}:${row.lon}`);
        if (state.markers.has(key)) continue;

        if (state.mapKind === 'google') {
          const marker = new google.maps.Marker({
            position: { lat: Number(row.lat), lng: Number(row.lon) },
            map: state.map,
            opacity: 0.6,
          });
          const info = new google.maps.InfoWindow({ content: historicalPopupHtml(row) });
          marker.__infoWindow = info;
          marker.addListener('click', function () {
            info.open({ map: state.map, anchor: marker });
          });
          state.markers.set(key, marker);
          continue;
        }

        if (state.mapKind === 'leaflet') {
          const marker = L.marker([row.lat, row.lon], { opacity: 0.6 }).addTo(state.map);
          marker.bindPopup(historicalPopupHtml(row));
          state.markers.set(key, marker);
        }
      }
    } catch (e) {
      // keep UI resilient
    }
  }

  function setupFilterHandlers() {
    const ids = ['filter-type', 'filter-confidence', 'filter-location'];
    for (const id of ids) {
      const el = document.getElementById(id);
      if (!el) continue;
      el.addEventListener('change', function () {
        renderActiveAlerts(state.lastEvents);
        applyMarkerVisibility();
      });
    }
  }

  function ensureInit() {
    if (state.map) return;
    const mapEl = document.getElementById('map');
    if (!mapEl) return;

    loadGoogleMapsIfConfigured().then(function (ok) {
      if (ok && window.google && window.google.maps) {
        state.mapKind = 'google';
        state.map = new google.maps.Map(mapEl, {
          center: { lat: 20, lng: 0 },
          zoom: 2,
          mapTypeId: 'roadmap',
          fullscreenControl: false,
          streetViewControl: false,
        });

        setupFilterHandlers();
        loadHistorical();
        refresh();
        state.pollHandle = setInterval(refresh, 3000);
        return;
      }

      // Fallback to Leaflet if Google Maps isn't configured.
      if (window.L && typeof window.L.map === 'function') {
        state.mapKind = 'leaflet';
        state.map = L.map('map').setView([20, 0], 2);
        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
          maxZoom: 19,
          attribution: '&copy; OpenStreetMap contributors',
        }).addTo(state.map);

        setupFilterHandlers();
        loadHistorical();
        refresh();
        state.pollHandle = setInterval(refresh, 3000);

        setTimeout(function () {
          try {
            state.map.invalidateSize();
          } catch (e) {
            // ignore
          }
        }, 50);
        return;
      }

      mapEl.innerHTML = 'Map unavailable';
    });
  }

  window.DWMap = {
    ensureInit,
  };
})();
