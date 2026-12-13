'use strict';
// LearningApp page: topic list, start screen, live sheet (streamed while written), verification and sources.

const $ = id => document.getElementById(id);
const state = { topics: [], current: null, live: {}, renderTimer: null, renderCost: 0, typical: null };
const EXAMPLES = ['Fotosynteza', 'Wojna trzydziestoletnia', 'Jak działa kredyt hipoteczny', 'Układ odpornościowy',
  'Sztuczna inteligencja: jak działają modele językowe', 'Rewolucja francuska'];

const call = async (fn, ...args) => {
  try { return await eel[fn](...args)(); } catch (e) { return { error: String(e) }; }
};

// ---------- topic list ----------
async function loadTopics() {
  const list = await call('topics_list');
  if (list.error) return;
  state.topics = list;
  const ul = $('topic-list');
  ul.innerHTML = '';
  for (const t of list) {
    const li = document.createElement('li');
    if (t.id === state.current) li.classList.add('active');
    const open = document.createElement('button');
    open.className = 'topic-open';
    const name = document.createElement('span');
    name.className = 'name';
    name.textContent = t.title;
    open.append(name);
    if (t.status === 'working' || t.status === 'error') {
      const st = document.createElement('span');
      st.className = 'st ' + t.status;
      open.append(st);
    }
    open.onclick = () => openTopic(t.id);
    const del = document.createElement('button');
    del.className = 'topic-del';
    del.title = 'Usuń temat';
    del.textContent = '×';
    del.onclick = async e => {
      e.stopPropagation();
      if (!confirm(`Usunąć „${t.title}”?`)) return;
      await call('topic_delete', t.id);
      if (state.current === t.id) showStart();
      loadTopics();
    };
    li.append(open, del);
    ul.append(li);
  }
}

// ---------- screens ----------
function showStart() {
  closeDrawer();
  state.current = null;
  setRail('learn');
  Quiz.showSection('start');
  $('regen').hidden = true;
  $('quiz-top').hidden = true;
  localStorage.removeItem('lastTopic');
  $('top-title').textContent = 'LearningApp';
  document.querySelectorAll('#topic-list li').forEach(li => li.classList.remove('active'));
  $('topic-input').focus();
}

function resetSheetView() {
  setRail('learn');
  Quiz.showSection('sheet-wrap');
  $('quiz-top').hidden = true;
  $('quiz-cta').hidden = true;
  $('sheet').innerHTML = '';
  $('sheet-error').hidden = true;
  $('verify-bar').hidden = true;
  $('sources').hidden = true;
  $('claims').hidden = true;
  $('progress').hidden = true;
  $('scroll').scrollTop = 0;
}

async function openTopic(id) {
  closeDrawer();
  state.current = id;
  state.sheet = null;
  localStorage.setItem('lastTopic', id);
  resetSheetView();
  loadTopics();
  const live = state.live[id];
  if (live) {                              // being written right now: show the live state
    $('top-title').textContent = live.title || '';
    showProgress(live.step, live.status);
    if (live.sources) showSources(live.sources);
    renderLive();
    return;
  }
  const t = await call('topic_get', id);
  if (t.error) return /Nie ma takiego/.test(t.error) ? showStart() : showError(t.error);
  $('top-title').textContent = t.title;
  $('regen').hidden = false;
  if (!t.sheet) return;
  if (t.sheet.status === 'error') showError(t.sheet.error || 'Nie udało się utworzyć arkusza.');
  else if (t.sheet.status === 'working') showProgress(1, 'Arkusz był w trakcie tworzenia, gdy aplikacja została zamknięta. Kliknij Odśwież.');
  showSheet(t.sheet);
}

async function createTopic() {
  const q = $('topic-input').value.trim();
  if (!q) return;
  $('topic-go').disabled = true;
  const t = await call('topic_create', q, $('lang-select').value, $('depth-select').value);
  $('topic-go').disabled = false;
  if (t.error) return alert(t.error);
  $('topic-input').value = '';
  autosize();
  state.live[t.id] = { md: '', title: t.title, step: 1, status: 'Zaczynam', started: Date.now() };
  await loadTopics();
  openTopic(t.id);
}

