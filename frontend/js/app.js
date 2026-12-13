'use strict';
// LearningApp page: topic list, start screen, live sheet (streamed while written), verification and sources.

const $ = id => document.getElementById(id);
const state = { topics: [], sections: [], pickSection: null, current: null, live: {}, renderTimer: null, renderCost: 0, typical: null };
const EXAMPLES = ['Fotosynteza', 'Wojna trzydziestoletnia', 'Jak działa kredyt hipoteczny', 'Układ odpornościowy',
  'Sztuczna inteligencja: jak działają modele językowe', 'Rewolucja francuska'];

// entrance animation, one child after another
function stagger(box) {
  box.classList.add('stagger');
  [...box.children].forEach((c, i) => c.style.setProperty('--i', Math.min(i, 14)));
}

const call = async (fn, ...args) => {
  try { return await eel[fn](...args)(); } catch (e) { return { error: String(e) }; }
};

// ---------- sections and lessons (sidebar) ----------
const sectionOf = id => state.sections.find(x => x.id === id) || null;
const collapsed = () => new Set(JSON.parse(localStorage.getItem('collapsed') || '[]'));

async function loadTopics() {
  const [list, secs] = await Promise.all([call('topics_list'), call('sections_list')]);
  if (list.error) return;
  const fresh = !state.loaded; state.loaded = true;
  state.topics = list;
  if (!secs.error) state.sections = secs;
  if (fresh && !$('start').hidden && !state.pickSection) refreshSuggestions();
  renderSidebar();
  updateTopChip();
  renderSectionPick();
}

function renderSidebar() {
  const box = $('section-list');
  box.innerHTML = '';
  box.classList.remove('stagger');
  const q = $('topic-search').value.trim().toLowerCase();
  const shut = collapsed();
  const groups = [...state.sections.map(sec => ({ sec, key: sec.id })), { sec: null, key: 0 }];
  for (const { sec, key } of groups) {
    const topics = state.topics.filter(t => (t.section_id || 0) === key && (!q || t.title.toLowerCase().includes(q)));
    if (!sec && !topics.length) continue;
    if (q && !topics.length) continue;
    const g = document.createElement('div');
    g.className = 'sec' + (shut.has(key) && !q ? ' shut' : '') + (sec && !$('road').hidden && Road.current() === key ? ' active' : '');
    g.dataset.id = key;
    const head = document.createElement('div');
    head.className = 'sec-head';
    const prog = sec?.progress;
    const count = prog?.total ? `${prog.done}/${prog.total}` : (topics.length || '');
    head.innerHTML = (sec ? sectionChip(sec) : '<span class="chip ghost">' + iconSvg('book') + '</span>') +
      `<span class="sec-name">${escapeHtml(sec ? sec.name : 'Bez sekcji')}</span><span class="sec-count" title="${prog?.total ? 'Tematy z mapy, które umiesz' : 'Lekcje'}">${count}</span>`;
    const toggle = () => {
      const s2 = collapsed();
      s2.has(key) ? s2.delete(key) : s2.add(key);
      localStorage.setItem('collapsed', JSON.stringify([...s2]));
      g.classList.toggle('shut');
    };
    head.onclick = () => {
      if (!sec) return toggle();
      if (g.classList.contains('shut')) toggle();
      Road.open(sec.id);
    };
    const fold = document.createElement('button');
    fold.className = 'fold'; fold.title = 'Zwiń / rozwiń';
    fold.innerHTML = '<svg viewBox="0 0 24 24"><path d="M7 10l5 5 5-5"/></svg>';
    fold.onclick = e => { e.stopPropagation(); toggle(); };
    head.prepend(fold);
    const tools = document.createElement('span');
    tools.className = 'sec-tools';
    const add = document.createElement('button');
    add.className = 'mini-btn'; add.title = 'Nowa lekcja w tej sekcji';
    add.innerHTML = '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>';
    add.onclick = e => { e.stopPropagation(); showStart(key || null); };
    tools.append(add);
    if (sec) {
      const edit = document.createElement('button');
      edit.className = 'mini-btn'; edit.title = 'Zmień nazwę, ikonę lub kolor';
      edit.innerHTML = '<svg viewBox="0 0 24 24"><circle cx="6" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="18" cy="12" r="1"/></svg>';
      edit.onclick = e => { e.stopPropagation(); openSectionModal(sec); };
      tools.append(edit);
    }
    head.append(tools);
    const ul = document.createElement('ul');
    ul.className = 'lessons';
    for (const t of topics) ul.append(topicRow(t));
    if (!topics.length) {
      const li = document.createElement('li');
      li.className = 'empty';
      li.textContent = 'Brak lekcji. Kliknij +, aby dodać.';
      ul.append(li);
    }
    g.append(head, ul);
    box.append(g);
  }
  if (!state.sideShown) { state.sideShown = true; stagger(box); }
  if (!box.children.length) box.innerHTML = `<div class="side-empty">${q ? 'Nic nie pasuje.' : 'Utwórz sekcję, np. „Trading”, i dodawaj w niej lekcje.'}</div>`;
}

