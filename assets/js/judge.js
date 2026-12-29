import { $, spEmpty, axisStyle, cap, daysBetween, drawRules, el, emptyChart, fact, FEW, fillTypeSelect, findHref, fmt, fmtDate, fmtMDY, fmtMonth, fmtShort, frame, hashFor, isMotion, joinAnd, judgesAlpha, KNOWN, later, legendItem, lineChart, linkKind, magData, MCAT_LONG, mcatLabel, MCATS, median, meritsOf, monthColumns, numLink, ocBar, opinionLink, ord, outcomePill, OUTCOMES, PAGE_BINS, pageCount, pctOf, plural, SAFE_URL, setHead, sinceWhen, state, textMatch, tipHide, tipShow, todayIso, typeMatch, writeHash, zeroCats } from './shared.js';
import { ca5Mix, ca5Rows, ca5Since, judgePlaces, rateNote } from './home.js';
import { chip, drawer, factTile, infoPop, stripChart, tabs } from './components.js';
import { followStar } from './follow.js';
import * as CN from './counsel.js';  // the counsel index; the Counsel page owns the counting rules (judgeCounselTop)
const { cnIndex, counselLoad } = CN;
import { AU_NOTE, CITES, authCite, authHref, authName, citeCounts, citesLoad } from './motions.js';
import { cjraJudge as cjraJudgeRow, drawJudgeCjra, drawJudgeTrials, idbAll } from './trials.js';
import { ACT_DAYS, actItems, activity } from './activity.js';
import { drawJudgeCal } from './calendar.js';
import { caseHref, caseNumLink, dayWord, waitSamples } from './cases.js';
import { magHref, magJudges } from './magistrates.js';
import { drawJudgePending, judgePending, pendingRows } from './pending.js';
import { drawJudgePractice } from './practice.js';
import { drawJudgeStandards } from './standard.js';
import { positionOf, spLoad, splitsFor } from './splits.js';
// ------------------------------------------------------------ page: one judge
// ------------------------------------------------------------ judge dossier (redesign, Dec. 19, 2026)
// One sentence and a fingerprint (the judge's place among the district judges on eight measures), the three to five
// measures on which the judge stands furthest from the median judge, then five tabs. A tab's charts are drawn when the
// tab is first shown after a render, because a chart sizes itself to a visible box.
const JTABS = [['rulings', 'Rulings'], ['practice', 'Procedure'], ['standards', 'Legal standards'], ['pace', 'Pace'], ['docket', 'Docket now'], ['counsel', 'Counsel who appear'], ['requirements', 'Requirements']];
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
  rulings: ({ code, name, or, op }) => { drawJudgeOutcomes(op, name); drawJudgeDecided(code, name, op); drawJudgeAuthorities(code, name); drawJudgeSplits(code, name); drawFeed(); drawJudgeAppeals(code, name); drawJudgeTrials(code, name);
    $('j-trials-panel').hidden = !idbAll().some((r) => r.trial && r.judge === code); },
  pace: ({ code, name, or, op }) => { drawJudgeActivity(or, op, name); drawJudgePace(code, name, or, op); },
  docket: ({ code, name }) => {
    drawJudgePending(code, name); drawJudgeMotions(code); drawJudgeCal(code, name); drawJudgeCjra(code, name); drawJudgeDocket(code, name);
    // The reported list is kept for a judge it names; a judge with nothing reported over six months or three years gets no panel.
    const cjJ = cjraJudgeRow(code); $('j-cjra-panel').hidden = !!cjJ && !(cjJ.motions || cjJ.cases || cjJ.bench);
    // The reported pending matters list every motion; five show until opened.
    const cj = $('j-cjra').querySelector('table tbody'); if (cj) capKids(cj, 5, 'Show all ' + cj.children.length + ' motions', cj.closest('.scroll') || cj.closest('table'));
    const acts = activity().rows.filter((r) => r.judge === code);
    if (acts.length) setHead('h-jact', `The court's feed shows ${plural(acts.length, 'docket entry', 'docket entries')} in Judge ${name}'s cases in the last ${ACT_DAYS} days.`);
    $('j-act-box').replaceChildren(drawer(actItems(acts.slice(0, 40), { empty: 'Nothing in the last ' + ACT_DAYS + ' days.' }), { tag: 'ol', className: 'act compact', limit: 5 }));
    $('j-act-all').href = hashFor('activity', { act: { judge: code, days: '14' } });
  },
  practice: ({ code, name }) => drawJudgePractice(code, name),
  standards: ({ code, name }) => drawJudgeStandards(code, name),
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

