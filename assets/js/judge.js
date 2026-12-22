import { $, CATS, cap, ord, writeHash, FEW, MCATS, MCAT_LONG, PAGE_BINS, SAFE_URL, addDays, axisStyle, drawRules, el, emptyChart, fact, fillTypeSelect, findHref, fmt, fmtDate, fmtMonth, fmtShort, frame, groupedColumns, hashFor, hourClock, isWorkday, joinAnd, judgesAlpha, later, legendItem, lineChart, linkKind, magData, mcatLabel, median, meritsOf, monthColumns, numLink, ocBar, opinionLink, outcomePill, pageCount, pctOf, plural, setHead, sinceWhen, state, textMatch, tipHide, tipShow, todayIso, typeMatch, utc, zeroCats } from './shared.js';
import { ca5Mix, ca5Rows, ca5Since, judgePlaces, rateNote } from './home.js';
import { chip, drawer, factTile, infoPop, stripChart, tabs } from './components.js';
import { followStar } from './follow.js';
import * as CN from './counsel.js';  // the counsel index; the Counsel page owns the counting rules (judgeCounselTop)
const { cnIndex, counselLoad } = CN;
import { motionTable } from './motions.js';
import { drawJudgeCjra, drawJudgeTrials, idbAll } from './trials.js';
import { ACT_DAYS, actItems, activity, cleanEvent } from './activity.js';
import { CAL_SRC, calEvents, drawJudgeCal, fmtTime, mondayOf } from './calendar.js';
import { caseHref, dayWord, waitSamples } from './cases.js';
import { magHref, magJudges } from './magistrates.js';
import { drawJudgePending } from './pending.js';
// ------------------------------------------------------------ page: one judge
// ------------------------------------------------------------ judge dossier (redesign, Dec. 19, 2026)
// One sentence and a fingerprint (the judge's place among the district judges on eight measures), the three to five
// measures on which the judge stands furthest from the median judge, then five tabs. A tab's charts are drawn when the
// tab is first shown after a render, because a chart sizes itself to a visible box.
const JTABS = [['rulings', 'Rulings'], ['pace', 'Pace'], ['docket', 'Docket now'], ['counsel', 'Counsel who appear'], ['requirements', 'Requirements']];
// Each panel's name, kept as the eyebrow over the finding that setHead() writes into the heading (judge, magistrate, and trial pages).
document.querySelectorAll('.jd .ph h2').forEach((h) => { const t = h.firstChild && h.firstChild.nodeType === 3 ? h.firstChild.textContent : h.textContent; h.dataset.eyebrow = t.trim(); });
const jtabKey = () => (JTABS.some(([k]) => k === state.jtab) ? state.jtab : 'rulings');
let jdDrawn = new Set(); let jdCtx = null; let jdTabs = null;

function renderJudge() {
  const S = state.stats; const code = state.judge;
  const name = S.names[code];
  const or = S.orders.find((r) => r.code === code); const op = S.opinions.find((r) => r.code === code);
  if (state.jf.judge !== code) state.jf = { q: '', type: '', judge: code };
  document.title = 'Judge ' + name + ' · EDLA Analyzer';
  $('j-name').textContent = 'Judge ' + name; $('j-crumb').textContent = name; $('j-code').textContent = code;
  const P = state.pages[code]; const sec = P && P.contact && P.contact.section;
  $('j-section').hidden = !sec; $('j-section').textContent = sec ? 'Section ' + sec : '';
  $('j-full').textContent = P && P.title ? P.title : '';
  const meta = (state.period ? 'Last ' + state.period + ' days. ' : '') + 'Written opinions counted from ' + fmtDate(op.start) + '; civil orders from ' + fmtDate(or.start) + '. Data through ' + fmtDate(S.through) + rateNote(S) + (S.opThrough < S.through ? '; written opinions through ' + fmtDate(S.opThrough) : '') + '.';
  $('j-meta').textContent = meta;
  $('j-meta-i').replaceChildren(infoPop([meta, ' ', el('a', { href: 'methodology.html#profile', textContent: 'Definitions' })], { label: 'Periods counted' }));
  const list = judgesAlpha(); const i = list.findIndex((j) => j.code === code);
  const near = (c) => hashFor('judge', { judge: c, jtab: state.jtab });
  $('j-prev').href = near(list[(i - 1 + list.length) % list.length].code); $('j-next').href = near(list[(i + 1) % list.length].code);
  const pick = $('j-pick'); if (!pick.options.length) pick.append(...list.map((j) => new Option('Judge ' + j.name, j.code))); pick.value = code;
  $('j-star').replaceChildren(followStar('judge', code, { label: 'Judge ' + name }));
  $('j-compare').href = hashFor('compare', { cmp: [code, ...state.vs.filter((c) => c !== code)] });

  drawJudgeIntro(code, name);

  // Tabs. A render (new judge, new period, new data) clears what was drawn; the tab shown is drawn now.
  jdCtx = { code, name, or, op }; jdDrawn = new Set();
  if (!jdTabs) { jdTabs = tabs({ items: JTABS, active: jtabKey(), label: 'Sections of the judge page', onChange: (k) => { state.jtab = k === 'rulings' ? '' : k; showJudgeTab(); writeHash(); } }); $('j-tabs').replaceChildren(jdTabs.el);
    document.querySelectorAll('#page-judge .jd-pane').forEach((p) => p.setAttribute('aria-labelledby', jdTabs.panelId(p.dataset.tab))); }
  showJudgeTab();
}
function showJudgeTab() {
  const k = jtabKey(); jdTabs.set(k);
  document.querySelectorAll('#page-judge .jd-pane').forEach((p) => { p.hidden = p.dataset.tab !== k; });
  if (!jdDrawn.has(k) && jdCtx) { jdDrawn.add(k); JTAB_DRAW[k](jdCtx); }
}
const JTAB_DRAW = {
  rulings: ({ code, name, or, op }) => { drawJudgeOutcomes(op, name); drawJudgeDecided(code, name, op); drawJudgeHabits(or, op, name); drawFeed(); drawJudgeAppeals(code, name); drawJudgeTrials(code, name);
    $('j-trials-panel').hidden = !idbAll().some((r) => r.trial && r.judge === code); },
  pace: ({ code, name, or, op }) => { drawJudgeActivity(or, op, name); drawJudgePace(code, name, or, op); },
  docket: ({ code, name }) => {
    drawJudgePending(code, name); drawJudgeMotions(code); drawJudgeCal(code, name); drawJudgeCjra(code, name); drawJudgeDocket(code, name);
    // The reported pending matters list every motion; five show until opened.
    const cj = $('j-cjra').querySelector('table tbody'); if (cj) capKids(cj, 5, 'Show all ' + cj.children.length + ' motions', cj.closest('.scroll') || cj.closest('table'));
    const acts = activity().rows.filter((r) => r.judge === code);
    if (acts.length) setHead('h-jact', `The court's feed shows ${plural(acts.length, 'docket entry', 'docket entries')} in Judge ${name}'s cases in the last ${ACT_DAYS} days.`);
    $('j-act-box').replaceChildren(drawer(actItems(acts.slice(0, 40), { empty: 'Nothing in the last ' + ACT_DAYS + ' days.' }), { tag: 'ol', className: 'act compact', limit: 5 }));
    $('j-act-all').href = hashFor('activity', { act: { judge: code, days: '14' } });
  },
  counsel: ({ code, name }) => drawJudgeCounselTab(code, name),
  requirements: ({ code, name }) => drawRules(code, name),
};

// Hide a list's children past the first `limit` (rows of a table body, bars of a chart) and put a "Show all" button
// after `after` (the list itself by default). keep: children that always show (a total row).
function capKids(box, limit, label, after = box, keep = () => false) {
  const kids = [...box.children].filter((n) => !keep(n));
  const old = after.nextElementSibling; if (old && old.classList.contains('drawer-more')) old.remove();
  if (kids.length <= limit) return;
  kids.forEach((n, i) => { if (i >= limit) n.hidden = true; });
  const b = el('button', { type: 'button', className: 'drawer-more', textContent: label }); b.setAttribute('aria-expanded', 'false');
  b.addEventListener('click', () => { const open = b.getAttribute('aria-expanded') !== 'true'; kids.forEach((n, i) => { if (i >= limit) n.hidden = !open; });
    b.setAttribute('aria-expanded', String(open)); b.textContent = open ? 'Show fewer' : label; });
  after.after(b);
}

// An info mark after a heading the finding sentence has replaced (setHead keeps the heading's first text node).
// Each mark ends with a link to the definition on the methodology page: the anchor given, else the page's own section.
const NOTE_ANCHOR = { judge: 'profile', judges: 'home', trials: 'trials', magistrates: 'magistrates', magistrate: 'magistrates', compare: 'compare' };
function noteMark(id, note, anchor) { const h = $(id); if (!h) return; h.querySelectorAll('button.info').forEach((n) => n.remove());
  const a = anchor || NOTE_ANCHOR[state.page] || 'definitions';
  h.append(' ', infoPop([...(Array.isArray(note) ? note : [note]), ' ', el('a', { href: 'methodology.html#' + a, textContent: 'How we count' })])); }

