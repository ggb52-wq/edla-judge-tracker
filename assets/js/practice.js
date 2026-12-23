// ------------------------------------------------------------ judge page: Procedure (Dec. 23, 2026; drawn as charts the same day)
// How a district judge handles procedure, drawn as charts: each panel puts the judge's figure beside all district
// judges, ranks the 16 judges on it, and opens the rulings behind any bar, segment, or cell, with the words of each
// ruling the figure rests on. Explanations sit behind the info marks; definitions at methodology.html#procedure.
//
// Sources. Written rulings since Jan. 3, 2022 (data/opinions.json and outcomes.json, through moBase()), read by
// scripts/procedure.py into data/procedure.json: `rulings` (oral argument, Rule 12 leave and prejudice, opposition,
// cross-motions, Rule 56(d), experts), `rr` (a district judge's ruling on a magistrate judge's report and
// recommendation: adopted, modified, or rejected, and whether objections were filed), `events` (docket entries since
// Oct. 18, 2026). A ruling a magistrate judge signed is left out of a district judge's figures.
import { $, cssIn, CASE_GROUPS, FEW, KNOWN, addDays, el, emptyFinder, family, fmt, fmtDate, hashFor, linkKind, magData, median, opinionLink, outcomePill, plural, state } from './shared.js';
import { drawer, infoPop } from './components.js';
import { moBase } from './motions.js';
import { caseHref } from './cases.js';

cssIn(el('link', { rel: 'stylesheet', href: new URL('../practice.css' + new URL(import.meta.url).search, import.meta.url).href }));
let PROC = null; let procWait = null;
function procLoad() {
  if (PROC) return Promise.resolve(PROC);
  if (!procWait) procWait = fetch('data/procedure.json', { cache: 'no-cache' }).then((r) => (r.ok ? r.json() : null)).then((d) => {
    PROC = d && d.rulings ? d : { rulings: {}, rr: {}, events: [], feed_since: '2026-10-18' };
    PROC.rr = PROC.rr || {};
    return PROC;
  }).catch(() => { procWait = null; return null; });
  return procWait;
}
const pr = (o) => (PROC && PROC.rulings[o.case + '|' + o.doc]) || {};

// ------------------------------------------------------------ filters
const SPANS = () => {
  const y = +state.stats.opThrough.slice(0, 4);
  return [['', 'Since 2022'], ['12m', 'Last 12 months'], ...[y, y - 1, y - 2, y - 3, y - 4].filter((v) => v >= 2022).map((v) => [String(v), String(v)])];
};
const PF = { grp: '', span: '' };
const inSpan = (date) => (!PF.span ? true : PF.span === '12m' ? date >= addDays(state.stats.opThrough, -364) : date.slice(0, 4) === PF.span);
function prRows() {
  const S = state.stats;
  return moBase().filter((o) => !o.mj && S.names[o.judge] && (!PF.grp || o.grp === PF.grp) && inSpan(o.date));
}
const codesAlpha = () => { const S = state.stats; return Object.keys(S.names).sort((a, b) => S.names[a].localeCompare(S.names[b])); };
const nameOf = (c) => state.stats.names[c];
const granted = (o) => ['granted', 'granted_leave', 'partial'].includes(o.oc);
const pct = (a, n) => (n ? fmt.pct0(a / n) : '—');
const ordinal = (n) => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th');