function topicRow(t) {
  const li = document.createElement('li');
  if (t.id === state.current) li.classList.add('active');
  const open = document.createElement('button');
  open.className = 'topic-open';
  const name = document.createElement('span');
  name.className = 'name';
  name.textContent = t.title;
  if (t.mastered) { const ok = document.createElement('span'); ok.className = 'ok-mark'; ok.title = 'Opanowane'; ok.textContent = '✓'; open.append(ok); }
  open.append(name);
  if (t.status === 'working' || t.status === 'error') {
    const st = document.createElement('span');
    st.className = 'st ' + t.status;
    open.append(st);
  }
  open.onclick = () => openTopic(t.id);
  const more = document.createElement('button');
  more.className = 'topic-more';
  more.title = 'Przenieś lub usuń';
  more.innerHTML = '<svg viewBox="0 0 24 24"><circle cx="6" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="18" cy="12" r="1"/></svg>';
  more.onclick = e => { e.stopPropagation(); topicMenu(t, more); };
  li.append(open, more);
  return li;
}

function topicMenu(t, anchor) {
  const items = [{ label: 'Przenieś do sekcji', head: true }];
  for (const sec of state.sections)
    items.push({ sec, label: sec.name, current: t.section_id === sec.id, run: () => moveTopic(t, sec.id) });
  items.push({ label: 'Bez sekcji', icon: 'book', current: !t.section_id, run: () => moveTopic(t, null) });
  items.push({ sep: true });
  items.push({ label: 'Usuń lekcję', danger: true, run: async () => {
    if (!confirm(`Usunąć „${t.title}”?`)) return;
    await call('topic_delete', t.id);
    if (state.current === t.id) showStart();
    loadTopics();
  } });
  showMenu(anchor, items);
}

async function moveTopic(t, sectionId) {
  await call('topic_move', t.id, sectionId);
  if (sectionId) { const s2 = collapsed(); s2.delete(sectionId); localStorage.setItem('collapsed', JSON.stringify([...s2])); }
  loadTopics();
}

// a small popup list under a button
function showMenu(anchor, items) {
  const m = $('menu');
  m.innerHTML = '';
  for (const it of items) {
    if (it.sep) { m.append(Object.assign(document.createElement('div'), { className: 'menu-sep' })); continue; }
    if (it.head) { m.append(Object.assign(document.createElement('div'), { className: 'menu-head', textContent: it.label })); continue; }
    const b = document.createElement('button');
    b.className = 'menu-item' + (it.danger ? ' danger' : '') + (it.current ? ' current' : '');
    b.innerHTML = (it.sec ? sectionChip(it.sec, 'sm') : it.icon ? `<span class="chip sm ghost">${iconSvg(it.icon)}</span>` : '') +
      `<span>${escapeHtml(it.label)}</span>` + (it.current ? '<svg class="ic tick" viewBox="0 0 24 24"><path d="M5 12l5 5 9-10"/></svg>' : '');
    b.onclick = () => { hideMenu(); it.run(); };
    m.append(b);
  }
  m.hidden = false;
  const r = anchor.getBoundingClientRect();
  const w = m.offsetWidth, h = m.offsetHeight;
  m.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, r.left)) + 'px';
  m.style.top = (r.bottom + 6 + h > window.innerHeight ? Math.max(8, r.top - h - 6) : r.bottom + 6) + 'px';
}
function hideMenu() { $('menu').hidden = true; }
document.addEventListener('mousedown', e => { if (!e.target.closest('#menu')) hideMenu(); });

