// Stand-ins for the redesign foundation's components (assets/js/components.js), with the same names and arguments,
// used by today.js and cases.js until components.js lands on this branch. Delete this file then and import from
// './components.js' instead.
import { el, readJson, saveWatch, store, todayIso, watchList } from './shared.js';

// A section's heading: a small eyebrow, the finding as a sentence, an optional line beneath, and an info mark.
function findingHead({ eyebrow, finding, sub, info, level = 2, id }) {
  const h = el('h' + level, { className: 'k-finding', textContent: finding || '' }); if (id) h.id = id;
  if (info) h.append(' ', infoPop(info, { label: 'How this is counted' }));
  return el('header', { className: 'k-head' }, eyebrow ? el('p', { className: 'k-eyebrow', textContent: eyebrow }) : null, h, sub ? el('p', { className: 'k-sub' }, sub) : null);
}

// An info mark that opens a short note on click or focus; caveats live here, not in the page's text.
let popId = 0;
function infoPop(content, { label = 'More about this figure' } = {}) {
  const id = 'kpop-' + (++popId);
  const b = el('button', { type: 'button', className: 'k-info', textContent: 'i', title: label });
  b.setAttribute('aria-label', label); b.setAttribute('aria-expanded', 'false'); b.setAttribute('aria-controls', id);
  const pop = el('span', { className: 'k-pop', id, role: 'note' }, ...(Array.isArray(content) ? content : [content])); pop.hidden = true;
  const set = (on) => { pop.hidden = !on; b.setAttribute('aria-expanded', String(on)); };
  b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); set(pop.hidden); });
  b.addEventListener('blur', () => setTimeout(() => { if (!pop.contains(document.activeElement)) set(false); }, 120));
  return el('span', { className: 'k-infowrap' }, b, pop);
}

// A record rendered as a chip: a case, a judge, an attorney, a firm. note is a short grey suffix.
function chip(kind, { id, label, href, note }) {
  const a = el(href ? 'a' : 'span', { className: 'k-chip k-chip-' + kind, textContent: label });
  if (href) a.href = href;
  if (id) a.dataset.id = id;
  return note ? el('span', { className: 'k-chipwrap' }, a, el('span', { className: 'k-chipnote', textContent: note })) : a;
}

// The first `limit` nodes, then a button that shows the rest in place.
function drawer(nodes, { limit = 5, more, tag = 'div', className = '' } = {}) {
  const box = el(tag, { className: 'k-drawer ' + className });
  const list = nodes.filter(Boolean);
  list.forEach((n, i) => { if (i >= limit) n.hidden = true; box.append(n); });
  if (list.length > limit) {
    const btn = el('button', { type: 'button', className: 'k-more', textContent: more || 'Show all ' + list.length });
    btn.addEventListener('click', () => { list.forEach((n) => { n.hidden = false; }); btn.remove(); });
    box.append(tag === 'ol' || tag === 'ul' ? el('li', { className: 'k-moreli' }, btn) : btn);
  }
  return box;
}

// A large figure with its label, its count, and where it places the subject.
function factTile({ value, unit, label, count, place, info, href, tone }) {
  const t = el(href ? 'a' : 'div', { className: 'k-tile' + (tone ? ' ' + tone : '') });
  if (href) t.href = href;
  t.append(el('span', { className: 'k-tv' }, value, unit ? el('small', { textContent: ' ' + unit }) : null),
    el('span', { className: 'k-tl', textContent: label }));
  if (count) t.append(el('span', { className: 'k-tc', textContent: count }));
  if (place) t.append(el('span', { className: 'k-tp', textContent: place }));
  if (info) t.append(infoPop(info));
  return t;
}

// Tabs: [[key, label]]; onChange(key).
function tabs({ items, active, onChange, label }) {
  const bar = el('div', { className: 'k-tabs', role: 'tablist' }); if (label) bar.setAttribute('aria-label', label);
  const btns = items.map(([k, l]) => { const b = el('button', { type: 'button', role: 'tab', textContent: l }); b.dataset.k = k; b.addEventListener('click', () => { set(k); onChange(k); }); return b; });
  const set = (k) => btns.forEach((b) => b.setAttribute('aria-selected', String(b.dataset.k === k)));
  bar.append(...btns); set(active);
  return { el: bar, set };
}