// ------------------------------------------------------------ chart pieces
// A panel: a short title, the judge's figure large beside all judges', then the charts.
function panel(id, title, { big, court, place, info, wide } = {}, ...body) {
  const fig = big != null ? el('div', { className: 'pc-fig' },
    el('span', { className: 'pc-big', textContent: big }),
    court != null ? el('span', { className: 'pc-court' }, el('i'), 'All judges ' + court) : null,
    place ? el('span', { className: 'pc-place', textContent: place }) : null) : null;
  return el('section', { className: 'pc' + (wide ? ' wide' : ''), id: 'pr-' + id },
    el('header', { className: 'pc-h' }, el('h3', { textContent: title }), info ? infoPop(info, { label: 'How this is counted' }) : null), fig, ...body.filter(Boolean));
}
// Rank bars: one row per district judge, sorted, the judge on the page in blue, the median judge as a tick, a figure on
// fewer than FEW rulings in outline at the bottom. items: [{c, v, n, label, list}]; a click lists the rulings.
function rankBars(items, { code, asc = false, onPick, unit = 'pct' } = {}) {
  const ok = items.filter((x) => x.n >= FEW); const few = items.filter((x) => x.n < FEW && x.n > 0);
  ok.sort((a, b) => (asc ? a.v - b.v : b.v - a.v) || nameOf(a.c).localeCompare(nameOf(b.c)));
  few.sort((a, b) => nameOf(a.c).localeCompare(nameOf(b.c)));
  const top = Math.max(1e-9, ...items.map((x) => x.v));
  const med = ok.length ? median(ok.map((x) => x.v)) : null;
  const row = (x, i) => {
    const b = el('button', { type: 'button', className: 'rb' + (x.c === code ? ' me' : '') + (x.n < FEW ? ' few' : ''), title: 'List the rulings' });
    const track = el('span', { className: 'rb-track' }, el('span', { className: 'rb-fill', style: `width:${x.v > 0 ? Math.max(1.2, 100 * x.v / top) : 0}%` }));
    if (med != null) track.append(el('span', { className: 'rb-med', style: `left:${100 * med / top}%` }));
    b.append(el('span', { className: 'rb-r', textContent: x.n < FEW ? '' : String(i + 1) }), el('span', { className: 'rb-n', textContent: nameOf(x.c) }), track,
      el('span', { className: 'rb-v', textContent: x.label }));
    b.onclick = () => onPick && onPick(x);
    return b;
  };
  return el('div', { className: 'rbs' }, ...ok.map(row), ...few.map((x) => row(x, 0)),
    el('div', { className: 'rb-key' }, el('span', { className: 'k-me' }, el('i'), 'Judge ' + nameOf(code)),
      med != null ? el('span', { className: 'k-med' }, el('i'), 'Median judge ' + (unit === 'pct' ? fmt.pct0(med) : fmt.med(med) + ' days')) : null,
      few.length ? el('span', { className: 'k-few' }, el('i'), 'Fewer than ' + FEW + ' rulings') : null));
}
// Share of `num` among `den` for each judge.
function shareItems(rows, num, den = () => true) {
  return codesAlpha().map((c) => { const D = rows.filter((o) => o.judge === c && den(o)); const N = D.filter(num);
    return { c, v: D.length ? N.length / D.length : 0, n: D.length, label: D.length ? (D.length >= FEW ? fmt.pct0(N.length / D.length) + ' · ' : '') + fmt.int(N.length) + '/' + fmt.int(D.length) : '—', list: N }; })
    .filter((x) => x.n > 0);
}
function medianItems(rows, val) {
  return codesAlpha().map((c) => { const L = rows.filter((o) => o.judge === c && val(o) != null && val(o) >= 0); const v = L.length ? median(L.map(val)) : 0;
    return { c, v, n: L.length, label: L.length ? fmt.med(v) + ' d · ' + fmt.int(L.length) : '—', list: L }; }).filter((x) => x.n);
}
function placeOfItems(items, code, asc = false) {
  const ok = items.filter((x) => x.n >= FEW); const me = ok.find((x) => x.c === code); if (!me || ok.length < 3) return '';
  const r = ok.filter((x) => (asc ? x.v < me.v : x.v > me.v)).length + 1; const tied = ok.filter((x) => x.v === me.v).length > 1;
  return (tied ? 'Tied ' : '') + ordinal(r) + ' of ' + ok.length + (asc ? ', fastest first' : '');
}
// A stacked bar: segments [{k, label, color, list}]; a click on a segment lists its rulings.
function stackBar(label, segs, onPick, { total } = {}) {
  const n = total != null ? total : segs.reduce((s, x) => s + x.list.length, 0);
  const bar = el('div', { className: 'sb-bar' + (n < FEW ? ' few' : '') });
  segs.forEach((x) => { if (!x.list.length || !n) return;
    const seg = el('button', { type: 'button', className: 'sb-seg', title: x.label + ': ' + fmt.int(x.list.length) + ' (' + pct(x.list.length, n) + ')' });
    seg.style.flexGrow = String(x.list.length); seg.style.background = `var(${x.color})`;
    if (x.list.length / n >= 0.1) seg.textContent = pct(x.list.length, n);
    seg.onclick = () => onPick(x); bar.append(seg); });
  if (!n) bar.append(el('span', { className: 'sb-none', textContent: 'None' }));
  return el('div', { className: 'sb' }, el('span', { className: 'sb-l' }, el('span', { textContent: label }), el('small', { textContent: fmt.int(n) })), bar);
}
const stackKey = (segs, onPick) => el('div', { className: 'sb-key' }, ...segs.map((x) => { const i = el('i'); i.style.background = `var(${x.color})`;
  const b = el('button', { type: 'button' }, i, x.label + ' ' + fmt.int(x.list.length)); b.onclick = () => onPick(x); return b; }));
const OC_STACK = (L) => [
  { k: 'g', label: 'Granted', color: '--o-granted', list: L.filter((o) => family(o.oc) === 'granted') },
  { k: 'p', label: 'In part', color: '--o-partial', list: L.filter((o) => o.oc === 'partial') },
  { k: 'd', label: 'Denied', color: '--o-denied', list: L.filter((o) => family(o.oc) === 'denied') },
  { k: 'o', label: 'Moot or other', color: '--o-other', list: L.filter((o) => !['granted', 'partial', 'denied'].includes(family(o.oc))) }];
function chips(opts, cur, onPick, label) {
  const g = el('div', { className: 'pr-chips' }, ...opts.map(([k, l]) => { const b = el('button', { type: 'button', className: 'pr-chip' + (k === cur ? ' on' : ''), textContent: l }); b.setAttribute('aria-pressed', String(k === cur)); b.onclick = () => onPick(k); return b; }));
  g.setAttribute('role', 'group'); g.setAttribute('aria-label', label); return g;
}
const sub = (t) => el('div', { className: 'pc-sub', textContent: t });

// ------------------------------------------------------------ the rulings behind a figure
const titleOf = (o) => (o.title || o.case).replace(/\s+/g, ' ').trim();
function rulingItem(o, words, pill) {
  const kind = linkKind(o);
  return el('li', { className: 'pr-ev' },
    el('div', { className: 'pr-ev-h' }, el('span', { className: 'pr-ev-d', textContent: fmtDate(o.date) }),
      el('a', { className: 'pr-ev-t', href: caseHref(o.case), textContent: titleOf(o) }),
      el('span', { className: 'pr-ev-n', textContent: o.case + ' · doc. ' + o.doc })),
    el('div', { className: 'pr-ev-m' }, el('span', { textContent: (o.event || 'Order').slice(0, 120) }), pill || outcomePill(o),
      o.judge !== state.judge && nameOf(o.judge) ? el('span', { className: 'pr-ev-j', textContent: nameOf(o.judge) }) : null,
      el('a', { href: opinionLink(o, kind), target: '_blank', rel: 'noopener noreferrer', textContent: kind === 'pdf' ? 'PDF ↗' : 'Docket ↗' })),
    words ? el('blockquote', { className: 'pr-q-w', textContent: words }) : null);
}
function evidenceBox() {
  const box = el('div', { className: 'pr-evbox', hidden: true });
  const close = () => { box.hidden = true; };
  const show = (label, rows, words, pill) => {
    box.hidden = false;
    const list = rows.slice().sort((a, b) => b.date.localeCompare(a.date) || (+b.doc || 0) - (+a.doc || 0));
    box.replaceChildren(el('div', { className: 'pr-evbox-h' }, el('b', { textContent: label }), el('span', { textContent: plural(list.length, 'ruling') }),
      el('button', { type: 'button', className: 'pr-x', textContent: '×', title: 'Close', onclick: close })),
      list.length ? drawer(list.map((o) => rulingItem(o, words ? words(o) : '', pill ? pill(o) : null)), { tag: 'ol', className: 'pr-evlist', limit: 8 }) : el('p', { className: 'dim', textContent: 'None.' }));
    box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  };
  return { box, show };
}