// ---------- section editor ----------
const sectionDraft = { id: null, icon: 'book', color: 'gray' };

function openSectionModal(sec, after) {
  Object.assign(sectionDraft, { id: sec?.id || null, icon: sec?.icon || 'book', color: sec?.color || 'blue', after });
  $('section-modal-title').textContent = sec ? 'Edytuj sekcję' : 'Nowa sekcja';
  $('section-name').value = sec?.name || '';
  $('section-delete').hidden = !sec;
  $('section-del-note').hidden = !sec;
  const grid = $('icon-grid');
  grid.innerHTML = '';
  for (const name of Object.keys(ICONS)) {
    const b = document.createElement('button');
    b.className = 'icon-pick'; b.dataset.icon = name;
    b.innerHTML = iconSvg(name);
    b.onclick = () => { sectionDraft.icon = name; syncSectionModal(); };
    grid.append(b);
  }
  const row = $('color-row');
  row.innerHTML = '';
  for (const [name, hex] of Object.entries(COLORS)) {
    const b = document.createElement('button');
    b.className = 'swatch'; b.dataset.color = name; b.style.setProperty('--c', hex); b.title = name;
    b.onclick = () => { sectionDraft.color = name; syncSectionModal(); };
    row.append(b);
  }
  syncSectionModal();
  $('section-modal').hidden = false;
  setTimeout(() => $('section-name').focus(), 30);
}

function syncSectionModal() {
  $('section-preview').innerHTML = sectionChip(sectionDraft, 'lg');
  document.querySelectorAll('.icon-pick').forEach(b => {
    b.classList.toggle('on', b.dataset.icon === sectionDraft.icon);
    b.style.setProperty('--c', COLORS[sectionDraft.color]);
  });
  document.querySelectorAll('.swatch').forEach(b => b.classList.toggle('on', b.dataset.color === sectionDraft.color));
}

async function saveSection() {
  const r = await call('section_save', $('section-name').value, sectionDraft.icon, sectionDraft.color, sectionDraft.id);
  if (r.error) return alert(r.error);
  $('section-modal').hidden = true;
  await loadTopics();
  if (sectionDraft.after) sectionDraft.after(r);
  if (!$('road').hidden && Road.current() === r.id) Road.open(r.id);
}

// the section a new lesson goes to (start screen)
function renderSectionPick() {
  const sec = sectionOf(state.pickSection);
  if (!sec) state.pickSection = null;
  $('section-pick').innerHTML = (sec ? sectionChip(sec, 'sm') : `<span class="chip sm ghost">${iconSvg('book')}</span>`) +
    `<span>${escapeHtml(sec ? sec.name : 'Bez sekcji')}</span><svg class="ic caret" viewBox="0 0 24 24"><path d="M7 10l5 5 5-5"/></svg>`;
}