// Counsel who appear before the judge: from the counsel index (data/counsel_index.json), distinct cases per attorney
// and per firm on each side, in the judge's civil cases. Read the first time the tab opens.
function drawJudgeCounselTab(code, name) {
  const box = $('j-cn'); $('j-cn-all').href = hashFor('counsel', { cn: { judge: code } });
  const X0 = cnIndex();
  if (!X0) { box.replaceChildren(el('p', { className: 'cap', textContent: 'Reading the counsel records…' }));
    counselLoad().then(() => { if (state.page === 'judge' && state.judge === code && cnIndex()) drawJudgeCounselTab(code, name); else if (!cnIndex()) box.replaceChildren(el('p', { className: 'cap', textContent: 'The counsel records did not load.' })); }); return; }
  const rows = X0.rows.filter((r) => r.judge === code && (r.side === 'p' || r.side === 'd') && !/^pro se\b/i.test(X0.C.people[r.p].name));
  const cases = new Set(rows.map((r) => r.case));
  const mine = new Set([...X0.rows.filter((r) => r.judge === code).map((r) => r.case)]);
  if (!rows.length) { box.replaceChildren(el('p', { className: 'cap', textContent: `The counsel records do not name an attorney on either side in Judge ${name}'s cases.` })); return; }
  const agg = (side, key, nameOf, hrefOf) => {
    const m = new Map();
    rows.filter((r) => r.side === side && r[key]).forEach((r) => { let a = m.get(r[key]); if (!a) m.set(r[key], (a = { key: r[key], name: nameOf(r), cases: new Set(), at: '' })); a.cases.add(r.case); if (r.last > a.at) { a.at = r.last; a.name = nameOf(r); } });
    return [...m.values()].map((a) => ({ ...a, n: a.cases.size, href: hrefOf(a.key) })).sort((x, y) => y.n - x.n || x.name.localeCompare(y.name));
  };
  const C = X0.C;
  const people = (side) => agg(side, 'pn', (r) => C.people[r.p].name, (k) => hashFor('counsel', { cn: { atty: k } }));
  const firms = (side) => agg(side, 'fn', (r) => C.firms[r.f].name, (k) => hashFor('counsel', { cn: { firm: k } }));
  const sideCases = (side) => new Set(rows.filter((r) => r.side === side).map((r) => r.case)).size;
  const col = (title, list, side, kind) => {
    const top = list.length ? list[0].n : 1;
    const items = list.slice(0, 25).map((a) => { const bar = el('span', { className: 'jd-cbar' }, el('i')); bar.firstChild.style.width = Math.max(4, (a.n / top) * 100) + '%';
      bar.firstChild.style.background = side === 'p' ? 'var(--side-p, var(--judge))' : 'var(--side-d, var(--series-2))';
      return el('div', { className: 'jd-crow' }, el('span', { className: 'jd-cn' }, chip(kind, { id: a.key, label: a.name, href: a.href })), bar, el('b', { textContent: fmt.int(a.n), title: plural(a.n, 'case') })); });
    return el('div', { className: 'jd-ccol' }, el('h3', { textContent: title }), items.length ? drawer(items, { limit: 5, more: (n) => 'Show ' + n }) : el('p', { className: 'cap', textContent: 'None on file.' }));
  };
  // The Counsel page's own ranking where it is on this branch (judgeCounselTop: mass filings count once as matters,
  // ties to the latest appearance), so the two pages agree; otherwise distinct cases from the index.
  const top = (side, by, own) => { const L = typeof CN.judgeCounselTop === 'function' ? CN.judgeCounselTop(code, side, by, 25) : null;
    return Array.isArray(L) ? L.map((a) => ({ key: a.key, name: a.name, n: a.n, href: a.href })) : own(side); };
  const pp = top('p', 'pn', people); const dp = top('d', 'pn', people); const pf = top('p', 'fn', firms); const df = top('d', 'fn', firms);
  const unit = typeof CN.judgeCounselTop === 'function' ? 'matter' : 'case';  // judgeCounselTop counts a mass filing once
  const lead = [pf[0] && `${pf[0].name} appears for plaintiffs in ${plural(pf[0].n, unit)}`, df[0] && `${df[0].name} appears for defendants in ${plural(df[0].n, unit)}`].filter(Boolean);
  setHead('h-jcn', lead.length ? `In Judge ${name}'s cases with counsel on file, ${joinAnd(lead)}.` : `Counsel who appear before Judge ${name}`);
  noteMark('h-jcn', `Distinct civil cases assigned to Judge ${name} in which the counsel records name the attorney or the firm on that side: ${fmt.int(cases.size)} of the ${fmt.int(mine.size)} cases of Judge ${name}'s with any counsel on file. Figures come from available public records; the Counsel page gives the sources.`, 'counsel');
  box.replaceChildren(
    el('div', { className: 'jd-cfacts' }, factTile({ value: fmt.int(cases.size), label: 'Cases with counsel on either side' }), factTile({ value: fmt.int(sideCases('p')), label: 'with plaintiff-side counsel' }),
      factTile({ value: fmt.int(sideCases('d')), label: 'with defense-side counsel' }), factTile({ value: fmt.int(new Set(rows.map((r) => r.pn)).size), label: 'Attorneys named' })),
    el('div', { className: 'jd-cgrid' }, col('Plaintiff-side firms', pf, 'p', 'firm'), col('Defense-side firms', df, 'd', 'firm'), col('Plaintiff-side attorneys', pp, 'p', 'attorney'), col('Defense-side attorneys', dp, 'd', 'attorney')));
}

// Printing a judge page prints every tab: each pane is shown and drawn first.
window.addEventListener('beforeprint', () => {
  if (state.page !== 'judge' || !jdCtx) return;
  document.querySelectorAll('#page-judge .jd-pane').forEach((p) => { p.hidden = false; });
  JTABS.forEach(([k]) => { if (!jdDrawn.has(k)) { jdDrawn.add(k); JTAB_DRAW[k](jdCtx); } });
});
window.addEventListener('afterprint', () => { if (state.page === 'judge' && jdTabs) showJudgeTab(); });

// The opening sentence, the fingerprint, and the standout figures.
function drawJudgeIntro(code, name) {
  const M = judgePlaces(code);
  const placed = M.filter((m) => m.rank && m.value != null);
  // The figures the judge stands furthest from the median judge on: places in the top or bottom quarter first, then
  // the next furthest, three to five in all.
  const far = placed.slice().sort((a, b) => b.z - a.z || FP_ORDER.indexOf(a.key) - FP_ORDER.indexOf(b.key));
  const stand = far.filter((m) => m.z >= 0.6).slice(0, 5);
  while (stand.length < 3 && far[stand.length]) stand.push(far[stand.length]);
  const [a, b] = stand;
  $('j-lede').textContent = !a ? `Judge ${name} does not yet have enough rulings on file for a place among the district judges.`
    : `Judge ${name} ${a.say}, ${the(a.place)}` + (b ? `, and ${b.say}, ${the(b.place)}.` : '.');
  $('h-fp').textContent = `Where Judge ${name} stands among the ${M[0].rows.length} district judges`;
  $('j-fp-i').replaceChildren(infoPop(['Each row places every district judge on one figure. The large blue dot is Judge ' + name + '; the tick is the median judge. A dot in outline rests on fewer than ' + FEW + ' rulings and takes no place. A dot opens that judge\'s page. ',
    el('a', { href: 'methodology.html#fingerprint', textContent: 'Definitions' })], { label: 'How to read the fingerprint' }));
  const rowsFp = M.map((m) => ({ ...m, placeNode: el('a', { className: 'sc-place', href: m.href, textContent: m.place ? cap(m.place) : m.few ? 'Fewer than ' + FEW + ' rulings' : 'Not placed' }) }));
  const ca5 = ca5Measure(code); if (ca5) rowsFp.push(ca5);
  $('j-fp').replaceChildren(el('div', { className: 'sc-stack jd-fp' }, ...rowsFp.map((m) => stripChart(m.rows, { subject: code, fmt: m.fmt, label: m.label, lowFirst: m.lowFirst, info: m.cap, place: m.placeNode }))));
  drawStandouts(code);
}
// The Fifth Circuit row of the fingerprint, once the judge has a decision on file: decisions on appeal from rulings
// each judge signed (ca5Rows()). Every count rests on fewer than five decisions until a judge has five, so those dots
// are drawn in outline and the row states a count, not a place.
function ca5Measure(code) {
  const R = ca5Rows().filter((a) => !a.mj); const S = state.stats;
  const n = (c) => R.filter((a) => a.signer === c).length; if (!n(code)) return null;
  const rows = S.opinions.map((o) => ({ code: o.code, name: o.name, v: n(o.code), few: n(o.code) < FEW }));
  const mine = n(code); const rev = R.filter((a) => a.signer === code && a.cls === 'reversed').length;
  return { label: 'Fifth Circuit decisions', rows, fmt: (v) => fmt.int(v), lowFirst: false,
    cap: 'Fifth Circuit decisions on appeal from a ruling the judge signed, since ' + fmtDate(ca5Since()) + '. Fewer than ' + FEW + ' decisions per judge, so the row gives counts and no place.',
    placeNode: el('a', { className: 'sc-place', href: '#judges/appeals', textContent: plural(mine, 'decision') + (rev ? ', ' + fmt.int(rev) + ' reversed or vacated' : '') }) };
}

// Standout records: the facts from the docket (judgeFacts) that the fingerprint does not show, each ranked against the
// same record for every district judge. Tiles show the records in the top or bottom quarter, furthest first, up to
// four; none when nothing stands out.
const REC_WORDS = { longest: ['longest', 'shortest'], long20: ['highest', 'lowest'], opday: ['most', 'fewest'], opmonth: ['most', 'fewest'], run: ['longest', 'shortest'],
  case: ['most', 'fewest'], ordday: ['most', 'fewest'], early: ['earliest', 'latest'], late: ['latest', 'earliest'] };
const REC_NOTE = { longest: 'The longest written opinion with a page count.', long20: 'The share of written opinions with a page count that run 20 pages or more.',
  opday: 'The most written opinions dated the same day.', opmonth: 'The most written opinions in one calendar month.', run: 'The most consecutive working days with at least one written opinion.',
  case: 'The most written opinions in one case.', ordday: 'The most civil orders entered on one day.', early: 'The earliest time of day a civil order was entered (Central).', late: 'The latest time of day a civil order was entered (Central).' };