// Questions on which the judge has taken a side (data/splits.json, assets/js/splits.js): each entry with the position
// the judge's opinions take; the panel stays hidden for a judge the entries do not name.
function drawJudgeSplits(code, name) {
  const panel = $('j-sp-panel'); if (!panel) return;
  spLoad().then(() => {
    if (state.page !== 'judge' || state.judge !== code) return;
    const L = splitsFor({ judge: code }); panel.hidden = !L.length; if (!L.length) return;
    $('h-jsp').textContent = `Questions on which Judge ${name} has taken a side`;
    $('j-sp-all').href = hashFor('splits', { sp: { ...spEmpty(), judge: code } });
    $('j-sp').replaceChildren(el('ul', { className: 'sp-jl' }, ...L.map((e) => el('li', {},
      el('a', { href: hashFor('splits', { sp: { ...spEmpty(), id: e.id } }), textContent: e.issue }),
      el('span', { className: 'sp-jp', textContent: e.status + ' · ' + positionOf(e, code).join('; ') })))));
  });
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
    cap: 'Fifth Circuit decisions on appeal from a ruling the judge signed, since ' + fmtDate(ca5Since()) + '. The row gives counts and no place.',
    placeNode: el('a', { className: 'sc-place', href: '#judges/appeals', textContent: plural(mine, 'decision') + (rev ? ', ' + fmt.int(rev) + ' reversed or vacated' : '') }) };
}

// Standout records: the facts from the docket (judgeFacts) that the fingerprint does not show, each ranked against the
// same record for every district judge. Tiles show the records in the top or bottom quarter, furthest first, up to
// four; none when nothing stands out.
// The records ranked among the judges (Dec. 22, 2026: the clock-time, one-day, and run-of-days records were cut as trivia).
const REC_WORDS = { longest: ['longest', 'shortest'], long20: ['highest', 'lowest'], opmonth: ['most', 'fewest'], case: ['most', 'fewest'] };
const REC_NOTE = { longest: 'The longest written opinion with a page count.', long20: 'The share of written opinions with a page count that run 20 pages or more.',
  opmonth: 'The most written opinions in one calendar month.', case: 'The most written opinions in one case.' };
let recMemo = null;
function allRecords() {
  const S = state.stats; if (recMemo && recMemo.S === S) return recMemo.by;
  const by = new Map();
  S.opinions.forEach((op) => { const or = S.orders.find((r) => r.code === op.code); if (!or) return;
    by.set(op.code, judgeFacts(op.code, op.name, or, op)); });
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
  setHead('j-h-weekly', `Judge ${name} has issued ${fmt.d1(or.per_day)} civil orders per working day ${sinceWhen(or.start)}; the median judge has issued ${fmt.d1(S.totals.medPerDay)}.`);
  setHead('j-h-monthly', `Judge ${name} has issued ${fmt.int(op.total)} written opinions ${sinceWhen(op.start)}; ${fmt.int(op.merits)} were dispositive rulings.`);
}