// ---------- live events from Python ----------
eel.expose(sheet_event);
function sheet_event(topicId, kind, data) {
  const live = state.live[topicId] ||= { md: '', step: 1, status: '', started: Date.now() };
  const visible = state.current === topicId;
  if (kind === 'start') { live.md = ''; live.sources = null; live.started ||= Date.now(); }
  if (kind === 'status') {
    live.step = data.step; live.status = data.text;
    if (visible) showProgress(data.step, data.text);
  }
  if (kind === 'title') {
    live.title = data.title;
    if (visible) $('top-title').textContent = data.title;
    loadTopics();
  }
  if (kind === 'sources') { live.sources = data.sources; live.images = data.images || []; if (visible) showSources(data.sources); }
  if (kind === 'token') { live.md += data.text; if (visible) scheduleRender(); }
  if (kind === 'done') {
    delete state.live[topicId];
    notifyDone(data.topic?.title || live.title);
    loadTopics();
    if (visible) { $('progress').hidden = true; $('regen').hidden = false; showSheet(data.topic.sheet); }
  }
  if (kind === 'error') {
    delete state.live[topicId];
    loadTopics();
    if (visible) { $('progress').hidden = true; $('regen').hidden = false; showError(data.text); }
  }
}

function scheduleRender() {
  if (state.renderTimer) return;
  // a long sheet takes longer to re-render: wait at least 4x the last render, so the window stays smooth
  const wait = Math.min(1500, Math.max(150, state.renderCost * 4));
  state.renderTimer = setTimeout(() => { state.renderTimer = null; renderLive(); }, wait);
}

function renderLive() {
  const live = state.live[state.current];
  if (!live) return;
  const sc = $('scroll');
  const atBottom = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 120;
  const el = $('sheet');
  const t0 = performance.now();
  el.innerHTML = Render.toHtml(live.md, live.images);
  Render.decorate(el, { drawDiagrams: false });
  state.renderCost = performance.now() - t0;
  el.classList.toggle('streaming-caret', live.step === 3);
  if (atBottom && live.step === 3) sc.scrollTop = sc.scrollHeight;
}

function showProgress(step, text) {
  $('progress').hidden = false;
  $('progress-text').textContent = text || '';
  tickClock();
  document.querySelectorAll('#steps li').forEach(li => {
    const n = +li.dataset.step;
    li.className = n < step ? 'done' : n === step ? 'now' : '';
  });
}

// elapsed time next to the progress text, and how long a sheet usually takes here
function tickClock() {
  const live = state.live[state.current];
  const el = $('progress-clock');
  if (!live || !live.started || $('progress').hidden) { el.textContent = ''; return; }
  const s = Math.round((Date.now() - live.started) / 1000);
  const mmss = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  el.textContent = state.typical ? `${mmss} · zwykle ok. ${Math.max(1, Math.round(state.typical / 60))} min` : mmss;
}
setInterval(tickClock, 1000);

// a finished sheet while the window is in the background: say so in the window title / taskbar
function notifyDone(title) {
  if (document.hasFocus()) return;
  document.title = `✓ Gotowe: ${title || 'arkusz'}`;
  window.addEventListener('focus', () => { document.title = 'LearningApp'; }, { once: true });
}

function showError(text) {
  $('sheet-error').hidden = false;
  $('sheet-error').textContent = text;
}

