// Markdown -> safe HTML: headings, lists, tables (marked), formulas (KaTeX), citations [n] as small links,
// verification marks (<mark>), Mermaid diagrams (drawn after the text is complete, repaired once by the model
// when the syntax is wrong).
'use strict';

const Render = (() => {
  marked.setOptions({ gfm: true, breaks: false });
  // Mermaid is 5.7 MB: loaded only when a lesson really has a diagram, so the app starts without a freeze
  let mermaidReady = null;
  const loadMermaid = () => mermaidReady ||= new Promise((ok, fail) => {
    const sc = document.createElement('script');
    sc.src = 'vendor/mermaid.min.js';
    sc.onload = () => { initMermaid(); ok(); };
    sc.onerror = () => { mermaidReady = null; fail(new Error('mermaid')); };
    document.head.append(sc);
  });
  const initMermaid = () => mermaid.initialize({
    startOnLoad: false, theme: 'base', securityLevel: 'strict', htmlLabels: false,
    flowchart: { htmlLabels: false, curve: 'basis', padding: 14 }, fontFamily: 'Segoe UI Variable Text, Segoe UI, sans-serif',
    themeVariables: {
      darkMode: true, background: '#1b1b1b', fontSize: '15px',
      primaryColor: '#2c2c2c', primaryTextColor: '#ececec', primaryBorderColor: '#5c5c5c',
      secondaryColor: '#333333', tertiaryColor: '#262626', lineColor: '#8a8a8a', textColor: '#d8d8d8',
      mainBkg: '#2c2c2c', nodeBorder: '#5c5c5c', clusterBkg: '#222222', clusterBorder: '#444444',
      edgeLabelBackground: '#1b1b1b', titleColor: '#ececec',
      cScale0: '#3a3a3a', cScale1: '#333333', cScale2: '#2d2d2d', cScale3: '#3f3f3f', cScale4: '#363636',
      cScale5: '#303030', cScale6: '#3b3b3b', cScale7: '#343434',
      cScaleInv0: '#5c5c5c', cScaleInv1: '#5c5c5c', cScaleInv2: '#5c5c5c', cScaleInv3: '#5c5c5c',
      cScaleInv4: '#5c5c5c', cScaleInv5: '#5c5c5c', cScaleInv6: '#5c5c5c', cScaleInv7: '#5c5c5c',
      cScaleLabel0: '#ececec', cScaleLabel1: '#ececec', cScaleLabel2: '#ececec', cScaleLabel3: '#ececec',
      cScaleLabel4: '#ececec', cScaleLabel5: '#ececec', cScaleLabel6: '#ececec', cScaleLabel7: '#ececec',
    },
  });

  // Formulas are taken out before markdown runs (markdown would eat the backslashes), drawn with KaTeX, put back.
  function protectMath(md, store) {
    const keep = (tex, display) => {
      store.push(katex.renderToString(tex, { displayMode: display, throwOnError: false, output: 'html' }));
      return `@@MATH${store.length - 1}@@`;
    };
    return md
      .replace(/\$\$([\s\S]+?)\$\$/g, (_, tex) => keep(tex.trim(), true))
      .replace(/(^|[^\\$\w])\$(?![\s\d])([^\n$]+?)(?<!\s)\$(?!\w)/g, (_, pre, tex) => pre + keep(tex, false));
  }

  const cite = text => text.replace(/[ \t]*\[(\d{1,2})\](?!\()/g, '<sup class="cite"><a data-n="$1">$1</a></sup>');

  function citations(md) {
    // outside code blocks only; [1][3] -> two small links
    return md.split(/(```[\s\S]*?(?:```|$))/g).map((part, i) => i % 2 ? part : cite(part)).join('');
  }

  const inline = text => marked.parseInline(cite(text || ''));
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  // ```flow: "Title | description" boxes, "-> label" arrows between them; tint goes from blue-grey to green-grey
  function flowHtml(body) {
    const items = [];
    for (const raw of body.split('\n')) {
      const line = raw.trim();
      if (!line) continue;
      if (line.startsWith('->')) { items.push({ arrow: line.slice(2).trim() }); continue; }
      const [title, ...rest] = line.split('|');
      items.push({ title: title.trim(), desc: rest.join('|').trim() });
    }
    const boxes = items.filter(x => !('arrow' in x));
    let out = '<div class="flow">', k = 0, prevBox = false;
    for (const it of items) {
      if ('arrow' in it) {
        out += `<div class="flow-arrow"><span>↓</span>${it.arrow ? `<em>${inline(it.arrow)}</em>` : ''}</div>`;
        prevBox = false;
        continue;
      }
      if (prevBox) out += '<div class="flow-arrow"><span>↓</span></div>';
      const tone = boxes.length > 1 ? Math.round((k / (boxes.length - 1)) * 3) : 0;
      out += `<div class="flow-box tone${tone}"><div class="flow-title">${inline(it.title)}</div>` +
             (it.desc ? `<div class="flow-desc">${inline(it.desc)}</div>` : '') + '</div>';
      k++; prevBox = true;
    }
    return out + '</div>';
  }

  // ```cards: "[Badge] Title", a description line, "- bullets", "img: url", cards split by "---"
  function cardsHtml(body, images) {
    const cards = body.split(/\n\s*---+\s*\n/);
    let out = '<div class="cards">';
    cards.forEach((card, idx) => {
      let badge = '', title = '', img = '', desc = [], bullets = [];
      for (const raw of card.split('\n')) {
        const line = raw.trim();
        if (!line) continue;
        let m;
        if (!title && (m = line.match(/^\[([^\]]{1,40})\]\s*(.*)$/)) && !/^\d+$/.test(m[1])) { badge = m[1]; title = m[2]; }
        else if ((m = line.match(/^img:\s*(\S+)$/i))) img = imageUrl(m[1], images);
        else if (/^[-*+]\s+/.test(line)) bullets.push(line.replace(/^[-*+]\s+/, ''));
        else if (!title) title = line.replace(/^#+\s*/, '').replace(/^\*\*(.*)\*\*$/, '$1');
        else desc.push(line);
      }
      out += `<div class="card${img ? ' with-img' : ''}">` +
        (img ? `<img class="card-img" src="${esc(img)}" alt="" loading="lazy">` : '') + '<div class="card-body">' +
        (badge ? `<span class="badge b${idx % 5}">${esc(badge)}</span>` : '') +
        (title ? `<div class="card-title">${inline(title)}</div>` : '') +
        (desc.length ? `<div class="card-desc">${inline(desc.join(' '))}</div>` : '') +
        (bullets.length ? '<ul>' + bullets.map(b => `<li>${inline(b)}</li>`).join('') + '</ul>' : '') +
        '</div></div>';
    });
    return out + '</div>';
  }

  // while the sheet is being written the model writes img:N; the finished sheet has real URLs
  function imageUrl(ref, images) {
    const m = String(ref).match(/^img:?\s*(\d+)$/i) || String(ref).match(/^(\d+)$/);
    const url = m ? (images || []).find(im => im.n === +m[1])?.url || '' : /^https:\/\//.test(ref) ? ref : '';
    return isPhoto(url) ? url : '';
  }

  // only photographs of real things; downloaded schemes and charts (SVG/PNG) are left out, Koro draws its own
  function isPhoto(url) { return /\.(jpe?g|webp)$/i.test(String(url).split('?')[0]); }

  function toHtml(md, images) {
    const math = [], blocks = [];
    let text = protectMath(md || '', math);
    // the app's own boxes: taken out, drawn as HTML, put back after markdown
    text = text.replace(/```(flow|cards)[ \t]*\n([\s\S]*?)(?:```|$)/g, (_, kind, body) => {
      blocks.push(kind === 'flow' ? flowHtml(body) : cardsHtml(body, images));
      return `\n\n@@BLOCK${blocks.length - 1}@@\n\n`;
    });
    text = text.replace(/!\[([^\]]*)\]\((img:\s*\d+)\)/g, (_, alt, ref) => {
      const url = imageUrl(ref.replace(/\s/g, ''), images);
      return url ? `![${alt}](${url})` : '';
    });
    text = text.replace(/!\[([^\]]*)\]\((https:\/\/[^)\s]+)\)/g, (all, alt, url) => isPhoto(url) ? all : '');
    text = citations(text);
    let html = marked.parse(text);
    html = html.replace(/<p>@@BLOCK(\d+)@@<\/p>|@@BLOCK(\d+)@@/g, (_, a, b) => blocks[+(a ?? b)] || '');
    html = html.replace(/@@MATH(\d+)@@/g, (_, i) => math[+i] || '');
    return DOMPurify.sanitize(html, { ADD_ATTR: ['data-n', 'data-note', 'loading'], ADD_TAGS: ['mark'] });
  }

  function decorate(root, { drawDiagrams }) {
    root.querySelectorAll('table').forEach(t => {
      if (t.parentElement.classList.contains('table-wrap')) return;
      const wrap = document.createElement('div');
      wrap.className = 'table-wrap';
      t.replaceWith(wrap);
      wrap.appendChild(t);
    });
    root.querySelectorAll('pre > code.language-mermaid').forEach(code => {
      const box = document.createElement('div');
      box.className = 'diagram pending';
      box.dataset.code = code.textContent;
      box.textContent = drawDiagrams ? 'Rysuję diagram…' : 'Diagram pojawi się po napisaniu arkusza…';
      code.parentElement.replaceWith(box);
    });
    root.querySelectorAll('a[href]').forEach(a => { a.target = '_blank'; a.rel = 'noopener'; });
    // a picture alone in its paragraph becomes a figure with its caption (alt text) and the source
    root.querySelectorAll('p > img').forEach(img => {
      const p = img.parentElement;
      if (p.textContent.trim()) return;
      const fig = document.createElement('figure');
      fig.className = 'pic';
      const cap = document.createElement('figcaption');
      cap.textContent = img.alt || '';
      const src = document.createElement('span');
      src.textContent = ' · Wikimedia Commons';
      cap.append(src);
      img.loading = 'lazy';
      img.onerror = () => fig.remove();
      fig.append(img.cloneNode(), cap);
      fig.querySelector('img').onerror = () => fig.remove();
      p.replaceWith(fig);
    });
  }

  let seq = 0;
  async function tryDraw(code) {
    const id = `mmd-${Date.now()}-${seq++}`;
    try {
      await loadMermaid();
      await mermaid.parse(code);
      const { svg } = await mermaid.render(id, code);
      return svg;
    } catch (e) {
      document.getElementById('d' + id)?.remove();   // mermaid leaves an error box behind
      return null;
    }
  }

  // Draws every diagram; returns a list of {from, to} code repairs so the caller can save them.
  async function drawDiagrams(root, fixer) {
    const repairs = [];
    for (const box of root.querySelectorAll('.diagram.pending')) {
      const code = box.dataset.code;
      let svg = await tryDraw(code);
      if (!svg && fixer) {
        box.textContent = 'Poprawiam diagram…';
        const fixed = await fixer(code);
        if (fixed) {
          svg = await tryDraw(fixed);
          if (svg) repairs.push({ from: code, to: fixed });
        }
      }
      box.classList.remove('pending');
      if (svg) {
        box.innerHTML = DOMPurify.sanitize(svg, { USE_PROFILES: { svg: true, svgFilters: true, html: true }, ADD_TAGS: ['foreignObject'] });
      } else {
        box.classList.add('failed');
        box.innerHTML = '';
        const note = document.createElement('div');
        note.textContent = 'Nie udało się narysować diagramu. Jego treść:';
        const pre = document.createElement('pre');
        pre.textContent = code;
        box.append(note, pre);
      }
    }
    return repairs;
  }

  return { toHtml, decorate, drawDiagrams };
})();