// Motions on the docket with no ruling matched, longest pending first, each beside the judge's own median time to rule
// on that kind of motion (all judges' when the judge has fewer than FEW rulings of the kind with a filing date).
function typicalWait(code, kind) {
  const R = waitSamples(); const own = R.filter((r) => r.judge === code && r.kind === kind).map((r) => r.days).sort((a, b) => a - b);
  const all = R.filter((r) => r.kind === kind).map((r) => r.days).sort((a, b) => a - b);
  if (own.length >= FEW) return { med: d3.quantileSorted(own, 0.5), n: own.length, own: true };
  if (all.length >= FEW) return { med: d3.quantileSorted(all, 0.5), n: all.length, own: false };
  return null;
}
let jmAll = false;
function drawJudgeMotions(code) {
  const S = state.stats; const name = S.names[code]; const M = S.motions.filter((m) => m.judge === code); const today = todayIso();
  $('j-motions-all').href = hashFor('motions', { mo: { type: 'pending' }, mt: { judge: code, view: 'pending' } });
  const box = $('j-motions');
  if (!M.length) { box.replaceChildren(el('p', { className: 'cap', textContent: S.motionsSince ? `The feed has not shown a motion in Judge ${name}'s cases since ${fmtDate(S.motionsSince)}.` : 'No motions have been recorded yet.' })); return; }
  const waiting = M.filter((m) => !m.ruled);
  const proc = waiting.filter((m) => m.kind === 'procedural');
  const rows = waiting.filter((m) => m.kind !== 'procedural').map((m) => { const age = daysBetween(m.date, today); const t = typicalWait(code, m.kind); return { m, age, t, late: !!t && age > t.med }; })
    .sort((a, b) => b.age - a.age || a.m.case.localeCompare(b.m.case));
  const late = rows.filter((r) => r.late).length; const under = rows.filter((r) => r.m.past).length;
  setHead('h-jm', `${plural(rows.length, 'motion')} in Judge ${name}'s cases await a ruling; ${fmt.int(late)} ${late === 1 ? 'has' : 'have'} been pending longer than the median time to rule on that kind of motion.`);
  noteMark('h-jm', `Motions the court's feed has shown since ${fmtDate(S.motionsSince)} with no later order or opinion in the case matched to them. Scheduling and procedural motions (continuances, consent dismissals, leave to file) are counted below the list and left out of it. The median is Judge ${name}'s own time from filing to ruling on that kind of motion when ${FEW} or more rulings are on file, and all judges' otherwise.`, 'slow');
  const lim = jmAll ? rows.length : 10;
  const table = el('table', { className: 't' }, el('thead', {}, el('tr', {}, ...['Case · doc', 'Motion', 'Filed', 'Submission', 'Days pending', 'Median to ruling', 'Case name'].map((c, i) => el('th', { className: [4, 5].includes(i) ? 'r' : '', textContent: c })))),
    el('tbody', {}, ...rows.slice(0, lim).map(({ m, age, t, late: lt }) => el('tr', { className: lt ? 'jd-late' : '' },
      el('td', { className: 'txt' }, caseNumLink(m.case, m.doc)),
      el('td', { className: 'ev', textContent: m.event }),
      el('td', { className: 'mono', textContent: fmtMDY(m.date) }),
      el('td', { className: 'mono' + (m.submit && !m.subEst ? '' : ' dim'), textContent: m.submit ? fmtMDY(m.submit) + (m.subEst ? ' est.' : '') : 'not stated' }),
      el('td', { className: 'num' }, el('b', { textContent: fmt.int(age) })),
      el('td', { className: 'num' + (t ? '' : ' dim'), textContent: t ? fmt.int(Math.round(t.med)) + (t.own ? '' : ' (all judges)') : '—', title: t ? (t.own ? 'Judge ' + name : 'All judges') + ': median from ' + plural(t.n, 'ruling') : 'Fewer than ' + FEW + ' rulings of this kind with a filing date' }),
      el('td', { className: 'wrap', textContent: m.title || '' })))));
  const more = rows.length > 10 ? el('button', { type: 'button', className: 'drawer-more', textContent: jmAll ? 'Show the 10 longest pending' : 'Show all ' + fmt.int(rows.length) + ' motions' }) : null;
  if (more) more.addEventListener('click', () => { jmAll = !jmAll; drawJudgeMotions(code); });
  box.replaceChildren(
    el('div', { className: 'facts' }, fact('Awaiting a ruling', fmt.int(rows.length), 'besides ' + plural(proc.length, 'procedural motion')),
      fact('Past the median', fmt.int(late), 'pending longer than the median ruling'), fact('Under submission', fmt.int(under), 'submission date passed'),
      fact('Longest pending', rows.length ? plural(rows[0].age, 'day') : '—', rows.length ? rows[0].m.case + ' · ' + rows[0].m.event : 'none')),
    rows.length ? el('div', { className: 'scroll', style: 'margin-top:12px' }, table) : el('p', { className: 'cap', textContent: 'Every motion on file other than procedural ones has a ruling matched to it.' }),
    ...(more ? [more] : []));
}