// ---------- finished sheet ----------
async function showSheet(sheet) {
  if (!sheet) return;
  state.sheet = sheet;
  const ready = sheet.status === 'ready';
  $('quiz-top').hidden = !ready;
  $('quiz-cta').hidden = !ready;
  const el = $('sheet');
  el.classList.remove('streaming-caret');
  el.innerHTML = Render.toHtml(sheet.markdown, sheet.stats?.images);
  Render.decorate(el, { drawDiagrams: true });
  if (sheet.sources?.length) showSources(sheet.sources);
  if (sheet.status === 'ready') showVerification(sheet);
  const repairs = await Render.drawDiagrams(el, async code => (await call('mermaid_fix', code)).code);
  if (repairs.length) {
    let md = sheet.markdown;
    for (const r of repairs) md = md.replace(r.from.trim(), r.to.trim());
    sheet.markdown = md;
    call('sheet_save_markdown', sheet.id, md);
  }
}

function showSources(sources) {
  $('sources').hidden = !sources.length;
  const ol = $('source-list');
  ol.innerHTML = '';
  for (const s of sources) {
    const li = document.createElement('li');
    li.id = 'src-' + s.n;
    const a = document.createElement('a');
    a.href = s.url; a.target = '_blank'; a.rel = 'noopener';
    const n = document.createElement('span');
    n.className = 'src-n'; n.textContent = s.n;
    a.append(n, document.createTextNode(s.title));
    const meta = document.createElement('div');
    meta.className = 'src-meta';
    meta.textContent = s.domain + (s.date ? ` · ${s.date_kind} ${s.date}` : '');
    li.append(a, meta);
    ol.append(li);
  }
}

const GROUPS = [
  ['fixed', 'Poprawione po sprawdzeniu', 'var(--fixed)'],
  ['unsure', 'Niepewne (źródła tego nie potwierdzają w pełni)', 'var(--unsure)'],
  ['unchecked', 'Nie udało się sprawdzić', 'var(--faint)'],
];

function showVerification(sheet) {
  const st = sheet.stats || {};
  const bar = $('verify-bar');
  bar.hidden = false;
  bar.innerHTML = '';
  const item = (cls, label) => {
    const s = document.createElement('span');
    s.className = 'vb-item';
    s.innerHTML = `<span class="vb-dot ${cls}"></span>`;
    s.append(label);
    return s;
  };
  const head = document.createElement('span');
  head.innerHTML = `<b>Sprawdzono ${st.claims || 0} twierdzeń</b> w ${st.sources || 0} źródłach`;
  bar.append(head, item('vb-ok', `${st.ok || 0} potwierdzone`));
  if (st.fixed) bar.append(item('vb-fixed', `${st.fixed} poprawione`));
  if (st.unsure) bar.append(item('vb-unsure', `${st.unsure} niepewne`));
  const asOf = document.createElement('span');
  asOf.textContent = `stan na ${st.as_of || ''}`;
  bar.append(asOf);
  if (st.unsure || st.fixed) {
    const toggle = document.createElement('button');
    const sync = () => {
      const on = localStorage.getItem('showMarks') === '1';
      $('sheet').classList.toggle('show-marks', on);
      toggle.textContent = on ? 'ukryj zaznaczenia' : 'pokaż w tekście';
    };
    toggle.onclick = () => { localStorage.setItem('showMarks', localStorage.getItem('showMarks') === '1' ? '0' : '1'); sync(); };
    sync();
    bar.append(toggle);
  }
  const more = document.createElement('button');
  more.textContent = 'szczegóły';
  more.onclick = () => { $('claims').hidden = false; $('claims').scrollIntoView({ behavior: 'smooth' }); };
  bar.append(more);

  const list = $('claim-list');
  list.innerHTML = '';
  let any = false;
  for (const [status, label, color] of GROUPS) {
    const items = (sheet.claims || []).filter(c => c.status === status);
    if (!items.length) continue;
    any = true;
    const g = document.createElement('div');
    g.className = 'claim-group'; g.textContent = `${label} (${items.length})`;
    list.append(g);
    for (const c of items) {
      const row = document.createElement('div');
      row.className = 'claim';
      const ic = document.createElement('span');
      ic.className = 'ic'; ic.style.background = color;
      const body = document.createElement('div');
      const txt = document.createElement('div');
      txt.textContent = (status === 'fixed' ? c.fix : c.text).replace(/\[\d+\]/g, '').trim();
      const why = document.createElement('div');
      why.className = 'why';
      why.textContent = status === 'fixed' ? `Było: ${c.text.replace(/\[\d+\]/g, '').trim()}` : c.note || '';
      body.append(txt, why);
      if (c.quote && status !== 'fixed') {
        const q = document.createElement('div');
        q.className = 'why';
        q.textContent = `Źródło: „${c.quote}”`;
        body.append(q);
      }
      row.append(ic, body);
      list.append(row);
    }
  }
  if (!any) list.innerHTML = '<div class="muted">Wszystkie twierdzenia potwierdzone w źródłach.</div>';
}