let recMemo = null;
function allRecords() {
  const S = state.stats; if (recMemo && recMemo.S === S) return recMemo.by;
  const by = new Map();
  S.opinions.forEach((op) => { const or = S.orders.find((r) => r.code === op.code); if (!or) return;
    const ords = state.data.orders.filter((o) => o.judge === op.code && o.date >= or.start && o.date <= S.through);
    by.set(op.code, judgeFacts(op.code, op.name, or, op, ords)); });
  recMemo = { S, by }; return by;
}
function drawStandouts(code) {
  const by = allRecords(); const mine = by.get(code) || [];
  const picks = mine.filter((f) => f.id && Number.isFinite(f.num)).map((f) => {
    const vals = [...by.values()].map((L) => (L.find((x) => x.id === f.id) || {}).num).filter((v) => Number.isFinite(v));
    const n = vals.length; if (n < 3) return null;
    const better = (v) => (f.asc ? v < f.num : v > f.num);
    const rank = 1 + vals.filter(better).length; const tied = vals.filter((v) => v === f.num).length;
    const fromEnd = n - (rank + tied - 1) + 1; const w = REC_WORDS[f.id] || ['highest', 'lowest'];
    const word = rank === 1 ? w[0] : fromEnd === 1 ? w[1] : rank <= n / 2 ? ord(rank) + ' ' + w[0] : ord(fromEnd) + ' ' + w[1];
    const z = Math.abs((rank - 1 + (tied - 1) / 2) / (n - 1) - 0.5) * 2;
    return { f, z, place: cap((tied > 1 ? 'tied for ' : '') + word + ' of ' + n + ' judges') };
  }).filter((x) => x && x.z >= 0.6).sort((a, b) => b.z - a.z).slice(0, 4);
  // Two or more standouts are tiles; one is a sentence under the lede, since a lone tile reads as orphaned.
  const box = $('j-stand'); const one = $('j-stand-one'); const lone = picks.length === 1 && picks[0].f.say;
  box.hidden = picks.length < 2 && !!lone || !picks.length; one.hidden = !lone;
  one.textContent = lone ? `Judge ${state.stats.names[code]} ${picks[0].f.say}, ${the(picks[0].place.replace(/^[A-Z]/, (c) => c.toLowerCase()))}.` : '';
  box.replaceChildren(...(lone ? [] : picks.map(({ f, place }) => factTile({ value: f.v, label: f.k, count: f.sub, place, info: REC_NOTE[f.id], href: f.href }))));
}
const the = (place) => (/^tied/.test(place) ? place : 'the ' + place);
const FP_ORDER = ['days', 'r12', 'r56', 'pages', 'perday', 'perweek', 'pending', 'trials'];

function drawJudgeOutcomes(op, name) {
  const S = state.stats; const code = op.code;
  $('j-oc-cap').textContent = ''; const ocNote = `Granted means granted in full, with or without leave to amend. The thin bar under each row shows all judges. An outlined bar rests on fewer than ${FEW} rulings with a known outcome.`;
  const shown = MCATS.filter(([k]) => op.cats[k].n).sort((a, b) => op.cats[b[0]].n - op.cats[a[0]].n);
  const hasDays = shown.some(([k]) => op.cats[k].nDays);
  const cols = ['Motion type', 'Rulings', 'Known outcome', 'Outcomes', 'Granted in full', 'All judges'].concat(hasDays ? ['Median days to ruling'] : []);
  const head = el('thead', {}, el('tr', {}, ...cols.map((c, i) => {
    const th = el('th', { textContent: c, className: i === 0 || i === 3 ? '' : 'r' });
    if (c === 'Known outcome') th.title = 'Rulings whose outcome could be read from the docket text or the order';
    if (c === 'Granted in full') th.title = 'Share of rulings with a known outcome that were granted in full (with or without leave to amend)';
    if (c === 'All judges') th.title = 'The same share for all 16 judges combined';
    if (c === 'Median days to ruling') th.title = 'Calendar days from the motion\'s docket date to the ruling; n is how many rulings have a filing date';
    return th;
  })));
  const line = (label, t, pool, type, total) => {
    const preset = { judge: code, type, by: 'dj' };
    const few = t.known && t.known < FEW;
    const tr = el('tr', { className: total ? 'total' : '' });
    tr.append(el('td', { className: 'txt', title: MCAT_LONG[type] || '' }, mcatLabel[type] ? el('a', { className: 'judge', href: hashFor('motions', { mo: { type, who: code } }), textContent: label, title: 'Outcomes, time to ruling, and the rulings to read' }) : label),
      el('td', { className: 'num' }, t.n ? numLink(fmt.int(t.n), findHref(preset)) : '0'),
      el('td', { className: 'num' + (t.known ? '' : ' dim') }, t.known ? numLink(fmt.int(t.known), findHref({ ...preset, oc: 'known' }), 'List the rulings with a known outcome') : '0'));
    const cell = el('td', { className: 'ocwrap' }, ocBar(t, { labels: true, who: 'Judge ' + name, href: (k) => findHref({ ...preset, oc: k }) }), ocBar(pool, { thin: true, who: 'All judges' }));
    tr.append(cell,
      el('td', { className: 'num' + (few || !t.known ? ' dim' : '') }, t.known ? fmt.pct0(t.granted / t.known) : '—'),
      el('td', { className: 'num dim allj' }, pool.known ? fmt.pct0(pool.granted / pool.known) : '—'));
    tr.children[1].dataset.l = 'rulings'; tr.children[2].dataset.l = 'known'; tr.children[4].dataset.l = 'granted';
    if (hasDays) tr.append(el('td', { className: 'num days' + (t.medDays == null ? ' dim' : ''), textContent: t.medDays == null ? '—' : fmt.med(t.medDays) + ' (n=' + t.nDays + ')', title: t.p25 != null ? 'Middle half: ' + fmt.med(t.p25) + ' to ' + fmt.med(t.p75) + ' days' : '' }));
    return tr;
  };
  const body = el('tbody', {}, ...shown.map(([k, label]) => line(label, op.cats[k], S.pooled[k], k)), line('All motion rulings', op.motions, S.pooled.motions, 'motion', true));
  if (!shown.length) body.prepend(el('tr', {}, el('td', { className: 'txt dim', colSpan: cols.length, textContent: 'No motion rulings in this period.' })));
  $('j-oc-table').replaceChildren(head, body);
  capKids(body, 5, 'Show all ' + shown.length + ' motion types', $('j-oc-table').parentNode, (n) => n.classList.contains('total'));
  const none = MCATS.filter(([k]) => !op.cats[k].n).map(([, l]) => l);
  const t = op.motions; const notes = [];
  if (op.mj_motions) notes.push(`The table counts the rulings Judge ${name} signed. Magistrate judges signed ${plural(op.mj_motions, 'more motion ruling')} in Judge ${name}'s cases.`);
  if (none.length && shown.length) notes.push('None in this period: ' + none.join(', ') + '.');
  if (t.nDays) notes.push(`Days to ruling: ${fmt.int(t.nDays)} of ${plural(t.n, 'ruling')} dated.`);
  if (t.nHearing) notes.push(`Hearing set while pending: ${fmt.int(t.hearings)} of ${fmt.int(t.nHearing)}.`);
  $('j-oc-foot').replaceChildren(notes.join(' ') + (notes.length ? ' ' : ''), el('a', { href: hashFor('motions', { mo: { type: 'r12', who: code } }), textContent: `Judge ${name} on each kind of motion →` }));
  const part = [[op.cats.r12, 'Rule 12'], [op.cats.r56, 'Rule 56']].filter(([c]) => c.known).map(([c, l]) => `${fmt.pct0(c.granted / c.known)} of the ${fmt.int(c.known)} ${l} rulings`);
  const said = part.length ? joinAnd(part) : op.motions.known ? `${fmt.pct0(op.motions.granted / op.motions.known)} of the ${fmt.int(op.motions.known)} motion rulings` : '';
  setHead('h-oc', said && `Judge ${name} granted ${said} whose outcome is known.`);
  noteMark('h-oc', ocNote);
}

function drawJudgeActivity(or, op, name) {
  const S = state.stats; const code = op.code; const judge = 'var(--judge)'; const court = 'var(--court)';
  $('j-act-legend').replaceChildren(legendItem(judge, 'Judge ' + name), legendItem(court, 'Court'));
  lineChart($('c-j-weekly'), { rows: S.weekly, fmtY: fmt.d1, label: 'Orders per working day by week, Judge ' + name + ' and the median judge',
    series: [{ label: 'Judge ' + name, color: judge, get: (r) => r[code] || 0 }, { label: 'Median judge', color: court, get: (r) => r.median || 0 }] });
  monthColumns($('c-j-monthly'), { rows: S.monthly, label: 'Written opinions by month, Judge ' + name,
    keys: [{ k: 'merits', label: 'Dispositive rulings', color: judge }, { k: 'rest', label: 'Other opinions and R&Rs', color: court }],
    get: (r, k) => { const c = r.by[code] || zeroCats(); return k === 'merits' ? meritsOf(c) : c.other + c.rr; },
    href: (r) => findHref({ judge: code, month: r.month }) });
  const days = [['mon', 'Mon'], ['tue', 'Tue'], ['wed', 'Wed'], ['thu', 'Thu'], ['fri', 'Fri']];
  if (!or.orders) emptyChart($('c-j-dow'), 168, 'No civil orders in this period');
  else groupedColumns($('c-j-dow'), { cats: days.map(([k]) => k), catLabel: (k) => days.find((d) => d[0] === k)[1], fmtY: fmt.pct0, label: 'Share of orders by weekday',
    tipTitle: (k) => days.find((d) => d[0] === k)[1] + ': share of civil orders',
    series: [{ label: 'Judge ' + name, color: judge, values: days.map(([k]) => or[k]) }, { label: 'All judges', color: court, values: days.map(([k]) => S.dowCourt[k]) }] });
  setHead('j-h-weekly', `Judge ${name} has issued ${fmt.d1(or.per_day)} civil orders per working day ${sinceWhen(or.start)}; the median judge has issued ${fmt.d1(S.totals.medPerDay)}.`);
  setHead('j-h-monthly', `Judge ${name} has issued ${fmt.int(op.total)} written opinions ${sinceWhen(op.start)}; ${fmt.int(op.merits)} were dispositive rulings.`);
  if (or.orders) { const top = days.reduce((a, [k]) => (or[k] > or[a] ? k : a), 'mon'); const full = { mon: 'Monday', tue: 'Tuesday', wed: 'Wednesday', thu: 'Thursday', fri: 'Friday' };
    setHead('j-h-dow', `${full[top]} is Judge ${name}'s busiest day for civil orders: ${fmt.pct0(or[top])} of the total, against ${fmt.pct0(S.dowCourt[top])} for all judges.`); }
}