// Pending cases by nature of suit and by referred magistrate judge: each group opens the list of its cases, the most
// involved first (pending.js ranks them). The gray mark is the same share among every district judge's pending cases.
function groupList(groups, total, courtOf, courtTotal) {
  const max = d3.max(groups, (g) => Math.max(g.list.length / total, courtTotal ? courtOf(g.key) / courtTotal : 0)) || 1;
  return el('div', { className: 'sbars jd-groups' }, ...groups.map((g) => {
    const n = g.list.length; const share = n / total; const cs = courtTotal ? courtOf(g.key) / courtTotal : null;
    const track = el('span', { className: 'sb-track' }); const bar = el('i'); bar.style.width = (share / max) * 100 + '%'; track.append(bar);
    if (cs != null) { const mk = el('b'); mk.style.left = (cs / max) * 100 + '%'; track.append(mk); }
    const sum = el('summary', { className: 'sb-row', title: g.label + ': ' + plural(n, 'pending case') + (cs != null ? '; all judges ' + fmt.pct0(cs) : '') }, el('span', { className: 'sb-l', textContent: g.label }), track, el('span', { className: 'sb-v', textContent: fmt.int(n) + ' · ' + fmt.pct0(share) }));
    const items = g.list.slice(0, 30).map((r) => el('li', {}, el('a', { href: caseHref(r.case), textContent: r.case }), ' ', el('span', { textContent: r.title || '' }), el('small', { textContent: ' · ' + plural(r.score, 'point') + (r.last ? ' · last action ' + fmtDate(r.last) : '') })));
    if (g.list.length > 30) items.push(el('li', { className: 'dim', textContent: plural(g.list.length - 30, 'more case') + ' in the pending-cases table above.' }));
    return el('details', { className: 'jd-grp' }, sum, el('ol', { className: 'jd-glist' }, ...items));
  }));
}
function drawJudgeDocket(code, name) {
  const CI = caseIndex(); const S = state.stats;
  const mine = judgePending(code); const all = pendingRows().filter((r) => S.names[r.judge]);
  // The FJC list gives a nature-of-suit code; CourtListener's docket gives the name. A code takes the name most often
  // paired with it among the pending cases that have both.
  const named = new Map(); pendingRows().forEach((r) => { const t = (CI.docket.get(r.case) || {}).nos; if (t && typeof r.nos === 'number') { const m = named.get(r.nos) || new Map(); m.set(t, (m.get(t) || 0) + 1); named.set(r.nos, m); } });
  const codeName = new Map([...named].map(([c, m]) => [c, [...m].sort((a, b) => b[1] - a[1])[0][0]]));
  const nosOf = (r) => (CI.docket.get(r.case) || {}).nos || (typeof r.nos === 'string' ? r.nos : '') || (typeof r.nos === 'number' && r.nos ? codeName.get(r.nos) || 'Nature of suit ' + r.nos : '');
  const group = (L, keyOf) => { const m = new Map(); L.forEach((r) => { const k = keyOf(r); if (!k) return; if (!m.has(k)) m.set(k, []); m.get(k).push(r); }); return m; };
  const mN = group(mine, nosOf); const aN = group(all, nosOf);
  const nTot = d3.sum([...mN.values()], (v) => v.length); const aTot = d3.sum([...aN.values()], (v) => v.length);
  const nGroups = [...mN].map(([k, list]) => ({ key: k, label: k, list })).sort((a, b) => b.list.length - a.list.length || a.label.localeCompare(b.label));
  $('j-nos').replaceChildren(nGroups.length ? groupList(nGroups, nTot, (k) => (aN.get(k) || []).length, aTot) : el('p', { className: 'cap', textContent: 'None on file.' }));
  if (nGroups.length) capKids($('j-nos').firstChild, 6, 'Show all ' + nGroups.length + ' natures of suit');
  $('j-nos-n').textContent = fmt.int(nTot) + ' of ' + plural(mine.length, 'pending case') + ' with a nature of suit on file';
  if (nGroups.length) setHead('j-h-nos', `${nGroups[0].label} is the most common nature of suit among Judge ${name}'s pending cases: ${fmt.int(nGroups[0].list.length)} of ${fmt.int(nTot)}.`);
  else setHead('j-h-nos', 'Nature of suit');

  const mjNames = magData().names || {};
  const refOf = (r) => mjNames[(CI.docket.get(r.case) || {}).referred] || '';
  const mR = group(mine, refOf); const aR = group(all, refOf);
  const rTot = d3.sum([...mR.values()], (v) => v.length); const arTot = d3.sum([...aR.values()], (v) => v.length);
  const rGroups = magJudges().filter((j) => mR.get(j.code)).map((j) => ({ key: j.code, label: j.name, list: mR.get(j.code) })).sort((a, b) => b.list.length - a.list.length);
  $('j-ref').replaceChildren(...(rGroups.length ? [groupList(rGroups, rTot, (k) => (aR.get(k) || []).length, arTot), el('p', { className: 'foot-note' }, ...rGroups.slice(0, 3).flatMap((g, i) => [i ? ' · ' : '', el('a', { href: magHref(g.key), textContent: 'Judge ' + g.label + ' →' })]))] : [el('p', { className: 'cap', textContent: 'None on file.' })]));
  $('j-ref-n').textContent = fmt.int(rTot) + ' of ' + plural(mine.length, 'pending case') + ' with a referral on file';
  if (rGroups.length) setHead('j-h-ref', `Magistrate Judge ${rGroups[0].label} is the referred judge in ${fmt.int(rGroups[0].list.length)} of Judge ${name}'s ${fmt.int(rTot)} pending cases with a referral on file.`);
  else setHead('j-h-ref', 'Referred magistrate judges');
}

