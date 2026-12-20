import { el, fmt, fmtDate, hashFor, joinAnd, legendItem, plural, state, todayIso } from './shared.js';
import { CNS, cnIndex, cnsFailed, counselLoad } from './counsel.js';
import { idbAll, trData } from './trials.js';
import { drawer, infoPop, tabs } from './components.js';
// ------------------------------------------------------------ counsel in tried cases
// Joins the counsel of record (data/counsel_index.json, through cnIndex()) to every case tried since 2020: the Federal
// Judicial Center's closed cases with a trial, the court's calendar and feed (a trial held, or a trial day already past),
// and bench-trial decisions. Shown on the Trials page (follows its judge picker) and on the Counsel page (follows its
// judge and side). Definition: methodology.html#trial-counsel.
// Who stood up at trial is in no free source (the pretrial order and minute entries are PACER documents), so the board
// lists counsel of record in a tried case and leaves out a relationship that ended (withdrawn, substituted, terminated)
// before the trial's first day.
const TC_ENDED = new Set(['withdrawn', 'substituted', 'terminated']);
const TC_SHOW = 5; const TC_MAX = 25;
const tcView = { by: 'pn', side: '' };   // attorneys (pn) or firms (fn); side '' both, 'p', 'd'
let tcMemo = null;

// Every tried case: { case, title, judge, kind jury|bench, start, judgment (1 plaintiff, 2 defendant, 3 both, 0 not recorded) }.
function triedCases() {
  const D = state.data; const T = trData(); const today = todayIso();
  if (tcMemo && tcMemo.idb === D.idb_trials && tcMemo.tr === D.trials && tcMemo.cases === state.cases) return tcMemo.list;
  const m = new Map();
  const put = (id, x) => { const o = m.get(id); if (!o) { m.set(id, { case: id, title: '', judge: '', kind: '', start: '', judgment: 0, ...x }); return; }
    Object.keys(x).forEach((k) => { if (x[k] && !o[k]) o[k] = x[k]; });
    if (x.start && o.start && x.start < o.start) o.start = x.start; };
  idbAll().forEach((r) => { if (r.trial) put(r.case, { title: r.title || [r.plt, r.def].filter(Boolean).join(' v. '), judge: r.judge, kind: r.kind === 'bench' ? 'bench' : 'jury',
    start: r.began || r.ended || r.term || '', judgment: [1, 2, 3].includes(r.judgment) ? r.judgment : 0 }); });
  (T.trials || []).forEach((t) => { const past = (t.days || []).filter((d) => d <= today);
    if (t.held || past.length) put(t.case, { title: t.title, judge: t.judge, kind: t.kind === 'bench' ? 'bench' : 'jury', start: past[0] || (t.days || [])[0] || '' }); });
  (T.decisions || []).forEach((d) => put(d.case, { title: d.title, judge: d.judge, kind: 'bench', start: d.date }));
  tcMemo = { idb: D.idb_trials, tr: D.trials, cases: state.cases, list: [...m.values()] };
  return tcMemo.list;
}

// Counsel rows in tried cases: one per attorney, case, and side, with the trial's facts. Sides p and d only.
function trialCounselRows(X) {
  const tried = new Map(triedCases().map((t) => [t.case, t]));
  const seen = new Set(); const out = [];
  X.rows.forEach((r) => {
    const t = tried.get(r.case); if (!t || !r.atty || (r.side !== 'p' && r.side !== 'd')) return;
    if (TC_ENDED.has(r.status) && t.start && r.last && r.last < t.start) return;
    const k = r.pn + '|' + r.case + '|' + r.side + '|' + r.fn; if (seen.has(k)) return; seen.add(k);
    out.push({ ...r, trial: t, won: t.judgment === (r.side === 'p' ? 1 : 2) });
  });
  return out;
}