// ------------------------------------------------------------ oral argument
const OA = (o) => (pr(o).oa || [])[0] || '';
const OA_SEGS = (L) => [
  { k: 'held', label: 'Argument heard', color: '--judge', list: L.filter((o) => OA(o) === 'held') },
  { k: 'declined', label: 'Request denied', color: '--o-denied', list: L.filter((o) => ['declined', 'moot'].includes(OA(o))) },
  { k: 'cancelled', label: 'Argument cancelled', color: '--o-partial', list: L.filter((o) => OA(o) === 'cancelled') },
  { k: 'briefs', label: 'On the briefs', color: '--o-other', list: L.filter((o) => OA(o) === 'briefs') },
  { k: 'req', label: 'Request noted', color: '--tick', list: L.filter((o) => ['requested', 'set'].includes(OA(o))) }];
const OA_KINDS = [['', 'All motions'], ['r56', 'Rule 56'], ['r12', 'Rule 12'], ['other', 'Other']];
let oaKind = '';
function oaPanel(code, rows) {
  const sel = (o) => !oaKind || (oaKind === 'other' ? !['r12', 'r56'].includes(o.mcat) : o.mcat === oaKind);
  const all = rows.filter(sel); const mine = all.filter((o) => o.judge === code);
  const held = (o) => OA(o) === 'held';
  const items = shareItems(all, held);
  const ev = evidenceBox(); const words = (o) => (pr(o).oa || [])[1] || '';
  const nm = 'Judge ' + nameOf(code);
  const pick = (who) => (x) => ev.show(x.label + ' · ' + who, x.list, words);
  const mM = mine.filter(OA); const mA = all.filter(OA);
  const redraw = () => $('pr-oa').replaceWith(oaPanel(code, rows));
  return panel('oa', 'Oral argument heard', {
    big: pct(mine.filter(held).length, mine.length), court: pct(all.filter(held).length, all.length), place: placeOfItems(items, code),
    info: ['Share of written motion rulings the judge signed whose words state the Court heard oral argument. A ruling that does not mention argument is not counted as a denial.', el('a', { href: 'methodology.html#procedure-oa', textContent: 'Definitions' })] },
  chips(OA_KINDS, oaKind, (k) => { oaKind = k; redraw(); }, 'Kind of motion'),
  sub('Rulings that mention argument'),
  stackBar(nm, OA_SEGS(mM), pick(nm), { total: mM.length }), stackBar('All judges', OA_SEGS(mA), pick('all district judges'), { total: mA.length }),
  stackKey(OA_SEGS(mM), pick(nm)),
  el('p', { className: 'pc-note' }, el('button', { type: 'button', className: 'pr-lk', textContent: fmt.int(mine.length - mM.length) + ' of ' + fmt.int(mine.length),
    onclick: () => ev.show('No mention of argument · ' + nm, mine.filter((o) => !OA(o))) }), ' rulings do not mention argument'),
  sub('Argument heard, by judge'),
  rankBars(items, { code, onPick: (x) => ev.show('Argument heard · Judge ' + nameOf(x.c), x.list, words) }), ev.box);
}