// Authorities the judge cites most (data/citations.json): for the judge's own written opinions, optionally one kind of
// motion, each authority's count is the number of those opinions that cite it, beside the share of the other district
// judges' opinions of the same kind that cite it. "Cited more than by other judges" orders by that ratio, among
// authorities cited in at least FEW of the judge's opinions.
const AU_KINDS = [['', 'All written opinions'], ['r12', 'Rule 12'], ['r56', 'Rule 56'], ['discovery', 'Discovery'], ['daubert', 'Daubert / expert'], ['limine', 'In limine'], ['remand', 'Remand']];
let auKind = ''; let auSort = 'n'; let auCode = ''; let auLimit = 10;
function drawJudgeAuthorities(code, name) {
  const box = $('j-au'); if (auCode !== code) { auKind = ''; auSort = 'n'; auLimit = 10; auCode = code; }
  if (!CITES) { box.replaceChildren(el('p', { className: 'cap', textContent: 'Reading the citations…' }));
    citesLoad().then((C) => { if (state.page === 'judge' && state.judge === code) { if (C) drawJudgeAuthorities(code, name); else box.replaceChildren(el('p', { className: 'cap', textContent: 'The citation data did not load.' })); } }); return; }
  const S = state.stats; const own = (o) => !o.mj && !Number(o.rr) && S.names[o.judge];
  const pick = (o) => typeMatch(o, auKind);
  const mineRows = S.recent.filter((o) => o.judge === code && own(o) && pick(o));
  const otherRows = S.recent.filter((o) => o.judge !== code && own(o) && pick(o));
  const { list, read } = citeCounts(mineRows); const other = citeCounts(otherRows);
  const oN = new Map(other.list.map((e) => [e.i, e.n]));
  list.forEach((e) => { e.o = oN.get(e.i) || 0; e.os = other.read ? e.o / other.read : 0; e.ratio = read ? (e.n / read) / Math.max(e.os, 1 / Math.max(1, other.read)) : 0; });
  const kinds = AU_KINDS.filter(([k]) => !k || S.recent.some((o) => o.judge === code && own(o) && typeMatch(o, k) && CITES.ops.has(o.case + '|' + o.doc)));
  const kindLabel = (AU_KINDS.find(([k]) => k === auKind) || AU_KINDS[0])[1];
  const sorted = auSort === 'ratio' ? list.filter((e) => e.n >= FEW).sort((a, b) => b.ratio - a.ratio || b.n - a.n) : list;
  const top = list[0];
  const what = auKind ? `written opinions on ${kindLabel} motions` : 'written opinions';
  if (top) setHead('h-jau', `Judge ${name}'s ${fmt.int(read)} ${what} with text on file cite ${authName(CITES.auth[top.i])} most often: ${fmt.int(top.n)} of the ${fmt.int(read)}.`);
  else setHead('h-jau', 'Authorities the judge cites most');
  noteMark('h-jau', [`Each count is the number of Judge ${name}'s written opinions${auKind ? ' on ' + kindLabel + ' motions' : ''} that cite the authority at least once; reports and recommendations and rulings a magistrate judge signed are left out. "Other judges" is the share of the other district judges' opinions of the same kind that cite it. `, AU_NOTE], 'authorities');
  const seg = (items, cur, set) => el('div', { className: 'jd-kinds', role: 'group' }, ...items.map(([k, l]) => { const b = el('button', { type: 'button', className: 'jd-kind' + (k === cur ? ' on' : ''), textContent: l }); b.setAttribute('aria-pressed', String(k === cur)); b.addEventListener('click', () => { set(k); auLimit = 10; drawJudgeAuthorities(code, name); }); return b; }));
  const max = sorted.length ? d3.max(sorted, (e) => e.n) : 1;
  const row = (e, k) => {
    const a = CITES.auth[e.i]; const track = el('span', { className: 'sb-track' }); const bar = el('i'); bar.style.width = (e.n / max) * 100 + '%'; track.append(bar);
    const cites = e.rulings.slice().sort((x, y) => y.date.localeCompare(x.date));
    const rel = e.n >= FEW && e.os ? (e.n / read) / e.os : null;
    return el('details', { className: 'au-row' },
      el('summary', {}, el('span', { className: 'au-n', textContent: String(k) }),
        el('span', { className: 'au-name' }, el('a', { href: authHref(a), target: '_blank', rel: 'noopener noreferrer', textContent: authName(a), title: 'Open the authority on CourtListener' }), el('small', { textContent: authCite(a) })),
        el('span', { className: 'au-bar' }, track),
        el('span', { className: 'au-v', textContent: fmt.int(e.n) + ' of ' + fmt.int(read), title: `Other judges: ${fmt.pct0(e.os)} of ${fmt.int(other.read)} opinions` + (rel ? ` · Judge ${name} cites it ${fmt.d1(rel)} times as often` : '') })),
      el('p', { className: 'foot-note', textContent: `Cited in ${fmt.pct0(e.n / read)} of Judge ${name}'s ${what} and ${fmt.pct0(e.os)} of the other judges' (${fmt.int(e.o)} of ${fmt.int(other.read)}).` }),
      el('ul', { className: 'au-list' }, ...cites.slice(0, 10).map((o) => el('li', {}, el('a', { href: opinionLink(o, linkKind(o)), target: '_blank', rel: 'noopener noreferrer', textContent: o.title || o.case }),
        el('small', { textContent: [fmtDate(o.date), o.event || '', KNOWN.includes(o.oc) ? OUTCOMES[o.oc] : ''].filter(Boolean).join(' · ') }))),
        ...(cites.length > 10 ? [el('li', { className: 'dim', textContent: plural(cites.length - 10, 'more opinion') + ' cite this authority.' })] : [])));
  };
  const more = sorted.length > auLimit ? el('button', { type: 'button', className: 'drawer-more', textContent: 'Show 15 more' }) : null;
  if (more) more.addEventListener('click', () => { auLimit += 15; drawJudgeAuthorities(code, name); });
  box.replaceChildren(seg(kinds, auKind, (k) => { auKind = k; }),
    seg([['n', 'Most cited'], ['ratio', 'Cited more than by other judges']], auSort, (k) => { auSort = k; }),
    sorted.length ? el('div', { className: 'au' }, ...sorted.slice(0, auLimit).map((e, k) => row(e, k + 1))) : el('p', { className: 'cap', textContent: auSort === 'ratio' ? `No authority is cited in ${FEW} or more of these opinions.` : 'The texts of these opinions do not contain a case citation the site can read.' }),
    ...(more ? [more] : []));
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
const holidays = () => new Set(state.data.calendar.filter((r) => r.kind === 'holiday').map((r) => r.date));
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
  // A judge from CourtListener's quarterly bulk snapshot (jsrc "b") is months old: it fills a case without one and
  // gives way to the judge on the case's orders and opinions.
  (D.dockets || []).forEach((r) => { if (S.names[r.judge] && !(r.jsrc === 'b' && owner.get(r.case))) owner.set(r.case, r.judge); });
  caseIdx = { S, dk: D.dockets, byJudge, docket: dk, owner };
  return caseIdx;
}
const filedYear = (id, dk) => { const f = dk && /^\d{4}/.test(dk.filed || '') ? +dk.filed.slice(0, 4) : 0; if (f) return f; const m = String(id).match(/:(\d\d)-/); if (!m) return 0; const y = 2000 + +m[1]; return y > Math.max(+state.stats.through.slice(0, 4), +todayIso().slice(0, 4)) ? y - 100 : y; };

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

