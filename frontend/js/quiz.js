'use strict';
// Quizzes: one question at a time, answer checked by Python, instant feedback with the source; summary at the end.
// Kinds: choice (ABCD), open (graded by the model), cloze (fill the gap), order (drag into order), match (pairs).

const Quiz = (() => {
  const q = { topic: null, items: [], i: 0, results: [], answer: null, checked: false, busy: false, sources: [], info: null };
  const KIND = { choice: 'Wybierz odpowiedź', open: 'Odpowiedz własnymi słowami', cloze: 'Uzupełnij lukę',
    order: 'Ułóż w kolejności', match: 'Połącz w pary' };
  const body = () => $('quiz-body');
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  function showSection(name) {
    for (const id of ['start', 'sheet-wrap', 'quiz', 'tests', 'road']) $(id).hidden = id !== name;
    const shown = $(name);
    shown.classList.remove('enter'); void shown.offsetWidth; shown.classList.add('enter');
    $('scroll').scrollTop = 0;
  }

  // ---------- intro ----------
  async function open(topicId, sources) {
    q.topic = topicId;
    q.sources = sources || [];
    showSection('quiz');
    $('quiz-fill').style.width = '0';
    $('quiz-count').textContent = '';
    body().innerHTML = '<div class="quiz-card muted"><span class="spinner"></span> Przygotowuję pytania</div>';
    q.tree = null;
    const info = await call('quiz_prepare', topicId);
    if (info.error) { body().innerHTML = ''; body().append(el('div', 'error', info.error)); return; }
    q.info = info;
    if (info.busy) return waitForModel();
    intro();
  }

  function intro() {
    const info = q.info;
    const card = el('div', 'quiz-card quiz-intro');
    card.append(el('h2', null, 'Sprawdź się'));
    const k = info.kinds || {};
    const parts = [['choice', 'ABCD'], ['open', 'otwarte'], ['order', 'kolejność'], ['cloze', 'luki'], ['match', 'pary']]
      .filter(([kind]) => k[kind]).map(([kind, label]) => `${k[kind]} ${label}`);
    card.append(el('p', 'muted', info.total
      ? `Gotowe pytania: ${info.total} (${parts.join(', ')}). Sesja to do 10 pytań, najpierw te, na które ostatnio odpowiedziałeś źle.`
      : 'Ten arkusz nie ma jeszcze pytań, które da się ułożyć bez modelu.'));
    const row = el('div', 'quiz-actions');
    if (info.total) {
      const go = el('button', 'primary-btn', 'Zacznij');
      go.onclick = start;
      row.append(go);
    }
    if (!info.has_model) {
      const gen = el('button', info.total ? 'ghost-btn bordered' : 'primary-btn', 'Dodaj pytania ABCD i otwarte');
      gen.title = 'Model układa pytania ze sprawdzonych faktów (ok. 1 minuty, obciąża kartę graficzną)';
      gen.onclick = async () => { await call('quiz_generate_model', q.topic); waitForModel(); };
      row.append(gen);
    }
    card.append(row);
    if (!info.has_model) card.append(el('div', 'quiz-note', 'Pytania ABCD i otwarte układa model (ok. 1 minuty). Pozostałe powstają od razu ze struktury arkusza.'));
    body().innerHTML = '';
    body().append(card);
    setTimeout(() => card.querySelector('button')?.focus(), 0);
  }

  // while the model writes questions a small tree grows, and it keeps growing with each update
  function waitForModel(text) {
    const msg = text || 'Model układa pytania ze sprawdzonych faktów';
    if (q.tree && body().contains(q.tree.el)) { q.tree.text(msg); q.tree.stage(Math.min(4, (q.treeStage = (q.treeStage || 2) + 1))); return; }
    body().innerHTML = '';
    q.tree = Tree.mount(body(), { seed: 'quiz' + q.topic, color: '#ffffff', title: 'Układam pytania', text: msg });
    q.treeStage = 1; q.tree.stage(1);
    setTimeout(() => q.tree && q.tree.stage(q.treeStage = Math.max(q.treeStage, 2)), 900);
    body().append(el('div', 'quiz-note center', 'Możesz w tym czasie wrócić do arkusza, pytania zapiszą się same.'));
  }

  eel.expose(quiz_event);
  function quiz_event(topicId, kind, data) {
    if (topicId !== q.topic || $('quiz').hidden || q.items.length) return;
    if (kind === 'status') waitForModel(data.text);
    if (kind === 'done' || kind === 'error') {
      call('quiz_prepare', topicId).then(info => {
        q.info = info;
        intro();
        if (kind === 'error' || !data.added) body().prepend(el('div', 'error', kind === 'error' ? data.text : 'Model nie ułożył pytań, które przeszłyby sprawdzenie. Spróbuj ponownie.'));
      });
    }
  }
  window.quiz_event = quiz_event;

  // ---------- a session ----------
  async function start() {
    const s = await call('quiz_session', q.topic, 10);
    if (s.error) { body().prepend(el('div', 'error', s.error)); return; }
    q.items = s.items; q.i = 0; q.results = [];
    show();
  }

  function show() {
    const item = q.items[q.i];
    q.answer = null; q.checked = false; q.busy = false;
    $('quiz-count').textContent = `${q.i + 1} / ${q.items.length}`;
    $('quiz-fill').style.width = `${100 * q.i / q.items.length}%`;
    const card = el('div', 'quiz-card');
    card.append(el('div', 'quiz-kind', KIND[item.kind] || ''));
    if (item.kind !== 'cloze') card.append(el('div', 'quiz-q', item.prompt));
    const area = el('div', 'quiz-area');
    card.append(area);
    ({ choice: choiceUi, open: openUi, cloze: clozeUi, order: orderUi, match: matchUi })[item.kind](item, area);
    const fb = el('div', 'quiz-feedback'); fb.hidden = true;
    const row = el('div', 'quiz-actions');
    const btn = el('button', 'primary-btn', 'Sprawdź');
    btn.id = 'quiz-check';
    btn.onclick = () => (q.checked ? next() : check());
    const skip = el('button', 'ghost-btn', 'Nie wiem');
    skip.id = 'quiz-skip';
    skip.onclick = () => { if (!q.checked) check(true); };
    row.append(btn, skip);
    card.append(fb, row);
    body().innerHTML = '';
    body().append(card);
    $('scroll').scrollTop = 0;
    const first = card.querySelector('input, textarea');
    if (first) first.focus();
  }

  // choice
  function choiceUi(item, area) {
    const list = el('div', 'choices');
    item.options.forEach((o, k) => {
      const b = el('button', 'choice');
      b.append(el('span', 'choice-key', 'ABCD'[k]), el('span', null, o));
      b.onclick = () => { if (q.checked) return; q.answer = k; list.querySelectorAll('.choice').forEach((x, j) => x.classList.toggle('picked', j === k)); };
      list.append(b);
    });
    area.append(list);
  }

  // open
  function openUi(item, area) {
    const ta = el('textarea', 'quiz-text');
    ta.rows = 4; ta.placeholder = 'Twoja odpowiedź (Ctrl+Enter, aby sprawdzić)';
    ta.oninput = () => { q.answer = ta.value; };
    area.append(ta);
  }

  // cloze
  function clozeUi(item, area) {
    const p = el('div', 'quiz-q cloze');
    const input = el('input', 'cloze-input');
    input.size = Math.max(6, Math.min(28, (item.hint.match(/\((\d+)/)?.[1] || 8) * 1 + 2));
    input.autocomplete = 'off'; input.spellcheck = false;
    input.oninput = () => { q.answer = input.value; };
    p.append(document.createTextNode(item.before), input, document.createTextNode(item.after));
    const hint = el('button', 'link-btn', 'Podpowiedź');
    hint.onclick = () => { hint.replaceWith(el('span', 'quiz-note', `Zaczyna się na „${item.hint}”`)); input.focus(); };
    area.append(p, hint);
  }

  // order: drag, or the arrows (keyboard friendly)
  function orderUi(item, area) {
    const list = el('ol', 'order-list');
    const sync = () => { q.answer = [...list.children].map(li => +li.dataset.id); };
    let dragging = null;
    for (const s of item.steps) {
      const li = el('li', 'order-item');
      li.dataset.id = s.id; li.draggable = true;
      const grip = el('span', 'grip', '⋮⋮');
      const txt = el('span', 'order-text', s.text);
      const up = el('button', 'mini', '↑'); up.title = 'W górę';
      const down = el('button', 'mini', '↓'); down.title = 'W dół';
      up.onclick = () => { if (!q.checked && li.previousElementSibling) { list.insertBefore(li, li.previousElementSibling); sync(); } };
      down.onclick = () => { if (!q.checked && li.nextElementSibling) { list.insertBefore(li.nextElementSibling, li); sync(); } };
      li.append(grip, txt, up, down);
      li.addEventListener('dragstart', e => { if (q.checked) return e.preventDefault(); dragging = li; li.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; });
      li.addEventListener('dragend', () => { li.classList.remove('dragging'); dragging = null; sync(); });
      li.addEventListener('dragover', e => {
        e.preventDefault();
        if (!dragging || dragging === li) return;
        const r = li.getBoundingClientRect();
        list.insertBefore(dragging, e.clientY < r.top + r.height / 2 ? li : li.nextElementSibling);
      });
      // touch screens have no HTML5 drag and drop: drag by the grip with a finger
      grip.addEventListener('pointerdown', e => {
        if (q.checked || e.pointerType === 'mouse') return;
        e.preventDefault();
        try { grip.setPointerCapture(e.pointerId); } catch { /* not an active pointer */ }
        li.classList.add('dragging');
        const move = ev => {
          const over = [...list.children].find(o => o !== li && (() => {
            const r = o.getBoundingClientRect();
            return ev.clientY > r.top && ev.clientY < r.bottom;
          })());
          if (!over) return;
          const r = over.getBoundingClientRect();
          list.insertBefore(li, ev.clientY < r.top + r.height / 2 ? over : over.nextElementSibling);
        };
        const up = () => { li.classList.remove('dragging'); grip.removeEventListener('pointermove', move); sync(); };
        grip.addEventListener('pointermove', move);
        grip.addEventListener('pointerup', up, { once: true });
        grip.addEventListener('pointercancel', up, { once: true });
      });
      list.append(li);
    }
    sync();
    area.append(list);
  }

  // match: click a term, then its description; click a paired one to undo
  function matchUi(item, area) {
    const pairs = {};                // left id -> right id
    let pickedLeft = null;
    const grid = el('div', 'match-grid');
    const colL = el('div', 'match-col'), colR = el('div', 'match-col');
    const paint = () => {
      const colorOf = {};
      Object.keys(pairs).forEach((l, k) => { colorOf['l' + l] = k; colorOf['r' + pairs[l]] = k; });
      grid.querySelectorAll('.match-item').forEach(b => {
        b.className = 'match-item' + (b.dataset.key in colorOf ? ` paired p${colorOf[b.dataset.key] % 5}` : '') + (b.dataset.key === 'l' + pickedLeft ? ' picked' : '');
      });
      q.answer = { ...pairs };
    };
    for (const s of item.left) {
      const b = el('button', 'match-item', s.text);
      b.dataset.key = 'l' + s.id;
      b.onclick = () => { if (q.checked) return; if (s.id in pairs) delete pairs[s.id]; pickedLeft = pickedLeft === s.id ? null : s.id; paint(); };
      colL.append(b);
    }
    for (const s of item.right) {
      const b = el('button', 'match-item', s.text);
      b.dataset.key = 'r' + s.id;
      b.onclick = () => {
        if (q.checked) return;
        const owner = Object.keys(pairs).find(l => pairs[l] === s.id);
        if (owner != null) delete pairs[owner];
        if (pickedLeft != null) { pairs[pickedLeft] = s.id; pickedLeft = null; }
        paint();
      };
      colR.append(b);
    }
    grid.append(colL, colR);
    area.append(grid, el('div', 'quiz-note', 'Kliknij pojęcie, potem jego opis.'));
    paint();
  }

  // ---------- checking ----------
  async function check(gaveUp = false) {
    if (q.busy || q.checked) return;
    const item = q.items[q.i];
    let answer = gaveUp ? null : q.answer;
    if (!gaveUp) {
      if (item.kind === 'choice' && answer == null) return nudge('Wybierz jedną odpowiedź.');
      if ((item.kind === 'cloze' || item.kind === 'open') && !String(answer || '').trim()) return nudge('Wpisz odpowiedź albo kliknij „Nie wiem”.');
      if (item.kind === 'match' && Object.keys(answer || {}).length < item.left.length) return nudge('Połącz wszystkie pary.');
    }
    if (item.kind === 'open' && gaveUp) answer = '';
    if (item.kind === 'match' && gaveUp) answer = {};
    if (item.kind === 'order' && gaveUp) answer = [];
    q.busy = true;
    const btn = $('quiz-check');
    btn.disabled = true;
    btn.innerHTML = item.kind === 'open' && !gaveUp ? '<span class="spinner"></span> Oceniam' : 'Sprawdzam';
    const r = await call('quiz_answer', item.id, answer);
    q.busy = false;
    btn.disabled = false;
    if (r.error) { btn.textContent = 'Sprawdź'; return nudge(r.error); }
    q.checked = true;
    q.results.push({ item, r });
    $('quiz-skip').hidden = true;
    btn.textContent = q.i + 1 < q.items.length ? 'Dalej' : 'Wynik';
    btn.focus();
    feedback(item, r);
  }

  function nudge(text) {
    const fb = document.querySelector('.quiz-feedback');
    fb.hidden = false; fb.className = 'quiz-feedback hint'; fb.textContent = text;
  }

  function feedback(item, r) {
    const fb = document.querySelector('.quiz-feedback');
    fb.hidden = false;
    fb.innerHTML = '';
    const partial = !r.correct && r.score > 0;
    fb.className = 'quiz-feedback ' + (r.correct ? 'good' : partial ? 'part' : 'bad');
    const head = el('div', 'fb-head', r.correct ? 'Dobrze' : partial ? `Częściowo (${Math.round(r.score * 100)}%)` : 'Nie tym razem');
    fb.append(head);
    if (item.kind === 'choice') {
      document.querySelectorAll('.choice').forEach((b, k) => {
        b.disabled = true;
        if (k === r.answer) b.classList.add('right');
        else if (b.classList.contains('picked')) b.classList.add('wrong');
      });
    } else if (item.kind === 'cloze') {
      const input = document.querySelector('.cloze-input');
      input.readOnly = true;
      input.classList.add(r.correct ? 'right' : 'wrong');
      if (!r.correct) fb.append(el('div', null, `Poprawnie: ${r.answer}`));
    } else if (item.kind === 'order') {
      const lis = [...document.querySelectorAll('.order-item')];
      lis.forEach((li, k) => { li.draggable = false; li.classList.add(+li.dataset.id === k ? 'right' : 'wrong'); li.querySelectorAll('.mini').forEach(b => b.remove()); });
      if (!r.correct) {
        const ol = el('ol', 'fb-order');
        for (const s of r.answer) {
          const li = el('li');
          li.append(el('b', null, s.text));
          if (s.detail) li.append(document.createTextNode(` · ${s.detail}`));
          ol.append(li);
        }
        fb.append(el('div', 'fb-label', 'Właściwa kolejność'), ol);
      }
    } else if (item.kind === 'match') {
      const given = q.answer || {};
      document.querySelectorAll('.match-col:first-child .match-item').forEach(b => {
        const id = +b.dataset.key.slice(1);
        b.className = 'match-item ' + (+given[id] === id ? 'right' : 'wrong');
        const partner = document.querySelector(`.match-item[data-key="r${given[id]}"]`);
        if (partner) partner.className = 'match-item ' + (+given[id] === id ? 'right' : 'wrong');
      });
      if (!r.correct) {
        const ul = el('ul', 'fb-pairs');
        for (const p of r.answer) { const li = el('li'); li.append(el('b', null, p.left), document.createTextNode(` · ${p.right}`)); ul.append(li); }
        fb.append(el('div', 'fb-label', 'Poprawne pary'), ul);
      }
    } else if (item.kind === 'open') {
      document.querySelector('.quiz-text').readOnly = true;
      head.textContent = `${r.correct ? 'Dobrze' : partial ? 'Częściowo' : 'Nie tym razem'} · ${r.points ?? 0} / 100`;
      if (r.feedback) fb.append(el('div', null, r.feedback));
      if (r.hit?.length) fb.append(el('div', 'fb-label', 'Trafione'), list(r.hit));
      if (r.missed?.length) fb.append(el('div', 'fb-label', 'Zabrakło'), list(r.missed));
      fb.append(el('div', 'fb-label', 'Wzorcowa odpowiedź'), el('div', null, r.answer));
    }
    if (r.explanation && item.kind !== 'open' && item.kind !== 'order' && item.kind !== 'match') fb.append(el('div', 'fb-expl', r.explanation));
    else if (r.explanation && item.kind === 'open') fb.append(el('div', 'fb-expl', r.explanation));
    if (r.cites?.length) {
      const src = el('div', 'fb-src');
      src.append('Źródło: ');
      r.cites.forEach((n, k) => {
        const s = q.sources.find(x => x.n === n);
        if (k) src.append(', ');
        if (s) { const a = el('a', null, s.title); a.href = s.url; a.target = '_blank'; a.rel = 'noopener'; src.append(a); }
        else src.append(`[${n}]`);
      });
      fb.append(src);
    }
  }

  const short = (t, n) => (t = String(t || '')).length > n ? t.slice(0, n - 1).trimEnd() + '…' : t;
  const list = items => { const ul = el('ul'); for (const t of items) ul.append(el('li', null, t)); return ul; };

  function next() {
    if (q.i + 1 < q.items.length) { q.i++; show(); } else summary();
  }

  // ---------- summary ----------
  function summary() {
    $('quiz-fill').style.width = '100%';
    $('quiz-count').textContent = '';
    const total = q.results.length;
    const points = q.results.reduce((a, x) => a + (x.r.score || 0), 0);
    const pct = total ? Math.round(100 * points / total) : 0;
    const card = el('div', 'quiz-card quiz-summary');
    card.append(el('div', 'big-score', `${pct}%`));
    card.append(el('p', 'muted', `${q.results.filter(x => x.r.correct).length} z ${total} dobrze. ` +
      (pct >= 90 ? 'Świetnie, ten temat masz opanowany.' : pct >= 60 ? 'Nieźle. Błędne pytania wrócą w następnej sesji.' : 'Warto jeszcze raz przeczytać arkusz, potem powtórz.')));
    const wrong = q.results.filter(x => !x.r.correct);
    if (wrong.length) {
      card.append(el('div', 'fb-label', 'Do powtórki'));
      const ul = el('ul', 'sum-list');
      for (const { item, r } of wrong) {
        const li = el('li');
        li.append(el('div', null, item.kind === 'cloze' ? `${item.before}___${item.after}` : item.prompt));
        const ans = item.kind === 'order' ? r.answer.map(s => s.text).join(' → ')
          : item.kind === 'match' ? r.answer.map(p => `${p.left}: ${short(p.right, 60)}`).join(' · ')
          : item.kind === 'choice' ? item.options[r.answer] : short(r.answer, 240);
        li.append(el('div', 'muted', ans));
        ul.append(li);
      }
      card.append(ul);
    }
    const row = el('div', 'quiz-actions');
    const again = el('button', 'primary-btn', wrong.length ? 'Powtórz błędne' : 'Kolejna sesja');
    again.onclick = start;
    const back = el('button', 'ghost-btn bordered', 'Wróć do arkusza');
    back.onclick = close;
    row.append(again, back);
    card.append(row);
    body().innerHTML = '';
    body().append(card);
    q.items = [];
    $('scroll').scrollTop = 0;
    again.focus({ preventScroll: true });
  }

  function close() {
    q.items = [];
    if (q.topic) openTopic(q.topic); else showStart();
  }

  // ---------- tests overview ----------
  async function overview() {
    showSection('tests');
    $('top-title').textContent = 'Testy'; $('top-chip').innerHTML = '';
    $('regen').hidden = true; $('quiz-top').hidden = true;
    const box = $('tests-list');
    box.innerHTML = '<div class="muted">Wczytuję</div>';
    const rows = await call('quiz_stats');
    box.innerHTML = '';
    if (rows.error) return box.append(el('div', 'error', rows.error));
    const ready = rows.filter(r => r.ready);
    if (!ready.length) return box.append(el('div', 'muted', 'Najpierw utwórz arkusz w zakładce Nauka.'));
    box.classList.add('stagger');
    const groups = [...state.sections.map(sec => ({ sec, key: sec.id })), { sec: null, key: 0 }];
    for (const { sec, key } of groups) {
     const inGroup = ready.filter(r => (r.section_id || 0) === key);
     if (!inGroup.length) continue;
     const head = el('div', 'test-group');
     head.innerHTML = (sec ? sectionChip(sec, 'sm') : `<span class="chip sm ghost">${iconSvg('book')}</span>`) + `<span>${escapeHtml(sec ? sec.name : 'Bez sekcji')}</span>`;
     box.append(head);
     for (const r of inGroup) {
      const row = el('div', 'test-row');
      const info = el('div', 'test-info');
      info.append(el('div', 'test-title', r.title));
      info.append(el('div', 'muted', r.answers ? `${r.answers} odpowiedzi · ostatnio ${ago(r.last)}` +
        (r.due ? ` · ${r.due} do powtórki` : '') : 'Jeszcze nie ćwiczone'));
      const score = el('div', 'test-score', r.accuracy == null ? '–' : `${r.accuracy}%`);
      if (r.accuracy != null) score.classList.add(r.accuracy >= 80 ? 'good' : r.accuracy >= 50 ? 'part' : 'bad');
      score.title = 'Wynik z ostatnich 30 odpowiedzi';
      const go = el('button', 'ghost-btn bordered', 'Sprawdź się');
      go.onclick = async () => { setRail('learn'); const t = await call('topic_get', r.id); state.current = r.id; loadTopics(); open(r.id, t.sheet?.sources); $('top-title').textContent = r.title; };
      const read = el('button', 'ghost-btn bordered', 'Czytaj');
      read.onclick = () => { setRail('learn'); openTopic(r.id); };
      row.append(info, score, read, go);
      box.append(row);
     }
    }
    stagger(box);
  }

  function ago(iso) {
    if (!iso) return '';
    const m = Math.round((Date.now() - new Date(iso)) / 60000);
    if (m < 60) return m <= 1 ? 'przed chwilą' : `${m} min temu`;
    const h = Math.round(m / 60);
    if (h < 24) return `${h} godz. temu`;
    const d = Math.round(h / 24);
    return d === 1 ? 'wczoraj' : `${d} dni temu`;
  }

  // ---------- keyboard ----------
  document.addEventListener('keydown', e => {
    if ($('quiz').hidden) return;
    if (e.key === 'Escape') { e.preventDefault(); close(); return; }
    const item = q.items[q.i];
    if (!item) return;
    const typing = e.target.matches('textarea, input');
    if (!typing && !q.checked && item.kind === 'choice' && /^[1-4a-dA-D]$/.test(e.key)) {
      const k = /\d/.test(e.key) ? +e.key - 1 : 'abcd'.indexOf(e.key.toLowerCase());
      document.querySelectorAll('.choice')[k]?.click();
      return;
    }
    if (e.key === 'Enter' && (!e.target.matches('textarea') || e.ctrlKey) && !e.target.matches('button')) {
      e.preventDefault();
      q.checked ? next() : check();
    }
  });

  return { open, overview, close, showSection };
})();