// Docket since Oct. 18, 2026: a judge-by-kind grid of counts, each cell listing its cases.
const EV_KINDS = [['oa_request', 'Requests filed'], ['hearing_set', 'Hearings set'], ['oa_calendar', 'On calendar'], ['hearing_held', 'Hearings held']];
function titles() {
  const D = state.data; const T = new Map();
  [...(D.feed || []), ...(D.motions || []), ...(D.orders || []), ...(state.stats.allOpinions || [])].forEach((r) => { if (r.case && r.title && !T.has(r.case)) T.set(r.case, r.title); });
  return T;
}
function docketPanel(code) {
  const E = PROC.events || []; const since = PROC.feed_since || '2026-10-18'; const T = titles();
  const count = (c, k) => E.filter((e) => e[3] === c && e[4] === k).length;
  const max = Math.max(1, ...codesAlpha().flatMap((c) => EV_KINDS.map(([k]) => count(c, k))));
  const list = el('div', { className: 'pr-evbox', hidden: true });
  const showCases = (c, k) => {
    const hit = new Set(E.filter((e) => e[3] === c && e[4] === k).map((e) => e[1])); const byCase = new Map();
    E.filter((e) => e[3] === c && hit.has(e[1])).forEach((e) => { if (!byCase.has(e[1])) byCase.set(e[1], []); byCase.get(e[1]).push(e); });
    const last = (L) => L.map((e) => e[0]).sort().pop();
    const items = [...byCase.entries()].sort((a, b) => last(b[1]).localeCompare(last(a[1]))).map(([cs, L]) => el('li', { className: 'pr-ev' },
      el('div', { className: 'pr-ev-h' }, el('a', { className: 'pr-ev-t', href: caseHref(cs), textContent: T.get(cs) || cs }), el('span', { className: 'pr-ev-n', textContent: cs })),
      el('ol', { className: 'pr-tl' }, ...L.slice().sort((a, b) => a[0].localeCompare(b[0])).map((e) => el('li', { className: e[4] === k ? 'on' : '' },
        el('span', { className: 'pr-ev-d', textContent: fmtDate(e[0]) }), el('span', { textContent: ((EV_KINDS.find(([x]) => x === e[4]) || ['', 'Hearings terminated'])[1]) + (e[2] ? ' · doc. ' + e[2] : '') + (e[5] ? ' · ' + e[5].trim() : '') }))))));
    list.hidden = false;
    list.replaceChildren(el('div', { className: 'pr-evbox-h' }, el('b', { textContent: EV_KINDS.find(([x]) => x === k)[1] + ' · Judge ' + nameOf(c) }), el('span', { textContent: plural(items.length, 'case') }),
      el('button', { type: 'button', className: 'pr-x', textContent: '×', onclick: () => { list.hidden = true; } })), drawer(items, { tag: 'ol', className: 'pr-evlist', limit: 6 }));
    list.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  };
  const head = el('div', { className: 'hm-row hm-head' }, el('span'), ...EV_KINDS.map(([, l]) => el('span', { textContent: l })));
  const rowsEl = codesAlpha().map((c) => el('div', { className: 'hm-row' + (c === code ? ' me' : '') }, el('span', { className: 'hm-n', textContent: nameOf(c) }),
    ...EV_KINDS.map(([k]) => { const n = count(c, k);
      const b = el('button', { type: 'button', className: 'hm-c' + (n ? '' : ' z'), textContent: n ? fmt.int(n) : '·', title: n ? 'List the cases' : '', disabled: !n });
      if (n) { b.style.setProperty('--a', String(0.14 + 0.86 * n / max)); b.onclick = () => showCases(c, k); }
      return b; })));
  const req = new Set(E.filter((e) => e[3] === code && e[4] === 'oa_request').map((e) => e[1]));
  return panel('oa-docket', 'Argument on the docket since ' + fmtDate(since), {
    big: fmt.int(req.size), place: req.size === 1 ? 'case with a request for argument' : 'cases with a request for argument',
    info: ['From the court\u2019s RSS feed (kept since Oct. 18, 2026), the court\u2019s calendar, and the orders on file. The feed names each entry and does not carry its text, so an entry is tied to its case, not to a motion.', el('a', { href: 'methodology.html#procedure-docket', textContent: 'Definitions' })] },
  el('div', { className: 'hm' }, head, ...rowsEl), list);
}

// ------------------------------------------------------------ Rule 12: leave to amend, prejudice, renewed motions
const R12 = (o) => pr(o).r12 || {};
const leave = (o) => o.oc === 'granted_leave' || R12(o).leave === 'granted';
function r12Panel(code, rows) {
  const all = rows.filter((o) => o.mcat === 'r12' && granted(o)); const mine = all.filter((o) => o.judge === code);
  const items = shareItems(all, leave);
  const ev = evidenceBox(); const words = (o) => R12(o).q || ''; const nm = 'Judge ' + nameOf(code);
  const PJ = (L) => [
    { k: 'with', label: 'With prejudice', color: '--o-denied', list: L.filter((o) => R12(o).pj === 'with') },
    { k: 'both', label: 'Some of each', color: '--o-partial', list: L.filter((o) => R12(o).pj === 'both') },
    { k: 'without', label: 'Without prejudice', color: '--o-granted', list: L.filter((o) => R12(o).pj === 'without') },
    { k: 'ns', label: 'Not stated', color: '--o-other', list: L.filter((o) => !R12(o).pj) }];
  const LV = (L) => [
    { k: 'yes', label: 'Leave given', color: '--o-granted', list: L.filter(leave) },
    { k: 'no', label: 'Leave denied', color: '--o-denied', list: L.filter((o) => !leave(o) && R12(o).leave === 'denied') },
    { k: 'ns', label: 'Not stated', color: '--o-other', list: L.filter((o) => !leave(o) && R12(o).leave !== 'denied') }];
  const pick = (who) => (x) => ev.show(x.label + ' · ' + who, x.list, words);
  return panel('r12-leave', 'Leave to amend on Rule 12 dismissals', {
    big: pct(mine.filter(leave).length, mine.length), court: pct(all.filter(leave).length, all.length), place: placeOfItems(items, code),
    info: ['Rule 12 motions granted in full or in part by a written ruling the judge signed. Leave and prejudice are read from the conclusion and decretal sentences.', el('a', { href: 'methodology.html#procedure-r12', textContent: 'Definitions' })] },
  sub('Leave to amend'), stackBar(nm, LV(mine), pick(nm)), stackBar('All judges', LV(all), pick('all district judges')), stackKey(LV(mine), pick(nm)),
  sub('Prejudice'), stackBar(nm, PJ(mine), pick(nm)), stackBar('All judges', PJ(all), pick('all district judges')), stackKey(PJ(mine), pick(nm)),
  sub('Leave given, by judge'),
  rankBars(items, { code, onPick: (x) => ev.show('Leave given · Judge ' + nameOf(x.c), x.list, words) }), ev.box);
}
function renewedPanel(code, rows) {
  const r12all = moBase().filter((o) => o.mcat === 'r12' && !o.mj);
  const byCase = new Map(); r12all.forEach((o) => { if (!byCase.has(o.case)) byCase.set(o.case, []); byCase.get(o.case).push(o); });
  const renewed = new Set();
  byCase.forEach((L0) => { let gave = 0; L0.slice().sort((a, b) => a.date.localeCompare(b.date) || (+a.doc - +b.doc)).forEach((o) => { if (gave) renewed.add(o.case + '|' + o.doc); if (granted(o) && leave(o)) gave += 1; }); });
  const all = rows.filter((o) => o.mcat === 'r12' && renewed.has(o.case + '|' + o.doc) && KNOWN.includes(o.oc)); const mine = all.filter((o) => o.judge === code);
  const g = (L) => L.filter((o) => family(o.oc) === 'granted').length; const nm = 'Judge ' + nameOf(code);
  const ev = evidenceBox(); const pick = (who) => (x) => ev.show(x.label + ' · ' + who, x.list, (o) => R12(o).q || '');
  return panel('r12-renewed', 'Renewed Rule 12 motions after leave to amend', {
    big: pct(g(mine), mine.length), court: pct(g(all), all.length), place: 'granted in full · ' + plural(mine.length, 'ruling'),
    info: ['A Rule 12 ruling in a case where an earlier Rule 12 ruling gave leave to amend. The earlier ruling may have been on another party\u2019s motion.'] },
  stackBar(nm, OC_STACK(mine), pick(nm)), stackBar('All judges', OC_STACK(all), pick('all district judges')), stackKey(OC_STACK(mine), pick(nm)), ev.box);
}