function factCard({ k, v, sub, href, ext }) {
  const node = el(href ? 'a' : 'div', { className: 'fact' + (href ? ' go' : '') }, el('span', { textContent: k }), el('b', { textContent: v }), sub ? el('small', { textContent: sub }) : null);
  if (href) { node.href = href; if (ext) { node.target = '_blank'; node.rel = 'noopener noreferrer'; } }
  return node;
}
// The largest group of a d3.rollup map; ties go to the latest key, so a fact names the most recent instance.
const topOf = (map) => [...map].reduce((a, b) => (!a || b[1] > a[1] || (b[1] === a[1] && b[0] > a[0]) ? b : a), null);

function judgeFacts(code, name, or, op) {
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
    const [mo, mn] = topOf(d3.rollup(R, (v) => v.length, (o) => o.date.slice(0, 7)));
    out.push({ id: 'opmonth', num: mn, k: 'Most written opinions in a month', v: fmt.int(mn), sub: fmtMonth(mo), href: findHref({ judge: code, month: mo }), say: `issued ${plural(mn, 'written opinion')} in ${fmtMonth(mo)}` });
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
  return out;
}

// Pace: the facts from the docket, the judge's rulings one by one from filing to ruling, and opinion length with the
// longest opinions to read. (Dec. 22, 2026: the weekday chart, the order-hour grid, the opinions-by-day calendar, the
// ruling-type small multiples, and the cases-by-year chart were cut; they did not answer how long a motion will take.)
const SLOW_MARKS = [30, 90, 180, 365];
let slowKind = ''; let slowAll = false; let slowCode = '';
// Each motion ruling with a filing date: written opinions the district judge signed (filing date from the docket), and
// the feed's motions with a matched order, other than scheduling and procedural motions, when no opinion covers them.
function rulingWaits(code) {
  const S = state.stats; const cited = new Set(); const out = [];
  S.recent.forEach((o) => {
    if (!S.names[o.judge] || o.mj || !isMotion(o) || o.days == null || o.days < 0 || (code && o.judge !== code)) return;
    if (o.motionDoc) cited.add(o.case + '|' + o.motionDoc);
    out.push({ judge: o.judge, case: o.case, title: o.title || '', kind: o.mcat || 'othermotion', what: o.event || '', filed: o.filed, ruled: o.date, days: o.days, oc: o.oc, href: opinionLink(o, linkKind(o)), ext: true });
  });
  S.allMotions.forEach((m) => {
    if (!S.names[m.judge] || (code && m.judge !== code) || m.daysToRule == null || m.daysToRule < 0 || m.kind === 'procedural' || cited.has(m.case + '|' + m.doc)) return;
    out.push({ judge: m.judge, case: m.case, title: m.title || '', kind: m.kind || 'othermotion', what: m.event || '', filed: m.date, ruled: m.ruled, days: m.daysToRule, oc: '', href: caseHref(m.case), ext: false });
  });
  return out;
}
const kindName = (k) => mcatLabel[k] || 'Other motions';
function drawJudgeSlow(code, name) {
  if (slowCode !== code) { slowKind = ''; slowAll = false; slowCode = code; }
  const box = $('j-slow'); const all = rulingWaits(code); const court = rulingWaits('');
  const kinds = MCATS.map(([k]) => k).filter((k) => all.some((r) => r.kind === k));
  if (slowKind && !kinds.includes(slowKind)) slowKind = '';
  const mine = all.filter((r) => !slowKind || r.kind === slowKind).sort((a, b) => b.days - a.days || b.ruled.localeCompare(a.ruled));
  const pool = court.filter((r) => !slowKind || r.kind === slowKind);
  const noun = slowKind ? kindName(slowKind) + ' rulings' : 'motion rulings';
  if (!all.length) { setHead('h-slow', 'Slowest motion rulings'); box.replaceChildren(el('p', { className: 'cap', textContent: `The docket on file does not give a filing date for any of Judge ${name}'s motion rulings.` })); return; }
  const over = mine.filter((r) => r.days > 180).length; const top = mine[0];
  setHead('h-slow', `Judge ${name} took more than 180 days on ${fmt.int(over)} of ${plural(mine.length, slowKind ? kindName(slowKind) + ' ruling' : 'motion ruling')} with a filing date; the longest, in ${top.title || top.case}, took ${plural(top.days, 'day')}.`);
  noteMark('h-slow', `Written opinions Judge ${name} signed on a motion whose filing date is on file (rulings since Sept. 2025 for the most part), and motions the court's feed has shown since Oct. 18, 2026 with a later order matched to them, other than scheduling and procedural motions. Days run from the motion's docket date to the ruling. A share resting on fewer than ${FEW} rulings is given as a count. `, 'slow');
  const chips = el('div', { className: 'jd-kinds', role: 'group', 'aria-label': 'Kind of motion' }, ...[['', 'All motions', all.length], ...kinds.map((k) => [k, kindName(k), all.filter((r) => r.kind === k).length])].map(([k, l, n]) => {
    const b = el('button', { type: 'button', className: 'jd-kind' + (k === slowKind ? ' on' : ''), textContent: l + ' · ' + fmt.int(n) }); b.setAttribute('aria-pressed', String(k === slowKind));
    b.addEventListener('click', () => { slowKind = k; slowAll = false; drawJudgeSlow(code, name); }); return b; }));
  const within = (L, d) => L.filter((r) => r.days <= d).length;
  const tiles = el('div', { className: 'jd-cfacts' }, ...SLOW_MARKS.map((d) => {
    const k = within(mine, d); const kc = within(pool, d); const few = mine.length < FEW;
    return factTile({ value: few ? fmt.int(k) : fmt.pct0(k / mine.length), label: 'Decided within ' + d + ' days',
      count: (few ? 'of ' + plural(mine.length, 'ruling') : fmt.int(k) + ' of ' + fmt.int(mine.length)) + (pool.length >= FEW ? ' · all judges ' + fmt.pct0(kc / pool.length) : '') });
  }));
  const lim = slowAll ? mine.length : 10;
  const ocText = (r) => (KNOWN.includes(r.oc) ? OUTCOMES[r.oc] : '');
  const table = el('table', { className: 't jd-slow' }, el('thead', {}, el('tr', {}, ...['Case', 'Motion', 'Filed', 'Ruled', 'Days', 'Outcome', ''].map((c, i) => el('th', { className: [2, 3, 4].includes(i) ? 'r' : '', textContent: c })))),
    el('tbody', {}, ...mine.slice(0, lim).map((r) => el('tr', {},
      el('td', { className: 'pend-case' }, el('a', { href: caseHref(r.case), textContent: r.case }), el('small', { textContent: r.title })),
      el('td', { className: 'wrap', textContent: r.what }),
      el('td', { className: 'num', textContent: fmtShort(r.filed) + ', ' + r.filed.slice(0, 4) }),
      el('td', { className: 'num', textContent: fmtShort(r.ruled) + ', ' + r.ruled.slice(0, 4) }),
      el('td', { className: 'num' }, el('b', { textContent: fmt.int(r.days) })),
      el('td', { className: 'txt', textContent: ocText(r) }),
      el('td', { className: 'txt' }, el('a', Object.assign({ href: r.href, textContent: r.ext ? 'Read ↗' : 'Case' }, r.ext ? { target: '_blank', rel: 'noopener noreferrer' } : {})))))));
  const more = mine.length > 10 ? el('button', { type: 'button', className: 'drawer-more', textContent: slowAll ? 'Show the 10 longest' : 'Show all ' + fmt.int(mine.length) + ' ' + noun }) : null;
  if (more) more.addEventListener('click', () => { slowAll = !slowAll; drawJudgeSlow(code, name); });
  box.replaceChildren(chips, tiles, el('div', { className: 'scroll' }, table), ...(more ? [more] : []));
}
function drawJudgePace(code, name, or, op) {
  const S = state.stats;
  const facts = judgeFacts(code, name, or, op);
  $('j-facts').replaceChildren(facts.length ? drawer(facts.map(factCard), { tag: 'ul', className: 'facts many', limit: 6, more: (n) => 'Show all ' + n + ' records' }) : el('p', { className: 'cap pad', textContent: 'Nothing in this period.' }));
  noteMark('h-facts', `Opinions since ${fmtDate(op.start)}; orders since ${fmtDate(or.start)}. Ties go to the most recent.`);
  drawJudgeSlow(code, name);
  // Opinion length, and the longest opinions to read.
  const R = S.recent.filter((o) => o.judge === code);
  binColumns($('c-j-pages'), { bins: PAGE_BINS.map((b) => b[0]), mine: pageCount(R), court: pageCount(S.recent), label: 'Written opinions by page count, Judge ' + name + ' and all judges', unit: 'pages' });
  const paged = R.filter((o) => o.pages);
  $('j-pages-n').textContent = plural(paged.length, 'opinion') + ' with a page count';
  if (op.n_pages >= FEW) setHead('j-h-pages', `Judge ${name}'s median written opinion is ${fmt.med(op.med_pages)} pages across ${fmt.int(op.n_pages)} opinions${S.totals.medPages ? '; the median judge\'s is ' + fmt.med(S.totals.medPages) + ' pages' : ''}.`);
  const longest = paged.slice().sort((a, b) => b.pages - a.pages || b.date.localeCompare(a.date)).slice(0, 15);
  $('j-long').replaceChildren(...(longest.length ? [el('h3', { className: 'mt', textContent: `Judge ${name}'s longest written opinions` }), drawer(longest.map((o) => el('li', {},
    el('span', { className: 'd', textContent: plural(o.pages, 'page') }),
    el('span', { className: 'h' }, chip('case', { id: o.case, label: o.title || o.case, href: caseHref(o.case), note: 'doc ' + o.doc }), outcomePill(o)),
    el('span', { className: 'e', textContent: fmtDate(o.date) + ' · ' + (o.event || '') }),
    el('span', { className: 'c' }, el('a', { href: opinionLink(o, linkKind(o)), target: '_blank', rel: 'noopener noreferrer', textContent: 'Read the opinion ↗' })))), { tag: 'ol', className: 'feed', limit: 5, more: (n) => 'Show the ' + n + ' longest' })] : []));
}

function drawJudgeDecided(code, name, op) {
  const S = state.stats;
  const nWait = waitDots($('c-j-wait'), { code, name });
  $('j-wait-n').textContent = nWait ? plural(nWait, 'ruling') + ' with a filing date' : '';
  if (op.motions.nDays >= FEW) setHead('j-h-wait', `Judge ${name}'s median time from filing to ruling is ${fmt.med(op.motions.medDays)} days across ${fmt.int(op.motions.nDays)} rulings${S.totals.medDays == null ? '' : '; the median judge\'s is ' + fmt.med(S.totals.medDays) + ' days'}.`);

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

export { binColumns, capKids, caseIndex, drawFeed, factCard, holidays, noteMark, renderJudge, shareBars, topOf };