function drawJudgeHabits(or, op, name) {
  const S = state.stats;
  const habNote = `Civil orders ${sinceWhen(or.start)}, and the orders chambers marked for the Written Opinions Report. The figure measures how often chambers uses that designation. An order that gives reasons without the designation is not counted.`;
  if (or.orders) setHead('h-habits', `Judge ${name} marked ${fmt.pct0(op.written_window / or.orders)} of ${fmt.int(or.orders)} civil orders as written opinions; the median judge marked ${fmt.pct0(S.totals.medWrittenShare)}.`);
  $('j-habits').replaceChildren(
    fact('Civil orders', fmt.int(or.orders), fmt.int(or.text_orders) + ' entered as text orders (' + pctOf(or.text_orders, or.orders) + ')'),
    fact('Marked as written opinions', fmt.int(op.written_window), pctOf(op.written_window, or.orders) + ' of orders · median judge ' + fmt.pct0(S.totals.medWrittenShare)),
    fact('Orders on motions', fmt.int(or.motion_orders), 'orders whose docket event names a motion'),
    fact('Written opinions on motions', fmt.int(op.written_motions), pctOf(op.written_motions, or.motion_orders) + ' of orders on motions'),
  );
  noteMark('h-habits', habNote);
}

function drawJudgeMotions(code) {
  const S = state.stats; const M = S.motions.filter((m) => m.judge === code);
  $('j-motions-all').href = hashFor('motions', { mo: { type: 'pending' }, mt: { judge: code, view: 'pending' } });
  const box = $('j-motions');
  if (!M.length) {
    box.replaceChildren(el('p', { className: 'cap', textContent: S.motionsSince
      ? `None since ${fmtDate(S.motionsSince)}.`
      : 'No motions have been recorded yet.' }));
    return;
  }
  const past = M.filter((m) => m.past); const waiting = M.filter((m) => !m.ruled);
  const rows = waiting.slice(0, 5);
  setHead('h-jm', `${fmt.int(waiting.length)} of Judge ${S.names[code]}'s ${fmt.int(M.length)} recorded motions have no ruling on the docket.`);
  box.replaceChildren(
    el('div', { className: 'facts' }, fact('Motions recorded', fmt.int(M.length), 'since ' + fmtShort(S.motionsSince)), fact('Awaiting a ruling', fmt.int(waiting.length), 'no later order matched'),
      fact('Under submission', fmt.int(past.length), past.length ? 'median ' + fmt.med(median(past.map((m) => m.daysPast))) + ' days past' : 'none right now'), fact('Ruling found', fmt.int(M.length - waiting.length), 'matched to a later order')),
    rows.length ? el('div', { className: 'scroll', style: 'margin-top:12px' }, motionTable(rows, false)) : null);
}

function drawFeed() {
  const S = state.stats; const code = state.judge; const J = state.jf; const q = J.q.trim().toLowerCase();
  const sel = $('j-op-type'); fillTypeSelect(sel); sel.value = J.type; if ($('j-op-q').value !== J.q) $('j-op-q').value = J.q;
  const rows = S.recent.filter((o) => o.judge === code && typeMatch(o, J.type) && textMatch(o, q));
  const shown = rows.slice(0, 25);
  $('j-op-count').textContent = '';
  if (rows.length) setHead('h-latest', (q || J.type ? `${plural(rows.length, 'written opinion')} of Judge ${S.names[code]}'s match the filter` : `Judge ${S.names[code]} has issued ${plural(rows.length, 'written opinion')} ${sinceWhen(S.opinions.find((r) => r.code === code).start)}`) + `; the latest is dated ${fmtDate(rows[0].date)}.`);
  $('j-feed-box').replaceChildren(drawer(shown.length ? shown.map((o) => el('li', {},
    el('span', { className: 'd', textContent: fmtShort(o.date) }),
    el('span', { className: 'h' }, chip('case', { id: o.case, label: o.title || o.case, href: caseHref(o.case), note: 'doc ' + o.doc }), outcomePill(o)),
    el('span', { className: 'e', textContent: o.event }),
    el('span', { className: 'c' }, (() => { const k = linkKind(o); return el('a', { href: opinionLink(o, k), target: '_blank', rel: 'noopener noreferrer', textContent: k === 'pdf' ? 'Read the opinion (PDF) ↗' : 'Open the docket entry ↗' }); })())))
    : [el('li', {}, el('span', { className: 'empty', textContent: q || J.type ? 'No written opinions match this filter.' : 'No written opinions in this period.' }))], { tag: 'ol', className: 'feed', limit: 5, more: (n) => 'Show the ' + n + ' latest' }));
  $('j-op-all').href = findHref({ judge: code, q: J.q, type: J.type });
  $('j-op-all').textContent = rows.length > shown.length ? 'All ' + fmt.int(rows.length) + ' in the opinion search →' : 'Open in the opinion search →';
}

// ------------------------------------------------------------ judge page: docket profile charts and facts from the data
// Sequential shades of the judge's blue, mixed over the panel in CSS so a theme switch or the print sheet restyles them.
const SHADES = [34, 52, 70, 85, 100];
const shade = (lvl) => (lvl <= 0 ? 'var(--line)' : `color-mix(in srgb, var(--judge) ${SHADES[Math.min(SHADES.length, lvl) - 1]}%, var(--panel))`);
const DAY_CLASSES = [[1, '1'], [2, '2'], [3, '3'], [4, '4–5'], [6, '6+']];  // written opinions in a day
const dayLevel = (n) => (n <= 0 ? 0 : n >= 6 ? 5 : n >= 4 ? 4 : n);
const WD = [[1, 'Mon'], [2, 'Tue'], [3, 'Wed'], [4, 'Thu'], [5, 'Fri'], [6, 'Sat'], [0, 'Sun']];
const hourName = (h) => (h % 12 || 12) + (h < 12 ? 'a' : 'p');
const hourLong = (h) => (h % 12 || 12) + (h < 12 ? ' a.m.' : ' p.m.');
const holidays = () => new Set(state.data.calendar.filter((r) => r.kind === 'holiday').map((r) => r.date));
function shadeKey(items) {
  return el('div', { className: 'shades' }, el('span', { textContent: 'Fewer' }), ...items.map(([lvl, label]) => { const i = el('i'); i.style.background = shade(lvl); return el('span', { className: 'sw' }, i, label || null); }), el('span', { textContent: 'More' }));
}
// The judge's cases in the period: every case with a written opinion or a civil order entered by the judge.
let caseIdx = null;
function caseIndex() {
  const D = state.data; const S = state.stats;
  if (caseIdx && caseIdx.S === S && caseIdx.dk === D.dockets) return caseIdx;
  const byJudge = {}; const add = (j, c) => { if (S.names[j]) (byJudge[j] = byJudge[j] || new Set()).add(c); };
  S.recent.forEach((o) => add(o.judge, o.case));
  const ors = Object.fromEntries(S.orders.map((r) => [r.code, r.start]));
  D.orders.forEach((o) => { if (ors[o.judge] && o.date >= ors[o.judge] && o.date <= S.through) add(o.judge, o.case); });
  const dk = new Map((D.dockets || []).map((r) => [r.case, r]));
  const owner = new Map(state.cases.map((c) => [c.case, c.judge]));
  (D.dockets || []).forEach((r) => { if (S.names[r.judge]) owner.set(r.case, r.judge); });
  caseIdx = { S, dk: D.dockets, byJudge, docket: dk, owner };
  return caseIdx;
}
const filedYear = (id, dk) => { const f = dk && /^\d{4}/.test(dk.filed || '') ? +dk.filed.slice(0, 4) : 0; if (f) return f; const m = String(id).match(/:(\d\d)-/); if (!m) return 0; const y = 2000 + +m[1]; return y > Math.max(+state.stats.through.slice(0, 4), +todayIso().slice(0, 4)) ? y - 100 : y; };

// Written opinions by day: one cell per weekday, a column per week, shaded by count.
// Holidays are outlined; days no Written Opinions Report on file covers are outlined with a dashed line.
const heatCellStyle = (r, n, hol, gap) => {
  if (hol || gap) r.attr('fill', 'none').style('stroke', 'var(--line-2)').attr('stroke-width', 1).attr('stroke-dasharray', gap && !hol ? '2 2' : null);
  else r.style('fill', shade(dayLevel(n)));
};
const heatTip = (n, hol, gap) => (hol ? 'Court holiday' + (n ? ' · ' + plural(n, 'written opinion') : '')
  : gap ? 'No Written Opinions Report on file for this day' + (n ? ' · ' + plural(n, 'written opinion') + ' from other sources' : '') : plural(n, 'written opinion'));
function calHeat(box, { start, end, counts, label, href, gaps = new Set() }) {
  const H = holidays();
  const weeks = []; for (let w = mondayOf(start); w <= end; w = addDays(w, 7)) weeks.push(w);
  const ml = 30; const mt = 16;
  const W0 = Math.max(220, Math.floor(box.clientWidth || 300));
  if ((W0 - ml) / Math.max(1, weeks.length) < 10) { calHeatByMonth(box, { start, end, counts, label, href, W0, H, gaps }); return; }
  const step = Math.max(6, Math.min(17, Math.floor((W0 - ml) / Math.max(1, weeks.length))));
  const cell = step - 2; const Hh = mt + step * 5;
  const { svg } = frame(box, Hh, label);
  svg.attr('viewBox', `0 0 ${W0} ${Hh}`);
  ['Mon', 'Wed', 'Fri'].forEach((d, i) => svg.append('text').attr('x', 0).attr('y', mt + step * (i * 2) + cell - 1).text(d));
  let lastMonth = ''; let lastX = -99;
  weeks.forEach((w, wi) => {
    const x = ml + wi * step;
    const firstDay = [0, 1, 2, 3, 4].map((k) => addDays(w, k)).find((d) => d >= start) || w;
    const mo = firstDay.slice(0, 7);
    if (mo !== lastMonth && wi < weeks.length - 1 && x - lastX >= 30) { lastX = x; svg.append('text').attr('x', x).attr('y', 10).text(d3.utcFormat(wi === 0 || mo.endsWith('-01') ? '%b ’%y' : '%b')(utc(mo + '-01'))); lastMonth = mo; }
    [0, 1, 2, 3, 4].forEach((k) => {
      const d = addDays(w, k); if (d < start || d > end) return;
      const y = mt + k * step; const n = counts.get(d) || 0; const hol = H.has(d);
      const r = svg.append('rect').attr('x', x).attr('y', y).attr('width', cell).attr('height', cell).attr('rx', 1.5);
      heatCellStyle(r, n, hol, gaps.has(d));
      r.on('pointermove', (e) => tipShow([fmtDate(d), heatTip(n, hol, gaps.has(d))].concat(n && href ? ['Click to list the month\'s opinions'] : []), e.clientX, e.clientY)).on('pointerleave', tipHide);
      if (n && href) r.style('cursor', 'pointer').on('click', () => { location.hash = href(d); });
    });
  });
}