// The board's entries: attorneys or firms by tried cases, most first, then the latest trial, then the name.
function trialLeaders(rows, by) {
  const m = new Map();
  rows.forEach((r) => { const key = r[by]; if (!key) return; let a = m.get(key);
    if (!a) m.set(key, (a = { key, name: '', at: '', firm: '', firmAt: '', cases: new Map(), people: new Set() }));
    const nm = by === 'pn' ? CNS.people[r.p].name : CNS.firms[r.f].name;
    if (!a.name || r.last > a.at) { a.name = nm; a.at = r.last; }
    if (by === 'pn' && r.f >= 0 && (!a.firm || r.last > a.firmAt)) { a.firm = CNS.firms[r.f].name; a.firmAt = r.last; }
    a.people.add(r.pn);
    const c = a.cases.get(r.case) || { t: r.trial, sides: new Set(), won: false };
    c.sides.add(r.side); if (r.won) c.won = true; a.cases.set(r.case, c); });
  return [...m.values()].map((a) => { const C = [...a.cases.values()];
    const latest = C.reduce((x, c) => (c.t.start > x ? c.t.start : x), '');
    const known = C.filter((c) => (c.t.judgment === 1 || c.t.judgment === 2) && c.sides.size === 1);
    return { ...a, n: C.length, latest, jury: C.filter((c) => c.t.kind === 'jury').length, bench: C.filter((c) => c.t.kind === 'bench').length,
      p: C.filter((c) => c.sides.has('p')).length, d: C.filter((c) => c.sides.has('d')).length,
      known: known.length, won: known.filter((c) => c.won).length, split: C.filter((c) => c.t.judgment === 3).length, list: C.map((c) => c.t).sort((x, y) => (y.start || '').localeCompare(x.start || '')) }; })
    .sort((x, y) => y.n - x.n || (y.latest || '').localeCompare(x.latest || '') || x.name.localeCompare(y.name));
}

// Places with ties: equal counts share the place.
const places = (L) => { let p = 0; return L.map((x, i) => (i && x.n === L[i - 1].n ? p : (p = i + 1))); };

function tcRow(x, i, place, max, isA) {
  const bar = el('span', { className: 'cn-br tc-br' });
  [['p', x.p], ['d', x.d]].forEach(([s, n]) => { if (!n) return; const seg = el('i', { className: 'tc-' + s }); seg.style.width = (n / max) * 100 + '%'; bar.append(seg); });
  const kinds = [x.jury ? plural(x.jury, 'jury trial') : '', x.bench ? plural(x.bench, 'bench trial') : ''].filter(Boolean).join(', ');
  const res = x.known ? `judgment for the client in ${fmt.int(x.won)} of ${fmt.int(x.known)}` : '';
  const split = x.split ? `judgment for both sides in ${fmt.int(x.split)}` : '';
  const sub = [isA ? x.firm : plural(x.people.size, 'attorney'), kinds, res, split].filter(Boolean).join(' \u00b7 ');
  const href = hashFor('counsel', { cn: isA ? { atty: x.key } : { firm: x.key } });
  const a = el('a', { className: 'cn-lr', href }, el('span', { className: 'cn-rk', textContent: String(place) }),
    el('span', { className: 'cn-nm' }, el('b', { textContent: x.name }), el('small', { textContent: sub })), bar, el('span', { className: 'cn-v', textContent: fmt.int(x.n) }));
  a.dataset.tip = [x.name, plural(x.n, 'tried case') + (x.p && x.d ? ` (${fmt.int(x.p)} for plaintiffs, ${fmt.int(x.d)} for defendants)` : x.d ? ', defense side' : ', plaintiff side'),
    ...x.list.slice(0, 6).map((t) => '\u2022 ' + (t.title || t.case) + (t.start ? ', ' + fmtDate(t.start) : '')), x.list.length > 6 ? plural(x.list.length - 6, 'more case') : ''].filter(Boolean).join('\n');
  return a;
}