// ------------------------------------------------------------ Rule 56
function r56Panel(code, rows) {
  const all = rows.filter((o) => o.mcat === 'r56' && KNOWN.includes(o.oc)); const mine = all.filter((o) => o.judge === code);
  const un = (o) => !!pr(o).unopposed; const op = (o) => !un(o);
  const g = (L) => L.filter((o) => family(o.oc) === 'granted').length;
  const ev = evidenceBox(); const words = (o) => pr(o).unopposed || '';
  const pick = (who) => (x) => ev.show(x.label + ' · ' + who, x.list, words);
  const nm = 'Judge ' + nameOf(code);
  const items = shareItems(all, (o) => family(o.oc) === 'granted', op);
  return panel('r56-opp', 'Rule 56 motions granted in full', {
    big: pct(g(mine.filter(op)), mine.filter(op).length), court: pct(g(all.filter(op)), all.filter(op).length), place: (placeOfItems(items, code) ? placeOfItems(items, code) + ' · ' : '') + 'other than unopposed',
    info: ['Rule 56 rulings with a known outcome. A ruling counts as unopposed when its opening pages state that the motion is unopposed or that no opposition was filed; the rest are counted together, opposed or not.', el('a', { href: 'methodology.html#procedure-r56', textContent: 'Definitions' })] },
  sub('Unopposed'), stackBar(nm, OC_STACK(mine.filter(un)), pick(nm + ', unopposed')), stackBar('All judges', OC_STACK(all.filter(un)), pick('all judges, unopposed')),
  sub('All other Rule 56 motions'), stackBar(nm, OC_STACK(mine.filter(op)), pick(nm)), stackBar('All judges', OC_STACK(all.filter(op)), pick('all district judges')),
  stackKey(OC_STACK(mine), pick(nm)),
  sub('Granted in full, other than unopposed, by judge'),
  rankBars(items, { code, onPick: (x) => ev.show('Granted in full · Judge ' + nameOf(x.c), x.list, words) }), ev.box);
}
function crossPanel(code, rows) {
  const xa = rows.filter((o) => o.mcat === 'r56' && pr(o).cross && KNOWN.includes(o.oc)); const xm = xa.filter((o) => o.judge === code);
  const d56a = rows.filter((o) => o.mcat === 'r56' && pr(o).r56d); const d56m = d56a.filter((o) => o.judge === code);
  const nm = 'Judge ' + nameOf(code);
  const ev = evidenceBox(); const pick = (who) => (x) => ev.show(x.label + ' · ' + who, x.list, (o) => pr(o).cross || '');
  return panel('r56-cross', 'Cross-motions for summary judgment', { big: fmt.int(xm.length), court: fmt.int(xa.length), place: xm.length === 1 ? 'ruling' : 'rulings',
    info: ['Written Rule 56 rulings that decide cross-motions. Rule 56(d) rulings are listed and not counted by outcome: the request asks the Court to deny or defer, so its words and the ruling\u2019s are the same.'] },
  stackBar(nm, OC_STACK(xm), pick(nm)), stackBar('All judges', OC_STACK(xa), pick('all district judges')), stackKey(OC_STACK(xm), pick(nm)),
  sub('Rule 56(d) requests taken up'),
  el('div', { className: 'pc-pair' },
    el('button', { type: 'button', className: 'pc-tile me', onclick: () => ev.show('Rule 56(d) · ' + nm, d56m, (o) => pr(o).r56d || '') }, el('b', { textContent: fmt.int(d56m.length) }), el('span', { textContent: nm })),
    el('button', { type: 'button', className: 'pc-tile', onclick: () => ev.show('Rule 56(d) · all district judges', d56a, (o) => pr(o).r56d || '') }, el('b', { textContent: fmt.int(d56a.length) }), el('span', { textContent: 'All judges' }))), ev.box);
}
function timePanel(code, rows) {
  const all = rows.filter((o) => o.mcat === 'r56' && o.days != null && o.days >= 0);
  const items = medianItems(all, (o) => o.days);
  const me = items.find((x) => x.c === code); if (!me) return null;
  const ev = evidenceBox();
  return panel('r56-time', 'Days from filing to a Rule 56 ruling', { big: fmt.med(me.v), court: fmt.med(median(all.map((o) => o.days))), place: placeOfItems(items, code, true),
    info: ['Median days from the motion\u2019s filing to the written ruling, for rulings whose motion has a filing date on file.'] },
  rankBars(items, { code, asc: true, unit: 'days', onPick: (x) => ev.show('Days to rule · Judge ' + nameOf(x.c), x.list.slice().sort((a, b) => b.days - a.days), (o) => o.days + ' days from filing') }),
  el('a', { className: 'pc-more', href: hashFor('motions', { mo: { type: 'r56', who: code } }), textContent: 'Time curve on the Motions page →' }), ev.box);
}