// The same cells at phone width: one row per month, one cell per working day in order.
function calHeatByMonth(box, { start, end, counts, label, href, W0, H, gaps }) {
  const months = []; for (let m = start.slice(0, 7); m <= end.slice(0, 7); m = addDays(m + '-01', 32).slice(0, 7)) months.push(m);
  const days = (m) => { const out = []; for (let d = m + '-01'; d.startsWith(m); d = addDays(d, 1)) { const w = utc(d).getUTCDay(); if (w > 0 && w < 6 && d >= start && d <= end) out.push(d); } return out; };
  const ml = 34; const step = Math.max(6, Math.min(16, Math.floor((W0 - ml) / 23))); const cell = step - 2;
  const Hh = months.length * step + 2;
  const { svg } = frame(box, Hh, label);
  months.forEach((m, mi) => {
    const y = mi * step;
    svg.append('text').attr('x', 0).attr('y', y + cell - 1).text(d3.utcFormat('%b')(utc(m + '-01')));
    days(m).forEach((d, i) => {
      const n = counts.get(d) || 0; const hol = H.has(d);
      const r = svg.append('rect').attr('x', ml + i * step).attr('y', y).attr('width', cell).attr('height', cell).attr('rx', 1.5);
      heatCellStyle(r, n, hol, gaps.has(d));
      r.on('pointermove', (e) => tipShow([fmtDate(d), heatTip(n, hol, gaps.has(d))], e.clientX, e.clientY)).on('pointerleave', tipHide);
      if (n && href) r.style('cursor', 'pointer').on('click', () => { location.hash = href(d); });
    });
  });
}

// Civil orders by weekday and clock hour of entry, with the hour totals as a column row on top.
function hourHeat(box, { rows, courtShare, label, noun = 'civil order', nouns, who = 'this judge', of = 'this judge\'s timed orders' }) {
  const used = rows.map((o) => +o.time.slice(0, 2));
  const lo = Math.min(8, d3.min(used)); const hi = Math.max(17, d3.max(used));
  const hours = d3.range(lo, hi + 1);
  const days = WD.filter(([w]) => w >= 1 && w <= 5 || rows.some((o) => utc(o.date).getUTCDay() === w));
  const grid = new Map(); rows.forEach((o) => { const k = utc(o.date).getUTCDay() + '|' + +o.time.slice(0, 2); grid.set(k, (grid.get(k) || 0) + 1); });
  const byHour = hours.map((h) => d3.sum(days, ([w]) => grid.get(w + '|' + h) || 0));
  const max = d3.max([...grid.values()]) || 1; const total = rows.length;
  const ml = 32; const mt = 34; const ch = 18; const Hh = mt + days.length * ch + 18;
  const { svg, W } = frame(box, Hh, label);
  const x = d3.scaleBand(hours, [ml, W - 2]).paddingInner(0.08);
  const top = d3.scaleLinear([0, d3.max([...byHour.map((v) => v / total), ...hours.map((h) => courtShare[h] || 0)]) || 1], [mt - 6, 2]);
  const bw = Math.min(24, x.bandwidth());
  hours.forEach((h, i) => {
    const x0 = x(h) + (x.bandwidth() - bw) / 2; const v = byHour[i] / total; const y0 = top(v);
    if (byHour[i]) svg.append('path').style('fill', 'var(--judge)').attr('d', `M${x0},${mt - 6}V${y0 + 1.5}q0,-1.5 1.5,-1.5H${x0 + bw - 1.5}q1.5,0 1.5,1.5V${mt - 6}Z`);
    if (courtShare[h]) svg.append('line').attr('x1', x(h)).attr('x2', x(h) + x.bandwidth()).attr('y1', top(courtShare[h])).attr('y2', top(courtShare[h])).style('stroke', 'var(--court)').attr('stroke-width', 2);
    svg.append('rect').attr('x', x(h)).attr('y', 0).attr('width', x.bandwidth()).attr('height', mt - 4).attr('fill', 'transparent')
      .on('pointermove', (e) => tipShow([hourLong(h) + ' to ' + hourLong((h + 1) % 24), { color: 'var(--judge)', value: fmt.pct0(v), label: who + ' (' + fmt.int(byHour[i]) + ')' }].concat(courtShare.length ? [{ color: 'var(--court)', value: fmt.pct0(courtShare[h] || 0), label: 'all judges' }] : []), e.clientX, e.clientY)).on('pointerleave', tipHide);
  });
  days.forEach(([w, name], di) => {
    const y = mt + di * ch;
    svg.append('text').attr('x', 0).attr('y', y + ch - 6).text(name);
    hours.forEach((h) => {
      const n = grid.get(w + '|' + h) || 0;
      svg.append('rect').attr('x', x(h)).attr('y', y).attr('width', x.bandwidth()).attr('height', ch - 2).attr('rx', 1.5).style('fill', shade(n ? Math.ceil((n / max) * 5) : 0))
        .on('pointermove', (e) => tipShow([name + ', ' + hourLong(h) + ' to ' + hourLong((h + 1) % 24), plural(n, noun, nouns) + ' · ' + pctOf(n, total) + ' of ' + of], e.clientX, e.clientY)).on('pointerleave', tipHide);
    });
  });
  const every = Math.ceil(hours.length / Math.max(2, Math.floor((W - ml) / 30)));
  hours.forEach((h, i) => { if (i % every === 0) svg.append('text').attr('x', x(h) + x.bandwidth() / 2).attr('y', Hh - 3).attr('text-anchor', 'middle').text(hourName(h)); });
}

// Small multiples: one column chart per ruling type, all on the same y scale.
function typeMultiples(box, { rows, code, name }) {
  const shown = CATS.filter(([k]) => rows.some((r) => (r.by[code] || {})[k]));
  if (!shown.length) { box.replaceChildren(el('p', { className: 'cap', textContent: 'No written opinions in this period.' })); return; }
  const max = d3.max(rows, (r) => d3.max(shown, ([k]) => (r.by[code] || {})[k] || 0)) || 1;
  box.replaceChildren(...shown.map(([k, label]) => {
    const cellBox = el('div', { className: 'chart' });
    const wrap = el('div', { className: 'mult' }, el('h4', {}, label, el('b', { textContent: fmt.int(d3.sum(rows, (r) => (r.by[code] || {})[k] || 0)) })), cellBox);
    return wrap;
  }));
  [...box.querySelectorAll('.mult .chart')].forEach((cb, idx) => {
    const [k, label] = shown[idx]; const Hh = 78; const m = { t: 4, b: 16, l: 2, r: 2 };
    const { svg, W } = frame(cb, Hh, label + ' opinions by month, Judge ' + name);
    const x = d3.scaleBand(rows.map((r) => r.month), [m.l, W - m.r]).paddingInner(0.25);
    const y = d3.scaleLinear([0, max], [Hh - m.b, m.t]);
    svg.append('line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', Hh - m.b + 0.5).attr('y2', Hh - m.b + 0.5).style('stroke', 'var(--line-2)');
    const bw = Math.min(14, x.bandwidth());
    rows.forEach((r) => {
      const v = (r.by[code] || {})[k] || 0; const x0 = x(r.month) + (x.bandwidth() - bw) / 2; const h = y(0) - y(v);
      if (h > 0) svg.append('path').style('fill', 'var(--judge)').attr('d', `M${x0},${y(0)}V${y(v) + Math.min(1.5, h)}q0,-1.5 1.5,-1.5H${x0 + bw - 1.5}q1.5,0 1.5,1.5V${y(0)}Z`);
      svg.append('rect').attr('x', x(r.month)).attr('width', x.step()).attr('y', 0).attr('height', Hh - m.b).attr('fill', 'transparent')
        .on('pointermove', (e) => tipShow([fmtMonth(r.month), plural(v, label.toLowerCase().startsWith('magistrate') ? 'R&R' : 'opinion') + ' · ' + label], e.clientX, e.clientY)).on('pointerleave', tipHide);
    });
    const first = rows[0]; const last = rows[rows.length - 1];
    svg.append('text').attr('x', m.l).attr('y', Hh - 3).text(d3.utcFormat('%b')(first.dt));
    if (rows.length > 2) svg.append('text').attr('x', W - m.r).attr('y', Hh - 3).attr('text-anchor', 'end').text(d3.utcFormat('%b')(last.dt));
  });
}

