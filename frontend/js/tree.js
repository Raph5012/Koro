'use strict';
// Koro's growing tree: shown while a lesson or a learning map is being made. The trunk grows first,
// branches sprout as the work goes on, leaves light up at the end. Drawn once per call, animated by CSS.

const Tree = (() => {
  function rng(seed) {                      // small deterministic random, so a topic always grows the same tree
    let s = seed >>> 0 || 1;
    return () => ((s = Math.imul(s ^ (s >>> 15), 2246822507) ^ Math.imul(s ^ (s >>> 13), 3266489909)) >>> 0) / 4294967296;
  }

  function hash(text) {
    let h = 2166136261;
    for (const c of String(text || 'branchwise')) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
    return h >>> 0;
  }

  // returns the SVG markup: branches as paths (depth in class), leaves as circles
  function build(seed) {
    const rand = rng(seed);
    const parts = [], leaves = [];
    let order = 0;
    function branch(x, y, angle, len, width, depth) {
      const a = angle * Math.PI / 180;
      const x2 = x + Math.sin(a) * len, y2 = y - Math.cos(a) * len;
      const bend = (rand() - .5) * len * .35;
      const cx = (x + x2) / 2 + Math.cos(a) * bend, cy = (y + y2) / 2 + Math.sin(a) * bend;
      parts.push(`<path class="br d${Math.min(depth, 6)}" style="--o:${order++};--w:${width.toFixed(2)}" pathLength="1" d="M${x.toFixed(1)} ${y.toFixed(1)} Q${cx.toFixed(1)} ${cy.toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)}"/>`);
      if (depth >= 6 || len < 9) {
        leaves.push({ x: x2, y: y2, r: 2.2 + rand() * 2.6 });
        if (rand() < .6) leaves.push({ x: x2 + (rand() - .5) * 10, y: y2 + (rand() - .5) * 10, r: 1.4 + rand() * 1.8 });
        return;
      }
      const n = depth < 2 ? 2 + (rand() < .5 ? 1 : 0) : 2;
      for (let i = 0; i < n; i++) {
        const spread = 16 + rand() * 22;
        const dir = n === 3 ? (i - 1) * spread : (i ? 1 : -1) * spread;
        branch(x2, y2, angle + dir + (rand() - .5) * 10, len * (.68 + rand() * .14), width * .68, depth + 1);
      }
    }
    branch(150, 228, (rand() - .5) * 6, 62, 7, 0);
    const leafSvg = leaves.map((l, i) =>
      `<circle class="leaf" style="--o:${i % 40}" cx="${l.x.toFixed(1)}" cy="${l.y.toFixed(1)}" r="${l.r.toFixed(1)}"/>`).join('');
    const motes = Array.from({ length: 14 }, (_, i) =>
      `<circle class="mote" style="--o:${i};--x:${(20 + rand() * 260).toFixed(0)}px;--t:${(5 + rand() * 6).toFixed(1)}s" cx="0" cy="235" r="${(0.8 + rand() * 1.4).toFixed(1)}"/>`).join('');
    return `<svg class="tree-svg" viewBox="0 0 300 240" aria-hidden="true">
      <defs><radialGradient id="tglow"><stop offset="0" stop-color="var(--leaf)" stop-opacity=".35"/><stop offset="1" stop-color="var(--leaf)" stop-opacity="0"/></radialGradient></defs>
      <ellipse class="glow" cx="150" cy="110" rx="140" ry="100" fill="url(#tglow)"/>
      <path class="ground" pathLength="1" d="M40 229 Q150 222 260 229"/>
      <g class="sway">${parts.join('')}${leafSvg}</g>${motes}</svg>`;
  }

  // mount a tree in el; stage 1..4 grows it further (plan, sources, writing, checking)
  function mount(el, { seed, color, title, text } = {}) {
    el.innerHTML = `<div class="tree-box s0" style="--leaf:${color || '#ffffff'}">${build(hash(seed))}
      <div class="tree-title"></div><div class="tree-text"></div></div>`;
    const box = el.firstElementChild;
    const api = {
      stage(n) { box.className = 'tree-box s' + Math.max(0, Math.min(4, n)); },
      text(t) {
        const tt = box.querySelector('.tree-text');
        if (tt.textContent === t) return;
        tt.classList.remove('swap'); void tt.offsetWidth; tt.classList.add('swap');
        tt.textContent = t || '';
      },
      title(t) { box.querySelector('.tree-title').textContent = t || ''; },
      el: box,
    };
    api.title(title); api.text(text);
    requestAnimationFrame(() => requestAnimationFrame(() => api.stage(1)));
    return api;
  }

  return { mount };
})();