// ------------------------------------------------------------ experts
let expField = '';
function expertPanel(code, rows) {
  const base = rows.filter((o) => o.mcat === 'daubert' && KNOWN.includes(o.oc));
  const fields = new Map(); base.forEach((o) => ((pr(o).expert || {}).fields || []).forEach((f) => fields.set(f, (fields.get(f) || 0) + 1)));
  const all = base.filter((o) => !expField || ((pr(o).expert || {}).fields || []).includes(expField)); const mine = all.filter((o) => o.judge === code);
  const excl = (o) => family(o.oc) === 'granted';
  const items = shareItems(all, excl); const nm = 'Judge ' + nameOf(code);
  const ev = evidenceBox(); const words = (o) => (pr(o).expert || {}).q || ((pr(o).expert || {}).fields || []).join(', ');
  const pick = (who) => (x) => ev.show(x.label + ' · ' + who, x.list, words);
  const SEG = (L) => OC_STACK(L).map((x) => ({ ...x, label: { g: 'Excluded', p: 'Limited', d: 'Admitted', o: 'Moot or other' }[x.k] }));
  const redraw = () => $('pr-exp').replaceWith(expertPanel(code, rows));
  const opts = [['', 'Any field'], ...[...fields.entries()].sort((a, b) => b[1] - a[1]).slice(0, 9).map(([f]) => [f, f.charAt(0).toUpperCase() + f.slice(1)])];
  return panel('exp', 'Expert testimony excluded', { big: pct(mine.filter(excl).length, mine.length), court: pct(all.filter(excl).length, all.length), place: placeOfItems(items, code),
    info: ['Motions whose name asks to exclude or limit an expert or invokes Daubert, decided by a written ruling with a known outcome. Excluded means the motion was granted in full. The field is read from the words the ruling uses for the experts.', el('a', { href: 'methodology.html#procedure-experts', textContent: 'Definitions' })] },
  chips(opts, expField, (k) => { expField = k; redraw(); }, 'Field of the expert'),
  stackBar(nm, SEG(mine), pick(nm)), stackBar('All judges', SEG(all), pick('all district judges')), stackKey(SEG(mine), pick(nm)),
  sub('Excluded in full, by judge'),
  rankBars(items, { code, onPick: (x) => ev.show('Excluded · Judge ' + nameOf(x.c), x.list, words) }), ev.box);
}

// ------------------------------------------------------------ other motions: a grid of kinds, share and days as bars
const OTHER = [
  ['Remand', (o) => o.mcat === 'remand'], ['Arbitration', (o) => o.mcat === 'arbitration'], ['Reconsideration', (o) => o.mcat === 'reconsideration'],
  ['Stay', (o) => o.mcat === 'stay'], ['TRO or injunction', (o) => o.mcat === 'injunction'], ['Default judgment', (o) => o.mcat === 'default'],
  ['Attorney\u2019s fees', (o) => o.mcat === 'fees'], ['In limine', (o) => o.mcat === 'limine'], ['Discovery', (o) => o.mcat === 'discovery'],
  ['Sanctions', (o) => /sanction/i.test(o.event || '')], ['Disqualify counsel', (o) => /disqualif/i.test(o.event || '')],
  ['Enforce settlement', (o) => /enforce\w*\s+(?:the\s+|a\s+)?settlement/i.test(o.event || '')],
  ['Leave to amend', (o) => /leave\s+to\s+(?:file\s+(?:an?\s+|its\s+|his\s+|her\s+|their\s+)?)?(?:first\s+|second\s+|third\s+)?amend|amend(?:ed)?\s+(?:complaint|answer|petition|pleading)/i.test(o.event || '')],
];
function otherPanel(code, rows) {
  const ev = evidenceBox(); const nm = nameOf(code);
  const kn = (L) => L.filter((o) => KNOWN.includes(o.oc)); const g = (L) => L.filter((o) => family(o.oc) === 'granted');
  const days = (L) => L.map((o) => o.days).filter((d) => d != null && d >= 0);
  const lines = OTHER.map(([label, test]) => { const A = rows.filter(test); return { label, A, M: A.filter((o) => o.judge === code) }; }).filter((x) => x.A.length);
  const dMax = Math.max(1, ...lines.flatMap((x) => [days(x.M).length ? median(days(x.M)) : 0, days(x.A).length ? median(days(x.A)) : 0]));
  const cell = (v, c, scale, text, few, onClick) => {
    const b = el('button', { type: 'button', className: 'gb' + (few ? ' few' : ''), disabled: !onClick, title: onClick ? 'List the rulings' : '' });
    b.append(el('span', { className: 'gb-track' }, v != null ? el('span', { className: 'gb-fill', style: `width:${100 * v / scale}%` }) : null,
      c != null ? el('span', { className: 'gb-tick', style: `left:${100 * c / scale}%` }) : null), el('span', { className: 'gb-v', textContent: text }));
    if (onClick) b.onclick = onClick;
    return b;
  };
  const grid = el('div', { className: 'og' },
    el('div', { className: 'og-row og-head' }, el('span', { textContent: 'Motion' }), el('span', { textContent: 'Rulings' }), el('span', { textContent: 'Granted in full' }), el('span', { textContent: 'Median days to ruling' })),
    ...lines.map(({ label, A, M }) => {
      const KM = kn(M); const KA = kn(A); const dM = days(M); const dA = days(A);
      const v = KM.length ? g(KM).length / KM.length : null; const c = KA.length ? g(KA).length / KA.length : null;
      const nb = el('button', { type: 'button', className: 'og-n', textContent: fmt.int(M.length), disabled: !M.length }); if (M.length) nb.onclick = () => ev.show(label + ' · Judge ' + nm, M);
      return el('div', { className: 'og-row' + (M.length ? '' : ' z') }, el('span', { className: 'og-l', textContent: label }), nb,
        cell(v, c, 1, KM.length ? (KM.length >= FEW ? fmt.pct0(v) : fmt.int(g(KM).length) + '/' + fmt.int(KM.length)) : '—', KM.length < FEW, KM.length ? () => ev.show(label + ' granted in full · Judge ' + nm, g(KM)) : null),
        cell(dM.length ? median(dM) : null, dA.length ? median(dA) : null, dMax, dM.length ? fmt.med(median(dM)) + ' d' : '—', dM.length < FEW,
          dM.length ? () => ev.show(label + ' · days to ruling · Judge ' + nm, M.filter((o) => o.days != null && o.days >= 0).sort((a, b2) => b2.days - a.days), (o) => o.days + ' days from filing') : null));
    }));
  return panel('other', 'Other motions', { wide: true,
    info: ['Written rulings the judge signed, by the motion\u2019s name in the docket text. Bars are the judge; the tick is all district judges; a figure on fewer than five rulings is drawn in outline. Motions decided by short orders that are not written opinions are not counted.'] },
  el('div', { className: 'rb-key' }, el('span', { className: 'k-me' }, el('i'), 'Judge ' + nm), el('span', { className: 'k-med' }, el('i'), 'All district judges')), grid, ev.box);
}