// Each past ruling as a dot on a days axis, one row per motion type; ticks mark the judge's and all judges' medians.
function waitDots(box, { code, name }) {
  const R = waitSamples();
  const kinds = [...MCATS.map(([k]) => k), 'procedural'].filter((k) => R.some((r) => r.judge === code && r.kind === k));
  if (!kinds.length) { emptyChart(box, 80, 'No ruling with a filing date on file yet'); return 0; }
  const rowH = 30; const m = { t: 6, b: 22, l: Math.min(150, Math.max(122, (box.clientWidth || 300) * 0.3)), r: 10 };
  const Hh = m.t + kinds.length * rowH + m.b;
  const { svg, W } = frame(box, Hh, 'Days from filing to ruling, by motion type, Judge ' + name);
  const mine = R.filter((r) => r.judge === code && kinds.includes(r.kind));
  const courtMed = (k) => { const a = R.filter((r) => r.kind === k).map((r) => r.days).sort((p, q) => p - q); return a.length >= FEW ? d3.quantileSorted(a, 0.5) : 0; };
  const x = d3.scaleLinear([0, d3.max([...mine.map((r) => r.days), ...kinds.map(courtMed)]) || 1], [m.l, W - m.r]).nice(5);
  svg.append('g').attr('transform', `translate(0,${Hh - m.b})`).call(d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l) / 60))).tickSize(-(Hh - m.b - m.t)).tickPadding(6)).call(axisStyle);
  const lab = (k) => (k === 'procedural' ? 'Procedural' : mcatLabel[k]);
  kinds.forEach((k, i) => {
    const y = m.t + i * rowH + rowH / 2;
    const own = mine.filter((r) => r.kind === k).map((r) => r.days).sort((a, b) => a - b);
    const all = R.filter((r) => r.kind === k).map((r) => r.days).sort((a, b) => a - b);
    svg.append('text').attr('class', 'lbl').attr('x', 0).attr('y', y + 4).text(lab(k) + ' · ' + own.length);
    if (all.length >= FEW) { const cm = d3.quantileSorted(all, 0.5); svg.append('line').attr('x1', x(cm)).attr('x2', x(cm)).attr('y1', y - 11).attr('y2', y + 11).style('stroke', 'var(--court)').attr('stroke-width', 2).attr('stroke-linecap', 'round'); }
    if (own.length >= FEW) { const jm = d3.quantileSorted(own, 0.5); svg.append('line').attr('x1', x(jm)).attr('x2', x(jm)).attr('y1', y - 12).attr('y2', y + 12).style('stroke', 'var(--ink)').attr('stroke-width', 2).attr('stroke-linecap', 'round'); }
    // Ties stack a little up and down so each ruling stays visible.
    const seen = new Map();
    own.forEach((d) => {
      const b = Math.round(x(d) / 6); const c = seen.get(b) || 0; seen.set(b, c + 1);
      const dy = c === 0 ? 0 : (c % 2 ? -1 : 1) * Math.ceil(c / 2) * 4;
      svg.append('circle').attr('cx', x(d)).attr('cy', y + Math.max(-10, Math.min(10, dy))).attr('r', 4).style('fill', 'var(--judge)').style('stroke', 'var(--panel)').attr('stroke-width', 1.5);
    });
    const tip = [lab(k), 'This judge: ' + plural(own.length, 'ruling') + (own.length >= FEW ? ', median ' + dayWord(d3.quantileSorted(own, 0.5)) : own.length ? ', ' + own.map((d) => fmt.int(d)).join(', ') + ' days' : '')]
      .concat(all.length >= FEW ? ['All judges: median ' + dayWord(d3.quantileSorted(all, 0.5)) + ' from ' + plural(all.length, 'ruling')] : ['All judges: fewer than ' + FEW + ' rulings']);
    svg.append('rect').attr('x', 0).attr('y', y - rowH / 2).attr('width', W).attr('height', rowH).attr('fill', 'transparent').on('pointermove', (e) => tipShow(tip, e.clientX, e.clientY)).on('pointerleave', tipHide);
  });
  return mine.length;
}

// Columns of the judge's share in each ordered bin, with the all-judges share as a gray tick across the bin.
function binColumns(box, { bins, mine, court, label, unit, H = 150, who = ['this judge', 'all judges'] }) {
  const tm = d3.sum(mine); const tc = d3.sum(court);
  if (!tm) { emptyChart(box, H, 'No figures on file for this period.'); return; }
  const sm = mine.map((v) => v / tm); const sc = court.map((v) => (tc ? v / tc : 0));
  const m = { t: 8, r: 4, b: 22, l: 34 };
  const { svg, W } = frame(box, H, label);
  const x = d3.scaleBand(bins, [m.l, W - m.r]).paddingInner(0.28).paddingOuter(0.1);
  const y = d3.scaleLinear([0, d3.max([...sm, ...sc]) || 1], [H - m.b, m.t]).nice(4);
  const every = Math.ceil(bins.length / Math.max(2, Math.floor(W / 40)));
  svg.append('g').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).tickValues(bins.filter((_, i) => i % every === 0)).tickSize(0).tickPadding(8)).call(axisStyle);
  svg.append('g').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(4).tickSize(-(W - m.l - m.r)).tickPadding(6).tickFormat(fmt.pct0)).call(axisStyle);
  const bw = Math.min(24, x.bandwidth());
  bins.forEach((b, i) => {
    const x0 = x(b) + (x.bandwidth() - bw) / 2; const h = y(0) - y(sm[i]);
    if (h > 0) svg.append('path').style('fill', 'var(--judge)').attr('d', `M${x0},${y(0)}V${y(sm[i]) + Math.min(2, h)}q0,-2 2,-2H${x0 + bw - 2}q2,0 2,2V${y(0)}Z`);
    if (sc[i]) svg.append('line').attr('x1', x0 - 3).attr('x2', x0 + bw + 3).attr('y1', y(sc[i])).attr('y2', y(sc[i])).style('stroke', 'var(--court)').attr('stroke-width', 2).attr('stroke-linecap', 'round');
    svg.append('rect').attr('x', x(b) - x.step() * x.paddingInner() / 2).attr('width', x.step()).attr('y', m.t).attr('height', H - m.t - m.b).attr('fill', 'transparent')
      .on('pointermove', (e) => tipShow([b + ' ' + unit, { color: 'var(--judge)', value: fmt.pct0(sm[i]), label: who[0] + ' (' + fmt.int(mine[i]) + ')' }, { color: 'var(--court)', value: fmt.pct0(sc[i]), label: who[1] + ' (' + fmt.int(court[i]) + ')' }], e.clientX, e.clientY)).on('pointerleave', tipHide);
  });
}

// Horizontal share bars in HTML (long labels wrap at phone width): the judge's share as a bar, all judges' as a gray mark.
function shareBars(rows, { href, hrefTip } = {}) {
  const max = d3.max(rows, (r) => Math.max(r.share, r.court || 0)) || 1;
  return el('div', { className: 'sbars' }, ...rows.map((r) => {
    const track = el('span', { className: 'sb-track' }); const bar = el('i'); bar.style.width = (r.share / max) * 100 + '%'; track.append(bar);
    if (r.court != null) { const mk = el('b'); mk.style.left = (r.court / max) * 100 + '%'; track.append(mk); }
    const row = el(href && r.href ? 'a' : 'div', { className: 'sb-row' }, el('span', { className: 'sb-l', textContent: r.label }), track, el('span', { className: 'sb-v', textContent: fmt.int(r.n) + ' · ' + fmt.pct0(r.share) }));
    if (href && r.href) row.href = r.href;
    row.dataset.tip = [r.label, 'This judge: ' + fmt.int(r.n) + ' (' + fmt.pct0(r.share) + ')'].concat(r.court != null ? ['All judges: ' + fmt.pct0(r.court) + (r.courtN != null ? ' (' + fmt.int(r.courtN) + ')' : '')] : [], href && r.href ? [hrefTip || 'Click to list these opinions'] : []).join('\n');
    return row;
  }));
}

const PROC_ROWS = [['trial', 'Trials', /trial/i], ['hearing', 'Hearings', /hearing|argument/i], ['conference', 'Conferences', /conference/i], ['other', 'Other', /./]];
// Proceedings from 30 days back to 30 days ahead, one row per kind, with today marked.
function procTimeline(box, { code, name }) {
  const today = todayIso(); const from = addDays(today, -30); const to = addDays(today, 30);
  const ev = calEvents().events.filter((e) => e.judge === code && ['court', 'docket', 'held'].includes(e.src) && e.date >= from && e.date <= to);
  const kindOf = (e) => PROC_ROWS.find(([, , re]) => re.test(e.what || ''))[0];
  const rowsUsed = PROC_ROWS.filter(([k]) => ev.some((e) => kindOf(e) === k));
  const rws = rowsUsed.length ? rowsUsed : PROC_ROWS.slice(0, 3);
  const rowH = 24; const m = { t: 6, b: 22, l: 86, r: 8 }; const Hh = m.t + rws.length * rowH + m.b;
  const { svg, W } = frame(box, Hh, 'Proceedings from ' + fmtShort(from) + ' to ' + fmtShort(to) + ', Judge ' + name);
  const x = d3.scaleUtc([utc(from), utc(addDays(to, 1))], [m.l, W - m.r]);
  svg.append('g').attr('transform', `translate(0,${Hh - m.b})`).call(d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l) / 70))).tickFormat(d3.utcFormat('%b %-d')).tickSize(-(Hh - m.b - m.t)).tickPadding(6)).call(axisStyle);
  const tx = x(utc(today)) + (x(utc(addDays(today, 1))) - x(utc(today))) / 2;
  svg.append('line').attr('x1', tx).attr('x2', tx).attr('y1', m.t - 4).attr('y2', Hh - m.b).style('stroke', 'var(--ink-3)').attr('stroke-width', 1);
  svg.append('text').attr('x', tx + 3).attr('y', m.t + 4).text('today');
  rws.forEach(([k, label], i) => {
    const y = m.t + i * rowH + rowH / 2;
    svg.append('text').attr('class', 'lbl').attr('x', 0).attr('y', y + 4).text(label);
    const seen = new Map();
    ev.filter((e) => kindOf(e) === k).forEach((e) => {
      const c = seen.get(e.date) || 0; seen.set(e.date, c + 1);
      const cx = x(utc(e.date)) + (x(utc(addDays(e.date, 1))) - x(utc(e.date))) / 2;
      const dot = svg.append('circle').attr('cx', cx).attr('cy', y + (c ? (c % 2 ? -1 : 1) * Math.ceil(c / 2) * 5 : 0)).attr('r', 4.5).style('stroke', 'var(--panel)').attr('stroke-width', 2)
        .style('fill', e.src === 'held' ? 'var(--court)' : 'var(--judge)');
      const lines = [d3.utcFormat('%a, %b %-d')(utc(e.date)) + (e.time ? ' · ' + fmtTime(e.time) : ''), e.what, (e.short || e.case || '') + (e.title ? ' · ' + e.title : ''), CAL_SRC[e.src] || ''].filter(Boolean);
      dot.on('pointermove', (ev2) => tipShow(lines.concat(e.case ? ['Click to open the case page'] : []), ev2.clientX, ev2.clientY)).on('pointerleave', tipHide);
      if (e.case) dot.style('cursor', 'pointer').on('click', () => { location.hash = caseHref(e.case); });
    });
  });
  return ev;
}