// ---------- hover tips and citation clicks ----------
function sourceById(n) {
  const li = $('src-' + n);
  return li ? { title: li.querySelector('a').textContent.replace(/^\d+/, ''), meta: li.querySelector('.src-meta').textContent } : null;
}

document.addEventListener('mouseover', e => {
  const tip = $('tip');
  const mark = e.target.closest('.show-marks mark[data-note]');
  const cite = e.target.closest('sup.cite a');
  let html = null;
  if (cite) {
    const s = sourceById(cite.dataset.n);
    if (s) html = `<b>[${cite.dataset.n}] ${escapeHtml(s.title)}</b><br>${escapeHtml(s.meta)}`;
  } else if (mark) {
    const label = mark.classList.contains('fixed') ? 'Poprawione' : 'Niepewne';
    html = `<b>${label}</b><br>${escapeHtml(mark.dataset.note)}`;
  }
  if (!html) { tip.hidden = true; return; }
  tip.innerHTML = html;
  tip.hidden = false;
  const r = (cite || mark).getBoundingClientRect();
  tip.style.left = Math.min(window.innerWidth - 400, Math.max(8, r.left)) + 'px';
  tip.style.top = (r.bottom + 8 + 120 > window.innerHeight ? r.top - tip.offsetHeight - 8 : r.bottom + 8) + 'px';
});

document.addEventListener('click', e => {
  const cite = e.target.closest('sup.cite a');
  if (!cite) return;
  const li = $('src-' + cite.dataset.n);
  if (!li) return;
  li.scrollIntoView({ behavior: 'smooth', block: 'center' });
  li.classList.add('flash');
  setTimeout(() => li.classList.remove('flash'), 1600);
});

function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

// ---------- composer, models, status ----------
function autosize() {
  const ta = $('topic-input');
  ta.style.height = 'auto';
  ta.style.height = Math.min(180, ta.scrollHeight) + 'px';
  $('topic-go').disabled = !ta.value.trim();
}

