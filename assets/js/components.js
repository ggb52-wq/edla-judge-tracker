// Shared components of the redesign (Dec. 19, 2026). Every page module builds from these, so the site reads as one
// system: a finding stated as a sentence, entity chips with hover cards, caveats behind an info mark, lists that stop
// at five rows with a drawer for the rest, tabs, fact tiles, and the strip chart that places one judge among the 16.
// Styles: assets/foundation.css. Nothing here reads the data files; page modules pass in what to show.
import { el, median, tipHide, tipShow } from './shared.js';
import { followStar } from './follow.js';

let uid = 0; const nextId = (p) => p + '-' + (uid += 1);

// ------------------------------------------------------------ finding header
// The heading of a section: a small sentence-case label above, the finding as a large plain sentence, a line below.
// finding may be a string or nodes (a <b> inside marks the figure). info adds the info mark beside the label.
function findingHead({ eyebrow, finding, sub, info, level = 2, id } = {}) {
  const h = el('h' + level, { className: 'fd-finding', id: id || '' }); h.append(...[].concat(finding || []));
  const top = eyebrow || info ? el('div', { className: 'fd-eyebrow' }, eyebrow ? el('span', { textContent: eyebrow }) : null, info ? infoPop(info) : null) : null;
  return el('header', { className: 'fd' }, top, h, sub ? el('p', { className: 'fd-sub' }, sub) : null);
}

// ------------------------------------------------------------ info popover
// A small "i" that opens the caveats and definitions a figure rests on. content: text, a node, or a list of either.
const pop = el('div', { className: 'pop', id: 'pop', hidden: true }); pop.setAttribute('role', 'dialog');
document.body.append(pop);
let popFrom = null;
function placeFloat(box, anchor, gap = 8) {
  const a = anchor.getBoundingClientRect(); const r = box.getBoundingClientRect();
  let L = Math.min(Math.max(8, a.left + a.width / 2 - r.width / 2), innerWidth - r.width - 8);
  let T = a.bottom + gap; if (T + r.height > innerHeight - 8 && a.top - r.height - gap > 8) T = a.top - r.height - gap;
  box.style.left = L + scrollX + 'px'; box.style.top = T + scrollY + 'px';
}
function popClose() { if (!popFrom) return; popFrom.setAttribute('aria-expanded', 'false'); pop.hidden = true; popFrom = null; }
function infoPop(content, { label = 'About this figure' } = {}) {
  const b = el('button', { type: 'button', className: 'info', title: label }); b.setAttribute('aria-label', label); b.setAttribute('aria-expanded', 'false');
  b.append(el('span', { textContent: 'i' }));
  b.addEventListener('click', (e) => {
    e.stopPropagation();
    if (popFrom === b) { popClose(); return; }
    popClose();
    const parts = [].concat(content).filter((x) => x != null && x !== '');
    pop.replaceChildren(...parts.map((p) => (typeof p === 'string' ? el('p', { textContent: p }) : p)));
    pop.setAttribute('aria-label', label); pop.hidden = false; popFrom = b; b.setAttribute('aria-expanded', 'true');
    placeFloat(pop, b);
  });
  return b;
}
document.addEventListener('click', (e) => { if (popFrom && !pop.contains(e.target)) popClose(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && popFrom) { const b = popFrom; popClose(); b.focus(); } });
addEventListener('resize', popClose);