function factCard({ k, v, sub, href, ext }) {
  const node = el(href ? 'a' : 'div', { className: 'fact' + (href ? ' go' : '') }, el('span', { textContent: k }), el('b', { textContent: v }), sub ? el('small', { textContent: sub }) : null);
  if (href) { node.href = href; if (ext) { node.target = '_blank'; node.rel = 'noopener noreferrer'; } }
  return node;
}
// Longest run of consecutive working days in a sorted list of dates (each a working day).
function longestRun(dates, H) {
  let best = { n: 0 }; let cur = null;
  dates.forEach((d) => {
    if (cur) { let nx = addDays(cur.end, 1); while (!isWorkday(nx, H)) nx = addDays(nx, 1); if (nx === d) { cur.end = d; cur.n += 1; } else cur = null; }
    if (!cur) cur = { start: d, end: d, n: 1 };
    if (cur.n > best.n || (cur.n === best.n && cur.end > (best.end || ''))) best = { ...cur };
  });
  return best;
}
// The largest group of a d3.rollup map; ties go to the latest key, so a fact names the most recent instance.
const topOf = (map) => [...map].reduce((a, b) => (!a || b[1] > a[1] || (b[1] === a[1] && b[0] > a[0]) ? b : a), null);

const mins = (t) => +t.slice(0, 2) * 60 + +t.slice(3, 5);
function judgeFacts(code, name, or, op, ords) {
  const S = state.stats; const H = holidays(); const CI = caseIndex();
  const R = S.recent.filter((o) => o.judge === code);
  const out = [];
  const paged = R.filter((o) => o.pages);
  if (paged.length) {
    const L = paged.reduce((a, b) => (b.pages > a.pages || (b.pages === a.pages && b.date > a.date) ? b : a));
    const kind = linkKind(L);
    out.push({ id: 'longest', num: L.pages, k: 'Longest written opinion', v: plural(L.pages, 'page'), sub: L.case + ' · ' + fmtShort(L.date) + ' · ' + (L.title || ''), href: opinionLink(L, kind), ext: true, say: `wrote a ${L.pages}-page opinion in ${L.title || L.case} on ${fmtDate(L.date)}` });
    const long = paged.filter((o) => o.pages >= 20).length;
    out.push({ id: 'long20', num: long / paged.length, k: 'Opinions of 20 pages or more', v: fmt.int(long), sub: pctOf(long, paged.length) + ' of ' + plural(paged.length, 'opinion') + ' with a page count', say: `wrote ${plural(long, 'opinion')} of 20 pages or more, ${pctOf(long, paged.length)} of those with a page count` });
  }
  if (R.length) {
    const [d, n] = topOf(d3.rollup(R, (v) => v.length, (o) => o.date));
    out.push({ id: 'opday', num: n, k: 'Most written opinions in a day', v: fmt.int(n), sub: fmtDate(d), say: `issued ${plural(n, 'written opinion')} on ${fmtDate(d)}` });
    const [mo, mn] = topOf(d3.rollup(R, (v) => v.length, (o) => o.date.slice(0, 7)));
    out.push({ id: 'opmonth', num: mn, k: 'Most written opinions in a month', v: fmt.int(mn), sub: fmtMonth(mo), href: findHref({ judge: code, month: mo }), say: `issued ${plural(mn, 'written opinion')} in ${fmtMonth(mo)}` });
    const run = longestRun([...new Set(R.map((o) => o.date))].filter((d) => isWorkday(d, H)).sort(), H);
    if (run.n > 1) out.push({ id: 'run', num: run.n, k: 'Longest run of days with an opinion', v: plural(run.n, 'working day'), sub: fmtShort(run.start) + ' to ' + fmtShort(run.end), say: `issued a written opinion on ${run.n} working days in a row, ${fmtShort(run.start)} to ${fmtDate(run.end)}` });
    const [cs, cn] = topOf(d3.rollup(R, (v) => v.length, (o) => o.case));
    const ct = (R.find((o) => o.case === cs) || {}).title || '';
    out.push({ id: 'case', num: cn, k: 'Case with the most opinions', v: cs, sub: plural(cn, 'written opinion') + ' · ' + ct, href: caseHref(cs), say: `issued ${plural(cn, 'written opinion')} in ${ct || cs}` });
    out.push({ k: 'Cases with a written opinion', v: fmt.int(op.cases), sub: plural(R.length, 'opinion') + ' across them' });
    const ages = R.map((o) => ({ o, y: filedYear(o.case, CI.docket.get(o.case)) })).filter((x) => x.y);
    if (ages.length) {
      const old = ages.reduce((a, b) => (b.y < a.y || (b.y === a.y && b.o.case < a.o.case) ? b : a));
      out.push({ k: 'Oldest case with an opinion', v: old.o.case, sub: 'filed ' + old.y + ' · ' + (old.o.title || ''), href: caseHref(old.o.case) });
    }
  }
  const mt = MCATS.filter(([k]) => k !== 'othermotion' && op.cats[k].n).reduce((a, [k, l]) => (!a || op.cats[k].n > a.n ? { k, l, n: op.cats[k].n } : a), null);
  if (mt) out.push({ k: 'Most common motion decided', v: mt.l, sub: fmt.int(mt.n) + ' of ' + plural(op.motions.n, 'motion ruling') + ' in written opinions', href: findHref({ judge: code, type: mt.k, by: 'dj' }) });
  if (ords.length) {
    const [d, n] = topOf(d3.rollup(ords, (v) => v.length, (o) => o.date));
    out.push({ id: 'ordday', num: n, k: 'Most civil orders in a day', v: fmt.int(n), sub: fmtDate(d), say: `entered ${plural(n, 'civil order')} on ${fmtDate(d)}` });
    // The orders of days the checks did not run, and of the day the checks came back, carry the time of CourtListener's
    // reading of the court's feed, which came about once an hour that week (Dec. 7 to 14, 2026): not an entry time.
    const batch = (d) => (S.feedGaps || []).some((g) => d >= g.date && d <= (g.found > g.to ? g.found : g.to));
    const timed = ords.filter((o) => /^\d\d:\d\d/.test(o.time || '') && !batch(o.date));
    if (timed.length) {
      const first = timed.reduce((a, b) => (b.time < a.time ? b : a)); const last = timed.reduce((a, b) => (b.time > a.time ? b : a));
      out.push({ id: 'early', num: mins(first.time), asc: true, k: 'Earliest order entry time', v: fmtTime(first.time), sub: fmtShort(first.date) + ' · ' + first.case + ' · ' + cleanEvent(first.event), href: caseHref(first.case), say: `entered an order at ${fmtTime(first.time)} on ${fmtDate(first.date)}` });
      out.push({ id: 'late', num: mins(last.time), k: 'Latest order entry time', v: fmtTime(last.time), sub: fmtShort(last.date) + ' · ' + last.case + ' · ' + cleanEvent(last.event), href: caseHref(last.case), say: `entered an order at ${fmtTime(last.time)} on ${fmtDate(last.date)}` });
    }
  }
  const mine = [...(CI.byJudge[code] || [])].map((c) => CI.docket.get(c)).filter(Boolean);
  const withNos = mine.filter((r) => r.nos);
  if (withNos.length) {
    const [nos, n] = topOf(d3.rollup(withNos, (v) => v.length, (r) => r.nos));
    out.push({ k: 'Most common nature of suit', v: nos, sub: fmt.int(n) + ' of ' + plural(withNos.length, 'case') + ' with a nature of suit on file' });
  }
  const ref = mine.filter((r) => r.referred);
  if (ref.length) {
    const [mj, n] = topOf(d3.rollup(ref, (v) => v.length, (r) => r.referred));
    out.push({ k: 'Magistrate judge most often referred', v: 'Judge ' + mj, sub: fmt.int(n) + ' of ' + plural(ref.length, 'case') + ' with a referral on file' });
  }
  return out;
}