// ------------------------------------------------------------ reports and recommendations
const RR_ABOUT = [['', 'All reports'], ['habeas', 'Habeas'], ['complaint', 'Complaints screened'], ['social', 'Social Security'], ['r12', 'Rule 12'], ['motion', 'Other motions']];
const RR_WORD = { adopted: 'Adopted', modified: 'Modified or in part', rejected: 'Rejected' };
const RR_COLOR = { adopted: '--o-granted', modified: '--o-partial', rejected: '--o-denied' };
let rrAbout = ''; let rrObj = '';
function rrRows() {
  const S = state.stats; const R = PROC.rr || {}; const byKey = new Map((S.allOpinions || []).map((o) => [o.case + '|' + o.doc, o]));
  const out = [];
  Object.entries(R).forEach(([k, r]) => { const o = byKey.get(k); if (!o || !S.names[o.judge] || !inSpan(o.date)) return;
    const about = r.about === 'r56' ? 'motion' : (r.about || '');
    if (rrAbout && about !== rrAbout) return;
    out.push({ ...o, rr: r, about, rrDays: r.rd ? Math.round((new Date(o.date) - new Date(r.rd)) / 864e5) : null }); });
  return out;
}
const RR_SEGS = (L) => ['adopted', 'modified', 'rejected'].map((k) => ({ k, label: RR_WORD[k], color: RR_COLOR[k], list: L.filter((o) => o.rr.d === k) }));
function rrPanel(code) {
  const all = rrRows().filter((o) => !rrObj || o.rr.obj === rrObj); const mine = all.filter((o) => o.judge === code);
  const items = shareItems(all, (o) => o.rr.d !== 'adopted');
  const ev = evidenceBox(); const nm = 'Judge ' + nameOf(code);
  const MJ = {}; (magData().judges || []).forEach((j) => { MJ[j.code] = j.short || j.name; });
  const mjName = (c) => MJ[c] || c;
  const words = (o) => [o.rr.q, o.rr.oq].filter(Boolean).join(' … ');
  const pill = (o) => { const i = el('i'); i.style.background = `var(${RR_COLOR[o.rr.d]})`;
    return el('span', { className: 'pill' }, i, RR_WORD[o.rr.d] + (o.rr.obj === 'filed' ? ' · objection filed' : o.rr.obj === 'none' ? ' · no objection' : '') + (o.rr.mj ? ' · ' + mjName(o.rr.mj) : '')); };
  const pick = (who) => (x) => ev.show(x.label + ' · ' + who, x.list, words, pill);
  const objd = (L, k) => L.filter((o) => o.rr.obj === k);
  const dAll = all.filter((o) => o.rrDays != null && o.rrDays >= 0);
  const dItems = medianItems(dAll, (o) => o.rrDays);
  const dMe = dItems.find((x) => x.c === code);
  const mjs = [...new Set(mine.map((o) => o.rr.mj).filter(Boolean))].sort((a, b) => mine.filter((o) => o.rr.mj === b).length - mine.filter((o) => o.rr.mj === a).length);
  const redraw = () => $('pr-rr').replaceWith(rrPanel(code));
  return panel('rr', 'Rulings on magistrate judges\u2019 reports and recommendations', { wide: true,
    big: pct(mine.filter((o) => o.rr.d === 'adopted').length, mine.length), court: pct(all.filter((o) => o.rr.d === 'adopted').length, all.length), place: 'adopted in full · ' + plural(mine.length, 'ruling'),
    info: ['A district judge\u2019s written ruling on a magistrate judge\u2019s report and recommendation since Jan. 3, 2022: adopted (approved and adopted as the Court\u2019s opinion, a typographical correction included), modified (adopted in part, as modified, or with exceptions), or rejected. Whether objections were filed is read from the ruling\u2019s own words; a ruling that does not say is counted under neither. A ruling entered as a short order and not a written opinion is not counted.', el('a', { href: 'methodology.html#procedure-rr', textContent: 'Definitions' })] },
  el('div', { className: 'pc-ctl' }, chips(RR_ABOUT, rrAbout, (k) => { rrAbout = k; redraw(); }, 'Subject of the report'),
    chips([['', 'Objections either way'], ['filed', 'Objection filed'], ['none', 'No objection']], rrObj, (k) => { rrObj = k; redraw(); }, 'Objections')),
  el('div', { className: 'pc-cols' },
    el('div', {},
      sub('Decision'), stackBar(nm, RR_SEGS(mine), pick(nm)), stackBar('All judges', RR_SEGS(all), pick('all district judges')),
      rrObj ? null : sub('Objection filed'), rrObj ? null : stackBar(nm, RR_SEGS(objd(mine, 'filed')), pick(nm + ', objection filed')),
      rrObj ? null : stackBar('All judges', RR_SEGS(objd(all, 'filed')), pick('all judges, objection filed')),
      rrObj ? null : sub('No objection'), rrObj ? null : stackBar(nm, RR_SEGS(objd(mine, 'none')), pick(nm + ', no objection')),
      rrObj ? null : stackBar('All judges', RR_SEGS(objd(all, 'none')), pick('all judges, no objection')),
      stackKey(RR_SEGS(mine), pick(nm)),
      mjs.length ? sub('By magistrate judge') : null,
      ...mjs.map((c) => stackBar(mjName(c), RR_SEGS(mine.filter((o) => o.rr.mj === c)), pick(nm + ', reports of ' + mjName(c))))),
    el('div', {},
      sub('Modified or rejected, by judge'),
      rankBars(items, { code, onPick: (x) => ev.show('Modified or rejected · Judge ' + nameOf(x.c), x.list, words, pill) }),
      dMe ? sub('Median days from report to ruling: ' + fmt.med(dMe.v) + ' · all judges ' + fmt.med(median(dAll.map((o) => o.rrDays)))) : null,
      dMe ? rankBars(dItems, { code, asc: true, unit: 'days', onPick: (x) => ev.show('Days from report to ruling · Judge ' + nameOf(x.c), x.list.slice().sort((a, b) => b.rrDays - a.rrDays), (o) => o.rrDays + ' days from the report', pill) }) : null)),
  ev.box);
}