async function loadModels() {
  const info = await call('models_info');
  if (info.error) return;
  const sel = $('model-select');
  sel.innerHTML = '';
  for (const m of info.models.length ? info.models : [info.current]) {
    const o = document.createElement('option');
    o.value = m;
    o.textContent = m.replace(/^hf\.co\/[^/]+\//, '').replace(/-GGUF.*$/i, '');
    o.selected = m === info.current;
    sel.append(o);
  }
}

async function refreshStatus() {
  const s = await call('status');
  $('dot-ai').className = 'dot ' + (s.ai ? 'ok' : 'bad');
  $('dot-db').className = 'dot ' + (s.db ? 'ok' : 'bad');
  $('dot-ai').title = 'Model: ' + (s.model || '?');
  if (s.typical_seconds) state.typical = s.typical_seconds;
}

// ---------- views (icon rail) ----------
function setRail(view) {
  document.querySelectorAll('.rail-btn[data-view], .side-nav button').forEach(b => b.classList.toggle('active', b.dataset.view === view));
}

// ---------- phone: drawer on small screens, Android back button, QR panel on the PC ----------
function closeDrawer() { document.body.classList.remove('drawer'); }

window.ecBack = () => {             // called by the Android app's back button; true = handled here
  if (!$('phone-modal').hidden) { $('phone-modal').hidden = true; return true; }
  if (document.body.classList.contains('drawer')) { closeDrawer(); return true; }
  if (!$('quiz').hidden) { Quiz.close(); return true; }
  if (!$('tests').hidden) { setRail('learn'); state.current ? openTopic(state.current) : showStart(); return true; }
  if (!$('sheet-wrap').hidden && window.innerWidth < 760) { document.body.classList.add('drawer'); return true; }
  return false;
};

async function showPhone() {
  $('phone-modal').hidden = false;
  fillPhone(await call('phone_info'));
}

function fillPhone(info) {
  if (info.error || !info.enabled) {
    $('phone-qr').innerHTML = '';
    $('phone-url').textContent = info.error || 'Dostęp z telefonu jest wyłączony (APP_PHONE_ACCESS=0).';
    $('phone-pin').textContent = '';
    return;
  }
  $('phone-qr').innerHTML = info.qr || '';
  $('phone-url').textContent = info.url ? info.url + 'get' : 'Brak sieci Wi-Fi';
  $('phone-pin').textContent = info.pin;
}

function startQuiz() {
  if (!state.current || !state.sheet || state.sheet.status !== 'ready') return;
  Quiz.open(state.current, state.sheet.sources);
}

function init() {
  document.querySelectorAll('.rail-btn[data-view], .side-nav button').forEach(b => b.onclick = () => {
    setRail(b.dataset.view);
    closeDrawer();
    if (b.dataset.view === 'tests') Quiz.overview();
    else if (state.current) openTopic(state.current); else showStart();
  });
  $('menu-btn').onclick = () => document.body.classList.toggle('drawer');
  $('scrim').onclick = closeDrawer;
  $('phone-btn').onclick = showPhone;
  $('phone-close').onclick = () => { $('phone-modal').hidden = true; };
  $('phone-modal').onclick = e => { if (e.target === $('phone-modal')) $('phone-modal').hidden = true; };
  $('phone-newpin').onclick = async () => {
    if (!confirm('Nowy PIN wyloguje wszystkie telefony. Kontynuować?')) return;
    fillPhone(await call('phone_new_pin'));
  };
  if (/LearningAppApp|Android|iPhone/i.test(navigator.userAgent)) $('phone-btn').hidden = true;
  $('quiz-start').onclick = startQuiz;
  $('quiz-top').onclick = startQuiz;
  $('quiz-back').onclick = () => Quiz.close();
  document.addEventListener('keydown', e => {
    if (e.ctrlKey && e.key.toLowerCase() === 'q' && !$('sheet-wrap').hidden) { e.preventDefault(); startQuiz(); }
    if (e.ctrlKey && e.key.toLowerCase() === 'n') { e.preventDefault(); showStart(); }
  });
  if (window.innerWidth < 760) $('topic-input').placeholder = 'np. fotosynteza, kredyt hipoteczny';
  $('topic-input').addEventListener('input', autosize);
  $('topic-input').addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); createTopic(); }
  });
  $('topic-go').onclick = createTopic;
  $('new-topic').onclick = showStart;
  $('regen').onclick = async () => {
    const id = state.current;
    if (!id) return;
    state.live[id] = { md: '', title: $('top-title').textContent, step: 1, status: 'Zaczynam od nowa', started: Date.now() };
    await call('topic_regenerate', id);
    openTopic(id);
  };
  $('model-select').onchange = e => call('model_set', e.target.value);
  for (const ex of EXAMPLES) {
    const b = document.createElement('button');
    b.textContent = ex;
    b.onclick = () => { $('topic-input').value = ex; autosize(); $('topic-input').focus(); };
    $('examples').append(b);
  }
  loadTopics();
  loadModels();
  refreshStatus();
  setInterval(refreshStatus, 30000);
  const last = +localStorage.getItem('lastTopic');      // come back to where you were
  if (last) openTopic(last); else showStart();
}

init();