async function refreshSuggestions(sectionId) {
  if (sectionId !== undefined && sectionId !== state.pickSection) return;
  const box = $('examples');
  box.innerHTML = '';
  const chip = (title, tip, run) => {
    const b = document.createElement('button');
    b.textContent = title; if (tip) b.title = tip;
    b.onclick = run;
    box.append(b);
  };
  if (!state.pickSection) {
    const have = new Set((state.topics || []).map(t => t.title.toLowerCase()));
    for (const ex of EXAMPLES.filter(e => !have.has(e.toLowerCase()))) chip(ex, '', () => fillTopic(ex));
    stagger(box);
    return;
  }
  const sid = state.pickSection;
  const res = await call('section_suggestions', sid);
  if (sid !== state.pickSection) return;
  box.innerHTML = '';
  if (res.error) return;
  if (res.items?.length) {
    const label = document.createElement('div');
    label.className = 'ex-label';
    label.textContent = res.from_map ? 'Następne z Twojej mapy nauki' : 'Propozycje tematów';
    box.append(label);
    for (const it of res.items) chip(it.title, it.summary, () => fillTopic(it.title, it.node_id));
    stagger(box);
  } else if (res.busy) {
    box.innerHTML = '<span class="ex-label"><span class="spinner"></span> Szukam propozycji tematów</span>';
  }
}

function fillTopic(text, nodeId) {
  $('topic-input').value = text;
  state.pickNode = nodeId ? { id: nodeId, text } : null;
  autosize();
  $('topic-input').focus();
}

function startedTopic(t) {
  state.live[t.id] = { md: '', title: t.title, step: 1, status: 'Zaczynam', started: Date.now() };
  loadTopics().then(() => openTopic(t.id));
}

function pickSectionMenu() {
  const items = state.sections.map(sec => ({ sec, label: sec.name, current: state.pickSection === sec.id,
    run: () => { state.pickSection = sec.id; renderSectionPick(); refreshSuggestions(); } }));
  items.push({ label: 'Bez sekcji', icon: 'book', current: !state.pickSection, run: () => { state.pickSection = null; renderSectionPick(); refreshSuggestions(); } });
  items.push({ sep: true });
  items.push({ label: 'Nowa sekcja…', icon: 'star', run: () => openSectionModal(null, r => { state.pickSection = r.id; renderSectionPick(); refreshSuggestions(); }) });
  showMenu($('section-pick'), items);
}

function updateTopChip() {
  const t = state.topics.find(x => x.id === state.current);
  const sec = t && sectionOf(t.section_id);
  const visible = sec && !$('sheet-wrap').hidden;
  $('top-chip').innerHTML = visible ? sectionChip(sec, 'sm') + `<span>${escapeHtml(sec.name)}</span><span class="slash">/</span>` : '';
}

// ---------- screens ----------
function showStart(sectionId) {
  closeDrawer();
  if (sectionId !== undefined) state.pickSection = sectionId;
  renderSectionPick();
  refreshSuggestions();
  state.current = null;
  setRail('learn');
  Quiz.showSection('start');
  $('regen').hidden = true;
  $('quiz-top').hidden = true;
  localStorage.removeItem('lastTopic');
  $('top-title').textContent = 'Koro';
  $('top-chip').innerHTML = '';
  document.querySelectorAll('.lessons li').forEach(li => li.classList.remove('active'));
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
  updateTopChip();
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
  const node = state.pickNode && state.pickNode.text === q ? state.pickNode.id : null;
  const t = await call('topic_create', q, $('lang-select').value, $('depth-select').value, state.pickSection, node);
  $('topic-go').disabled = false;
  if (t.error) return alert(t.error);
  $('topic-input').value = '';
  state.pickNode = null;
  autosize();
  startedTopic(t);
}