// ------------------------------------------------------------ relief search
function reliefBox(code) {
  const inp = el('input', { type: 'search', placeholder: 'Search the judge\u2019s rulings: "leave to file a surreply"' }); inp.setAttribute('aria-label', 'Relief to search for');
  const go = (oc) => { const q = inp.value.trim(); if (!q) { inp.focus(); return; } location.hash = hashFor('opinions', { f: { ...emptyFinder(), judge: code, oc, text: q } }); };
  return el('form', { className: 'pr-relief', onsubmit: (e) => { e.preventDefault(); go('granted'); } }, inp,
    el('button', { type: 'submit', className: 'btn', textContent: 'Granted' }), el('button', { type: 'button', className: 'btn ghost', textContent: 'Denied', onclick: () => go('denied') }));
}

// ------------------------------------------------------------ the tab
function drawJudgePractice(code, name) {
  const box = $('j-practice'); if (!box) return;
  if (!PROC) { box.replaceChildren(el('p', { className: 'dim pad', textContent: 'Loading\u2026' }));
    procLoad().then((d) => { if (d && state.judge === code) drawJudgePractice(code, name); else if (!d) box.replaceChildren(el('p', { className: 'dim pad', textContent: 'The procedure file did not load. Reload the page to try again.' })); }); return; }
  const rows = prRows();
  const mineN = rows.filter((o) => o.judge === code).length;
  const sel = (id, opts, cur, on, label) => { const s = el('select', { id, className: 'pr-sel' }, ...opts.map(([k, l]) => new Option(l, k))); s.value = cur; s.setAttribute('aria-label', label); s.onchange = () => on(s.value); return s; };
  const have = new Set(rows.map((o) => o.grp));
  const top = el('div', { className: 'pr-top' },
    el('div', { className: 'pr-count' }, el('b', { textContent: fmt.int(mineN) }), el('span', { textContent: 'written motion rulings' })),
    sel('pr-grp', [['', 'Any type of case'], ...CASE_GROUPS.filter(([k]) => have.has(k) || k === PF.grp).map(([k, , n]) => [k, n.charAt(0).toUpperCase() + n.slice(1)])], PF.grp, (v) => { PF.grp = v; drawJudgePractice(code, name); }, 'Type of case'),
    sel('pr-span', SPANS(), PF.span, (v) => { PF.span = v; drawJudgePractice(code, name); }, 'Decided'),
    reliefBox(code),
    infoPop(['Written rulings the district judge signed since Jan. 3, 2022; a ruling a magistrate judge signed is left out. Every bar, segment, and cell opens the rulings behind it with the words each rests on. Not measured: which side moved, outcomes of motions decided by short orders or minute entries, continuances, extensions, and hourly rates.', el('a', { href: 'methodology.html#procedure', textContent: 'Definitions and limits' })], { label: 'About this tab' }));
  const sec = (t) => el('h3', { className: 'pr-sec', textContent: t });
  const grid = (...p) => el('div', { className: 'pc-grid' }, ...p.filter(Boolean));
  box.replaceChildren(top,
    sec('Oral argument'), grid(oaPanel(code, rows), docketPanel(code)),
    sec('Motions to dismiss'), grid(r12Panel(code, rows), renewedPanel(code, rows)),
    sec('Summary judgment and experts'), grid(r56Panel(code, rows), timePanel(code, rows), crossPanel(code, rows), expertPanel(code, rows)),
    sec('Magistrate judges\u2019 reports'), grid(rrPanel(code)),
    sec('Other motions'), grid(otherPanel(code, rows)));
}

export { drawJudgePractice, procLoad };