// ------------------------------------------------------------ entity chips and hover cards
// chip('judge', { id: 'BSL', label: 'Judge Long', href }) renders a link; hovering or focusing it for a moment opens a
// card with up to three facts from the provider registered for its kind. Kinds: judge, magistrate, case, attorney,
// firm, party. A kind without a provider is a plain chip.
const CARDS = {};
const registerCard = (kind, fn) => { CARDS[kind] = fn; };
const FOLLOWABLE = ['case', 'judge', 'attorney', 'firm'];  // the kinds follow.js keeps
const CASE_NO = /^\d:\d\d-[a-z]{2}-\d+(?:-[A-Z]+)*$/;
const INITIAL = { judge: 'J', magistrate: 'M', case: '#', attorney: 'A', firm: 'F', party: 'P' };
function chip(kind, { id, label, href, note } = {}) {
  const n = el(href ? 'a' : 'span', { className: 'chip chip-' + kind });
  if (href) n.href = href;
  n.dataset.chip = kind; n.dataset.id = id == null ? '' : String(id);
  // A kind without an initial ('tag', for a nature of suit or a date) is a plain chip; only a case number is set in mono.
  const text = label || id || '';
  if (INITIAL[kind]) n.append(el('i', { className: 'chip-k', textContent: INITIAL[kind] }));
  n.append(el(CASE_NO.test(text) ? 'code' : 'span', { className: 'chip-l', textContent: text }));
  if (note) n.append(el('span', { className: 'chip-n', textContent: note }));
  return n;
}
const card = el('div', { className: 'hcard', id: 'hcard', hidden: true }); card.setAttribute('role', 'tooltip');
document.body.append(card);
let cardFrom = null; let cardTimer = 0; let hideTimer = 0;
function cardShow(c) {
  const fn = CARDS[c.dataset.chip]; if (!fn) return;
  let d = null; try { d = fn(c.dataset.id); } catch (e) { d = null; }
  if (!d) return;
  const facts = (d.facts || []).filter((f) => f && f[1] != null && f[1] !== '').slice(0, 3);
  card.replaceChildren(...[
    el('div', { className: 'hc-k', textContent: d.kicker || '' }),
    el('div', { className: 'hc-t', textContent: d.title || '' }),
    facts.length ? el('dl', { className: 'hc-f' }, ...facts.map(([k, v]) => el('div', {}, el('dt', { textContent: k }), el('dd', {}, v)))) : null,
    el('div', { className: 'hc-foot' }, d.href || c.getAttribute('href') ? el('a', { className: 'hc-go', href: d.href || c.getAttribute('href'), textContent: d.cta || 'Open' }) : null,
      FOLLOWABLE.includes(c.dataset.chip) && c.dataset.id ? followStar(c.dataset.chip, c.dataset.id, { label: d.title }) : null)].filter(Boolean));
  card.hidden = false; cardFrom = c; c.setAttribute('aria-describedby', 'hcard');
  placeFloat(card, c, 6);
}
function cardHide() { clearTimeout(cardTimer); if (cardFrom) cardFrom.removeAttribute('aria-describedby'); card.hidden = true; cardFrom = null; }
const want = (c) => { clearTimeout(hideTimer); if (cardFrom === c) return; clearTimeout(cardTimer); cardTimer = setTimeout(() => { cardHide(); cardShow(c); }, 280); };
const leave = () => { clearTimeout(cardTimer); hideTimer = setTimeout(cardHide, 160); };
document.addEventListener('pointerover', (e) => {
  if (e.pointerType !== 'mouse') return;
  const c = e.target.closest && e.target.closest('[data-chip]');
  if (c) want(c); else if (e.target.closest && e.target.closest('#hcard')) clearTimeout(hideTimer); else if (cardFrom || cardTimer) leave();
});
document.addEventListener('focusin', (e) => { const c = e.target.closest && e.target.closest('[data-chip]'); if (c) want(c); else if (!card.contains(e.target)) cardHide(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') cardHide(); });
addEventListener('scroll', () => { if (cardFrom) cardHide(); }, { passive: true });
addEventListener('hashchange', cardHide);

// ------------------------------------------------------------ drawer
// A list that shows its first five rows and keeps the rest behind "Show all". nodes are <li> elements (or any nodes,
// wrapped in <li>). more(n) words the button; the default is "Show all 23".
function drawer(nodes, { limit = 5, more, tag = 'ol', className = '' } = {}) {
  const items = nodes.map((n) => (n.tagName === 'LI' ? n : el('li', {}, n)));
  const list = el(tag, { className: 'drawer-list ' + className });
  const box = el('div', { className: 'drawer' }, list);
  list.append(...items.slice(0, limit));
  if (items.length > limit) {
    const rest = items.slice(limit); const b = el('button', { type: 'button', className: 'drawer-more' });
    const word = () => (open ? 'Show fewer' : more ? more(items.length) : 'Show all ' + items.length.toLocaleString('en-US'));
    let open = false; b.textContent = word(); b.setAttribute('aria-expanded', 'false');
    b.addEventListener('click', () => {
      open = !open; b.setAttribute('aria-expanded', String(open)); b.textContent = word();
      if (open) { list.append(...rest); rest[0].classList.add('drawer-first'); box.classList.add('open'); } else { rest.forEach((r) => r.remove()); box.classList.remove('open'); }
    });
    box.append(b);
  }
  return box;
}

// ------------------------------------------------------------ tabs
// tabs({ items: [['rulings', 'Rulings'], ['pace', 'Pace']], active, onChange }) returns { el, set }. Arrow keys move
// between tabs (the WAI-ARIA tabs pattern, automatic activation); onChange(key) draws the panel.
function tabs({ items, active, onChange, label = 'Sections' }) {
  const bar = el('div', { className: 'tabs' }); bar.setAttribute('role', 'tablist'); bar.setAttribute('aria-label', label);
  const ink = el('span', { className: 'tabs-ink' }); ink.setAttribute('aria-hidden', 'true');
  const base = nextId('tab');
  const btns = items.map(([k, l]) => { const b = el('button', { type: 'button', className: 'tab', id: base + '-' + k, textContent: l }); b.dataset.key = k; b.setAttribute('role', 'tab'); return b; });
  bar.append(...btns, ink);
  let cur = active || (items[0] || [])[0];
  const paint = () => {
    btns.forEach((b) => { const on = b.dataset.key === cur; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; });
    const b = btns.find((x) => x.dataset.key === cur); if (b) requestAnimationFrame(() => { ink.style.width = b.offsetWidth + 'px'; ink.style.transform = 'translateX(' + b.offsetLeft + 'px)'; });
  };
  const set = (k, fire) => { cur = k; paint(); if (fire && onChange) onChange(k); };
  bar.addEventListener('click', (e) => { const b = e.target.closest('.tab'); if (b) set(b.dataset.key, true); });
  bar.addEventListener('keydown', (e) => {
    const i = btns.findIndex((b) => b.dataset.key === cur); const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    let j = step ? (i + step + btns.length) % btns.length : e.key === 'Home' ? 0 : e.key === 'End' ? btns.length - 1 : -1;
    if (j < 0) return; e.preventDefault(); set(btns[j].dataset.key, true); btns[j].focus();
  });
  paint();
  return { el: bar, set: (k) => set(k, false), panelId: (k) => base + '-' + k };
}

// ------------------------------------------------------------ fact tile
// One figure with its label, the count it rests on, and the judge's place among the judges.
function factTile({ value, unit, label, count, place, info, href, few } = {}) {
  const n = el(href ? 'a' : 'div', { className: 'tile' + (few ? ' few' : '') }); if (href) n.href = href;
  n.append(...[el('div', { className: 'tile-l' }, el('span', { textContent: label || '' }), info ? infoPop(info) : null),
    el('div', { className: 'tile-v' }, value == null || value === '' ? '–' : value, unit ? el('small', { textContent: unit }) : null),
    count ? el('div', { className: 'tile-c', textContent: count }) : null,
    place ? el('div', { className: 'tile-p', textContent: place }) : null].filter(Boolean));  // the native append prints a null
  return n;
}

// ------------------------------------------------------------ strip chart
// The judges as dots on one line, the subject in blue and labeled, the median marked. rows: [{ code, name, v, few }];
// a row with few: true (fewer than five rulings behind it) is drawn in outline. lowFirst puts the lowest value at the
// right end, for measures where less reads as more (days to ruling).
// place (a string or node) is shown after the subject's value, for a builder that words or links the place itself;
// without it no place is printed. placeOf() gives the tie-aware place: equal values share a place.
function stripChart(rows, { subject, fmt = (v) => String(v), label = '', lowFirst = false, info, place: placeNote } = {}) {
  const pts = rows.filter((r) => r.v != null && Number.isFinite(r.v));
  const box = el('div', { className: 'sc' });
  const head = (subjV) => el('div', { className: 'sc-h' }, el('span', { className: 'sc-l', textContent: label }), info ? infoPop(info) : null,
    subjV != null ? el('b', { className: 'sc-v', textContent: fmt(subjV) }) : null, subjV != null && placeNote ? el('span', { className: 'sc-p' }, placeNote) : null);
  if (!pts.length) { box.append(head(null), el('div', { className: 'sc-empty', textContent: 'Not enough rulings on file.' })); return box; }
  const lo = Math.min(...pts.map((r) => r.v)); const hi = Math.max(...pts.map((r) => r.v));
  const pct = (v) => (hi === lo ? 50 : ((lowFirst ? hi - v : v - lo) / (hi - lo)) * 100);
  const solid = pts.filter((r) => !r.few); const med = median(solid.map((r) => r.v));
  const subj = pts.find((r) => r.code === subject);
  const track = el('div', { className: 'sc-track' }); track.setAttribute('role', 'img');
  if (solid.length) { const m = el('span', { className: 'sc-med' }); m.style.left = pct(med) + '%'; track.append(m); }
  const dot = (r, cls) => {
    const d = el('span', { className: cls + (r.few ? ' few' : '') }); d.style.left = pct(r.v) + '%';
    d.addEventListener('pointerenter', (e) => tipShow([r.name, fmt(r.v) + (r.few ? ' (fewer than five rulings)' : '')], e.clientX, e.clientY));
    d.addEventListener('pointerleave', tipHide);
    return d;
  };
  track.append(...pts.filter((r) => r !== subj).map((r) => dot(r, 'sc-dot')));
  if (subj) track.append(dot(subj, 'sc-subj'));
  const pl = subj ? placeOf(pts, subj.v, lowFirst) : null;
  track.setAttribute('aria-label', (label ? label + ': ' : '') + (subj ? subj.name + ' ' + fmt(subj.v) + ', ' + (pl.tied ? 'tied for ' : '') + pl.rank + ' of ' + pts.length + '; ' : '') + 'median ' + fmt(med));
  box.append(head(subj ? subj.v : null), track,
    el('div', { className: 'sc-ends' }, el('span', { textContent: fmt(lowFirst ? hi : lo) }), el('span', { textContent: 'Median ' + fmt(med) }), el('span', { textContent: fmt(lowFirst ? lo : hi) })));
  return box;
}
// The place of value v among rows (rank 1 is the highest, or the lowest with lowFirst); equal values share a place.
function placeOf(rows, v, lowFirst = false) {
  const vals = rows.map((r) => r.v).filter((x) => x != null && Number.isFinite(x));
  return { rank: 1 + vals.filter((x) => (lowFirst ? x < v : x > v)).length, tied: vals.filter((x) => x === v).length > 1, n: vals.length };
}
// One strip per measure, stacked: the judge's fingerprint among the 16. measures: [{ label, rows, fmt, lowFirst, info }].
function stripStack(measures, subject) {
  return el('div', { className: 'sc-stack' }, ...measures.map((m) => stripChart(m.rows, { subject, fmt: m.fmt, label: m.label, lowFirst: m.lowFirst, info: m.info, place: m.place })));
}

// ------------------------------------------------------------ spark columns
// A small column chart for a card: values oldest first, the last column in blue. label says what each column counts,
// for screen readers and the hover ("Written opinions by month").
function sparkCols(values, { label = '', names = [], fmt = (v) => String(v) } = {}) {
  const max = Math.max(1, ...values); const box = el('div', { className: 'spark' }); box.setAttribute('role', 'img');
  box.setAttribute('aria-label', label + (values.length ? ': latest ' + fmt(values[values.length - 1]) : ''));
  values.forEach((v, i) => { const b = el('i'); b.style.height = Math.max(v ? 6 : 2, (v / max) * 100) + '%'; if (i === values.length - 1) b.className = 'last';
    b.addEventListener('pointerenter', (e) => tipShow([names[i] || '', fmt(v) + (label ? ' · ' + label.toLowerCase() : '')], e.clientX, e.clientY)); b.addEventListener('pointerleave', tipHide); box.append(b); });
  return box;
}

export { placeOf, sparkCols, chip, drawer, factTile, findingHead, infoPop, registerCard, stripChart, stripStack, tabs };