// ---------- live events from Python ----------
eel.expose(sheet_event);
function sheet_event(topicId, kind, data) {
  const live = state.live[topicId] ||= { md: '', step: 1, status: '', started: Date.now() };
  const visible = state.current === topicId;
  if (kind === 'start') { live.md = ''; live.sources = null; live.started ||= Date.now(); }
  if (kind === 'status') {
    live.step = data.step; live.status = data.text;
    if (visible) { showProgress(data.step, data.text); if (!live.md.trim()) renderLive(); }
  }
  if (kind === 'title') {
    live.title = data.title;
    if (visible) { $('top-title').textContent = data.title; if (!live.md.trim()) renderLive(); }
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
  if (!live.md.trim()) {               // nothing written yet: the lesson's tree grows while sources are read
    if (!el.querySelector('.tree-box')) {
      const t = state.topics.find(x => x.id === state.current);
      const sec = t && sectionOf(t.section_id);
      state.tree = Tree.mount(el, { seed: live.title || state.current, color: sec ? COLORS[sec.color] : '#ffffff',
        title: live.title || 'Nowa lekcja', text: live.status });
    }
    state.tree.stage(live.step || 1);
    state.tree.text(live.status);
    if (live.title) state.tree.title(live.title);
    return;
  }
  const t0 = performance.now();
  const tree = el.querySelector(':scope > .tree-box');
  if (tree && !tree.classList.contains('leaving')) {       // let the tree bow out before the text flows in
    tree.classList.add('leaving');
    setTimeout(() => { tree.remove(); renderLive(); }, 450);
    return;
  }
  if (tree) return;
  // only touch the blocks that changed: finished blocks stay put, new ones fade in, the growing one updates in place
  const tmp = document.createElement('div');
  tmp.innerHTML = Render.toHtml(live.md, live.images);
  Render.decorate(tmp, { drawDiagrams: false });
  const next = [...tmp.children];
  next.forEach((n, i) => {
    const key = n.outerHTML, cur = el.children[i];
    if (cur && cur._k === key) return;
    n._k = key;
    if (cur) { if (cur.classList.contains('fresh')) n.classList.add('fresh'); n.style.animationDelay = '-1s'; cur.replaceWith(n); }
    else { n.classList.add('fresh'); el.append(n); }
  });
  while (el.children.length > next.length) el.lastElementChild.remove();
  el.querySelectorAll(':scope > .grow-tail').forEach(x => x.classList.remove('grow-tail'));
  if (live.step === 3 && el.lastElementChild) el.lastElementChild.classList.add('grow-tail');
  state.renderCost = performance.now() - t0;
  el.classList.toggle('streaming-caret', live.step === 3);
  if (atBottom && live.step === 3) sc.scrollTo({ top: sc.scrollHeight, behavior: 'smooth' });
}

function showProgress(step, text) {
  $('progress').hidden = false;
  $('sheet').classList.toggle('verifying', step === 4);   // a light sweeps over the text while facts are checked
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
  window.addEventListener('focus', () => { document.title = 'Koro'; }, { once: true });
}

function showError(text) {
  $('sheet-error').hidden = false;
  $('sheet-error').textContent = text;
}

// ---------- finished sheet ----------
async function showSheet(sheet) {
  $('sheet').classList.remove('verifying');
  if (!sheet) return;
  state.sheet = sheet;
  const ready = sheet.status === 'ready';
  $('quiz-top').hidden = !ready;
  $('quiz-cta').hidden = !ready;
  const el = $('sheet');
  el.classList.remove('streaming-caret', 'appear');
  el.innerHTML = Render.toHtml(sheet.markdown, sheet.stats?.images);
  [...el.children].slice(0, 12).forEach((c, i) => c.style.setProperty('--i', i));
  void el.offsetWidth; el.classList.add('appear');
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
  // one calm line: how much of the lesson is confirmed, the rest on demand
  const head = item('vb-ok', '');
  head.innerHTML += `<b>${st.ok || 0} z ${st.claims || 0}</b>&nbsp;twierdzeń potwierdzonych w ${st.sources || 0} źródłach`;
  head.title = `Stan na ${st.as_of || ''}`;
  bar.append(head);
  if (st.fixed) bar.append(item('vb-fixed', `${st.fixed} poprawione`));
  if (st.unsure) bar.append(item('vb-unsure', `${st.unsure} niepewne`));
  const gap = document.createElement('span'); gap.className = 'spacer'; bar.append(gap);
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
    o.textContent = (info.labels && info.labels[m]) || m.replace(/^hf\.co\/[^/]+\//, '').replace(/-GGUF.*$/i, '');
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
  if (!$('menu').hidden) { hideMenu(); return true; }
  if (!$('section-modal').hidden) { $('section-modal').hidden = true; return true; }
  if (!$('ai-modal').hidden) { $('ai-modal').hidden = true; return true; }
  if (!$('phone-modal').hidden) { $('phone-modal').hidden = true; return true; }
  if (document.body.classList.contains('drawer')) { closeDrawer(); return true; }
  if (!$('quiz').hidden) { Quiz.close(); return true; }
  if (!$('tests').hidden) { setRail('learn'); state.current ? openTopic(state.current) : showStart(); return true; }
  if ((!$('sheet-wrap').hidden || !$('road').hidden) && window.innerWidth < 760) { document.body.classList.add('drawer'); return true; }
  return false;
};

// ---------- back arrow (top left): out of a quiz, the tests, a lesson or a map, back to the start ----------
function goBack() {
  if (!$('quiz').hidden) return Quiz.close();
  if (!$('tests').hidden) { setRail('learn'); return state.current ? openTopic(state.current) : showStart(); }
  showStart();
}
function watchBack() {
  const views = ['sheet-wrap', 'quiz', 'road', 'tests'].map($);
  const update = () => { $('back-btn').hidden = views.every(v => v.hidden); };
  const mo = new MutationObserver(update);
  views.forEach(v => mo.observe(v, { attributes: true, attributeFilter: ['hidden'] }));
  $('back-btn').onclick = goBack;
  update();
}

// ---------- the phone app: way to connect, and working without the PC ----------
function phoneShell() {
  if (!window.KoroNative) return;
  const nav = document.querySelector('.side-nav');
  const b = document.createElement('button');
  b.id = 'conn-nav';
  b.innerHTML = '<svg viewBox="0 0 24 24"><path d="M5 12.5a10 10 0 0 1 14 0M8 15.5a5.5 5.5 0 0 1 8 0"/><circle cx="12" cy="19" r="1"/></svg>Połącz';
  b.onclick = () => KoroNative.modes();
  nav.append(b);
  if (!window.KORO_OFFLINE) return;
  document.body.classList.add('offline');
  let info = {};
  try { info = JSON.parse(KoroNative.info()); } catch (e) { /* older app */ }
  const chip = document.createElement('button');
  chip.className = 'offline-chip';
  chip.title = 'Bez komputera. Stuknij, żeby spróbować połączyć się z komputerem.';
  chip.innerHTML = '<span class="dot"></span>Bez komputera';
  chip.onclick = () => KoroNative.tryPc();
  document.querySelector('.topbar')?.append(chip);
  if (!info.lastSync || info.lastSync === 'jeszcze nie było')
    setTimeout(() => alert('Telefon nie ma jeszcze kopii Twoich lekcji. Połącz się raz z komputerem w domu, a potem Koro zadziała też bez niego.'), 600);
}

// ---------- AI models: the local one, or a cloud one through the learner's own API key ----------
async function showAi() {
  closeDrawer();
  $('ai-modal').hidden = false;
  renderAi(await call('cloud_status'));
}

function renderAi(info) {
  const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const list = $('ai-list');
  list.innerHTML = '';
  if (info.error) { list.append(h('div', 'error', info.error)); return; }
  info.providers.forEach((p, i) => {
    const b = BRANDS[p.id];
    const used = info.current.startsWith(p.id + ':');
    const card = h('div', 'ai-card' + (p.connected ? ' on' : '') + (used ? ' used' : ''));
    card.style.setProperty('--brand', b.color);
    card.style.setProperty('--i', i);
    const head = h('div', 'ai-head');
    const logo = h('span', 'ai-logo'); logo.innerHTML = brandSvg(p.id, 28);
    const t = h('div', 'ai-titles');
    t.append(h('div', 'ai-name', b.name), h('div', 'muted', p.connected ? `Podłączony · klucz …${p.hint}` : b.note));
    head.append(logo, t);
    if (used) head.append(h('span', 'ai-badge', 'W użyciu'));
    card.append(head);
    const row = h('div', 'ai-row');
    if (!p.connected) {
      const inp = h('input', 'ai-key'); inp.type = 'password'; inp.placeholder = 'Wklej klucz API'; inp.autocomplete = 'off';
      const go = h('button', 'primary-btn sm', 'Podłącz');
      const err = h('div', 'ai-err');
      go.onclick = async () => {
        if (!inp.value.trim()) return inp.focus();
        go.disabled = true; go.innerHTML = '<span class="spinner"></span> Sprawdzam'; err.textContent = '';
        const r = await call('cloud_connect', p.id, inp.value);
        inp.value = '';
        if (r.error) { go.disabled = false; go.textContent = 'Podłącz'; err.textContent = r.error; card.classList.add('shake'); setTimeout(() => card.classList.remove('shake'), 500); return; }
        loadModels(); refreshStatus(); renderAi(await call('cloud_status'));
      };
      inp.onkeydown = e => { if (e.key === 'Enter') go.click(); };
      row.append(inp, go);
      card.append(row, err);
    } else {
      const sel = h('select', 'ai-model');
      p.models.forEach(m => { const o = h('option', '', m); o.value = m; o.selected = m === p.model; sel.append(o); });
      sel.onchange = async () => { await call('cloud_choose', p.id, sel.value); loadModels(); renderAi(await call('cloud_status')); };
      const use = h('button', used ? 'ghost-btn bordered sm' : 'primary-btn sm', used ? 'Używasz' : 'Używaj');
      use.disabled = used;
      use.onclick = async () => { await call('model_set', `${p.id}:${sel.value}`); loadModels(); refreshStatus(); renderAi(await call('cloud_status')); };
      const off = h('button', 'link-btn danger', 'Odłącz');
      off.onclick = async () => { await call('cloud_disconnect', p.id); loadModels(); refreshStatus(); renderAi(await call('cloud_status')); };
      row.append(sel, use, off);
      card.append(row);
    }
    list.append(card);
  });
  if (window.KORO_OFFLINE) {
    $('ai-modal').querySelector('.ai-lead').textContent = 'Bez komputera Koro pisze lekcje i quizy Twoim kluczem API, oszczędnie: źródła z Wikipedii i jedno sprawdzenie faktów. Wszystko trafi na komputer przy następnym połączeniu.';
    $('ai-modal').querySelector('.quiz-note').textContent = 'Klucze są zapisane tylko w tym telefonie, zaszyfrowane kluczem Androida.';
  }
  if (!window.KORO_OFFLINE && /:/.test(info.current) && info.providers.some(p => info.current.startsWith(p.id + ':'))) {
    const back = h('button', 'link-btn', 'Wróć do modelu lokalnego na tym komputerze');
    back.onclick = async () => { await call('model_set', ''); loadModels(); refreshStatus(); renderAi(await call('cloud_status')); };
    list.append(back);
  }
}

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

// When Koro on the PC restarts (an update), an open window loses its connection and would just stop answering:
// wait for the PC to be back and reload, so the window keeps working.
function reconnectOnRestart() {
  if (window.KORO_OFFLINE) return;
  const hook = () => {
    const ws = eel._websocket;
    if (!ws) return setTimeout(hook, 500);
    ws.addEventListener('close', () => {
      const retry = () => fetch('/index.html', { cache: 'no-store' }).then(r => r.ok ? location.reload() : setTimeout(retry, 1500))
        .catch(() => setTimeout(retry, 1500));
      setTimeout(retry, 1200);
    });
  };
  hook();
}

function init() {
  reconnectOnRestart();
  watchBack();
  document.querySelectorAll('.rail-btn[data-view], .side-nav button').forEach(b => b.onclick = () => {
    setRail(b.dataset.view);
    closeDrawer();
    if (b.dataset.view === 'tests') Quiz.overview();
    else if (state.current) openTopic(state.current); else showStart();
  });
  $('menu-btn').onclick = () => document.body.classList.toggle('drawer');
  $('scrim').onclick = closeDrawer;
  $('phone-btn').onclick = showPhone;
  // settings: inline source numbers are hidden unless switched on
  const cites = () => document.body.classList.toggle('hide-cites', localStorage.getItem('showCites') !== '1');
  cites();
  const size = () => {
    const v = localStorage.getItem('readSize') || '1';
    document.documentElement.style.setProperty('--rs', v);
    document.querySelectorAll('#set-size button').forEach(b => b.classList.toggle('on', b.dataset.v === v));
  };
  size();
  document.querySelectorAll('#set-size button').forEach(b => b.onclick = () => { localStorage.setItem('readSize', b.dataset.v); size(); });
  const openSettings = () => { $('set-cites').checked = localStorage.getItem('showCites') === '1'; closeDrawer?.(); $('settings-modal').hidden = false; };
  $('settings-btn').onclick = openSettings; $('settings-nav').onclick = openSettings;
  $('set-cites').onchange = e => { localStorage.setItem('showCites', e.target.checked ? '1' : '0'); cites(); };
  $('settings-close').onclick = () => { $('settings-modal').hidden = true; };
  $('settings-modal').onclick = e => { if (e.target.id === 'settings-modal') $('settings-modal').hidden = true; };
  $('ai-btn').onclick = showAi;
  $('ai-nav').onclick = showAi;
  phoneShell();
  $('ai-close').onclick = () => { $('ai-modal').hidden = true; };
  $('ai-modal').onclick = e => { if (e.target === $('ai-modal')) $('ai-modal').hidden = true; };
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
    if (e.key === 'Escape') {
      if (!$('menu').hidden) hideMenu();
      else if (!/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || '') && !window.ecBack() && !$('back-btn').hidden) goBack();
    }
  });
  if (window.innerWidth < 760) $('topic-input').placeholder = 'np. fotosynteza, kredyt hipoteczny';
  $('topic-input').addEventListener('input', autosize);
  $('topic-input').addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); createTopic(); }
  });
  $('topic-go').onclick = createTopic;
  $('new-topic').onclick = () => showStart();
  $('new-section').onclick = () => openSectionModal(null);
  $('topic-search').addEventListener('input', renderSidebar);
  $('section-pick').onclick = pickSectionMenu;
  $('section-close').onclick = () => { $('section-modal').hidden = true; };
  $('section-modal').onclick = e => { if (e.target === $('section-modal')) $('section-modal').hidden = true; };
  $('section-save').onclick = saveSection;
  $('section-name').addEventListener('keydown', e => { if (e.key === 'Enter') saveSection(); if (e.key === 'Escape') $('section-modal').hidden = true; });
  $('section-delete').onclick = async () => {
    if (!confirm('Usunąć sekcję? Lekcje z niej zostaną, w „Bez sekcji”.')) return;
    await call('section_delete', sectionDraft.id);
    $('section-modal').hidden = true;
    if (!$('road').hidden && Road.current() === sectionDraft.id) showStart(null);
    loadTopics();
  };
  $('regen').onclick = async () => {
    const id = state.current;
    if (!id) return;
    state.live[id] = { md: '', title: $('top-title').textContent, step: 1, status: 'Zaczynam od nowa', started: Date.now() };
    await call('topic_regenerate', id);
    openTopic(id);
  };
  $('model-select').onchange = e => call('model_set', e.target.value);
  Road.init();
  loadTopics();
  loadModels();
  refreshStatus();
  setInterval(refreshStatus, 30000);
  const last = localStorage.getItem('lastTopic') || '';      // come back to where you were
  const first = last.startsWith('s') ? loadTopics().then(() => sectionOf(+last.slice(1)) ? Road.open(+last.slice(1)) : showStart())
    : +last ? openTopic(+last) : Promise.resolve(showStart());
  hideSplash(first);
}

// the start screen stays until the first view is ready (at least a short moment, so it never just flickers)
function hideSplash(ready) {
  const sp = $('splash');
  if (!sp) return;
  const shown = performance.now();
  const go = () => setTimeout(() => { sp.classList.add('done'); setTimeout(() => sp.remove(), 600); },
    Math.max(0, 650 - (performance.now() - shown)));
  Promise.race([Promise.resolve(ready).catch(() => {}), new Promise(r => setTimeout(r, 6000))]).then(() => requestAnimationFrame(go));
}

init();
