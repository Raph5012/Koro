'use strict';
// A section's own page: the learning map (stages of lessons in learning order, opened up deeper on demand,
// marked "I know this" or mastered through quizzes) and the list of its lessons with their scores.

const Road = (() => {
  const r = { section: null, tab: 'map', data: null, status: '', editGoals: false, openNode: null, expanding: new Set() };
  const body = () => $('road-body');
  const LEVELS = [['zero', 'Zaczynam od zera'], ['basics', 'Znam podstawy'], ['advanced', 'Jestem zaawansowany']];
  const STATE_LABEL = { known: 'Umiesz', mastered: 'Opanowane', learning: 'W trakcie' };
  const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  async function open(sectionId, tab) {
    closeDrawer();
    if (r.section !== sectionId) { r.openNode = null; r.editGoals = false; r.status = ''; }
    r.animated = false;
    r.section = sectionId;
    if (tab) r.tab = tab;
    state.current = null;
    setRail('learn');
    Quiz.showSection('road');
    $('regen').hidden = true; $('quiz-top').hidden = true; $('top-chip').innerHTML = '';
    localStorage.setItem('lastTopic', 's' + sectionId);
    document.querySelectorAll('.lessons li').forEach(li => li.classList.remove('active'));
    document.querySelectorAll('.sec').forEach(g => g.classList.toggle('active', +g.dataset.id === sectionId));
    header();
    await refresh();
  }

  function header() {
    const sec = sectionOf(r.section);
    if (!sec) return;
    $('top-title').textContent = sec.name;
    $('road-chip').innerHTML = sectionChip(sec, 'lg');
    $('road-name').textContent = sec.name;
    document.querySelectorAll('#road-tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === r.tab));
  }

  async function refresh() {
    const d = await call('roadmap_get', r.section);
    if (d.error) { body().innerHTML = ''; body().append(h('div', 'error', d.error)); return; }
    r.data = d;
    const pct = d.total ? Math.round(100 * d.done / d.total) : 0;
    $('road-progress').hidden = !d.total;
    $('road-fill').style.width = pct + '%';
    $('road-pct').textContent = `${d.done} z ${d.total} umiesz · ${pct}%`;
    $('road-sub').textContent = d.goals.length ? 'Cele: ' + d.goals.join(' · ') : 'Ustal cele, a ułożę mapę nauki.';
    r.tab === 'lessons' ? renderLessons() : renderMap();
  }

  // ---------- map ----------
  function renderMap() {
    const d = r.data;
    const box = body();
    box.classList.remove('stagger');
    if (d.busy || r.status) {               // the map is being made: grow a tree meanwhile
      const status = r.status || 'Układam etapy i lekcje';
      if (!box.querySelector('.tree-box')) {
        const sec = sectionOf(r.section);
        r.tree = Tree.mount(box, { seed: 'map' + r.section, color: sec ? COLORS[sec.color] : '#fff',
          title: 'Układam Twoją mapę nauki', text: status });
      }
      r.tree.text(status + ' · ok. 30-60 s');
      r.tree.stage(/Sprawdzam/.test(status) ? 2 : /Układam/.test(status) ? 3 : 1);
      return;
    }
    box.innerHTML = '';
    if (!d.branches.length || r.editGoals) return box.append(goalsForm(d));
    const bar = h('div', 'road-tools');
    const change = h('button', 'link-btn', 'Zmień cele i ułóż mapę od nowa');
    change.onclick = () => { r.editGoals = true; renderMap(); };
    bar.append(change);

    const flat = [];
    const walk = items => items.forEach(n => { flat.push(n); walk(n.children); });
    d.branches.forEach(b => walk(b.nodes));
    const next = flat.find(n => n.id === d.next_id);
    if (next) {
      const card = h('div', 'next-card');
      card.append(h('div', 'next-label', d.done ? 'Następny krok' : 'Zacznij tutaj'), h('div', 'next-title', next.title));
      if (next.summary) card.append(h('div', 'muted', next.summary));
      card.append(actions(next, true));
      box.append(card);
    } else if (flat.length) {
      box.append(h('div', 'next-card done', 'Cała mapa opanowana. Możesz rozwinąć dowolny temat głębiej albo dodać nowe cele.'));
    }
    box.append(treeMap(d));
    box.append(bar);
  }

  function path(nodes, nextId) {
    const ol = h('ol', 'path');
    nodes.forEach((n, i) => {
      const li = h('li', `node ${n.state || 'todo'}` + (n.id === nextId ? ' next' : '') + (r.openNode === n.id ? ' open' : ''));
      const mark = h('span', 'node-mark');
      mark.innerHTML = n.state === 'known' || n.state === 'mastered'
        ? '<svg class="ic" viewBox="0 0 24 24"><path d="M5 12l5 5 9-10"/></svg>' : String(i + 1);
      const main = h('div', 'node-main');
      const row = h('button', 'node-row');
      row.append(h('span', 'node-title', n.title));
      const tag = tagText(n);
      if (tag) row.append(h('span', 'node-tag ' + (n.state || ''), tag));
      row.onclick = () => { r.openNode = r.openNode === n.id ? null : n.id; renderMap(); };
      main.append(row);
      if (r.openNode === n.id) {
        if (n.summary) main.append(h('div', 'node-sum', n.summary));
        main.append(actions(n, false));
      }
      if (n.children.length) main.append(path(n.children, nextId));
      li.append(mark, main);
      ol.append(li);
    });
    return ol;
  }

  // ---------- the map drawn as a tree: trunk down the middle, lessons on branches left and right ----------
  const NS = 'http://www.w3.org/2000/svg';
  r.seen = new Set();

  function treeMap(d) {
    const sec = sectionOf(r.section);
    const map = h('div', 'tmap');
    map.style.setProperty('--leaf', sec ? COLORS[sec.color] : '#fff');
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('class', 'tmap-svg');
    map.append(svg);
    d.branches.forEach((b, i) => {
      const all = []; const w = items => items.forEach(n => { all.push(n); w(n.children); }); w(b.nodes);
      const done = all.filter(n => n.state === 'known' || n.state === 'mastered').length;
      const head = h('div', 'tm-head' + (all.length && done === all.length ? ' complete' : ''));
      head.dataset.key = 'h' + b.id;
      head.append(h('span', 'tm-num', String(i + 1)), h('div', 'tm-title', b.title));
      if (b.goal) head.append(h('div', 'tm-goal', b.goal));
      head.append(h('div', 'tm-count', `${done}/${all.length}`));
      map.append(head);
      b.nodes.forEach((n, j) => map.append(row(n, j % 2 ? 'right' : 'left', d.next_id, j + 1, null)));
    });
    requestAnimationFrame(() => { draw(map); watch(map); });
    new ResizeObserver(() => draw(map)).observe(map);
    return map;
  }

  function row(n, side, nextId, num, parentId) {
    const wrap = h('div', `tm-row ${side}` + (parentId ? ' twig' : '') + (r.seen.has(n.id) ? ' in' : ''));
    wrap.dataset.key = 'n' + n.id;
    if (parentId) wrap.dataset.parent = 'n' + parentId;
    const card = h('div', `tm-node ${n.state || 'todo'}` + (n.id === nextId ? ' next' : '') + (r.openNode === n.id ? ' open' : '') + (r.expanding.has(n.id) ? ' sprouting' : ''));
    const top = h('button', 'tm-top');
    const mark = h('span', 'tm-mark');
    mark.innerHTML = n.state === 'known' || n.state === 'mastered' ? '<svg class="ic" viewBox="0 0 24 24"><path d="M5 12l5 5 9-10"/></svg>' : String(num);
    top.append(mark, h('span', 'tm-name', n.title));
    const tag = tagText(n);
    if (tag) top.append(h('span', 'node-tag ' + (n.state || ''), tag));
    const more = h('div', 'tm-more');
    const inner = h('div', 'tm-inner');
    if (n.summary) inner.append(h('div', 'node-sum', n.summary));
    inner.append(actions(n, false));
    more.append(inner);
    top.onclick = () => { r.openNode = r.openNode === n.id ? null : n.id;
      document.querySelectorAll('.tm-node.open').forEach(c => c !== card && c.classList.remove('open'));
      card.classList.toggle('open', r.openNode === n.id); };
    card.append(top, more);
    wrap.append(card);
    n.children.forEach((c, k) => wrap.append(row(c, side, nextId, `${num}.${k + 1}`, n.id)));
    return wrap;
  }

  // branches: computed from where the cards ended up, redrawn when the layout changes
  function draw(map) {
    const svg = map.querySelector('.tmap-svg');
    if (!svg || !map.isConnected) return;
    const W = map.clientWidth, H = map.scrollHeight, mob = W < 620;
    const box = map.getBoundingClientRect();
    const tx = mob ? 18 : W / 2;
    map.classList.toggle('mob', mob);
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.setAttribute('width', W); svg.setAttribute('height', H);
    // drawn in layers so nothing blends: grey branches, then coloured ones, then the trunk and its knots on top
    const grey = [], lit = [], top = [`<path id="trunk" class="trunk" pathLength="1" d="M${tx} 0 L${tx} ${H - 30}"/>`];
    const rel = el => { const b = el.getBoundingClientRect(); return { l: b.left - box.left, r: b.right - box.left, t: b.top - box.top, b: b.bottom - box.top }; };
    map.querySelectorAll('.tm-head').forEach(hd => {
      const c = rel(hd.querySelector('.tm-num'));
      top.push(`<circle class="knot ${hd.classList.contains('in') ? 'in' : ''}" data-key="${hd.dataset.key}" cx="${tx}" cy="${(c.t + c.b) / 2}" r="5"/>`);
    });
    map.querySelectorAll('.tm-row').forEach(rw => {
      const node = rw.querySelector(':scope > .tm-node');
      const card = rel(node);
      const cls = node.classList.contains('known') || node.classList.contains('mastered') ? 'ok' : node.classList.contains('next') ? 'next' : '';
      const y = card.t + 24, inCls = rw.classList.contains('in') ? ' in' : '';
      const layer = cls ? lit : grey;
      let d;
      if (rw.dataset.parent) {
        // sub-lessons hang off one spine under their parent card, each joined by a rounded elbow
        const p = rel(map.querySelector(`[data-key="${rw.dataset.parent}"] > .tm-node`));
        const sx = card.l - 13;
        d = `M${sx} ${p.b - 4} L${sx} ${y - 12} Q${sx} ${y} ${sx + 12} ${y} L${card.l + 2} ${y}`;
      } else {
        // a branch grows out of the trunk below the card, then bends smoothly into the card's side
        const ex = mob ? card.l : rw.classList.contains('left') ? card.r : card.l;
        const dx = ex - tx, rise = Math.min(46, Math.abs(dx) * .7);
        if (mob) d = `M${tx} ${y - 14} Q${tx} ${y} ${tx + 14} ${y} L${ex} ${y}`;
        else {
          d = `M${tx} ${y + rise} C${tx} ${y + rise * .35} ${tx + dx * .3} ${y} ${tx + dx * .62} ${y} L${ex} ${y}`;
          top.push(`<circle class="joint ${cls}${inCls}" data-key="${rw.dataset.key}" cx="${tx}" cy="${y + rise}" r="3"/>`);
        }
        layer.push(`<circle class="bud ${cls}${inCls}" data-key="${rw.dataset.key}" cx="${ex}" cy="${y}" r="3.5"/>`);
      }
      layer.unshift(`<path class="branch ${cls}${inCls}" data-key="${rw.dataset.key}" pathLength="1" d="${d}"/>`);
    });
    top.push(`<circle class="sap" r="3"><animateMotion dur="5s" repeatCount="indefinite"><mpath href="#trunk"/></animateMotion></circle>`);
    const out = [...grey, ...lit, ...top];
    svg.innerHTML = out.join('');
    trunkProgress();
  }

  function watch(map) {
    const io = new IntersectionObserver(es => es.forEach(e => {
      if (!e.isIntersecting) return;
      const el = e.target;
      el.classList.add('in');
      if (el.dataset.key?.startsWith('n')) r.seen.add(+el.dataset.key.slice(1));
      map.querySelectorAll(`.tmap-svg [data-key="${el.dataset.key}"]`).forEach(p => p.classList.add('in'));
      io.unobserve(el);
    }), { root: $('scroll'), threshold: .2 });
    map.querySelectorAll('.tm-head, .tm-row').forEach(el => el.classList.contains('in') ? null : io.observe(el));
  }

  // the trunk grows down as you scroll
  function trunkProgress() {
    const map = document.querySelector('.tmap'), trunk = map?.querySelector('.trunk');
    if (!trunk) return;
    const sc = $('scroll');
    const top = map.getBoundingClientRect().top - sc.getBoundingClientRect().top;
    const p = Math.max(0, Math.min(1, (sc.clientHeight * .85 - top) / map.scrollHeight));
    trunk.style.strokeDashoffset = String(1 - p);
  }

  function tagText(n) {
    if (n.state === 'mastered') return `Opanowane · ${n.accuracy}%`;
    if (n.state === 'known') return 'Umiesz';
    if (n.topic_id && n.answers) return `${n.accuracy}% · ${n.answers} odp.`;
    if (n.topic_id) return n.ready ? 'Lekcja gotowa' : 'Lekcja';
    return '';
  }

  function actions(n, big) {
    const row = h('div', 'node-actions');
    if (!n.topic_id) {
      const b = h('button', 'primary-btn sm', 'Ucz się');
      b.title = 'Utwórz arkusz do nauki z tego tematu (sprawdzony w źródłach)';
      b.onclick = () => learn(n, b);
      row.append(b);
    } else {
      // reading is always offered, also after the lesson was read and the quiz unlocked
      const o = h('button', 'primary-btn sm', n.ready ? 'Czytaj' : 'Otwórz lekcję');
      o.title = 'Przeczytaj lekcję (możesz wracać do niej ile chcesz)';
      o.onclick = () => openTopic(n.topic_id);
      row.append(o);
      if (n.ready) {
        const q = h('button', 'primary-btn sm', 'Sprawdź się');
        q.title = 'Quiz z tej lekcji';
        q.onclick = () => quiz(n.topic_id);
        row.append(q);
      }
    }
    const k = h('button', 'ghost-btn bordered sm' + (n.known ? ' on' : ''), n.known ? '✓ Umiem to' : 'Umiem to');
    k.title = n.known ? 'Cofnij oznaczenie' : 'Znam ten temat: oznacz jako opanowany';
    k.onclick = async () => { await call('roadmap_known', n.id, !n.known); await refresh(); loadTopics(); };
    row.append(k);
    if (!n.children.length && !big) {
      const busy = r.expanding.has(n.id);
      const e = h('button', 'ghost-btn sm', busy ? 'Rozwijam…' : 'Rozwiń głębiej');
      e.title = 'Dodaj 3-5 bardziej zaawansowanych lekcji pod tym tematem';
      e.disabled = busy;
      e.onclick = () => { r.expanding.add(n.id); call('roadmap_expand', n.id, r.section); renderMap(); };
      row.append(e);
    }
    return row;
  }

  function goalsForm(d) {
    const sec = sectionOf(r.section);
    const card = h('div', 'quiz-card goals-card');
    card.append(h('h2', '', d.branches.length ? 'Zmień cele' : 'Co chcesz osiągnąć?'));
    card.append(h('p', 'muted', 'Wpisz cele, każdy w osobnej linii, np. „Daytrading”, „Jak działa rynek od środka”, ' +
      '„Polityka monetarna”. Ułożę z nich mapę lekcji w kolejności nauki: od podstaw do celu.'));
    const ta = h('textarea', 'quiz-text');
    ta.rows = 4;
    ta.placeholder = sec ? `Cele w sekcji ${sec.name}` : 'Twoje cele';
    ta.value = (d.goals || []).join('\n');
    const lv = h('div', 'seg');
    let level = d.level || 'zero';
    for (const [v, label] of LEVELS) {
      const b = h('button', v === level ? 'on' : '', label);
      b.onclick = () => { level = v; lv.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); };
      lv.append(b);
    }
    const go = h('button', 'primary-btn', 'Ułóż mapę nauki');
    go.onclick = async () => {
      const goals = ta.value.split(/\n|;/).map(x => x.trim()).filter(Boolean);
      if (!goals.length) return ta.focus();
      r.editGoals = false;
      r.status = 'Zaczynam';
      renderMap();
      const res = await call('roadmap_generate', r.section, goals, level);
      if (res.error) { r.status = ''; alert(res.error); refresh(); }
    };
    const acts = h('div', 'quiz-actions');
    acts.append(go);
    if (d.branches.length) {
      const cancel = h('button', 'link-btn', 'Anuluj');
      cancel.onclick = () => { r.editGoals = false; renderMap(); };
      acts.append(cancel);
    }
    card.append(ta, h('div', 'pick-label', 'Twój poziom'), lv, acts);
    if (d.branches.length) card.append(h('p', 'quiz-note', 'Nowa mapa zastąpi obecną. Twoje lekcje, wyniki i oznaczenia „Umiem to” zostaną przy tematach o tej samej nazwie.'));
    setTimeout(() => ta.focus(), 30);
    return card;
  }

  async function learn(n, btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> Tworzę';
    const t = await call('roadmap_learn', n.id);
    if (t.error) { btn.disabled = false; btn.textContent = 'Ucz się'; return alert(t.error); }
    startedTopic(t);
  }

  async function quiz(topicId) {
    const t = await call('topic_get', topicId);
    if (t.error) return alert(t.error);
    state.current = topicId;
    state.sheet = t.sheet;
    $('top-title').textContent = t.title;
    Quiz.open(topicId, t.sheet?.sources);
  }

  // ---------- lessons of the section ----------
  async function renderLessons() {
    const box = body();
    box.classList.remove('stagger');
    box.innerHTML = '<div class="muted">Wczytuję</div>';
    const rows = await call('quiz_stats');
    box.innerHTML = '';
    if (rows.error) return box.append(h('div', 'error', rows.error));
    const mine = rows.filter(x => (x.section_id || 0) === r.section);
    const add = h('button', 'ghost-btn bordered', '+ Nowa lekcja');
    add.onclick = () => showStart(r.section);
    if (!mine.length) {
      box.append(h('p', 'muted', 'Brak lekcji. Zacznij od mapy nauki albo dodaj własny temat.'), add);
      return;
    }
    for (const x of mine) {
      const t = state.topics.find(y => y.id === x.id);
      const row = h('div', 'test-row');
      const info = h('div', 'test-info');
      const title = h('div', 'test-title', x.title);
      if (t?.mastered) title.prepend(h('span', 'ok-mark', '✓ '));
      info.append(title, h('div', 'muted', !x.ready ? 'Arkusz w przygotowaniu' : x.answers
        ? `${x.answers} odpowiedzi${x.due ? ` · ${x.due} do powtórki` : ''}${t?.mastered ? ' · opanowane' : ''}` : 'Jeszcze nie ćwiczone'));
      const score = h('div', 'test-score', x.accuracy == null ? '–' : `${x.accuracy}%`);
      if (x.accuracy != null) score.classList.add(x.accuracy >= 80 ? 'good' : x.accuracy >= 50 ? 'part' : 'bad');
      const o = h('button', 'ghost-btn bordered', 'Czytaj');
      o.onclick = () => openTopic(x.id);
      row.append(info, score, o);
      if (x.ready) {
        const q = h('button', 'ghost-btn bordered', 'Sprawdź się');
        q.onclick = () => quiz(x.id);
        row.append(q);
      }
      box.append(row);
    }
    stagger(box);
    const foot = h('div', 'quiz-actions'); foot.style.marginTop = '18px'; foot.append(add);
    box.append(foot);
  }

  // ---------- events from Python ----------
  function event(sectionId, kind, data) {
    if (kind === 'suggestions') return refreshSuggestions(sectionId);
    if (kind === 'done' && data.node_id) r.expanding.delete(data.node_id);
    if (kind === 'error' && r.expanding.size) r.expanding.clear();
    const here = r.section === sectionId && !$('road').hidden;
    if (kind === 'status') { r.status = data.text; if (here) renderMap(); return; }
    if (kind === 'done' || kind === 'error') {
      r.status = '';
      loadTopics();
      if (kind === 'error') alert(data.text);
      if (here) refresh();
    }
  }

  function init() {
    $('scroll').addEventListener('scroll', () => requestAnimationFrame(trunkProgress), { passive: true });
    document.querySelectorAll('#road-tabs button').forEach(b => b.onclick = () => { r.tab = b.dataset.tab; header(); r.tab === 'lessons' ? renderLessons() : renderMap(); });
    $('road-edit').onclick = () => { const sec = sectionOf(r.section); if (sec) openSectionModal(sec, () => header()); };
  }

  return { open, init, event, current: () => r.section, refresh };
})();

eel.expose(roadmap_event);
function roadmap_event(sectionId, kind, data) { Road.event(sectionId, kind, data || {}); }
