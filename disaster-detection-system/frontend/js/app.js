(function () {
  function isAuthed() {
    try {
      return localStorage.getItem('dw_auth') === '1';
    } catch (e) {
      return false;
    }
  }

  function showView(name) {
    const views = [
      { name: 'dashboard', id: 'view-dashboard' },
      { name: 'alerts', id: 'view-alerts' },
      { name: 'admin', id: 'view-admin' },
    ];

    for (const v of views) {
      const el = document.getElementById(v.id);
      if (!el) continue;
      const active = v.name === name;
      el.classList.toggle('is-active', active);
      el.setAttribute('aria-hidden', active ? 'false' : 'true');
    }

    if (name === 'dashboard' && window.DWMap && typeof window.DWMap.ensureInit === 'function') {
      window.DWMap.ensureInit();
    }

    if (name === 'alerts' && window.DWAlerts && typeof window.DWAlerts.ensureInit === 'function') {
      window.DWAlerts.ensureInit();
    }
  }

  function route() {
    if (!isAuthed()) {
      window.location.href = '/login';
      return;
    }

    const raw = (location.hash || '').replace('#', '').trim();
    const target = raw || 'dashboard';
    if (target === 'admin') {
      showView('admin');
      return;
    }
    if (target === 'alerts') {
      showView('alerts');
      return;
    }
    showView('dashboard');
  }

  function setupLogout() {
    const logout = document.getElementById('logout');
    const logout2 = document.getElementById('logout-2');
    const logout3 = document.getElementById('logout-3');

    function doLogout(e) {
      if (e) e.preventDefault();
      try {
        localStorage.removeItem('dw_auth');
      } catch (err) {
        // ignore
      }
      window.location.href = '/login';
    }

    if (logout) logout.addEventListener('click', doLogout);
    if (logout2) logout2.addEventListener('click', doLogout);
    if (logout3) logout3.addEventListener('click', doLogout);
  }

  function setupAdmin() {
    const filtersEl = document.getElementById('admin-filters');
    const saveBtn = document.getElementById('admin-save-filters');
    const uploadEl = document.getElementById('admin-upload');
    const saveUploadBtn = document.getElementById('admin-save-upload');

    try {
      const saved = localStorage.getItem('dw_filters') || '';
      if (filtersEl) filtersEl.value = saved;
    } catch (e) {
      // ignore
    }

    if (saveBtn) {
      saveBtn.addEventListener('click', function () {
        try {
          localStorage.setItem('dw_filters', (filtersEl && filtersEl.value) || '');
        } catch (e) {
          // ignore
        }
      });
    }

    if (saveUploadBtn) {
      saveUploadBtn.addEventListener('click', function () {
        // UI-only in this project scaffold; backend has no upload endpoint.
        try {
          const file = uploadEl && uploadEl.files && uploadEl.files[0];
          localStorage.setItem('dw_last_upload_name', file ? file.name : '');
        } catch (e) {
          // ignore
        }
      });
    }
  }

  window.addEventListener('hashchange', route);
  window.addEventListener('DOMContentLoaded', function () {
    setupLogout();
    setupAdmin();
    route();
  });
})();
