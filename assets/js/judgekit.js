// Stand-ins for the redesign foundation's components (assets/js/components.js), with the same names and arguments, so
// the judge pages can switch to the foundation's versions by changing one import. Remove this file once
// components.js is on the branch: findingHead, infoPop, drawer, tabs, factTile, stripChart, stripStack.
import { el, judgeHref } from './shared.js';

// A section heading: small eyebrow, the finding as a sentence, a line under it, and an info mark for the caveat.
function findingHead({ eyebrow, finding, sub, info, level = 2, id }) {
  const h = el('h' + level, { className: 'jk-finding', textContent: finding || '' }); if (id) h.id = id;
  if (info) h.append(' ', infoPop(info));
  return el('header', { className: 'jk-head' }, eyebrow ? el('p', { className: 'jk-eyebrow', textContent: eyebrow }) : null, h, sub ? el('p', { className: 'jk-sub', textContent: sub }) : null);
}

// An "i" mark that opens a short note on click or keyboard; closes on a second click, Escape, or a click elsewhere.
let openPop = null;
function infoPop(content, { label = 'About this figure' } = {}) {
  const wrap = el('span', { className: 'jk-info' });
  const btn = el('button', { type: 'button', className: 'jk-info-btn', textContent: 'i', title: label });
  btn.setAttribute('aria-label', label); btn.setAttribute('aria-expanded', 'false');
  const pop = el('span', { className: 'jk-pop', hidden: true });
  pop.setAttribute('role', 'note');
  pop.append(...(Array.isArray(content) ? content : [content]));
  const set = (on) => { pop.hidden = !on; btn.setAttribute('aria-expanded', String(on)); if (on) { if (openPop && openPop !== set) openPop(false); openPop = set; } else if (openPop === set) openPop = null; };
  btn.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); set(pop.hidden); });
  wrap.append(btn, pop);
  return wrap;
}
document.addEventListener('click', (e) => { if (openPop && !e.target.closest('.jk-info')) openPop(false); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && openPop) openPop(false); });

// The first `limit` nodes, then a button that shows the rest ("Show all 23").
function drawer(nodes, { limit = 5, more, tag = 'div', className = '' } = {}) {
  const inner = el(tag, { className }); const box = el('div', { className: 'jk-drawer' }, inner);
  const list = nodes.filter(Boolean);
  list.forEach((n, i) => { if (i >= limit) n.hidden = true; inner.append(n); });
  if (list.length > limit) {
    const label = more || 'Show all ' + list.length;
    const b = el('button', { type: 'button', className: 'jk-more', textContent: label });
    b.setAttribute('aria-expanded', 'false');
    b.addEventListener('click', () => { const open = b.getAttribute('aria-expanded') !== 'true'; list.forEach((n, i) => { if (i >= limit) n.hidden = !open; });
      b.setAttribute('aria-expanded', String(open)); b.textContent = open ? 'Show fewer' : label; });
    box.append(b);
  }
  return box;
}

// Tab row. items: [[key, label]]. Returns {el, set(key)}; onChange(key) runs on a click or an arrow key.
function tabs({ items, active, onChange, label }) {
  const row = el('div', { className: 'jk-tabs' }); row.setAttribute('role', 'tablist'); if (label) row.setAttribute('aria-label', label);
  const btns = items.map(([k, l]) => { const b = el('button', { type: 'button', className: 'jk-tab', textContent: l, id: 'tab-' + k });
    b.setAttribute('role', 'tab'); b.dataset.k = k; b.addEventListener('click', () => { set(k); if (onChange) onChange(k); }); return b; });
  const set = (k) => btns.forEach((b) => { const on = b.dataset.k === k; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; });
  row.addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    const i = btns.findIndex((b) => b.getAttribute('aria-selected') === 'true'); const n = btns[(i + (e.key === 'ArrowRight' ? 1 : btns.length - 1)) % btns.length];
    n.focus(); n.click();
  });
  row.append(...btns); set(active);
  return { el: row, set };
}

// One figure: value and unit large, a label, its count, the judge's place, and an info mark.
function factTile({ value, unit, label, count, place, info, href }) {
  const node = el(href ? 'a' : 'div', { className: 'jk-tile' }); if (href) node.href = href;
  // el() drops a null child; the native append prints it, so filter first.
  node.append(...[el('span', { className: 'jk-tv' }, value, unit ? el('small', { textContent: unit }) : null),
    el('span', { className: 'jk-tl', textContent: label }),
    place ? el('span', { className: 'jk-tp', textContent: place }) : null,
    count ? el('span', { className: 'jk-tc', textContent: count }) : null].filter(Boolean));
  if (info) node.append(infoPop(info));
  return node;
}

// One measure as a track with a dot per judge: the subject large and blue, the median judge as a tick, a figure resting
// on fewer than five rulings in outline. A dot opens that judge's page.
function stripChart(rows, { subject, fmt, label, lowFirst }) {
  const v = rows.filter((r) => r.v != null);
  const lo = Math.min(0, ...v.map((r) => r.v)); const hi = Math.max(...v.map((r) => r.v), lo + 1e-9);
  const pos = (x) => ((x - lo) / (hi - lo)) * 100;
  const track = el('div', { className: 'jk-track' + (lowFirst ? ' low' : '') }); track.setAttribute('role', 'img');
  const me = rows.find((r) => r.code === subject);
  track.setAttribute('aria-label', label + (me && me.v != null ? ': ' + fmt(me.v) : ''));
  track.append(el('span', { className: 'jk-base' }));
  const solid = v.filter((r) => !r.few).map((r) => r.v).sort((a, b) => a - b);
  if (solid.length) { const m = solid.length % 2 ? solid[(solid.length - 1) / 2] : (solid[solid.length / 2 - 1] + solid[solid.length / 2]) / 2;
    const t = el('span', { className: 'jk-med' }); t.style.left = pos(m) + '%'; t.dataset.tip = 'Median judge: ' + fmt(m); track.append(t); }
  v.slice().sort((a, b) => (a.code === subject) - (b.code === subject)).forEach((r) => {
    const a = el('a', { className: 'jk-dot' + (r.code === subject ? ' me' : '') + (r.few ? ' few' : ''), href: judgeHref(r.code) });
    a.style.left = pos(r.v) + '%'; a.dataset.tip = 'Judge ' + r.name + ': ' + fmt(r.v) + (r.few ? '\nFewer than 5 rulings behind this figure' : '');
    a.setAttribute('aria-label', 'Judge ' + r.name + ', ' + fmt(r.v));
    if (r.code !== subject) a.tabIndex = -1;
    track.append(a);
  });
  return track;
}

// One row per measure: label, the strip, the subject's figure and place. measures: [{label, rows, fmt, lowFirst, info,
// value, place, href}].
function stripStack(measures, subject) {
  return el('div', { className: 'jk-stack' }, ...measures.map((m) => el('div', { className: 'jk-srow' },
    el('span', { className: 'jk-sl' }, m.href ? el('a', { href: m.href, textContent: m.label }) : m.label, m.info ? infoPop(m.info) : null),
    stripChart(m.rows, { subject, fmt: m.fmt, label: m.label, lowFirst: m.lowFirst }),
    el('span', { className: 'jk-sv' }, el('b', { className: m.few ? 'few' : '', textContent: m.value }), el('small', { textContent: m.place || '' })))));
}

export { drawer, factTile, findingHead, infoPop, stripChart, stripStack, tabs };