// Draws the board into box. opts: judge (a district judge's code, or ''), side ('' lets the board's own switch decide),
// lock (true: the side comes from the page, so the board shows no side switch), redraw (called after a switch).
function drawTrialCounsel(box, { judge = '', side, lock = false, redraw } = {}) {
  if (!box) return;
  const again = () => (redraw ? redraw() : drawTrialCounsel(box, { judge, side, lock, redraw }));
  if (!CNS && !cnsFailed) { box.replaceChildren(el('p', { className: 'status', textContent: 'Reading the counsel records\u2026' })); counselLoad().then(again); return; }
  const X = cnIndex();
  if (!X) { box.replaceChildren(el('p', { className: 'empty', textContent: cnsFailed ? 'The counsel data did not load.' : 'Counsel of record has not been collected yet.' })); return; }
  const S = state.stats; const sd = lock ? side || '' : tcView.side; const isA = tcView.by === 'pn';
  const tried = triedCases().filter((t) => !judge || t.judge === judge);
  const tset = new Set(tried.map((t) => t.case));
  const all = trialCounselRows(X).filter((r) => tset.has(r.case));
  const rows = all.filter((r) => !sd || r.side === sd);
  const L = trialLeaders(rows, tcView.by).slice(0, TC_MAX);
  const withC = new Set(all.map((r) => r.case)).size;
  const forWhom = { p: ' for plaintiffs', d: ' for defendants' }[sd] || '';
  const where = judge ? ` before Judge ${S.names[judge] || judge}` : '';
  const noun = isA ? 'attorney' : 'firm';
  let head = `Counsel of record in cases tried since 2020${where}`;
  const top = L.length ? L.filter((x) => x.n === L[0].n) : [];
  if (L.length && L[0].n > 1 && top.length <= 3) {
    const who = joinAnd(top.map((x) => x.name)); const lead = isA ? '' : 'Attorneys at ';
    head = top.length === 1 ? `${lead}${who} ${isA ? 'appears' : 'appear'} as counsel${forWhom} in more cases tried since 2020${where} than any other ${noun}: ${fmt.int(L[0].n)}.`
      : `${lead}${who} each appear as counsel${forWhom} in ${fmt.int(L[0].n)} cases tried since 2020${where}, more than any other ${noun}.`;
  }
  const h = el('h2', { className: 'fd-finding' + (head.endsWith('.') ? ' finding' : ''), id: 'h-tc-' + box.id, textContent: head });
  const info = infoPop([
    'A tried case is a case tried since 2020: a closed case the Federal Judicial Center\u2019s database records as tried, a trial held or a trial day past on the court\u2019s calendar or feed, or a findings-of-fact decision after a bench trial.',
    'Counsel are the attorneys of record the site has on file for the case from public records. The record does not show who examined witnesses at trial. An attorney who withdrew, was substituted, or was terminated before the first day of trial is left out.',
    'Judgment for the client counts the closed cases in which the clerk recorded the judgment for the attorney\u2019s side, out of those with a judgment for one side. A judgment for both sides is counted apart.',
    el('p', {}, el('a', { href: 'methodology.html#trial-counsel', textContent: 'How we count' }))], { label: 'About these counts' });
  const byTabs = tabs({ items: [['pn', 'Attorneys'], ['fn', 'Firms']], active: tcView.by, label: 'List by', onChange: (k) => { tcView.by = k; again(); } });
  const sideTabs = lock ? null : tabs({ items: [['', 'Both sides'], ['p', 'Plaintiff side'], ['d', 'Defense side']], active: tcView.side, label: 'Side', onChange: (k) => { tcView.side = k; again(); } });
  const legend = el('div', { className: 'jlegend tc-legend' }, legendItem('var(--judge)', 'For plaintiffs'), legendItem('var(--series-2)', 'For defendants'));
  const max = L.length ? L[0].n : 1; const pl = places(L);
  const list = L.length ? drawer(L.map((x, i) => tcRow(x, i, pl[i], max, isA)), { limit: TC_SHOW, className: 'cn-lb', more: (n) => 'Show the top ' + n })
    : el('p', { className: 'empty', textContent: tried.length ? `No ${noun} on file in these tried cases${forWhom}.` : 'No tried case on file.' });
  const cover = el('p', { className: 'foot-note tc-cover', textContent: `Counsel is on file for ${fmt.int(withC)} of the ${plural(tried.length, 'case')} tried since 2020${where}.` });
  box.replaceChildren(el('header', { className: 'fd cn-fd' }, el('div', { className: 'fd-eyebrow' }, el('span', { textContent: 'Trial counsel' }), info), h),
    el('div', { className: 'tc-sw' }, byTabs.el, sideTabs ? sideTabs.el : null, legend), el('div', { className: 'pb' }, list, cover));
}

// The counsel of record in one case, by side, for the Trials page's lists. null until the counsel data is read.
let tcByCase = null;
function trialCaseCounsel(id) {
  const X = CNS ? cnIndex() : null; if (!X) return null;
  if (!tcByCase || tcByCase.X !== X) {
    const m = new Map();
    X.rows.forEach((r) => { if (!r.atty || (r.side !== 'p' && r.side !== 'd')) return; let c = m.get(r.case); if (!c) m.set(r.case, (c = { p: new Map(), d: new Map() }));
      c[r.side].set(r.pn, CNS.people[r.p].name); });
    tcByCase = { X, m };
  }
  const c = tcByCase.m.get(id);
  return c ? { p: [...c.p.entries()], d: [...c.d.entries()] } : { p: [], d: [] };
}

export { drawTrialCounsel, trialCaseCounsel, trialCounselRows, trialLeaders, triedCases };