function drawJudgePace(code, name, or, op) {
  const S = state.stats; const D = state.data; const CI = caseIndex();
  const ords = D.orders.filter((o) => o.judge === code && o.date >= or.start && o.date <= S.through);
  const facts = judgeFacts(code, name, or, op, ords);
  $('j-facts').replaceChildren(facts.length ? drawer(facts.map(factCard), { tag: 'ul', className: 'facts many', limit: 6, more: (n) => 'Show all ' + n + ' records' }) : el('p', { className: 'cap pad', textContent: 'Nothing in this period.' }));
  noteMark('h-facts', `Opinions since ${fmtDate(op.start)}; orders since ${fmtDate(or.start)}. Ties go to the most recent.`);

  // Written opinions by day.
  const R = S.recent.filter((o) => o.judge === code);
  const counts = d3.rollup(R, (v) => v.length, (o) => o.date);
  // At most the last 12 months, so a day stays one readable cell; the monthly chart above covers the whole span.
  const dayStart = later(op.start, addDays(S.opThrough, -364));
  const weekend = R.filter((o) => { const w = utc(o.date).getUTCDay(); return o.date >= dayStart && (w === 0 || w === 6); }).length;
  const Hd = holidays(); let wdN = 0; for (let d = dayStart; d <= S.opThrough; d = addDays(d, 1)) if (isWorkday(d, Hd) && !S.gapDays.has(d)) wdN += 1;
  const dayN = [...counts.keys()].filter((d) => d >= dayStart && d <= S.opThrough).length;
  setHead('j-days-h', `Judge ${name} issued written opinions on ${fmt.int(dayN)} of the ${fmt.int(wdN)} working days from ${fmtDate(dayStart)} to ${fmtDate(S.opThrough)}.`);
  calHeat($('c-j-days'), { start: dayStart, end: S.opThrough, counts, gaps: S.gapDays, label: 'Written opinions by day, Judge ' + name, href: (d) => findHref({ judge: code, month: d.slice(0, 7) }) });
  const gapShown = [...S.gapDays].some((d) => d >= dayStart && d <= S.opThrough);
  $('j-days-key').replaceChildren(shadeKey([[0, '0'], ...DAY_CLASSES.map(([, l], i) => [i + 1, l])]), el('span', { className: 'dim wrap', textContent: 'Outlined: court holiday' + (gapShown ? ' · dashed: no Written Opinions Report on file' : '') + (weekend ? ' · ' + plural(weekend, 'opinion') + ' dated on a weekend not shown' : '') }));

  // Orders by weekday and hour.
  const timed = ords.filter((o) => /^\d\d:\d\d/.test(o.time || ''));
  const allH = S.hours.all; const allT = d3.sum(allH);
  if (timed.length) hourHeat($('c-j-hours'), { rows: timed, courtShare: allH.map((v) => (allT ? v / allT : 0)), label: 'Civil orders by weekday and hour of entry, Judge ' + name });
  else emptyChart($('c-j-hours'), 120, 'No timed civil orders in this period');
  $('j-hours-key').replaceChildren(shadeKey([[0, '0'], [1], [2], [3], [4], [5]]), legendItem('var(--judge)', 'Hour total, this judge'), legendItem('var(--court)', 'All judges', 'line'));
  $('j-hours-n').textContent = plural(timed.length, 'timed order') + ' since ' + fmtShort(or.start);
  const hb = S.hours.by[code] || []; const hn = d3.sum(hb);
  if (hn) { const th = hb.indexOf(d3.max(hb)); setHead('j-h-hours', `Judge ${name} enters the most civil orders at ${hourClock(th)} Central: ${fmt.pct0(hb[th] / hn)} of ${fmt.int(hn)} orders with an entry time.`); }

  typeMultiples($('c-j-mult'), { rows: S.monthly, code, name });
  const mixBits = [['r12', 'decide Rule 12 motions'], ['r56', 'decide Rule 56 motions'], ['trial', 'are trial rulings'], ['rr', 'are magistrate reports and recommendations'], ['other', 'are other orders']].filter(([k]) => op.mix[k]).map(([k, t]) => fmt.int(op.mix[k]) + ' ' + t);
  if (mixBits.length) setHead('j-h-mult', `Of Judge ${name}'s ${fmt.int(op.total)} written opinions, ${joinAnd(mixBits)}.`);

  // Opinion length.
  binColumns($('c-j-pages'), { bins: PAGE_BINS.map((b) => b[0]), mine: pageCount(R), court: pageCount(S.recent), label: 'Written opinions by page count, Judge ' + name + ' and all judges', unit: 'pages' });
  $('j-pages-n').textContent = plural(R.filter((o) => o.pages).length, 'opinion') + ' with a page count';
  if (op.n_pages >= FEW) setHead('j-h-pages', `Judge ${name}'s median written opinion is ${fmt.med(op.med_pages)} pages across ${fmt.int(op.n_pages)} opinions${S.totals.medPages ? '; the median judge\'s is ' + fmt.med(S.totals.medPages) + ' pages' : ''}.`);

  // Cases by year filed.
  const yearsOf = (set) => [...set].map((c) => filedYear(c, CI.docket.get(c))).filter(Boolean);
  const mineY = yearsOf(CI.byJudge[code] || new Set());
  const allY = Object.values(CI.byJudge).flatMap((s) => yearsOf(s));
  const ymax = +S.through.slice(0, 4); const y0 = ymax - 7;
  const YB = d3.range(y0, ymax + 1).map((y) => (y === y0 ? '≤' + String(y).slice(2) : '’' + String(y).slice(2)));
  const yc = (ys) => { const c = YB.map(() => 0); ys.forEach((y) => { c[Math.max(0, y - y0)] += 1; }); return c; };
  binColumns($('c-j-years'), { bins: YB, mine: yc(mineY), court: yc(allY), label: 'Cases by year filed, Judge ' + name + ' and all judges', unit: '(year filed)' });
  $('j-years-n').textContent = plural(mineY.length, 'case');
  if (mineY.length) { const yy = yc(mineY); const it = yy.indexOf(d3.max(yy)); setHead('j-h-years', `${fmt.pct0(yy[it] / mineY.length)} of Judge ${name}'s ${fmt.int(mineY.length)} cases were filed in ${y0 + it}${it === 0 ? ' or earlier' : ''}.`); }

}

function drawJudgeDecided(code, name, op) {
  const S = state.stats;
  const nWait = waitDots($('c-j-wait'), { code, name });
  $('j-wait-n').textContent = nWait ? plural(nWait, 'ruling') + ' with a filing date' : '';
  if (op.motions.nDays >= FEW) setHead('j-h-wait', `Judge ${name}'s median time from filing to ruling is ${fmt.med(op.motions.medDays)} days across ${fmt.int(op.motions.nDays)} rulings${S.totals.medDays == null ? '' : '; the median judge\'s is ' + fmt.med(S.totals.medDays) + ' days'}.`);

}

function drawJudgeDocket(code, name) {
  const CI = caseIndex();
  // Nature of suit.
  const nosOf = (set) => [...set].map((c) => (CI.docket.get(c) || {}).nos).filter(Boolean);
  const mineN = nosOf(CI.byJudge[code] || new Set()); const allN = Object.values(CI.byJudge).flatMap((s) => nosOf(s));
  const cnt = d3.rollup(mineN, (v) => v.length, (x) => x); const cntAll = d3.rollup(allN, (v) => v.length, (x) => x);
  const top = [...cnt].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 8);
  const rest = mineN.length - d3.sum(top, (t) => t[1]);
  const nrows = top.map(([k, n]) => ({ label: k, n, share: n / mineN.length, court: allN.length ? (cntAll.get(k) || 0) / allN.length : 0, courtN: cntAll.get(k) || 0 }));
  if (rest > 0) { const topK = new Set(top.map((t) => t[0])); const allRest = allN.filter((x) => !topK.has(x)).length; nrows.push({ label: 'All other natures of suit', n: rest, share: rest / mineN.length, court: allN.length ? allRest / allN.length : 0, courtN: allRest }); }
  $('j-nos').replaceChildren(nrows.length ? shareBars(nrows) : el('p', { className: 'cap', textContent: 'None on file.' }));
  if (nrows.length) capKids($('j-nos').firstChild, 5, 'Show all ' + nrows.length + ' groups');
  $('j-nos-n').textContent = plural(mineN.length, 'case') + ' with a nature of suit';
  if (top.length) setHead('j-h-nos', `${top[0][0]} is the most common nature of suit among Judge ${name}'s cases: ${fmt.int(top[0][1])} of ${fmt.int(mineN.length)}.`);

  // Magistrate judges the judge's cases are referred to (data/dockets.json `referred`), beside the same shares for all judges.
  const mjNames = magData().names || {};
  const refOf = (set) => [...set].map((c) => mjNames[(CI.docket.get(c) || {}).referred] || '').filter(Boolean);
  const mineR = refOf(CI.byJudge[code] || new Set()); const allR = Object.values(CI.byJudge).flatMap((s) => refOf(s));
  const rc = d3.rollup(mineR, (v) => v.length, (x) => x); const rcAll = d3.rollup(allR, (v) => v.length, (x) => x);
  const rrows = magJudges().filter((j) => rc.get(j.code)).map((j) => ({ label: j.name, n: rc.get(j.code), share: rc.get(j.code) / mineR.length, court: allR.length ? (rcAll.get(j.code) || 0) / allR.length : 0, courtN: rcAll.get(j.code) || 0, href: magHref(j.code) }));
  $('j-ref').replaceChildren(rrows.length ? shareBars(rrows, { href: true, hrefTip: 'Click to open the magistrate judge\'s page' }) : el('p', { className: 'cap', textContent: 'None on file.' }));
  $('j-ref-n').textContent = plural(mineR.length, 'case') + ' with a referral on file';
  if (rrows.length) { const tr0 = rrows.slice().sort((a, b) => b.n - a.n)[0]; setHead('j-h-ref', `Magistrate Judge ${tr0.label} is the referred judge in ${fmt.int(tr0.n)} of Judge ${name}'s ${fmt.int(mineR.length)} cases with a referral on file.`); }

  // Hearings and trials.
  const ev = procTimeline($('c-j-proc'), { code, name });
  const today = todayIso();
  $('j-proc-note').textContent = '';
  setHead('h-proc', `Judge ${name} held ${fmt.int(ev.filter((e) => e.date < today).length)} proceedings in the last 30 days and has ${fmt.int(ev.filter((e) => e.date >= today).length)} set for the next 30.`);

}

function drawJudgeAppeals(code, name) {
  // Fifth Circuit decisions on appeal from this judge's rulings (ca5Rows(): by the judge who signed the ruling), with a total.
  const ap = ca5Rows().filter((a) => !a.mj && a.signer === code).sort((a, b) => b.date.localeCompare(a.date));
  const ca5From = ca5Since();
  if (ap.length) setHead('h-ca5', `The Fifth Circuit has decided ${plural(ap.length, 'appeal')} from Judge ${name}'s rulings since ${fmtDate(ca5From)}: ${ca5Mix(ap)}.`);
  else if (ca5From) setHead('h-ca5', `The Fifth Circuit decisions on file since ${fmtDate(ca5From)} do not include an appeal from Judge ${name}'s rulings.`);
  $('j-ca5-panel').hidden = !ap.length;
  $('j-ca5').replaceChildren(...(ap.length ? ap.slice(0, 5).map((a) => el('li', {},
    el('span', { className: 'd', textContent: fmtShort(a.date) }),
    el('span', { className: 'h' }, el('a', { href: SAFE_URL.test(a.pdf || '') ? a.pdf : '#', target: '_blank', rel: 'noopener noreferrer', textContent: 'No. ' + a.ca5 }), el('span', { className: 'tag', textContent: a.kind || 'Opinion' })),
    el('span', { className: 'e', textContent: (a.disposition || 'Disposition not read') + ' · ' + (a.caption || '') }),
    el('span', { className: 'c' }, chip('case', { id: a.case, label: a.case, href: caseHref(a.case) }), a.ruling ? ' · ruling of ' + fmtDate(a.ruling.date) : '')))
    : [el('li', {}, el('span', { className: 'empty', textContent: 'None on file.' }))]));
}

export { binColumns, capKids, caseIndex, drawFeed, factCard, holidays, hourHeat, noteMark, renderJudge, shareBars, topOf };