// The follow store (foundation's assets/js/follow.js): cases in edla-watch, the rest in edla-follow.
const KINDS = ['judge', 'attorney', 'firm'];
const fstore = () => { const o = readJson('edla-follow', {}); KINDS.forEach((k) => { if (!Array.isArray(o[k])) o[k] = []; }); return o; };
const follows = (kind) => (kind === 'case' ? watchList().map((w) => ({ id: w.case, added: w.added, seen: w.seen })) : fstore()[kind] || []);
const isFollowed = (kind, id) => follows(kind).some((x) => x.id === id);
function toggleFollow(kind, id, seen) {
  if (kind === 'case') { const w = watchList(); const i = w.findIndex((x) => x.case === id); if (i >= 0) w.splice(i, 1); else w.unshift({ case: id, added: todayIso(), seen }); saveWatch(w); return i < 0; }
  const o = fstore(); const i = o[kind].findIndex((x) => x.id === id);
  if (i >= 0) o[kind].splice(i, 1); else o[kind].unshift({ id, added: todayIso(), seen: seen || '' });
  store.set('edla-follow', JSON.stringify(o)); return i < 0;
}
function markFollowSeen(kind, id, stamp) {
  if (!stamp) return;
  if (kind === 'case') { const w = watchList(); const x = w.find((y) => y.case === id); if (x && stamp > (x.seen || '')) { x.seen = stamp; saveWatch(w); } return; }
  const o = fstore(); const x = o[kind].find((y) => y.id === id); if (x && stamp > (x.seen || '')) { x.seen = stamp; store.set('edla-follow', JSON.stringify(o)); }
}

// One measure across the judges: a dot each on one line, the subject's dot large and labelled, the median ticked.
// rows: [{code, name, v, few}]; a figure resting on too few rulings (few) is an open dot.
function stripChart(rows, { subject, fmt = (v) => String(v), label = '', lowFirst = false } = {}) {
  const R = rows.filter((r) => r.v != null && Number.isFinite(r.v));
  const box = el('div', { className: 'k-strip' }); if (!R.length) return box;
  const vs = R.map((r) => r.v); let lo = Math.min(...vs); let hi = Math.max(...vs); if (hi === lo) { hi += 1; lo -= 1; }
  const pos = (v) => { const t = (v - lo) / (hi - lo); return ((lowFirst ? 1 - t : t) * 100).toFixed(2) + '%'; };
  const sorted = vs.slice().sort((a, b) => a - b); const med = sorted.length % 2 ? sorted[(sorted.length - 1) / 2] : (sorted[sorted.length / 2 - 1] + sorted[sorted.length / 2]) / 2;
  const line = el('div', { className: 'k-strip-line' });
  line.setAttribute('role', 'img'); line.setAttribute('aria-label', label);
  const m = el('i', { className: 'k-strip-med', title: 'Median judge: ' + fmt(med) }); m.style.left = pos(med); line.append(m);
  R.slice().sort((a, b) => (a.code === subject) - (b.code === subject)).forEach((r) => {
    const d = el('i', { className: 'k-strip-dot' + (r.code === subject ? ' me' : '') + (r.few ? ' few' : ''), title: r.name + ': ' + fmt(r.v) });
    d.style.left = pos(r.v); line.append(d);
  });
  const me = R.find((r) => r.code === subject);
  box.append(line, el('div', { className: 'k-strip-ends' }, el('span', { textContent: fmt(lowFirst ? hi : lo) }), el('span', { textContent: fmt(lowFirst ? lo : hi) })));
  if (me) { const tag = el('span', { className: 'k-strip-tag', textContent: fmt(me.v) }); tag.style.left = pos(me.v); line.append(tag); }
  return box;
}

export { stripChart, follows, isFollowed, markFollowSeen, toggleFollow, chip, drawer, factTile, findingHead, infoPop, tabs };
