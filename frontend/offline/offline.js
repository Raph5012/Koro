/* Koro without the PC: the phone app's own backend.

The page is the same as on the PC; this file stands in for the PC's Python side (eel). It works on a copy of the
PC's data (downloaded at every sync) and on the learner's own API key: lessons from Wikipedia sources with one
light check, questions, grading, the learning map. Everything done here is recorded as operations, which the
phone sends to the PC the next time it reaches it (home Wi-Fi or Tailscale).

The Android shell gives it KoroNative: files, encrypted keys and HTTP without browser limits (no CORS). */
(function () {
  'use strict';
  const N = window.KoroNative;
  const P = window.KORO_PROMPTS;
  const STOP = new Set(window.KORO_STOP || []);
  const MASTER_MIN = 8, MASTER_ACC = 80, MASTER_WIN = 20;

  // ---------- storage: the PC's copy + what was done here ----------
  let db = parse(N.load('data.json'), {});
  for (const k of ['sections', 'nodes', 'topics', 'items', 'attempts']) db[k] ||= [];
  let ops = parse(N.load('ops.json'), []);
  let local = parse(N.load('local.json'), { next: -1, active: '', models: {} });
  local.device ||= 'p' + Math.random().toString(36).slice(2, 12);    // the PC keeps the ids it gave per phone
  function parse(t, d) { try { return t ? JSON.parse(t) : d; } catch (e) { return d; } }
  let saveTimer = null;
  function save() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => { N.save('data.json', JSON.stringify(db)); N.save('ops.json', JSON.stringify(ops)); N.save('local.json', JSON.stringify(local)); }, 50);
  }
  function op(o) { ops.push({ ...o, at: new Date().toISOString(), dev: local.device }); save(); }
  function newId() { const id = local.next; local.next -= 1; return id; }
  const nowIso = () => new Date().toISOString();
  const today = () => new Date().toISOString().slice(0, 10);

  // ---------- eel stand-in ----------
  const handlers = {};
  const api = {};
  window.eel = new Proxy({}, {
    get(_, name) {
      if (name === 'expose') return (fn, n) => { handlers[n || fn.name] = fn; };
      return (...args) => () => Promise.resolve().then(() => {
        if (!api[name]) return { error: 'Ta funkcja działa tylko z komputerem.' };
        return api[name](...args);
      }).catch(e => ({ error: String(e.message || e) }));
    },
  });
  const emit = (handler, ...args) => { try { (handlers[handler] || window[handler])?.(...args); } catch (e) { console.error(e); } };
  window.KORO_OFFLINE = true;

  // ---------- HTTP through the shell ----------
  const pending = {};
  let seq = 0;
  window.KoroHttp = {
    line(id, l) { pending[id]?.onLine?.(l); },
    done(id, status, body) { const p = pending[id]; delete pending[id]; p?.resolve({ status, body }); },
  };
  function http(method, url, { headers = {}, body = null, onLine = null } = {}) {
    return new Promise(resolve => {
      const id = 'h' + (++seq);
      pending[id] = { resolve, onLine };
      N.http(id, method, url, JSON.stringify(headers), body == null ? '' : (typeof body === 'string' ? body : JSON.stringify(body)), !!onLine);
    });
  }

  // ---------- cloud models (same rules as backend/providers/cloud.py) ----------
  const PROVIDERS = {
    deepseek: { name: 'DeepSeek', base: 'https://api.deepseek.com', kind: 'openai', prefer: ['flash', 'chat', 'v4'] },
    openai: { name: 'ChatGPT', base: 'https://api.openai.com/v1', kind: 'openai', prefer: ['mini'] },
    anthropic: { name: 'Claude', base: 'https://api.anthropic.com/v1', kind: 'anthropic', prefer: ['haiku'] },
  };
  const SKIP = ['embed', 'image', 'dall', 'tts', 'whisper', 'audio', 'realtime', 'moderation', 'transcribe', 'search',
    'codex', 'computer', 'babbage', 'davinci', 'instruct', 'vision', 'sora', 'nano', 'reasoner'];
  const key = pid => N.keyGet(pid) || '';
  function headers(pid, k) {
    return PROVIDERS[pid].kind === 'anthropic'
      ? { 'x-api-key': k, 'anthropic-version': '2023-06-01', 'content-type': 'application/json' }
      : { Authorization: 'Bearer ' + k, 'Content-Type': 'application/json' };
  }
  function current() {
    if (local.active && key(local.active.split(':')[0])) return local.active;
    for (const pid of Object.keys(PROVIDERS)) if (key(pid) && local.models[pid]) return `${pid}:${local.models[pid]}`;
    return '';
  }
  function needModel() {
    const m = current();
    if (!m) throw new Error('Bez komputera potrzebny jest klucz API. Dodaj go w Modele AI (ikona chmurki / „AI” w menu).');
    return m;
  }
  async function checked(pid, r) {
    const name = PROVIDERS[pid].name;
    if (r.status === 0) throw new Error(`Nie mogę połączyć się z ${name} (brak internetu?).`);
    if (r.status === 401 || r.status === 403) throw new Error(`${name} odrzucił klucz API.`);
    if (r.status === 402 || (r.status === 429 && /quota/i.test(r.body))) throw new Error(`${name}: brak środków na koncie API.`);
    if (r.status >= 400) throw new Error(`${name}: błąd ${r.status}: ${String(r.body).slice(0, 160)}`);
    return r;
  }
  function body(pid, model, messages, temperature, maxTokens) {
    if (PROVIDERS[pid].kind === 'anthropic') {
      const system = messages.filter(m => m.role === 'system').map(m => m.content).join('\n\n');
      const b = { model, messages: messages.filter(m => m.role !== 'system'), max_tokens: maxTokens || 2000, temperature };
      if (system) b.system = system;
      return b;
    }
    const b = { model, messages };
    if (pid === 'deepseek' || !/^(o1|o3|o4|gpt-5|gpt-6)/.test(model)) b.temperature = temperature;
    if (maxTokens) b[pid === 'deepseek' ? 'max_tokens' : 'max_completion_tokens'] = maxTokens;
    return b;
  }
  async function stream(messages, { temperature = 0.3, maxTokens = null, onText = () => {} } = {}) {
    const [pid, model] = splitModel(needModel());
    const p = PROVIDERS[pid];
    const b = { ...body(pid, model, messages, temperature, maxTokens), stream: true };
    const url = p.kind === 'anthropic' ? `${p.base}/messages` : `${p.base}/chat/completions`;
    let out = '', err = '';
    const r = await http('POST', url, { headers: headers(pid, key(pid)), body: b, onLine: line => {
      if (!line.startsWith('data:')) return;
      const d = line.slice(5).trim();
      if (d === '[DONE]') return;
      let ev; try { ev = JSON.parse(d); } catch (e) { return; }
      let t = '';
      if (p.kind === 'anthropic') {
        if (ev.type === 'content_block_delta') t = ev.delta?.text || '';
        if (ev.type === 'error') err = ev.error?.message || 'błąd';
      } else t = (ev.choices || []).map(c => c.delta?.content || '').join('');
      if (t) { out += t; onText(t); }
    } });
    await checked(pid, r);
    if (err) throw new Error(err);
    return out;
  }
  async function completeJson(messages, schema, { temperature = 0.1, maxTokens = 2000 } = {}) {
    const [pid, model] = splitModel(needModel());
    const p = PROVIDERS[pid];
    if (p.kind === 'anthropic') {
      const b = body(pid, model, messages, temperature, maxTokens);
      b.tools = [{ name: 'answer', description: 'Zwróć odpowiedź.', input_schema: schema }];
      b.tool_choice = { type: 'tool', name: 'answer' };
      const r = await checked(pid, await http('POST', `${p.base}/messages`, { headers: headers(pid, key(pid)), body: b }));
      const block = (JSON.parse(r.body).content || []).find(x => x.type === 'tool_use');
      if (!block) throw new Error('Model zwrócił niepoprawną odpowiedź.');
      return block.input || {};
    }
    const msgs = messages.map(m => ({ ...m }));
    if (pid === 'deepseek') msgs[0].content += '\n\nOdpowiedz wyłącznie obiektem JSON zgodnym z tym schematem:\n' + JSON.stringify(schema);
    const b = body(pid, model, msgs, temperature, maxTokens);
    b.response_format = pid === 'openai' ? { type: 'json_schema', json_schema: { name: 'answer', schema, strict: false } } : { type: 'json_object' };
    for (let attempt = 0; attempt < 2; attempt++) {
      const r = await checked(pid, await http('POST', `${p.base}/chat/completions`, { headers: headers(pid, key(pid)), body: b }));
      try { return JSON.parse(JSON.parse(r.body).choices[0].message.content); } catch (e) { /* try again */ }
    }
    throw new Error('Model zwrócił niepoprawną odpowiedź.');
  }
  const complete = (messages, o) => stream(messages, o);
  function splitModel(m) { const i = m.indexOf(':'); return [m.slice(0, i), m.slice(i + 1)]; }
  function fmt(t, v) { return t.replace(/\{\{|\}\}|\{(\w+)\}/g, (m, k) => m === '{{' ? '{' : m === '}}' ? '}' : (k in v ? String(v[k]) : m)); }

  async function listModels(pid, k) {
    const r = await checked(pid, await http('GET', `${PROVIDERS[pid].base}/models`, { headers: headers(pid, k) }));
    let ids = (JSON.parse(r.body).data || []).map(m => m.id || '').filter(i => i && !SKIP.some(s => i.toLowerCase().includes(s)));
    if (pid === 'openai') ids = ids.filter(i => /^(gpt|o|chatgpt)/.test(i));
    return [...new Set(ids)].sort().reverse();
  }
  function pickDefault(pid, models) {
    for (const w of PROVIDERS[pid].prefer) { const hits = models.filter(m => m.toLowerCase().includes(w)).sort().reverse(); if (hits.length) return hits[0]; }
    return models[0];
  }

  // ---------- text helpers (ports of sheet_service / quiz_service) ----------
  const CITE = /\[(\d{1,2})\]/g;
  const MATH = /\$\$[^$]+\$\$|\$[^$\n]+\$/g;
  const keywords = t => new Set(((t || '').toLowerCase().match(/[a-z0-9][a-z0-9'&.-]*/g) || []).filter(w => !STOP.has(w) && w.length > 1));
  const stems = t => new Set([...keywords(t)].filter(w => w.length > 2).map(w => w.slice(0, 6)));
  const inter = (a, b) => { let n = 0; for (const x of a) if (b.has(x)) n++; return n; };
  const digits = t => t.replace(/[\s.,\u00a0\u202f]/g, '');
  const numbersIn = t => (t.replace(CITE, '').match(/\d[\d\s.,\u00a0\u202f]*\d/g) || []).map(digits).filter(n => n.length >= 2);
  const cites = t => [...new Set([...(t || '').matchAll(CITE)].map(m => +m[1]))].sort((a, b) => a - b);
  const sentences = t => t.split(/(?<=[.!?])\s+(?=["„(*]*[A-ZĄĆĘŁŃÓŚŹŻ0-9])/).filter(p => p.trim());
  function norm(t) {
    return (t || '').toLowerCase().replace(/ł/g, 'l').normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
      .replace(/[^\w\s]/g, ' ').split(/\s+/).filter(Boolean).join(' ');
  }
  function plain(t) {
    t = (t || '').replace(/<mark[^>]*>|<\/mark>/g, '').replace(CITE, '').replace(/!\[[^\]]*\]\([^)]*\)/g, '')
      .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/\\(rightarrow|to|longrightarrow)\b/g, '→').replace(/\\leftarrow\b/g, '←')
      .replace(/\\text\{([^}]*)\}/g, '$1').replace(/\$/g, '').replace(/[*_`]{1,3}/g, '').replace(/^\s*(>\s*)+/, '');
    return t.split(/\s+/).join(' ').trim().replace(/^[ .;:]+|[ .;:]+$/g, '');
  }
  const esc = t => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#x27;');
  const attr = t => esc(t.replace(CITE, '')).replace(/\$/g, '&#36;');

  function extractClaims(md) {
    const claims = []; let fence = null, inBody = false;
    md.split('\n').forEach((line, i) => {
      const s = line.trim();
      if (s.startsWith('```')) { fence = fence !== null ? null : (s.slice(3).trim().toLowerCase() || 'code'); return; }
      if (fence === 'flow' || fence === 'cards') {
        if (s.startsWith('->') || s === '---' || /^img:\s*\d+$/i.test(s)) return;
        if (/^\[[^\]]{1,40}\]\s/.test(s) && !/^\[\d{1,2}\]/.test(s)) return;
        let t = fence === 'flow' && s.includes('|') ? s.split('|').slice(1).join('|').trim() : s;
        t = t.replace(/^[-*+]\s+/, '');
        if (t.replace(CITE, '').trim().length > 12) claims.push({ line: i, text: t, table: false });
        return;
      }
      if (!s.startsWith('|')) inBody = false;
      if (fence || !s || s.startsWith('#')) return;
      if (/^\|?[\s:|-]+\|?$/.test(s)) { inBody = true; return; }
      if (s.startsWith('|')) { if (inBody && s.replace(CITE, '').trim().replace(/^\|+|\|+$/g, '').trim().length > 8) claims.push({ line: i, text: s, table: true }); return; }
      if (/^!\[[^\]]*\]\([^)]*\)\s*$/.test(s)) return;
      const b = s.replace(/^(>\s*)*(💡\s*)?(\d+[.)]\s+|[-*+]\s+)?/u, '');
      for (const sent of sentences(b)) {
        const pl = sent.replace(CITE, '').replace(MATH, '');
        if ((/\[\d{1,2}\]/.test(sent) || /\d/.test(pl)) && pl.replace(/^[ .,:;]+|[ .,:;]+$/g, '').length > 12)
          claims.push({ line: i, text: sent.trim(), table: false });
      }
    });
    claims.forEach((c, n) => { c.id = n + 1; c.cites = cites(c.text); });
    return claims;
  }
  function pieces(src) {
    const out = [];
    for (const ln of src.text.split('\n').filter(l => l.trim() && !l.startsWith('## '))) out.push(...(ln.length > 400 ? sentences(ln) : [ln]));
    return out;
  }
  function bestPassage(src, terms, nums, windows, limit) {
    const ps = pieces(src);
    const scored = ps.map((p, j) => [inter(terms, stems(p)) + 2 * nums.filter(x => digits(p).includes(x)).length, j]);
    const best = scored.sort((a, b) => b[0] - a[0] || b[1] - a[1]).slice(0, windows);
    const keep = [...new Set(best.filter(([sc]) => sc > 0).flatMap(([, j]) => [j - 1, j, j + 1]).filter(k => k >= 0 && k < ps.length))].sort((a, b) => a - b);
    return [best.reduce((a, [sc]) => a + sc, 0), keep.map(k => ps[k]).join(' ').slice(0, limit)];
  }
  function evidenceFor(claim, byN, windows = 3, limit = 700) {
    const pl = claim.text.replace(CITE, '');
    const terms = stems(pl), nums = numbersIn(claim.text);
    const cited = claim.cites.map(n => byN[n]).filter(Boolean);
    let picked = [];
    for (const src of cited.length ? cited : Object.values(byN)) {
      const [score, text] = bestPassage(src, terms, nums, windows, limit);
      if (text) picked.push([score, src.n, text]);
    }
    if (!cited.length) picked = picked.sort((a, b) => b[0] - a[0]).slice(0, 3);
    return picked.map(([, n, t]) => `[${n}] ${t}`).join('\n') || '(brak pasujących fragmentów)';
  }
  function parseVerdicts(text) {
    const out = {};
    for (const line of text.split('\n')) {
      const parts = line.trim().replace(/^[`*]+|[`*]+$/g, '').split('|').map(p => p.trim());
      if (parts.length < 2) continue;
      const num = parts[0].replace(/\D/g, ''), code = parts[1].slice(0, 1).toUpperCase();
      if (!num || !P.VERDICT_CODES[code]) continue;
      const third = parts.length > 2 ? parts[2].replace(/^["„”]+|["„”]+$/g, '') : '';
      out[+num] = { verdict: P.VERDICT_CODES[code], quote: code === 'S' ? third : '', note: code === 'S' ? '' : third,
        fix: code === 'C' && parts.length > 3 ? parts.slice(3).join('|').trim() : '' };
    }
    return out;
  }
  const quoteFound = (q, sources) => { const w = stems(q); return w.size >= 3 && sources.some(s => inter(w, stems(s.text)) >= 0.8 * w.size); };
  async function verifyClaims(claims, sources, onProgress) {
    // light check (cloud tokens cost money): one pass, 16 claims a request, short evidence
    const byN = Object.fromEntries(sources.map(s => [s.n, s]));
    const results = {};
    for (let i = 0; i < claims.length; i += 16) {
      const batch = claims.slice(i, i + 16);
      const blocks = batch.map(c => `### Twierdzenie ${c.id}\n${c.text}\nFragmenty źródeł:\n${evidenceFor(c, byN)}`);
      try {
        const text = await complete([{ role: 'system', content: P.VERIFY_SYSTEM }, { role: 'user', content: blocks.join('\n\n') }],
          { temperature: 0.1, maxTokens: 120 * batch.length + 100 });
        const found = parseVerdicts(text);
        for (const c of batch) if (found[c.id]) results[c.id] = found[c.id];
      } catch (e) { console.warn('verify', e); }
      onProgress(Math.min(i + 16, claims.length), claims.length);
    }
    return claims.map(c => {
      const r = results[c.id] || { verdict: 'unchecked', note: 'Nie udało się sprawdzić.', fix: '' };
      let { verdict, note = '', fix = '', quote = '' } = r;
      if (['supported', 'partial', 'unsupported', 'contradicted', ''].includes(note.toLowerCase())) note = '';
      if (verdict === 'supported' && !quoteFound(quote, sources)) { verdict = 'partial'; note = 'Weryfikator nie wskazał fragmentu źródła, który to potwierdza.'; }
      const citedText = digits(c.cites.map(n => byN[n]?.text || '').join(' '));
      const missing = numbersIn(c.text).filter(x => citedText && !citedText.includes(x));
      if (missing.length && verdict === 'supported') { verdict = 'partial'; note = `Liczba ${missing.slice(0, 3).join(', ')} nie występuje w cytowanym źródle.`; }
      return { ...c, verdict, note, fix, quote };
    });
  }
  function sameTopic(fix, orig) { const a = stems(orig.replace(CITE, '')), b = stems(fix.replace(CITE, '')); return a.size > 0 && inter(a, b) >= Math.max(1, 0.3 * Math.min(a.size, b.size)); }
  function applyVerification(md, claims) {
    const lines = md.split('\n');
    for (const c of claims) {
      const line = lines[c.line];
      if (!line.includes(c.text)) continue;
      if (c.table) {
        if (['unsupported', 'contradicted', 'partial'].includes(c.verdict)) {
          c.status = 'unsure';
          const mark = `<mark class="unsure badge-only" data-note="${attr(c.note || 'Niepewne')}">?</mark>`;
          lines[c.line] = line.trimEnd().endsWith('|') ? line.replace(/\|\s*$/, ` ${mark} |`) : line + ' ' + mark;
        } else c.status = c.verdict === 'supported' ? 'ok' : 'unchecked';
        continue;
      }
      let neu;
      if (c.verdict === 'contradicted' && c.fix && c.fix !== c.text && /\[\d{1,2}\]/.test(c.fix) && sameTopic(c.fix, c.text)) {
        c.status = 'fixed';
        neu = `<mark class="fixed" data-note="${attr('Poprawione po sprawdzeniu. Było: ' + c.text.replace(CITE, ''))}">${c.fix}</mark>`;
      } else if (['unsupported', 'partial', 'contradicted'].includes(c.verdict)) {
        c.status = 'unsure';
        if (c.text.replace(CITE, '').trim().length < 40 || c.text.slice(0, 3).includes('**')) continue;
        neu = `<mark class="unsure" data-note="${attr(c.note || 'Źródła tego nie potwierdzają.')}">${c.text}</mark>`;
      } else { c.status = c.verdict === 'supported' ? 'ok' : 'unchecked'; continue; }
      lines[c.line] = line.replace(c.text, () => neu);
    }
    return lines.join('\n');
  }
  function cleanMarkdown(t) {
    t = t.trim().replace(/^```(?:markdown|md)?\s*\n/, '').replace(/\n```\s*$/, '');
    return t.split(/\n#{1,3}\s*(?:Źródła|Bibliografia|Sources|References)\s*\n/)[0].trim();
  }
  function resolveImages(md, images) {
    const byN = Object.fromEntries(images.map(im => [im.n, im]));
    md = md.replace(/!\[([^\]]*)\]\(img:\s*(\d+)\)/g, (m, cap, n) => byN[n] ? `![${cap}](${byN[n].url})` : '');
    return md.replace(/^\s*img:\s*(\d+)\s*$/gim, (m, n) => byN[n] ? `img: ${byN[n].url}` : '');
  }

  // ---------- sources: Wikipedia (Polish and English), light on tokens ----------
  const SKIP_SECTIONS = /^(Przypisy|Bibliografia|Linki zewnętrzne|Zobacz też|Uwagi|References|External links|See also|Notes|Further reading|Sources|Citations)$/i;
  const wikiApi = async (lang, params) => {
    const q = new URLSearchParams({ format: 'json', formatversion: '2', ...params });
    const r = await http('GET', `https://${lang}.wikipedia.org/w/api.php?${q}`, { headers: { 'User-Agent': 'Koro/1.0 (learning app)' } });
    if (r.status !== 200) return {};
    try { return JSON.parse(r.body); } catch (e) { return {}; }
  };
  async function wikiArticle(lang, query) {
    const s = await wikiApi(lang, { action: 'query', list: 'search', srsearch: query, srlimit: '1' });
    const title = s.query?.search?.[0]?.title;
    if (!title) return null;
    const d = await wikiApi(lang, { action: 'query', prop: 'extracts|revisions|info', explaintext: '1', exsectionformat: 'wiki',
      rvprop: 'timestamp', inprop: 'url', titles: title, redirects: '1' });
    const page = d.query?.pages?.[0];
    if (!page || page.missing || (page.extract || '').length < 300) return null;
    return { title: page.title, url: page.fullurl, text: page.extract, date: (page.revisions?.[0]?.timestamp || '').slice(0, 10), lang };
  }
  function chunks(a) {
    const out = []; let heading = 'Wstęp', buf = [];
    for (const line of a.text.split('\n')) {
      const m = line.trim().match(/^=+\s*(.+?)\s*=+$/);
      if (m) { if (buf.length) out.push([heading, buf.join('\n')]); heading = m[1]; buf = []; }
      else if (line.trim()) buf.push(line.trim());
    }
    if (buf.length) out.push([heading, buf.join('\n')]);
    return out.filter(([h, t]) => !SKIP_SECTIONS.test(h) && t.length > 80);
  }
  function pick(cs, terms, budget) {
    const scored = cs.map(([h, t], i) => [inter(terms, keywords(h + ' ' + t.slice(0, 1500))) + (i === 0 ? 100 : 0), i]).sort((a, b) => b[0] - a[0]);
    const keep = new Set(); let used = 0;
    for (const [, i] of scored) { const size = Math.min(cs[i][1].length + cs[i][0].length + 6, 4000); if (used + size > budget) continue; keep.add(i); used += size; }
    return [...keep].sort((a, b) => a - b).map(i => `## ${cs[i][0]}\n${cs[i][1].slice(0, 4000)}`).join('\n');
  }
  async function wikiImages(lang, title, terms) {
    const d = await wikiApi(lang, { action: 'query', generator: 'images', titles: title, gimlimit: '30', prop: 'imageinfo',
      iiprop: 'url|size|extmetadata', iiurlwidth: '720', iiextmetadatafilter: 'ImageDescription' });
    const bad = /logo|icon|flag|symbol|commons-|wiki|padlock|question_book|disambig|ambox|oojs|edit-|stub|portal|signature|coat_of_arms/i;
    const out = [];
    for (const p of d.query?.pages || []) {
      const info = (p.imageinfo || [{}])[0], name = p.title || '', url = info.thumburl || info.url || '';
      if (bad.test(name) || !url || (info.width || 0) < 250 || (info.height || 0) < 150 || !/\.(jpe?g|webp)$/i.test(name)) continue;
      const desc = (info.extmetadata?.ImageDescription?.value || '').replace(/<[^>]+>/g, ' ').split(/\s+/).join(' ').slice(0, 200);
      const label = name.replace(/^(file|plik):|\.\w+$/gi, '').replace(/_/g, ' ');
      if (/diagram|schemat|scheme|schema|chart|graph|wykres|cycle|cykl|equation|równanie|formula|wzór|structure|struktur|mechanism|mechanizm|pathway|process|proces|map[a_ ]|location|lokalizacja|plot|infographic|timeline|table|tabela|overview|model|krok|step/i.test(label + ' ' + desc.slice(0, 80))) continue;
      const score = inter(terms, keywords(label + ' ' + desc));
      out.push({ url: url.split('?')[0], page: info.descriptionurl || '', label, desc: desc || label, score });
    }
    return out.sort((a, b) => b.score - a.score).slice(0, 5);
  }
  async function gather(plan, query, budget = 9000) {
    const terms = keywords([query, plan.title, plan.title_en, (plan.sections || []).join(' ')].join(' '));
    const arts = (await Promise.all([
      wikiArticle('pl', plan.wiki_query_pl || plan.title || query),
      wikiArticle('en', plan.wiki_query_en || plan.title_en || query),
    ])).filter(Boolean);
    const sources = [];
    for (const a of arts) {
      const text = pick(chunks(a), terms, Math.floor(budget / Math.max(1, arts.length)));
      if (text) sources.push({ title: `Wikipedia (${a.lang}): ${a.title}`, url: a.url, domain: `${a.lang}.wikipedia.org`, date: a.date, date_kind: 'edytowano', kind: 'wiki', text });
    }
    sources.forEach((s, i) => { s.n = i + 1; });
    let images = [];
    if (arts[0]) { try { images = await wikiImages(arts[0].lang, arts[0].title, terms); } catch (e) { images = []; } }
    images.forEach((im, i) => { im.n = i + 1; });
    return [sources, images];
  }

  // ---------- reads: same shapes as the PC's api.py ----------
  const topicById = id => db.topics.find(t => t.id === +id);
  const sectionById = id => db.sections.find(s => s.id === +id);
  function mastery() {
    const recent = {}, count = {};
    for (let i = db.attempts.length - 1; i >= 0; i--) {
      const [, tid, score] = db.attempts[i];
      count[tid] = (count[tid] || 0) + 1;
      (recent[tid] ||= []).length < MASTER_WIN && recent[tid].push(score);
    }
    const out = {};
    for (const t of db.topics) {
      const r = recent[t.id];
      const acc = r && r.length ? Math.round(100 * r.reduce((a, b) => a + b, 0) / r.length) : null;
      out[t.id] = { ready: t.sheet?.status === 'ready', answers: count[t.id] || 0, accuracy: acc,
        mastered: (count[t.id] || 0) >= MASTER_MIN && (acc || 0) >= MASTER_ACC };
    }
    return out;
  }
  function state(n, m) {
    if (n.status === 'known') return 'known';
    if (n.topic_id && m[n.topic_id]?.mastered) return 'mastered';
    return n.topic_id ? 'learning' : '';
  }
  function kidsOf(sectionId) {
    const kids = {};
    for (const n of db.nodes.filter(n => n.section_id === sectionId).sort((a, b) => a.position - b.position || a.id - b.id))
      (kids[n.parent_id ?? 'root'] ||= []).push(n);
    return kids;
  }
  function roadmapGet(sectionId) {
    sectionId = +sectionId;
    const sec = sectionById(sectionId);
    if (!sec) throw new Error('Nie ma takiej sekcji.');
    const m = mastery(), kids = kidsOf(sectionId);
    const nd = n => { const info = (n.topic_id && m[n.topic_id]) || {};
      return { id: n.id, title: n.title, summary: n.summary, state: state(n, m), known: n.status === 'known', topic_id: n.topic_id,
        topic_title: topicById(n.topic_id)?.title, ready: !!info.ready, answers: info.answers || 0, accuracy: info.accuracy ?? null,
        children: (kids[n.id] || []).map(nd) }; };
    const branches = (kids.root || []).map(b => ({ id: b.id, title: b.title, goal: b.summary, nodes: (kids[b.id] || []).map(nd) }));
    const flat = []; const walk = xs => xs.forEach(x => { flat.push(x); walk(x.children); }); branches.forEach(b => walk(b.nodes));
    return { section_id: sectionId, goals: sec.goals || [], level: sec.level || '', branches,
      done: flat.filter(x => ['known', 'mastered'].includes(x.state)).length, total: flat.length,
      next_id: flat.find(x => !['known', 'mastered'].includes(x.state))?.id ?? null, busy: busy.has('map' + sectionId) };
  }
  function topicView(t) { return { id: t.id, title: t.title, query: t.query, lang: t.lang, depth: t.depth, section_id: t.section_id, sheet: t.sheet }; }
  const busy = new Set();

  Object.assign(api, {
    topics_list() {
      const m = mastery();
      return db.topics.slice().sort((a, b) => (b.updated || '').localeCompare(a.updated || '')).map(t => ({
        id: t.id, title: t.title, updated: t.updated, section_id: t.section_id, status: t.sheet?.status || 'none',
        unsure: t.sheet?.stats?.unsure || 0, mastered: !!m[t.id]?.mastered }));
    },
    topic_get(id) { const t = topicById(id); return t ? topicView(t) : { error: 'Nie ma takiego tematu.' }; },
    topic_create(query, lang = 'pl', depth = 'normal', sectionId = null, nodeId = null) {
      needModel();
      const t = { id: newId(), section_id: sectionId ? +sectionId : null, title: query.slice(0, 200), query: query.slice(0, 500), lang, depth,
        updated: nowIso(), sheet: null, node_id: nodeId ? +nodeId : null, local: true };
      db.topics.unshift(t);
      if (nodeId) { const n = db.nodes.find(x => x.id === +nodeId); if (n) n.topic_id = t.id; }
      save();
      generateSheet(t);
      return topicView(t);
    },
    topic_regenerate(id) { const t = topicById(id); if (!t) return { error: 'Nie ma takiego tematu.' }; needModel(); generateSheet(t); return { ok: true }; },
    topic_delete(id) {
      id = +id;
      db.topics = db.topics.filter(t => t.id !== id);
      db.nodes.forEach(n => { if (n.topic_id === id) n.topic_id = null; });
      if (id < 0) ops = ops.filter(o => !(o.op === 'topic_new' && o.id === id) && o.topic_id !== id);
      else op({ op: 'topic_delete', id });
      save(); return { ok: true };
    },
    sheet_save_markdown(sheetId, md) { const t = db.topics.find(x => x.sheet?.id === +sheetId); if (t) { t.sheet.markdown = md; save(); } return { ok: true }; },
    async mermaid_fix(code) {
      const text = await complete([{ role: 'system', content: P.MERMAID_FIX_SYSTEM }, { role: 'user', content: code }], { temperature: 0.1, maxTokens: 800 });
      return { code: text.trim().replace(/^```(?:mermaid)?\s*|\s*```$/g, '') };
    },
    models_info() {
      const models = Object.keys(PROVIDERS).filter(p => key(p) && local.models[p]).map(p => `${p}:${local.models[p]}`);
      const cur = current();
      return { models: models.length ? models : [cur || 'brak'], current: cur || 'brak',
        labels: Object.fromEntries(models.map(m => [m, `${PROVIDERS[m.split(':')[0]].name} · ${m.split(':')[1]}`])) };
    },
    model_set(name) { local.active = name || ''; save(); return { current: current() }; },
    status() { return { ai: !!current(), db: true, model: current(), typical_seconds: null, offline: true }; },
    cloud_status() {
      return { current: current(), phone: true, providers: Object.entries(PROVIDERS).map(([id, p]) => {
        const k = key(id);
        return { id, name: p.name, connected: !!k, hint: k ? k.slice(-4) : '', models: (local.lists || {})[id] || [], model: local.models[id] || '' };
      }) };
    },
    async cloud_connect(pid, k) {
      k = (k || '').trim();
      if (k.length < 10) return { error: 'To nie wygląda na klucz API.' };
      const models = await listModels(pid, k);
      if (!models.length) return { error: 'Klucz działa, ale nie widzę żadnego modelu do pisania tekstu.' };
      N.keySet(pid, k);
      (local.lists ||= {})[pid] = models;
      local.models[pid] = pickDefault(pid, models);
      if (!local.active) local.active = `${pid}:${local.models[pid]}`;
      save();
      return { provider: { id: pid }, current: current() };
    },
    cloud_disconnect(pid) { N.keySet(pid, ''); delete local.models[pid]; if ((local.active || '').startsWith(pid + ':')) local.active = ''; save(); return { current: current() }; },
    cloud_choose(pid, model) { local.models[pid] = model; if ((local.active || '').startsWith(pid + ':')) local.active = `${pid}:${model}`; save(); return { current: current() }; },
    phone_info() { return { enabled: false }; },

    // ----- sections -----
    sections_list() {
      const m = mastery(), prog = {};
      for (const n of db.nodes.filter(n => n.parent_id != null)) {
        const p = prog[n.section_id] ||= { done: 0, total: 0 };
        p.total++; p.done += ['known', 'mastered'].includes(state(n, m)) ? 1 : 0;
      }
      return db.sections.slice().sort((a, b) => a.position - b.position || a.id - b.id).map(s => ({ ...s, progress: prog[s.id] }));
    },
    section_save(name, icon = 'book', color = 'gray', sectionId = null) {
      name = (name || '').trim().slice(0, 80);
      if (!name) return { error: 'Podaj nazwę sekcji.' };
      let s = sectionId ? sectionById(sectionId) : null;
      if (!s) { s = { id: newId(), name, icon, color, position: db.sections.length, goals: [], level: '', suggestions: [] }; db.sections.push(s); }
      Object.assign(s, { name, icon, color });
      op({ op: 'section_save', id: s.id, name, icon, color });
      return { ...s };
    },
    section_delete(id) {
      id = +id;
      db.sections = db.sections.filter(s => s.id !== id);
      db.topics.forEach(t => { if (t.section_id === id) t.section_id = null; });
      db.nodes = db.nodes.filter(n => n.section_id !== id);
      op({ op: 'section_delete', id }); return { ok: true };
    },
    topic_move(id, sectionId = null) {
      const t = topicById(id); if (!t) return { error: 'Nie ma takiego tematu.' };
      t.section_id = sectionId ? +sectionId : null;
      if (t.id < 0) { const o = ops.find(x => x.op === 'topic_new' && x.id === t.id); if (o) { o.section_id = t.section_id; save(); return { ok: true }; } }
      op({ op: 'topic_move', id: t.id, section_id: t.section_id }); return { ok: true };
    },

    // ----- learning map -----
    roadmap_get: roadmapGet,
    roadmap_generate(sectionId, goals, level = 'zero') { needModel(); makeMap(+sectionId, goals || [], level); return { ok: true }; },
    roadmap_expand(nodeId, sectionId) { needModel(); expand(+nodeId, +sectionId); return { ok: true }; },
    roadmap_known(nodeId, known = true) {
      const n = db.nodes.find(x => x.id === +nodeId); if (!n) return { error: 'Nie ma takiej lekcji.' };
      n.status = known ? 'known' : ''; op({ op: 'known', node_id: n.id, known: !!known }); return { ok: true };
    },
    roadmap_learn(nodeId, depth = 'normal', lang = 'pl') {
      const n = db.nodes.find(x => x.id === +nodeId); if (!n) return { error: 'Nie ma takiej lekcji.' };
      const sec = sectionById(n.section_id);
      let q = `${n.title} (${sec?.name || ''})`; if (n.summary) q += `: ${n.summary}`;
      return api.topic_create(q.slice(0, 500), lang, depth, n.section_id, n.id);
    },
    section_suggestions(sectionId) {
      sectionId = +sectionId;
      const road = roadmapGet(sectionId), out = [];
      const walk = xs => xs.forEach(x => { if (!x.topic_id && x.state !== 'known') out.push({ title: x.title, summary: x.summary, node_id: x.id }); walk(x.children); });
      road.branches.forEach(b => walk(b.nodes));
      if (out.length) return { items: out.slice(0, 8), from_map: true };
      const sec = sectionById(sectionId);
      const have = new Set(db.topics.filter(t => t.section_id === sectionId).map(t => t.title.toLowerCase()));
      const items = (sec?.suggestions || []).filter(x => !have.has((x.title || '').toLowerCase())).slice(0, 8);
      if (!items.length && current() && !busy.has('suggest' + sectionId)) { suggest(sectionId); return { items: [], from_map: false, busy: true }; }
      return { items, from_map: false, busy: busy.has('suggest' + sectionId) };
    },

    // ----- quizzes -----
    quiz_prepare(topicId) {
      const t = topicById(topicId);
      if (!t?.sheet || t.sheet.status !== 'ready') return { error: 'Ten temat nie ma jeszcze gotowego arkusza.' };
      const have = db.items.filter(i => i.sheet_id === t.sheet.id);
      const kinds = {}; have.forEach(i => { kinds[i.kind] = (kinds[i.kind] || 0) + 1; });
      return { sheet_id: t.sheet.id, total: have.length, kinds, has_model: have.some(i => i.source === 'model'), busy: busy.has('quiz' + t.id) };
    },
    quiz_generate_model(topicId) { needModel(); makeQuestions(+topicId); return { ok: true }; },
    quiz_session(topicId, n = 10) {
      const info = api.quiz_prepare(topicId); if (info.error) return info;
      const items = db.items.filter(i => i.sheet_id === info.sheet_id);
      const last = {}; db.attempts.forEach(([iid, , score, at]) => { last[iid] = { score, at }; });
      const rank = it => { const a = last[it.id]; if (!a) return [1, Math.random()]; if (a.score < 1) return [0, a.score]; return [2, Date.parse(a.at) || 0]; };
      const ranked = items.map(it => [rank(it), it]).sort((x, y) => x[0][0] - y[0][0] || x[0][1] - y[0][1]);
      const byKind = {}; ranked.forEach(([r, it]) => (byKind[it.kind] ||= []).push([r, it]));
      const kinds = shuffle(Object.keys(byKind)), picked = [];
      while (picked.length < n && kinds.some(k => byKind[k].length)) for (const k of kinds) if (byKind[k].length && picked.length < n) picked.push(byKind[k].shift());
      const due = picked.filter(([r]) => r[0] === 0), rest = picked.filter(([r]) => r[0] !== 0);
      return { ...info, items: [...due, ...rest].map(([, it]) => publicItem(it)) };
    },
    async quiz_answer(itemId, answer) {
      const it = db.items.find(i => i.id === +itemId); if (!it) return { error: 'Nie ma takiego pytania.' };
      const d = it.data, res = { explanation: d.explanation || '', cites: d.cites || [] };
      let score;
      if (it.kind === 'choice') { score = answer === d.answer ? 1 : 0; res.answer = d.answer; }
      else if (it.kind === 'cloze') { score = closeEnough(String(answer || ''), d.answer) ? 1 : 0; res.answer = d.answer; }
      else if (it.kind === 'order') { const got = (answer || []).map(Number); score = got.length ? lis(got) / d.steps.length : 0;
        res.answer = d.steps.map((st, k) => ({ id: k, text: st.text, detail: st.detail || '' })); }
      else if (it.kind === 'match') { const got = Object.fromEntries(Object.entries(answer || {}).map(([k, v]) => [+k, +v]));
        score = d.pairs.filter((_, k) => got[k] === k).length / d.pairs.length; res.answer = d.pairs; }
      else if (it.kind === 'open') { const g = await gradeOpen(d, String(answer || '')); score = g.score / 100;
        Object.assign(res, { answer: d.model_answer, hit: g.hit || [], missed: g.missed || [], feedback: g.feedback || '', points: g.score }); }
      else return { error: 'Nieznany typ pytania.' };
      res.score = Math.round(score * 1000) / 1000;
      res.correct = score >= (it.kind === 'open' ? 0.7 : 1);
      const at = nowIso();
      db.attempts.push([it.id, it.topic_id, res.score, at]);
      op({ op: 'attempt', item_id: it.id, topic_id: it.topic_id, score: res.score, answer, at });
      return res;
    },
    quiz_stats() {
      return db.topics.map(t => {
        const mine = db.attempts.filter(a => a[1] === t.id), recent = mine.slice(-30).reverse();
        const lastBy = {}; mine.forEach(([iid, , s]) => { lastBy[iid] = s; });
        return { id: t.id, title: t.title, section_id: t.section_id, ready: t.sheet?.status === 'ready',
          items: t.sheet ? db.items.filter(i => i.topic_id === t.id).length : 0, answers: mine.length,
          due: Object.values(lastBy).filter(v => v < 1).length,
          accuracy: recent.length ? Math.round(100 * recent.reduce((a, x) => a + x[2], 0) / recent.length) : null,
          last: recent[0]?.[3] || null };
      });
    },
  });

  function shuffle(a) { for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; }
  function publicItem(it) {
    const d = it.data, out = { id: it.id, kind: it.kind, prompt: d.prompt || '', source: it.source };
    if (it.kind === 'choice') out.options = d.options;
    else if (it.kind === 'cloze') Object.assign(out, { before: d.before, after: d.after, hint: d.answer[0] + '…' + ` (${d.answer.length} znaków)` });
    else if (it.kind === 'order') { const steps = d.steps.map((st, k) => ({ id: k, text: st.text })); while (steps.length > 1 && steps.every((s, k) => s.id === k)) shuffle(steps); out.steps = steps; }
    else if (it.kind === 'match') Object.assign(out, { left: shuffle(d.pairs.map((p, k) => ({ id: k, text: p.left }))), right: shuffle(d.pairs.map((p, k) => ({ id: k, text: p.right }))) });
    return out;
  }
  function lis(seq) { const best = []; for (const x of seq) { let k = best.findIndex(b => b >= x); if (k < 0) k = best.length; best[k] = x; } return best.length; }
  function similarity(a, b) {           // like difflib's ratio, good enough for typo tolerance
    const m = a.length, n = b.length; if (!m || !n) return 0;
    let prev = Array.from({ length: n + 1 }, (_, j) => j);
    for (let i = 1; i <= m; i++) { const cur = [i]; for (let j = 1; j <= n; j++) cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)); prev = cur; }
    return 1 - prev[n] / Math.max(m, n);
  }
  function closeEnough(answer, expected) {
    const a = norm(answer), e = norm(expected);
    if (!a || !e) return false;
    if (a === e || similarity(a, e) >= 0.85) return true;
    const aw = a.split(' '), ew = e.split(' ');
    const pre = (x, y) => { let k = 0; while (k < Math.min(x.length, y.length) && x[k] === y[k]) k++; return k; };
    return aw.length === ew.length && aw.every((x, i) => x.length >= 4 && ew[i].length >= 4 && pre(x, ew[i]) >= Math.max(4, Math.min(x.length, ew[i].length) - 3));
  }
  async function gradeOpen(d, answer) {
    if (answer.trim().length < 3 || /^\s*(nie wiem|nwm|\?+|-+|brak)\s*[.!]*\s*$/i.test(answer))
      return { score: 0, hit: [], missed: d.key_points, feedback: 'Brak odpowiedzi.' };
    const user = `Pytanie: ${d.prompt}\nOdpowiedź wzorcowa: ${d.model_answer}\nKluczowe punkty: ${d.key_points.join('; ')}\nSprawdzone fakty: ${(d.facts || []).join(' ')}\n\nOdpowiedź ucznia: ${answer.trim().slice(0, 1500)}`;
    const r = await completeJson([{ role: 'system', content: P.GRADE_SYSTEM }, { role: 'user', content: user }], P.GRADE_SCHEMA, { maxTokens: 400 });
    r.score = Math.max(0, Math.min(100, parseInt(r.score, 10) || 0));
    return r;
  }

  // ---------- making a lesson ----------
  async function generateSheet(t) {
    const ev = (kind, data) => emit('sheet_event', t.id, kind, data);
    const t0 = Date.now(), model = current();
    const sheetId = newId();
    ev('start', { sheet_id: sheetId, model });
    t.sheet = { id: sheetId, status: 'working', markdown: '', claims: [], sources: [], stats: {}, error: '', model, created: nowIso() };
    save();
    try {
      ev('status', { text: 'Planuję arkusz', step: 1 });
      const plan = await completeJson([{ role: 'system', content: fmt(P.PLAN_SYSTEM, { today: today() }) },
        { role: 'user', content: `Temat ucznia: ${t.query}` }], P.PLAN_SCHEMA, { maxTokens: 700 });
      t.title = (plan.title || t.query).trim().slice(0, 200);
      ev('title', { title: t.title });
      ev('status', { text: 'Czytam Wikipedię', step: 2 });
      const [sources, images] = await gather(plan, t.query);
      if (!sources.length) throw new Error('Nie znalazłem żadnych źródeł (brak internetu?). Bez źródeł nie piszę arkusza.');
      ev('sources', { sources: sources.map(({ text, ...rest }) => rest), images });
      ev('status', { text: 'Piszę arkusz ze źródeł', step: 3 });
      const system = fmt(P.WRITE_SYSTEM, { lang_name: P.LANG_NAME[t.lang] || 'polsku', today: today(), depth: P.DEPTH[t.depth] || P.DEPTH.normal,
        sections: (plan.sections || []).join(', ') || 'dobierz sam', visuals: (plan.visual_ideas || []).join('; ') || 'dobierz sam' });
      const srcText = sources.map(s => `=== ŹRÓDŁO [${s.n}] ${s.title} (${s.domain}, ${s.date_kind} ${s.date || 'data nieznana'}) ===\n${s.text}`).join('\n\n');
      const imgText = images.length ? images.map(im => `img:${im.n} — ${im.label}: ${im.desc}`).join('\n') : '(brak obrazów: nie wstawiaj obrazów)';
      const user = `Temat: ${t.title}\n\nŹRÓDŁA:\n\n${srcText}\n\nOBRAZY (Wikimedia Commons), których możesz użyć:\n${imgText}\n\nNapisz arkusz do nauki tematu: ${t.title}.`;
      let buf = '', last = Date.now();
      const raw = await stream([{ role: 'system', content: system }, { role: 'user', content: user }], { temperature: 0.3, maxTokens: 4000,
        onText: x => { buf += x; if (Date.now() - last > 80) { ev('token', { text: buf }); buf = ''; last = Date.now(); } } });
      if (buf) ev('token', { text: buf });
      const md = cleanMarkdown(raw);
      const claims = extractClaims(md);
      ev('status', { text: `Arkusz gotowy do czytania. Sprawdzam ${claims.length} twierdzeń`, step: 4 });
      const checkedClaims = await verifyClaims(claims, sources, (d, n) => ev('status', { text: `Możesz już czytać. Sprawdzam twierdzenia (${d}/${n})`, step: 4 }));
      const final = resolveImages(applyVerification(md, checkedClaims), images);
      const counts = Object.fromEntries(['ok', 'fixed', 'unsure', 'unchecked'].map(k => [k, checkedClaims.filter(c => c.status === k).length]));
      const stats = { ...counts, claims: checkedClaims.length, sources: sources.length, as_of: today(), time_sensitive: !!plan.time_sensitive,
        seconds: Math.round((Date.now() - t0) / 1000), uncited: checkedClaims.filter(c => !c.cites.length).length, diagram_flags: [], images, phone: true };
      t.sheet = { id: sheetId, status: 'ready', markdown: final, sources, model, error: '', created: t.sheet.created, stats,
        claims: checkedClaims.map(c => ({ id: c.id, text: c.text, cites: c.cites, verdict: c.verdict, note: c.note, fix: c.fix, quote: c.quote, status: c.status })) };
      t.updated = nowIso();
      record(t);
      save();
      ev('done', { topic: topicView(t) });
    } catch (e) {
      t.sheet = { ...t.sheet, status: 'error', error: String(e.message || e).slice(0, 500) };
      save();
      ev('error', { text: String(e.message || e).slice(0, 300) });
    }
  }
  // a lesson made here goes to the PC as one operation; a new sheet for a PC lesson as another
  function record(t) {
    const items = db.items.filter(i => i.topic_id === t.id && i.sheet_id === t.sheet.id).map(i => ({ id: i.id, kind: i.kind, source: i.source, data: i.data }));
    const sheet = { status: t.sheet.status, markdown: t.sheet.markdown, sources: t.sheet.sources, claims: t.sheet.claims, stats: t.sheet.stats, model: t.sheet.model };
    // replaced where it was (not moved to the end): answers recorded later refer to its questions
    const o = t.id < 0
      ? { op: 'topic_new', dev: local.device, id: t.id, section_id: t.section_id, node_id: t.node_id, query: t.query, title: t.title, lang: t.lang, depth: t.depth, sheet, items, at: t.updated }
      : { op: 'sheet_new', dev: local.device, topic_id: t.id, sheet, items, at: t.updated };
    const at = ops.findIndex(x => t.id < 0 ? (x.op === 'topic_new' && x.id === t.id) : (x.op === 'sheet_new' && x.topic_id === t.id));
    if (at >= 0) ops[at] = o; else ops.push(o);
  }

  // ---------- questions (port of generate_model_questions + validation) ----------
  function facts(sheet) {
    // confirmed facts; with the light check of a phone lesson also the ones it could not check (never the doubtful)
    const pickF = ok => (sheet.claims || []).filter(c => ok.includes(c.status)).map((c, k) => ({ n: k + 1, text: plain(c.text), cites: c.cites || [] }))
      .filter(f => f.text.length > 20).slice(0, 60);
    const fs = pickF(['ok']);
    return fs.length >= 5 ? fs : pickF(['ok', 'unchecked']);
  }
  function support(option, question, fs) {
    const words = stems(option), asked = stems(question); let best = 0;
    for (const f of fs) { const s = stems(f.text); const cover = words.size ? inter(words, s) / words.size : +norm(f.text).includes(norm(option)); best = Math.max(best, cover * (1 + inter(asked, s))); }
    return best;
  }
  function validate(q, byN) {
    const used = (q.facts || []).filter(n => byN[n]).map(n => byN[n]);
    const question = (q.question || '').split(/\s+/).join(' ').trim();
    if (!used.length || question.length < 10) return null;
    const base = { prompt: question, explanation: (q.explanation || '').split(/\s+/).join(' ').trim(), cites: [...new Set(used.flatMap(f => f.cites))].sort((a, b) => a - b), facts: used.map(f => f.text) };
    if (q.type === 'choice') {
      const answer = String(q.answer || '').split(/\s+/).join(' ').trim().replace(/\.$/, '');
      const wrong = (q.wrong || []).map(o => String(o).split(/\s+/).join(' ').trim().replace(/\.$/, '')).filter(Boolean).slice(0, 3);
      const options = [answer, ...wrong];
      if (!answer || wrong.length < 3 || new Set(options.map(norm)).size < 4) return null;
      if (/wszystkie (powyższe|odpowiedzi)|żadn[aey] z powyższych|all of the above/i.test(options.join(' '))) return null;
      const sa = stems(answer); if (sa.size && [...sa].every(x => stems(question).has(x))) return null;
      const right = support(answer, question, used);
      if (right < 0.5 || wrong.some(w => support(w, question, Object.values(byN)) >= right)) return null;
      const order = shuffle([0, 1, 2, 3]);
      return { ...base, kind: 'choice', options: order.map(i => options[i]), answer: order.indexOf(0) };
    }
    if (q.type === 'open') {
      const points = (q.key_points || []).map(p => p.trim()).filter(Boolean).slice(0, 4), answer = (q.model_answer || '').split(/\s+/).join(' ').trim();
      if (points.length < 2 || answer.length < 15) return null;
      return { ...base, kind: 'open', model_answer: answer, key_points: points };
    }
    return null;
  }
  async function makeQuestions(topicId) {
    const ev = (kind, data) => emit('quiz_event', topicId, kind, data);
    const t = topicById(topicId);
    if (!t?.sheet || busy.has('quiz' + topicId)) return;
    busy.add('quiz' + topicId);
    try {
      const fs = facts(t.sheet);
      if (fs.length < 5) throw new Error('Za mało sprawdzonych faktów, żeby ułożyć pytania.');
      ev('status', { text: 'Układam pytania ze sprawdzonych faktów' });
      const [nc, no] = fs.length >= 20 ? [7, 3] : [5, 2];
      const data = await completeJson([{ role: 'system', content: fmt(P.QUIZ_SYSTEM, { lang_name: P.LANG_NAME[t.lang] || 'polsku', n_choice: nc, n_open: no }) },
        { role: 'user', content: 'FAKTY:\n' + fs.map(f => `${f.n}. ${f.text}`).join('\n') }], P.QUIZ_SCHEMA, { temperature: 0.3, maxTokens: 3500 });
      const byN = Object.fromEntries(fs.map(f => [f.n, f]));
      const raw = ['choice', 'open'].flatMap(kind => (data[kind] || []).filter(q => q && typeof q === 'object')
        .map(q => ({ ...q, type: kind, facts: q.fact_numbers || [], answer: q.correct_answer, wrong: q.wrong_answers })));
      const kept = raw.map(q => validate(q, byN)).filter(Boolean);
      const items = kept.map(d => ({ id: newId(), topic_id: t.id, sheet_id: t.sheet.id, kind: d.kind, source: 'model', data: d }));
      db.items.push(...items);
      if (t.id < 0 || t.sheet.id < 0) record(t);
      else ops.push({ op: 'items_add', dev: local.device, topic_id: t.id, items: items.map(i => ({ id: i.id, kind: i.kind, source: i.source, data: i.data })), at: nowIso() });
      save();
      busy.delete('quiz' + topicId);
      ev('done', { added: items.length });
    } catch (e) {
      busy.delete('quiz' + topicId);
      ev('error', { text: String(e.message || e).slice(0, 300) });
    }
  }

  // ---------- learning map ----------
  function clean(items, limit) {
    const out = [], seen = new Set();
    for (const x of items || []) {
      if (!x || typeof x !== 'object') continue;
      const title = String(x.title || '').split(/\s+/).join(' ').trim().slice(0, 200);
      if (!title || seen.has(title.toLowerCase())) continue;
      seen.add(title.toLowerCase());
      out.push({ title, summary: String(x.summary || '').split(/\s+/).join(' ').trim().slice(0, 400) });
    }
    return out.slice(0, limit);
  }
  async function makeMap(sectionId, goals, level) {
    const ev = (kind, data) => emit('roadmap_event', sectionId, kind, data);
    goals = goals.map(g => String(g).split(/\s+/).join(' ').trim().slice(0, 200)).filter(Boolean).slice(0, 8);
    if (!goals.length) return ev('error', { text: 'Wpisz co najmniej jeden cel.' });
    if (busy.has('map' + sectionId)) return ev('error', { text: 'Mapa już się układa.' });
    busy.add('map' + sectionId);
    try {
      const sec = sectionById(sectionId);
      if (!sec) throw new Error('Nie ma takiej sekcji.');
      level = P.LEVELS[level] ? level : 'zero';
      ev('status', { text: 'Układam etapy i lekcje' });
      const data = await completeJson([{ role: 'system', content: fmt(P.ROADMAP_SYSTEM, { section: sec.name, level: P.LEVELS[level], today: today() }) },
        { role: 'user', content: 'CELE:\n' + goals.map(g => `- ${g}`).join('\n') }], P.ROADMAP_SCHEMA, { temperature: 0.3, maxTokens: 4000 });
      const branches = (data.branches || []).filter(b => b && typeof b === 'object').slice(0, 7);
      if (!branches.length) throw new Error('Model nie ułożył mapy.');
      const keep = {};
      db.nodes.filter(n => n.section_id === sectionId && (n.topic_id || n.status)).forEach(n => { keep[n.title.toLowerCase()] = [n.topic_id, n.status]; });
      db.nodes = db.nodes.filter(n => n.section_id !== sectionId);
      const tree = branches.map((b, i) => {
        const head = { id: newId(), section_id: sectionId, parent_id: null, title: String(b.title || '').split(/\s+/).join(' ').trim().slice(0, 200) || `Etap ${i + 1}`,
          summary: String(b.goal || '').slice(0, 400), position: i, status: '', topic_id: null };
        db.nodes.push(head);
        const kids = clean(b.topics, 10).map((x, j) => { const [tid, st] = keep[x.title.toLowerCase()] || [null, ''];
          const n = { id: newId(), section_id: sectionId, parent_id: head.id, title: x.title, summary: x.summary, position: j, status: st, topic_id: tid };
          db.nodes.push(n); return { id: n.id, title: n.title, summary: n.summary, status: st, topic_id: tid, children: [] }; });
        return { id: head.id, title: head.title, summary: head.summary, children: kids };
      });
      Object.assign(sec, { goals, level });
      op({ op: 'roadmap_set', section_id: sectionId, goals, level, branches: tree });
      busy.delete('map' + sectionId);
      ev('done', {});
    } catch (e) {
      busy.delete('map' + sectionId);
      ev('error', { text: `Nie udało się ułożyć mapy: ${e.message || e}`.slice(0, 300) });
    }
  }
  async function expand(nodeId, sectionId) {
    const ev = (kind, data) => emit('roadmap_event', sectionId, kind, data);
    if (busy.has('expand' + nodeId)) return;
    busy.add('expand' + nodeId);
    try {
      const n = db.nodes.find(x => x.id === nodeId);
      if (!n || n.parent_id == null) throw new Error('Nie ma takiej lekcji.');
      const sec = sectionById(n.section_id);
      const before = db.nodes.filter(x => x.section_id === n.section_id && x.parent_id != null).map(x => x.title);
      const data = await completeJson([{ role: 'system', content: fmt(P.EXPAND_SYSTEM, { section: sec.name, node: n.title, summary: n.summary, before: before.join('; ').slice(0, 2500) }) },
        { role: 'user', content: 'Podaj lekcje.' }], P.TOPICS_SCHEMA, { temperature: 0.3, maxTokens: 1200 });
      const have = new Set(before.map(x => x.toLowerCase()));
      const start = db.nodes.filter(x => x.parent_id === nodeId).length;
      const kids = clean(data.topics, 5).filter(x => !have.has(x.title.toLowerCase())).map((x, j) => {
        const c = { id: newId(), section_id: n.section_id, parent_id: nodeId, title: x.title, summary: x.summary, position: start + j, status: '', topic_id: null };
        db.nodes.push(c); return { id: c.id, title: c.title, summary: c.summary };
      });
      op({ op: 'expand', node_id: nodeId, children: kids });
      busy.delete('expand' + nodeId);
      ev('done', { node_id: nodeId, added: kids.length });
    } catch (e) {
      busy.delete('expand' + nodeId);
      ev('error', { text: `Nie udało się rozwinąć tematu: ${e.message || e}`.slice(0, 300) });
    }
  }
  async function suggest(sectionId) {
    busy.add('suggest' + sectionId);
    try {
      const sec = sectionById(sectionId);
      let system = fmt(P.SUGGEST_SYSTEM, { section: sec.name, goals: sec.goals?.length ? ` (cele: ${sec.goals.join('; ')})` : '' });
      const have = db.topics.filter(t => t.section_id === sectionId).map(t => t.title);
      if (have.length) system += '\nUczeń ma już lekcje (nie proponuj ich ani bardzo podobnych): ' + have.join('; ').slice(0, 1500);
      const data = await completeJson([{ role: 'system', content: system }, { role: 'user', content: 'Podaj tematy.' }], P.TOPICS_SCHEMA, { temperature: 0.5, maxTokens: 1200 });
      sec.suggestions = clean(data.topics, 8);
      op({ op: 'suggestions', section_id: sectionId, items: sec.suggestions });
      busy.delete('suggest' + sectionId);
      emit('roadmap_event', sectionId, 'suggestions', {});
    } catch (e) {
      busy.delete('suggest' + sectionId);
      emit('roadmap_event', sectionId, 'suggestions', { error: String(e.message || e) });
    }
  }

  // a lesson still "working" was cut off when the app closed: say so, like the PC does at start
  db.topics.forEach(t => { if (t.sheet?.status === 'working') Object.assign(t.sheet, { status: 'error', error: 'Przerwane, bo aplikacja została zamknięta. Kliknij Odśwież, żeby zrobić arkusz od nowa.' }); });
  window.KoroOffline = { pending: () => ops.length, syncedAt: () => db.at || '' };
})();
