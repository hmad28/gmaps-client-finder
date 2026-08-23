(() => {
  'use strict';

  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => [...document.querySelectorAll(selector)];
  const ADMIN_TOKEN = window.APP_CONFIG.adminToken;
  const CROSSCHECK_CONFIGURED = Boolean(window.APP_CONFIG.crosscheckConfigured);
  const SEARCH_PROVIDER = window.APP_CONFIG.searchProvider || 'ddgs';
  const state = { page: 1, perPage: 20, total: 0, items: [], selected: null, loading: false, elapsedTimer: null, progressStartedAt: 0, activeJobId: null, lastJobSaved: 0, deleteArmed: false, sort: 'score', sortDir: 'desc' };
  const statusMeta = {
    new: ['Baru', '#98a2b3'], qualified: ['Qualified', '#7f56d9'], first_contact: ['Kontak pertama', '#465fff'],
    audit_sent: ['Audit dikirim', '#2e90fa'], call_scheduled: ['Call', '#f79009'], proposal_sent: ['Proposal', '#ee46bc'],
    won: ['Won', '#12b76a'], lost: ['Lost', '#f04438']
  };
  const presenceMeta = {
    PENDING: ['Belum crosscheck', 'pending'],
    NO_WEBSITE_CONFIRMED: ['No website confirmed', 'confirmed'],
    THIRD_PARTY_MENTION: ['Third-party mention', 'third-party'],
    SOCIAL_ONLY: ['Social only', 'social'],
    WEBSITE_FOUND_SEARCH: ['Website via search', 'found'],
    WEBSITE_FOUND_SOCIAL: ['Website via social', 'found'],
    WEBSITE_FOUND_MAPS: ['Website di Maps', 'found'],
    UNCERTAIN: ['Perlu review', 'uncertain']
  };

  const esc = (value) => String(value ?? '').replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]));
  const initials = (name) => String(name || '?').split(/\s+/).slice(0, 2).map((part) => part[0]).join('').toUpperCase();
  const safeUrl = (value) => { try { const url = new URL(value); return ['http:', 'https:'].includes(url.protocol) ? url.href : '#'; } catch (_) { return '#'; } };
  const debounce = (fn, delay = 320) => { let timer; return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), delay); }; };
  const formatDate = (value, long = false) => {
    if (!value) return '—';
    const date = new Date(value);
    return new Intl.DateTimeFormat('id-ID', long ? { dateStyle: 'medium', timeStyle: 'short' } : { day: '2-digit', month: 'short', year: 'numeric' }).format(date);
  };
  const icon = (name) => ({
    detail: '<svg viewBox="0 0 24 24"><path d="M12 5c-5.5 0-9 7-9 7s3.5 7 9 7 9-7 9-7-3.5-7-9-7Zm0 12c-3.5 0-6.2-3.7-7-5 .8-1.3 3.5-5 7-5s6.2 3.7 7 5c-.8 1.3-3.5 5-7 5Zm0-8a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z"/></svg>',
    whatsapp: '<svg viewBox="0 0 24 24"><path d="M12 2a9.7 9.7 0 0 0-8.4 14.55L2 22l5.6-1.47A9.77 9.77 0 1 0 12 2Zm0 17.8c-1.43 0-2.82-.38-4.05-1.08l-.29-.17-3.32.87.89-3.23-.19-.31A7.6 7.6 0 1 1 12 19.8Zm4.2-5.7c-.23-.12-1.36-.67-1.57-.75-.21-.08-.36-.12-.52.12-.15.23-.59.75-.73.9-.13.16-.27.18-.5.06-1.35-.67-2.23-1.2-3.12-2.74-.24-.4.24-.37.67-1.23.08-.16.04-.3-.02-.42-.06-.11-.52-1.24-.7-1.7-.19-.45-.38-.39-.52-.4h-.44c-.15 0-.4.06-.61.29-.21.23-.8.78-.8 1.9s.82 2.21.93 2.36c.12.16 1.61 2.46 3.9 3.45 1.45.62 2.02.68 2.75.57.44-.07 1.36-.56 1.55-1.1.2-.54.2-1 .14-1.1-.06-.1-.21-.15-.44-.27Z"/></svg>',
    maps: '<svg viewBox="0 0 24 24"><path d="M12 2.75A7.25 7.25 0 0 0 4.75 10c0 5.55 6.45 10.72 6.72 10.94a.84.84 0 0 0 1.06 0c.27-.22 6.72-5.39 6.72-10.94A7.25 7.25 0 0 0 12 2.75Zm0 10.1A2.85 2.85 0 1 1 12 7a2.85 2.85 0 0 1 0 5.7Z"/></svg>',
    website: '<svg viewBox="0 0 24 24"><path d="M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm5.84 5h-2.55a13.7 13.7 0 0 0-1.17-2.73A7.04 7.04 0 0 1 17.84 8ZM12 5.08c.7.85 1.3 1.82 1.67 2.92h-3.34A10.2 10.2 0 0 1 12 5.08ZM5.29 14a7.1 7.1 0 0 1 0-4h3.55a16.3 16.3 0 0 0 0 4H5.29Zm.87 2h2.55c.27.97.66 1.9 1.17 2.73A7.04 7.04 0 0 1 6.16 16ZM8.71 8H6.16a7.04 7.04 0 0 1 3.72-2.73A13.7 13.7 0 0 0 8.71 8ZM12 18.92A10.2 10.2 0 0 1 10.33 16h3.34A10.2 10.2 0 0 1 12 18.92ZM14.16 14H9.84a14.1 14.1 0 0 1 0-4h4.32a14.1 14.1 0 0 1 0 4Zm-.04 4.73A13.7 13.7 0 0 0 15.29 16h2.55a7.04 7.04 0 0 1-3.72 2.73ZM15.16 14a16.3 16.3 0 0 0 0-4h3.55a7.1 7.1 0 0 1 0 4h-3.55Z"/></svg>',
    scan: '<svg viewBox="0 0 24 24"><path d="M10 3a7 7 0 1 0 4.9 12L20 20.1l1.1-1.1-5.1-5.1A7 7 0 0 0 10 3Zm0 2a5 5 0 1 1 0 10 5 5 0 0 1 0-10Z"/></svg>',
    empty: '<svg viewBox="0 0 24 24"><path d="M4 4h16v16H4V4Zm2 2v12h12V6H6Zm2 3h8v2H8V9Zm0 4h5v2H8v-2Z"/></svg>'
  }[name] || '');

  async function api(url, options = {}) {
    const headers = { ...(options.headers || {}), 'X-Admin-Token': ADMIN_TOKEN };
    const response = await fetch(url, { ...options, headers });
    let data = {};
    try { data = await response.json(); } catch (_) { data = {}; }
    if (!response.ok) throw new Error(data.detail || data.error || `Request gagal (${response.status})`);
    return data;
  }

  function toast(title, message = '', type = 'success') {
    const node = document.createElement('div');
    node.className = `toast ${type}`;
    node.innerHTML = `<strong>${esc(title)}</strong>${message ? `<span>${esc(message)}</span>` : ''}`;
    $('#toastRegion').append(node);
    setTimeout(() => node.remove(), 4300);
  }

  function initTheme() {
    const saved = localStorage.getItem('gmaps-theme');
    if (saved === 'dark' || (!saved && matchMedia('(prefers-color-scheme: dark)').matches)) document.body.classList.add('dark');
    $('#themeButton').addEventListener('click', () => {
      document.body.classList.toggle('dark');
      localStorage.setItem('gmaps-theme', document.body.classList.contains('dark') ? 'dark' : 'light');
    });
  }

  function initNavigation() {
    const sidebar = $('#sidebar');
    const overlay = $('#mobileOverlay');
    const closeMenu = () => { sidebar.classList.remove('open'); overlay.hidden = true; };
    $('#menuButton').addEventListener('click', () => { sidebar.classList.add('open'); overlay.hidden = false; });
    overlay.addEventListener('click', closeMenu);
    $$('.nav-item').forEach((link) => link.addEventListener('click', () => { $$('.nav-item').forEach((item) => item.classList.remove('active')); link.classList.add('active'); closeMenu(); }));
    const observer = new IntersectionObserver((entries) => entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      const match = $(`.nav-item[data-section="${entry.target.id}"]`);
      if (match) { $$('.nav-item').forEach((item) => item.classList.remove('active')); match.classList.add('active'); }
    }), { rootMargin: '-20% 0px -70% 0px' });
    ['overview', 'scanner', 'crosscheck', 'prospects', 'history'].forEach((id) => { const section = document.getElementById(id); if (section) observer.observe(section); });
  }

  async function loadStats() {
    try {
      const data = await api('/api/stats');
      $('#statTotal').textContent = data.total.toLocaleString('id-ID');
      $('#statPending').textContent = data.not_contacted.toLocaleString('id-ID');
      $('#statContacted').textContent = data.contacted.toLocaleString('id-ID');
      $('#statSearches').textContent = data.searches.toLocaleString('id-ID');
      $('#navTotal').textContent = data.total > 999 ? '999+' : data.total;
      $('#contactRate').textContent = `${data.total ? Math.round((data.contacted / data.total) * 100) : 0}% dari database`;
      const presence = data.presence || {};
      $('#presencePending').textContent = Number(presence.PENDING || 0).toLocaleString('id-ID');
      $('#presenceConfirmed').textContent = Number(presence.NO_WEBSITE_CONFIRMED || 0).toLocaleString('id-ID');
      $('#presenceThirdParty').textContent = Number(presence.THIRD_PARTY_MENTION || 0).toLocaleString('id-ID');
      $('#presenceSocial').textContent = Number(presence.SOCIAL_ONLY || 0).toLocaleString('id-ID');
      $('#presenceFound').textContent = Number((presence.WEBSITE_FOUND_SEARCH || 0) + (presence.WEBSITE_FOUND_SOCIAL || 0) + (presence.WEBSITE_FOUND_MAPS || 0)).toLocaleString('id-ID');
      renderPipeline(data.pipeline || {}, data.total);
    } catch (error) { toast('Statistik gagal dimuat', error.message, 'error'); }
  }

  function renderPipeline(pipeline, total) {
    const entries = Object.keys(statusMeta).map((status) => ({ status, count: pipeline[status] || 0, label: statusMeta[status][0], color: statusMeta[status][1] }));
    $('#pipelineChart').innerHTML = `<div class="pipeline-bar" aria-label="Distribusi pipeline">${entries.map((item) => `<i title="${esc(item.label)}: ${item.count}" style="width:${total ? item.count / total * 100 : 0}%;background:${item.color}"></i>`).join('')}</div><div class="pipeline-legend">${entries.map((item) => `<div class="legend-item"><i style="background:${item.color}"></i><span>${esc(item.label)}</span><strong>${item.count}</strong></div>`).join('')}</div>`;
  }

  async function loadHistory() {
    try {
      const data = await api('/api/history');
      const list = $('#historyList');
      if (!data.items.length) { list.innerHTML = '<div class="empty-state"><strong>Belum ada pencarian</strong><p>Riwayat scan akan muncul di sini.</p></div>'; return; }
      list.innerHTML = data.items.slice(0, 4).map((item) => `<div class="history-item"><span>${icon('scan')}</span><div><strong title="${esc(item.query)}">${esc(item.query)}</strong><small>${formatDate(item.created_at, true)}</small></div><b>+${item.results_count}</b></div>`).join('');
    } catch (error) { $('#historyList').innerHTML = `<div class="empty-state"><strong>Riwayat gagal dimuat</strong><p>${esc(error.message)}</p></div>`; }
  }

  function setTableLoading() {
    state.loading = true;
    $('#prospectRows').innerHTML = '';
    $('#tableState').hidden = false;
    $('#tableState').innerHTML = '<div class="skeleton row-skeleton"></div><div class="skeleton row-skeleton"></div><div class="skeleton row-skeleton"></div>';
  }

  async function loadProspects(resetPage = false) {
    if (resetPage) state.page = 1;
    setTableLoading();
    const params = new URLSearchParams({ contacted: $('#filterContacted').value, outreach_status: $('#filterPipeline').value, presence_status: $('#filterPresence').value, search: $('#filterSearch').value.trim(), sort: state.sort, sort_dir: state.sortDir, page: state.page, per_page: state.perPage });
    try {
      const data = await api(`/api/prospects?${params}`);
      state.total = data.total;
      state.items = data.items;
      state.loading = false;
      renderProspects();
      renderPagination(data.total, data.page, data.per_page);
    } catch (error) {
      state.loading = false;
      $('#tableState').innerHTML = `<div class="empty-state">${icon('empty')}<strong>Database tidak dapat dimuat</strong><p>${esc(error.message)}</p></div>`;
      toast('Prospek gagal dimuat', error.message, 'error');
    }
  }

  function statusBadge(status) {
    const meta = statusMeta[status] || statusMeta.new;
    const className = status === 'won' ? 'won' : status === 'lost' ? 'lost' : ['first_contact', 'audit_sent', 'call_scheduled', 'proposal_sent'].includes(status) ? 'active' : '';
    return `<span class="status-badge ${className}"><i></i>${esc(meta[0])}</span>`;
  }

  function presenceBadge(prospect) {
    if (prospect.crosscheck_status === 'running') return '<span class="presence-badge running"><i></i>Sedang dicek</span>';
    if (prospect.crosscheck_status === 'failed') return '<span class="presence-badge uncertain"><i></i>Crosscheck gagal</span>';
    const meta = presenceMeta[prospect.presence_status] || presenceMeta.PENDING;
    if (prospect.official_website) return `<a class="presence-badge ${meta[1]} clickable" href="${esc(safeUrl(prospect.official_website))}" target="_blank" rel="noopener noreferrer" title="Buka website ${esc(prospect.name)}"><i></i>${esc(meta[0])}<em aria-hidden="true">↗</em></a>`;
    return `<span class="presence-badge ${meta[1]}"><i></i>${esc(meta[0])}</span>`;
  }

  function renderProspects() {
    $('#resultCount').textContent = state.total.toLocaleString('id-ID');
    const body = $('#prospectRows');
    const tableState = $('#tableState');
    if (!state.items.length) {
      body.innerHTML = '';
      tableState.hidden = false;
      tableState.innerHTML = `<div class="empty-state">${icon('empty')}<strong>Tidak ada prospek yang cocok</strong><p>Ubah filter atau jalankan scan baru untuk menambah data.</p></div>`;
      return;
    }
    tableState.hidden = true;
    body.innerHTML = state.items.map((p) => `<tr class="${p.contacted ? 'contacted-row' : ''}">
      <td><div class="business-cell"><span class="business-avatar">${esc(initials(p.name))}</span><div><strong title="${esc(p.name)}">${esc(p.name)}</strong><small>${esc(p.category || 'Kategori tidak tersedia')}</small></div></div></td>
      <td><div class="contact-cell"><span>${esc(p.phone || '—')}</span><small title="${esc(p.address || '')}">${esc((p.address || 'Alamat tidak tersedia').slice(0, 36))}</small></div></td>
      <td><div class="performance"><strong>★ ${p.rating ?? '—'}</strong><small>${Number(p.reviews || 0).toLocaleString('id-ID')} ulasan</small></div></td>
      <td><span class="score-badge">${p.score || 0}</span></td><td>${presenceBadge(p)}</td><td>${statusBadge(p.outreach_status)}</td><td class="date-cell">${formatDate(p.created_at)}</td>
      <td><div class="row-actions">${p.wa_link ? `<a class="row-action whatsapp" href="${esc(safeUrl(p.wa_link))}" target="_blank" rel="noopener noreferrer" title="Buka WhatsApp">${icon('whatsapp')}</a>` : ''}${p.maps_url ? `<a class="row-action maps" href="${esc(safeUrl(p.maps_url))}" target="_blank" rel="noopener noreferrer" title="Buka Google Maps">${icon('maps')}</a>` : ''}${p.official_website ? `<a class="row-action website" href="${esc(safeUrl(p.official_website))}" target="_blank" rel="noopener noreferrer" title="Buka website">${icon('website')}</a>` : ''}<button class="row-action" data-crosscheck="${p.id}" title="Crosscheck digital">${icon('scan')}</button><button class="row-action" data-detail="${p.id}" title="Lihat detail">${icon('detail')}</button></div></td>
    </tr>`).join('');
    $$('[data-detail]').forEach((button) => button.addEventListener('click', () => openDrawer(Number(button.dataset.detail))));
    $$('[data-crosscheck]').forEach((button) => button.addEventListener('click', () => runCrosscheck(Number(button.dataset.crosscheck))));
  }

  function renderPagination(total, page, perPage) {
    const pages = Math.max(1, Math.ceil(total / perPage));
    const start = total ? (page - 1) * perPage + 1 : 0;
    const end = Math.min(page * perPage, total);
    $('#pageSummary').textContent = `Menampilkan ${start}–${end} dari ${total.toLocaleString('id-ID')} prospek`;
    const candidates = [...new Set([1, page - 1, page, page + 1, pages])].filter((n) => n >= 1 && n <= pages).sort((a, b) => a - b);
    let last = 0;
    const buttons = [];
    buttons.push(`<button data-page="${page - 1}" ${page <= 1 ? 'disabled' : ''} aria-label="Halaman sebelumnya">‹</button>`);
    candidates.forEach((value) => { if (value - last > 1) buttons.push('<button disabled>…</button>'); buttons.push(`<button data-page="${value}" class="${value === page ? 'active' : ''}">${value}</button>`); last = value; });
    buttons.push(`<button data-page="${page + 1}" ${page >= pages ? 'disabled' : ''} aria-label="Halaman berikutnya">›</button>`);
    $('#pagination').innerHTML = buttons.join('');
    $$('#pagination [data-page]').forEach((button) => button.addEventListener('click', () => { state.page = Number(button.dataset.page); loadProspects(); $('#prospects').scrollIntoView({ behavior: 'smooth' }); }));
  }

  function updateSortHeaders() {
    $$('[data-sort-header]').forEach((button) => {
      const active = button.dataset.sortHeader === state.sort;
      button.classList.toggle('active', active);
      button.querySelector('i').textContent = active ? (state.sortDir === 'asc' ? '↑' : '↓') : '↕';
      button.parentElement.setAttribute('aria-sort', active ? (state.sortDir === 'asc' ? 'ascending' : 'descending') : 'none');
    });
    $('#sortBy').value = state.sort;
  }

  function changeSort(field, toggleDirection = true) {
    const ascendingByDefault = ['name', 'phone', 'presence', 'pipeline'].includes(field);
    if (toggleDirection && state.sort === field) state.sortDir = state.sortDir === 'asc' ? 'desc' : 'asc';
    else { state.sort = field; state.sortDir = ascendingByDefault ? 'asc' : 'desc'; }
    updateSortHeaders(); loadProspects(true);
  }

  function setMode(mode) {
    const single = mode === 'single';
    $('#singleTab').classList.toggle('active', single); $('#bulkTab').classList.toggle('active', !single);
    $('#singleTab').setAttribute('aria-selected', String(single)); $('#bulkTab').setAttribute('aria-selected', String(!single));
    $('#singleForm').hidden = !single; $('#bulkForm').hidden = single;
  }

  function startProgress(title) {
    clearInterval(state.elapsedTimer);
    const wrap = $('#scanProgress'); wrap.hidden = false;
    $('#progressTitle').textContent = title; $('#progressMessage').textContent = 'Mengirim job ke worker lokal.';
    $('#progressPercent').textContent = '0%'; $('#progressBar').style.width = '0%'; $('#progressBar').style.background = '';
    state.progressStartedAt = Date.now();
    $$('.progress-phases span').forEach((node, index) => { node.classList.toggle('active', index === 0); node.classList.remove('done'); });
    const paintElapsed = () => { const total = Math.floor((Date.now() - state.progressStartedAt) / 1000); $('#progressElapsed').textContent = `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`; };
    paintElapsed(); state.elapsedTimer = setInterval(paintElapsed, 1000);
  }

  function setProgressKind(kind) {
    const crosscheck = kind === 'crosscheck';
    $('#progressKind').textContent = crosscheck ? 'VERIFY' : 'SCAN';
    $('#phaseOne').textContent = crosscheck ? 'Siapkan resolver' : 'Siapkan browser';
    $('#phaseTwo').textContent = crosscheck ? 'Cari web & social' : 'Baca listing Maps';
    $('#phaseThree').textContent = crosscheck ? 'Simpan evidence' : 'Simpan database';
  }

  function applyJobProgress(job) {
    const progress = Math.max(0, Math.min(100, Number(job.progress || 0)));
    $('#progressPercent').textContent = `${Math.round(progress)}%`; $('#progressBar').style.width = `${progress}%`;
    const saved = Number(job.saved || 0);
    const savedLabel = job.kind === 'crosscheck' ? 'prospek diperbarui' : 'prospek baru tersimpan';
    $('#progressMessage').textContent = `${job.message || 'Job sedang berjalan.'}${saved ? ` · ${saved} ${savedLabel}` : ''}`;
    const phase = job.stage === 'database' ? 2 : job.stage === 'maps' ? 1 : 0;
    $$('.progress-phases span').forEach((node, index) => { node.classList.toggle('active', index === phase && job.status === 'running'); node.classList.toggle('done', index < phase || job.status === 'completed'); });
  }

  async function waitForJob(jobId) {
    let failedPolls = 0;
    while (true) {
      try {
        const job = await api(`/api/jobs/${jobId}`);
        failedPolls = 0; applyJobProgress(job);
        const saved = Number(job.saved || 0);
        if (saved > state.lastJobSaved) {
          state.lastJobSaved = saved;
          await Promise.all([loadProspects(true), loadStats()]);
        }
        if (job.status === 'completed') return job.result;
        if (job.status === 'failed') throw new Error(job.error || job.message || 'Job gagal.');
        if (job.status === 'cancelled') throw new Error('Scan dibatalkan.');
      } catch (error) {
        failedPolls += 1;
        if (failedPolls >= 3 || /gagal|dibatalkan|batas|traffic/i.test(error.message)) throw error;
      }
      await new Promise((resolve) => setTimeout(resolve, 650));
    }
  }

  async function cancelActiveJob() {
    if (!state.activeJobId) return;
    try { await api(`/api/jobs/${state.activeJobId}`, { method: 'DELETE' }); } catch (_) { /* job may already be terminal */ }
  }

  function setScanButton(button, running, idleText, runningText = 'Batalkan scan') {
    button.disabled = false; button.classList.toggle('cancel', running); button.textContent = running ? runningText : idleText;
  }

  function finishProgress(message, failed = false, cancelled = false) {
    clearInterval(state.elapsedTimer); state.elapsedTimer = null;
    $('#progressPercent').textContent = cancelled ? 'Batal' : failed ? 'Gagal' : '100%';
    if (!failed && !cancelled) $('#progressBar').style.width = '100%';
    $('#progressBar').style.background = cancelled ? 'var(--warning)' : failed ? 'var(--danger)' : 'var(--success)'; $('#progressMessage').textContent = message;
    $$('.progress-phases span').forEach((node) => { node.classList.remove('active'); if (!failed && !cancelled) node.classList.add('done'); });
    setTimeout(() => { $('#scanProgress').hidden = true; $('#progressBar').style.background = ''; }, failed ? 6500 : 4200);
  }

  async function runSingle(event) {
    event.preventDefault();
    if (state.activeJobId) { await cancelActiveJob(); return; }
    const query = $('#searchQuery').value.trim(); const maxResults = Number($('#maxResults').value);
    if (query.length < 2) return toast('Query terlalu pendek', 'Masukkan jenis bisnis dan lokasinya.', 'error');
    const button = $('#searchButton'); setProgressKind('scan'); startProgress(`Mencari “${query}”`); setScanButton(button, true, 'Mulai scan');
    try {
      const accepted = await api(`/api/jobs/search?query=${encodeURIComponent(query)}&max_results=${maxResults}`, { method: 'POST' });
      state.activeJobId = accepted.job_id; state.lastJobSaved = 0; localStorage.setItem('gmaps-active-job', accepted.job_id);
      const data = await waitForJob(accepted.job_id);
      finishProgress(`${data.new_prospects} prospek baru disimpan. ${data.total_scraped - data.new_prospects} hasil duplikat atau tanpa nomor dilewati.`);
      toast('Scan selesai', `${data.new_prospects} prospek baru ditambahkan; data lama tetap tersimpan.`);
      await Promise.all([loadProspects(true), loadStats(), loadHistory()]);
    } catch (error) { const cancelled = /dibatalkan/i.test(error.message); finishProgress(error.message, !cancelled, cancelled); toast(cancelled ? 'Scan dibatalkan' : 'Scan gagal', error.message, cancelled ? 'success' : 'error'); }
    finally { if (localStorage.getItem('gmaps-active-job') === state.activeJobId) localStorage.removeItem('gmaps-active-job'); state.activeJobId = null; setScanButton(button, false, 'Mulai scan'); }
  }

  const lines = (value) => value.split('\n').map((part) => part.trim()).filter(Boolean);
  function updateEstimate() { const count = lines($('#bulkNiches').value).length * lines($('#bulkLocations').value).length; $('#queryEstimate').textContent = `${count.toLocaleString('id-ID')} query`; }
  async function runBulk(event) {
    event.preventDefault();
    if (state.activeJobId) { await cancelActiveJob(); return; }
    const niches = lines($('#bulkNiches').value); const locations = lines($('#bulkLocations').value); const maxResults = Number($('#bulkMaxResults').value);
    if (!niches.length || !locations.length) return toast('Input bulk belum lengkap', 'Isi minimal satu jenis bisnis dan satu lokasi.', 'error');
    const queries = niches.length * locations.length; if (queries > 500) return toast('Terlalu banyak query', 'Maksimal 500 kombinasi per proses.', 'error');
    const button = $('#bulkButton'); setProgressKind('scan'); startProgress(`Menjalankan ${queries} query`); setScanButton(button, true, 'Jalankan bulk scan');
    try {
      const accepted = await api('/api/jobs/search/bulk', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ niches, locations, max_results_per_query: maxResults }) });
      state.activeJobId = accepted.job_id; state.lastJobSaved = 0; localStorage.setItem('gmaps-active-job', accepted.job_id);
      const data = await waitForJob(accepted.job_id);
      finishProgress(`${data.new_prospects} prospek baru ditambahkan dari ${queries} query.`); toast('Bulk scan selesai', `${data.new_prospects} prospek baru tersimpan.`);
      await Promise.all([loadProspects(true), loadStats(), loadHistory()]);
    } catch (error) { const cancelled = /dibatalkan/i.test(error.message); finishProgress(error.message, !cancelled, cancelled); toast(cancelled ? 'Bulk scan dibatalkan' : 'Bulk scan gagal', error.message, cancelled ? 'success' : 'error'); }
    finally { if (localStorage.getItem('gmaps-active-job') === state.activeJobId) localStorage.removeItem('gmaps-active-job'); state.activeJobId = null; setScanButton(button, false, 'Jalankan bulk scan'); }
  }

  async function runCrosscheck(prospectId = null) {
    if (!CROSSCHECK_CONFIGURED) return toast('Search provider belum siap', `Periksa konfigurasi ${SEARCH_PROVIDER.toUpperCase()} lalu restart aplikasi.`, 'error');
    if (state.activeJobId) { await cancelActiveJob(); return; }
    const button = $('#crosscheckButton');
    const payload = prospectId
      ? { prospect_ids: [prospectId], force: true, limit: 1 }
      : { limit: Number($('#crosscheckLimit').value), force: $('#crosscheckScope').value === 'all' };
    setProgressKind('crosscheck');
    startProgress(prospectId ? 'Crosscheck satu prospek' : 'Crosscheck digital presence');
    setScanButton(button, true, 'Crosscheck pending', 'Batalkan crosscheck');
    $('#scanProgress').scrollIntoView({ behavior: 'smooth', block: 'center' });
    try {
      const accepted = await api('/api/jobs/crosscheck', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
      });
      state.activeJobId = accepted.job_id; state.lastJobSaved = 0;
      localStorage.setItem('gmaps-active-job', accepted.job_id);
      const data = await waitForJob(accepted.job_id);
      finishProgress(`${data.processed} prospek selesai: ${data.no_website} no website, ${data.third_party} hanya mention, ${data.social_only} social only, ${data.website_found} website terverifikasi.`);
      toast('Crosscheck selesai', `${data.no_website + data.third_party + data.social_only} lead dengan gap digital ditemukan.`);
      await Promise.all([loadProspects(), loadStats()]);
      if (state.selected) await loadCrosscheckDetail(state.selected.id);
    } catch (error) {
      const cancelled = /dibatalkan/i.test(error.message);
      finishProgress(error.message, !cancelled, cancelled);
      toast(cancelled ? 'Crosscheck dibatalkan' : 'Crosscheck gagal', error.message, cancelled ? 'success' : 'error');
    } finally {
      if (localStorage.getItem('gmaps-active-job') === state.activeJobId) localStorage.removeItem('gmaps-active-job');
      state.activeJobId = null; setScanButton(button, false, 'Crosscheck pending', 'Batalkan crosscheck');
    }
  }

  function openDrawer(id) {
    const prospect = state.items.find((item) => item.id === id); if (!prospect) return;
    state.selected = { ...prospect }; state.deleteArmed = false;
    $('#drawerName').textContent = prospect.name; $('#drawerCategory').textContent = prospect.category || 'Kategori tidak tersedia';
    $('#drawerScore').textContent = prospect.score || 0; $('#drawerScoreBar').style.width = `${prospect.score || 0}%`;
    $('#drawerPhone').textContent = prospect.phone || '—'; $('#drawerAddress').textContent = prospect.address || '—';
    $('#drawerRating').textContent = `${prospect.rating ?? '—'} · ${Number(prospect.reviews || 0).toLocaleString('id-ID')} ulasan`; $('#drawerQuery').textContent = prospect.search_query || '—';
    $('#drawerStatus').value = prospect.outreach_status || 'new'; $('#drawerNotes').value = prospect.notes || ''; updateNoteCount();
    $('#drawerWa').href = safeUrl(prospect.wa_link); $('#drawerMaps').href = safeUrl(prospect.maps_url);
    renderDrawerPresence(prospect, []); loadCrosscheckDetail(prospect.id);
    updateContactButton(); $('#deleteButton').textContent = 'Hapus prospek dari database';
    $('#drawerOverlay').hidden = false; $('#prospectDrawer').inert = false; $('#prospectDrawer').classList.add('open'); $('#prospectDrawer').setAttribute('aria-hidden', 'false'); document.body.style.overflow = 'hidden';
  }

  function evidenceSummary(item) {
    const breakdown = item.match_breakdown || {};
    const parts = [item.source || 'discovery'];
    if (breakdown.site_type) parts.push(breakdown.site_type);
    if (breakdown.reject_reason) parts.push(`reject: ${breakdown.reject_reason}`);
    if (breakdown.ownership_score !== undefined) parts.push(`ownership ${breakdown.ownership_score}%`);
    if (Array.isArray(breakdown.strong_signals) && breakdown.strong_signals.length) parts.push(breakdown.strong_signals.join(', '));
    return parts.join(' · ');
  }

  function renderDrawerPresence(prospect, evidence) {
    const meta = presenceMeta[prospect.presence_status] || presenceMeta.PENDING;
    $('#drawerPresence').textContent = prospect.crosscheck_status === 'failed' ? 'Crosscheck gagal' : meta[0];
    $('#drawerConfidence').textContent = `${Number(prospect.website_confidence || 0)}%`;
    const website = $('#drawerWebsite');
    if (prospect.official_website) {
      website.hidden = false; website.href = safeUrl(prospect.official_website); website.textContent = prospect.official_website;
    } else { website.hidden = true; website.removeAttribute('href'); website.textContent = ''; }
    const socials = Object.entries(prospect.social_links || {});
    $('#drawerSocials').innerHTML = socials.map(([network, url]) => `<a href="${esc(safeUrl(url))}" target="_blank" rel="noopener noreferrer">${esc(network)}</a>`).join('');
    const list = $('#drawerEvidence');
    if (evidence.length) {
      list.innerHTML = evidence.slice(0, 6).map((item) => `<div class="evidence-item"><a href="${esc(safeUrl(item.url))}" target="_blank" rel="noopener noreferrer" title="${esc(item.url)}">${esc(item.title || item.url)}</a><b>${Number(item.confidence || 0)}%</b><small>${esc(evidenceSummary(item))}</small></div>`).join('');
    } else {
      const message = prospect.crosscheck_error || (prospect.crosscheck_status === 'completed' ? 'Tidak ada evidence URL yang lolos.' : 'Jalankan crosscheck untuk melihat evidence.');
      list.innerHTML = `<p>${esc(message)}</p>`;
    }
    $('#drawerCrosscheck').textContent = prospect.crosscheck_status === 'completed' ? 'Crosscheck ulang prospek ini' : 'Crosscheck prospek ini';
  }

  async function loadCrosscheckDetail(prospectId) {
    try {
      const data = await api(`/api/prospects/${prospectId}/crosscheck`);
      if (!state.selected || state.selected.id !== prospectId) return;
      state.selected = { ...state.selected, ...data.prospect };
      renderDrawerPresence(state.selected, data.evidence || []);
    } catch (error) {
      if (state.selected?.id === prospectId) $('#drawerEvidence').innerHTML = `<p>${esc(error.message)}</p>`;
    }
  }
  function closeDrawer() { $('#prospectDrawer').classList.remove('open'); $('#prospectDrawer').setAttribute('aria-hidden', 'true'); $('#prospectDrawer').inert = true; $('#drawerOverlay').hidden = true; document.body.style.overflow = ''; state.deleteArmed = false; }
  function updateNoteCount() { $('#noteCount').textContent = $('#drawerNotes').value.length; }
  function updateContactButton() { const button = $('#drawerContacted'); button.classList.toggle('contacted', Boolean(state.selected?.contacted)); button.textContent = state.selected?.contacted ? '✓ Sudah dihubungi' : 'Tandai sudah dihubungi'; }
  async function saveDetail() {
    if (!state.selected) return;
    const button = $('#saveDetailButton'); button.disabled = true;
    try {
      const payload = { outreach_status: $('#drawerStatus').value, notes: $('#drawerNotes').value };
      await api(`/api/prospects/${state.selected.id}/outreach`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      state.selected.outreach_status = payload.outreach_status; state.selected.notes = payload.notes; toast('Perubahan tersimpan', 'Pipeline dan catatan prospek sudah diperbarui.'); await Promise.all([loadProspects(), loadStats()]);
    } catch (error) { toast('Perubahan gagal disimpan', error.message, 'error'); } finally { button.disabled = false; }
  }
  async function toggleContacted() {
    if (!state.selected) return;
    try { const data = await api(`/api/prospects/${state.selected.id}/contacted`, { method: 'PUT' }); state.selected.contacted = data.contacted; updateContactButton(); toast(data.contacted ? 'Ditandai sudah dihubungi' : 'Tanda follow-up dibatalkan'); await Promise.all([loadProspects(), loadStats()]); }
    catch (error) { toast('Status gagal diperbarui', error.message, 'error'); }
  }
  async function deleteProspect() {
    if (!state.selected) return;
    const button = $('#deleteButton');
    if (!state.deleteArmed) { state.deleteArmed = true; button.textContent = 'Klik sekali lagi untuk menghapus permanen'; setTimeout(() => { state.deleteArmed = false; button.textContent = 'Hapus prospek dari database'; }, 5000); return; }
    try { await api(`/api/prospects/${state.selected.id}`, { method: 'DELETE' }); closeDrawer(); toast('Prospek dihapus', 'Data ini sudah dikeluarkan dari database.'); await Promise.all([loadProspects(), loadStats()]); }
    catch (error) { toast('Prospek gagal dihapus', error.message, 'error'); }
  }

  async function resumeActiveJob() {
    const jobId = localStorage.getItem('gmaps-active-job');
    if (!jobId) return;
    let job;
    try { job = await api(`/api/jobs/${jobId}`); }
    catch (_) { localStorage.removeItem('gmaps-active-job'); return; }
    if (!['queued', 'running'].includes(job.status)) {
      localStorage.removeItem('gmaps-active-job');
      await Promise.all([loadProspects(true), loadStats(), loadHistory()]);
      return;
    }

    const isBulk = job.kind === 'bulk';
    const isCrosscheck = job.kind === 'crosscheck';
    const button = isCrosscheck ? $('#crosscheckButton') : isBulk ? $('#bulkButton') : $('#searchButton');
    if (isBulk) setMode('bulk');
    state.activeJobId = jobId; state.lastJobSaved = Number(job.saved || 0);
    setProgressKind(isCrosscheck ? 'crosscheck' : 'scan');
    startProgress(isCrosscheck ? 'Melanjutkan crosscheck' : isBulk ? 'Melanjutkan bulk scan' : 'Melanjutkan scan');
    const idleText = isCrosscheck ? 'Crosscheck pending' : isBulk ? 'Jalankan bulk scan' : 'Mulai scan';
    applyJobProgress(job); setScanButton(button, true, idleText, isCrosscheck ? 'Batalkan crosscheck' : 'Batalkan scan');
    toast(isCrosscheck ? 'Crosscheck masih berjalan' : 'Scan masih berjalan', `${state.lastJobSaved} prospek sudah diproses. Progress disambungkan kembali.`);
    try {
      const result = await waitForJob(jobId);
      if (isCrosscheck) {
        finishProgress(`${result.processed} prospek selesai dicrosscheck.`);
        toast('Crosscheck selesai', `${result.no_website + result.social_only} lead dengan gap digital ditemukan.`);
      } else {
        finishProgress(`${result.new_prospects} prospek baru tersimpan dari ${result.total_scraped ?? 'semua'} hasil.`);
        toast('Scan selesai', `${result.new_prospects} prospek baru ditambahkan.`);
      }
      await Promise.all([loadProspects(true), loadStats(), loadHistory()]);
    } catch (error) {
      const cancelled = /dibatalkan/i.test(error.message);
      finishProgress(error.message, !cancelled, cancelled);
      toast(cancelled ? 'Scan dibatalkan' : 'Scan gagal', error.message, cancelled ? 'success' : 'error');
    } finally {
      if (localStorage.getItem('gmaps-active-job') === jobId) localStorage.removeItem('gmaps-active-job');
      state.activeJobId = null; setScanButton(button, false, idleText, isCrosscheck ? 'Batalkan crosscheck' : 'Batalkan scan');
    }
  }

  function bindEvents() {
    $('#singleTab').addEventListener('click', () => setMode('single')); $('#bulkTab').addEventListener('click', () => setMode('bulk'));
    $('#singleForm').addEventListener('submit', runSingle); $('#bulkForm').addEventListener('submit', runBulk);
    $('#bulkNiches').addEventListener('input', updateEstimate); $('#bulkLocations').addEventListener('input', updateEstimate);
    const filter = debounce(() => loadProspects(true)); $('#filterSearch').addEventListener('input', filter);
    ['filterContacted', 'filterPipeline', 'filterPresence'].forEach((id) => $(`#${id}`).addEventListener('change', () => loadProspects(true)));
    $('#sortBy').addEventListener('change', () => changeSort($('#sortBy').value, false));
    $$('[data-sort-header]').forEach((button) => button.addEventListener('click', () => changeSort(button.dataset.sortHeader)));
    $('#refreshButton').addEventListener('click', () => Promise.all([loadProspects(), loadStats(), loadHistory()]));
    $('#globalSearch').addEventListener('input', debounce(() => { $('#filterSearch').value = $('#globalSearch').value; loadProspects(true); }, 300));
    $('#globalSearch').addEventListener('keydown', (event) => { if (event.key === 'Enter') $('#prospects').scrollIntoView({ behavior: 'smooth' }); });
    document.addEventListener('keydown', (event) => { if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); $('#globalSearch').focus(); } if (event.key === 'Escape') closeDrawer(); });
    $('#drawerClose').addEventListener('click', closeDrawer); $('#drawerOverlay').addEventListener('click', closeDrawer); $('#drawerNotes').addEventListener('input', updateNoteCount);
    $('#saveDetailButton').addEventListener('click', saveDetail); $('#drawerContacted').addEventListener('click', toggleContacted); $('#deleteButton').addEventListener('click', deleteProspect);
    $('#crosscheckButton').addEventListener('click', () => runCrosscheck()); $('#drawerCrosscheck').addEventListener('click', () => state.selected && runCrosscheck(state.selected.id));
  }

  function init() {
    initTheme(); initNavigation(); bindEvents();
    updateSortHeaders();
    if (!CROSSCHECK_CONFIGURED) { const button = $('#crosscheckButton'); button.disabled = true; button.textContent = 'Provider belum siap'; button.title = `Periksa konfigurasi ${SEARCH_PROVIDER.toUpperCase()} lalu restart aplikasi`; }
    $('#todayLabel').textContent = new Intl.DateTimeFormat('id-ID', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }).format(new Date());
    Promise.all([loadStats(), loadHistory(), loadProspects()]).then(resumeActiveJob);
  }
  init();
})();
