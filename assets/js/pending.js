import { $, addDays, daysBetween, el, fmt, fmtDate, fmtShort, hashFor, judgeHref, judgesAlpha, median, motionKind, plural, setHead, state, todayIso } from './shared.js';
import { calEvents } from './calendar.js';
import { factTile, infoPop } from './components.js';
import { downloadCsv } from './csv.js';
// ------------------------------------------------------------ pending civil cases, by judge (added Dec. 22, 2026)
// The owner asked for how many cases each judge has pending, the list behind the number, and the cases ranked by how
// involved the judge is in them. scripts/pending.py writes data/pending.json: the Federal Judicial Center's list of this
// court's pending civil cases (as of `as_of`), carried forward to today with the cases filed since and without the
// cases closed since. This module counts, for each case, the judge's own work on file and ranks the cases by it.
//
// Involvement points: a written opinion the district judge signed 5; a trial day 5; a hearing or conference held or set
// 3; a ruling (an order on a motion other than a scheduling or procedural one, a judgment, an order adopting a report and
// recommendation) 2; any other order 1, at most 10 a case (an asbestos case had 29 orders dismissing parties by consent,
// which outranked cases with six opinions). An order marked as a written opinion counts once, as the opinion. Written
// opinions are on file from Jan. 1, 2022, orders from Sept. 17, 2026, and hearings for 60 days back and those set.
const PTS = { opinion: 5, trial: 5, hearing: 3, ruling: 2, order: 1, orderCap: 10 };
const RULING_RE = /^(?:order on motion|order adopting report|judgment|findings of fact|order dismissing|order remanding|order granting|order denying)/i;
const pendData = () => state.data.pending || {};
let memo = null;
const isRuling = (ev) => {
  const e = String(ev || '');
  if (!RULING_RE.test(e)) return false;
  return !/^order on motion/i.test(e) || motionKind(e.replace(/^order on motion\s+/i, 'Motion ')) !== 'procedural';
};
function pendingRows() {
  const D = state.data; const P = pendData(); const S = state.stats;
  if (memo && memo.P === P && memo.S === S && memo.h === D.hearings) return memo.rows;
  const today = todayIso();
  const rows = (P.cases || []).map(([c, judge, title, filed, nos, src, mdl]) => ({ case: c, judge, title, filed, nos, src, mdl: mdl || 0,
    ops: 0, rulings: 0, orders: 0, hearings: 0, trial: 0, last: '', lastWhat: '', next: '', nextWhat: '', awaiting: 0, under: 0 }));
  const by = new Map(rows.map((r) => [r.case, r]));
  const touch = (r, date, what) => { if (date && date <= today && date > r.last) { r.last = date; r.lastWhat = what; } };
  const mjSigned = new Set((((D.magistrates || {}).opinions) || []).map((o) => o.case + '|' + o.doc));
  const opDocs = new Set();
  D.opinions.forEach((o) => {
    const r = by.get(o.case); if (!r || Number(o.rr) || mjSigned.has(o.case + '|' + o.doc)) return;
    opDocs.add(o.case + '|' + o.doc); r.ops += 1; touch(r, o.date, o.event || 'Written opinion');
  });
  D.orders.forEach((o) => {
    const r = by.get(o.case); if (!r || opDocs.has(o.case + '|' + o.doc)) return;
    if (isRuling(o.event)) r.rulings += 1; else r.orders += 1;
    touch(r, o.date, o.event || 'Order');
  });
  calEvents().all.forEach((e) => {
    const r = e.case && by.get(e.case); if (!r || e.cancelled || !['trial', 'hearing', 'conf'].includes(e.cat)) return;
    if (e.date > today) { if (!r.next || e.date < r.next) { r.next = e.date; r.nextWhat = e.what || (e.cat === 'trial' ? 'Trial' : 'Hearing'); } return; }
    if (e.cat === 'trial') r.trial += 1; else r.hearings += 1;
    touch(r, e.date, e.what || (e.cat === 'trial' ? 'Trial' : 'Hearing'));
  });
  (S.allMotions || []).forEach((m) => { const r = by.get(m.case); if (!r || m.ruled) return; r.awaiting += 1; if (m.submit && m.submit < today) r.under += 1; });
  rows.forEach((r) => {
    r.score = PTS.opinion * r.ops + PTS.trial * r.trial + PTS.hearing * r.hearings + PTS.ruling * r.rulings + Math.min(PTS.orderCap, PTS.order * r.orders);
    r.age = r.filed ? daysBetween(r.filed, today) : null;
  });
  memo = { P, S, h: D.hearings, rows };
  return rows;
}
// One judge's pending cases, most involved first; equal points go to the case with the later action, then the older case.
const rankCases = (list) => list.slice().sort((a, b) => b.score - a.score || (b.last || '').localeCompare(a.last || '') || (a.filed || '9').localeCompare(b.filed || '9') || a.case.localeCompare(b.case));
function judgePending(code) {
  const list = rankCases(pendingRows().filter((r) => r.judge === code));
  list.forEach((r, i) => { r.rank = i && list[i - 1].score === r.score ? list[i - 1].rank : i + 1; });
  return list;
}
// Per judge: { code, name, n, acted, idle, old3, new12, medAge, medScore, top }.
function pendingByJudge() {
  const all = pendingRows(); const today = todayIso(); const y3 = addDays(today, -1096); const y1 = addDays(today, -365);
  return judgesAlpha().map((j) => {
    const L = all.filter((r) => r.judge === j.code);
    const ages = L.map((r) => r.age).filter((v) => v != null);
    return { code: j.code, name: j.name, n: L.length, acted: L.filter((r) => r.score > 0).length, idle: L.filter((r) => r.score === 0).length,
      old3: L.filter((r) => r.filed && r.filed < y3).length, new12: L.filter((r) => r.filed && r.filed >= y1).length,
      medAge: ages.length ? median(ages) / 30.44 : null, medScore: L.length ? median(L.map((r) => r.score)) : null,
      hearings: L.filter((r) => r.hearings || r.trial).length, awaiting: d3.sum(L, (r) => r.awaiting), href: judgeHref(j.code) + '?view=docket' };
  });
}
const pendingCount = (code) => pendingRows().filter((r) => r.judge === code).length;
const pendingNoJudge = () => pendingRows().filter((r) => !state.stats.names[r.judge]).length;
// The sentence that states how the list was made, for the info marks and the methodology link.
function pendingSource() {
  const P = pendData(); if (!P.as_of) return '';
  const closed = (P.closed || []).length; const added = (P.cases || []).filter((r) => r[5] !== 'f').length;
  return `The Federal Judicial Center's civil file lists ${fmt.int(P.fjc_pending)} civil cases pending in this court on ${fmtDate(P.as_of)}. Since then the docket shows ${plural(closed, 'of them closed', 'of them closed')} and ${plural(added, 'case')} filed or reopened.`;
}
const ageText = (d) => (d == null ? '—' : d < 60 ? plural(d, 'day') : d < 730 ? fmt.int(Math.round(d / 30.44)) + ' mo.' : fmt.d1(d / 365.25) + ' yr.');
const caseLink = (r) => el('a', { href: '#case/' + r.case, textContent: r.case });
const COLS = [
  ['rank', '#', 'Place by involvement points', (r) => r.rank],
  ['case', 'Case', '', (r) => r.case],
  ['score', 'Points', 'Involvement points: written opinion 5, trial day 5, hearing or conference 3, ruling 2, other order 1 (at most 10 points from other orders)', (r) => r.score],
  ['ops', 'Opinions', 'Written opinions the district judge signed in the case, since Jan. 1, 2022', (r) => r.ops],
  ['rulings', 'Rulings', 'Orders on motions other than scheduling and procedural motions, judgments, and orders adopting a report, since Sept. 17, 2026', (r) => r.rulings],
  ['orders', 'Other orders', 'Every other order on file since Sept. 17, 2026', (r) => r.orders],
  ['hear', 'Hearings', 'Hearings, conferences, and trial days held in the last 60 days', (r) => r.hearings + r.trial],
  ['last', 'Last action', 'The judge\'s latest opinion, order, or proceeding on file', (r) => r.last],
  ['next', 'Next setting', 'The next hearing, conference, or trial day set', (r) => r.next || '9999'],
  ['awaiting', 'Motions awaiting', 'Motions the feed has shown with no ruling matched to them', (r) => r.awaiting],
  ['age', 'Age', 'Time since the case was filed or reopened', (r) => (r.age == null ? 1e9 : -r.age)],
];
const pendSort = { k: 'score', dir: -1 };
let pendShown = 25; let pendQ = '';
function drawJudgePending(code, name) {
  const box = $('j-pend'); const P = pendData();
  if (!P.as_of) { box.replaceChildren(el('p', { className: 'empty', textContent: 'The list of pending cases has not been built yet.' })); return; }
  const list = judgePending(code); const S = state.stats;
  const acted = list.filter((r) => r.score > 0).length; const idle = list.length - acted;
  const sum = pendingByJudge(); const me = sum.find((r) => r.code === code) || {};
  const ranked = sum.filter((r) => r.n).sort((a, b) => b.n - a.n); const place = ranked.findIndex((r) => r.code === code) + 1;
  setHead('h-jpend', `Judge ${name} has ${plural(list.length, 'pending civil case')}; the judge's own opinions, orders, or hearings are on file in ${fmt.int(acted)} of them.`);
  $('j-pend-n').textContent = 'through ' + fmtDate(S.through);
  $('j-pend-i').replaceChildren(infoPop([pendingSource(), 'Involvement points: a written opinion the judge signed 5, a trial day 5, a hearing or conference held 3, a ruling on a motion or a judgment 2, any other order 1 (at most 10 points a case from other orders). Written opinions count from Jan. 1, 2022, orders from Sept. 17, 2026, and hearings from the last 60 days.',
    el('a', { href: 'methodology.html#pending', textContent: 'How the list is made' })], { label: 'How pending cases are counted' }));
  const top = list[0];
  const tiles = el('div', { className: 'tiles pend-tiles' },
    factTile({ label: 'Pending civil cases', value: fmt.int(list.length), place: place ? (place === 1 ? 'Most' : place === ranked.length ? 'Fewest' : ordinal(place) + ' most') + ' of ' + ranked.length + ' judges' : '' }),
    factTile({ label: 'With the judge\'s action on file', value: fmt.int(acted), count: list.length ? Math.round((acted / list.length) * 100) + '% of the pending cases' : '' }),
    factTile({ label: 'Without an opinion, order, or hearing on file', value: fmt.int(idle) }),
    factTile({ label: 'Filed more than three years ago', value: fmt.int(me.old3 || 0) }),
    factTile({ label: 'Median age', value: me.medAge == null ? '—' : fmt.d1(me.medAge), unit: 'months' }));
  const lede = top && top.score ? el('p', { className: 'cap pend-lede' }, 'The case with the most involvement points is ', el('a', { href: '#case/' + top.case, textContent: top.title || top.case }),
    ` (${top.case}): ${pointsText(top)}.`) : null;
  const q = el('input', { type: 'search', placeholder: 'Filter: case number or party', value: pendQ, autocomplete: 'off' }); q.setAttribute('aria-label', 'Filter the pending cases');
  const csv = el('button', { type: 'button', className: 'btn', textContent: 'Export CSV' }); csv.addEventListener('click', () => downloadCsv('pend'));
  const tableBox = el('div', { className: 'scroll' });
  const moreBox = el('div');
  const draw = () => {
    const qq = pendQ.trim().toLowerCase();
    const rows = list.filter((r) => !qq || (r.case + ' ' + (r.title || '')).toLowerCase().includes(qq));
    const c = COLS.find((x) => x[0] === pendSort.k) || COLS[2];
    rows.sort((a, b) => { const x = c[3](a); const y = c[3](b); return (typeof x === 'number' ? x - y : String(x).localeCompare(String(y))) * pendSort.dir || a.rank - b.rank; });
    const th = el('tr', {}, ...COLS.map(([k, label, tip]) => { const t = el('th', { className: ['case'].includes(k) ? '' : 'r', title: tip }); t.dataset.k = k;
      t.setAttribute('aria-sort', k === pendSort.k ? (pendSort.dir > 0 ? 'ascending' : 'descending') : 'none'); t.append(el('button', { type: 'button', textContent: label })); return t; }));
    const body = el('tbody', {}, ...rows.slice(0, pendShown).map((r) => el('tr', { className: r.score ? '' : 'idle' },
      el('td', { className: 'num', textContent: fmt.int(r.rank) }),
      el('td', { className: 'pend-case' }, caseLink(r), el('small', { textContent: r.title || '' }), r.mdl ? el('span', { className: 'tag', textContent: 'MDL ' + r.mdl }) : null, r.src === 'r' ? el('span', { className: 'tag', textContent: 'Reopened' }) : null),
      el('td', { className: 'num' }, el('b', { textContent: fmt.int(r.score) })),
      el('td', { className: 'num', textContent: r.ops ? fmt.int(r.ops) : '' }),
      el('td', { className: 'num', textContent: r.rulings ? fmt.int(r.rulings) : '' }),
      el('td', { className: 'num', textContent: r.orders ? fmt.int(r.orders) : '' }),
      el('td', { className: 'num', textContent: r.hearings + r.trial ? fmt.int(r.hearings + r.trial) : '' }),
      el('td', { className: 'num', textContent: r.last ? fmtShort(r.last) + (r.last.slice(0, 4) !== todayIso().slice(0, 4) ? ', ' + r.last.slice(0, 4) : '') : '—', title: r.lastWhat || '' }),
      el('td', { className: 'num', textContent: r.next ? fmtShort(r.next) + (r.next.slice(0, 4) !== todayIso().slice(0, 4) ? ', ' + r.next.slice(0, 4) : '') : '', title: r.nextWhat || '' }),
      el('td', { className: 'num', textContent: r.awaiting ? fmt.int(r.awaiting) : '' }),
      el('td', { className: 'num', textContent: ageText(r.age) }))));
    tableBox.replaceChildren(el('table', { className: 't pend' }, el('thead', {}, th), body));
    moreBox.replaceChildren(...(rows.length > pendShown ? [el('button', { type: 'button', className: 'drawer-more', textContent: 'Show all ' + fmt.int(rows.length) + ' cases', onclick: () => { pendShown = 1e9; draw(); } })]
      : pendShown > 25 && rows.length > 25 ? [el('button', { type: 'button', className: 'drawer-more', textContent: 'Show fewer', onclick: () => { pendShown = 25; draw(); } })] : []));
  };
  tableBox.addEventListener('click', (e) => { const b = e.target.closest('th button'); if (!b) return; const k = b.parentElement.dataset.k;
    pendSort.dir = pendSort.k === k ? -pendSort.dir : (['case', 'rank'].includes(k) ? 1 : -1); pendSort.k = k; draw(); });
  q.addEventListener('input', () => { pendQ = q.value; draw(); });
  box.replaceChildren(tiles, ...(lede ? [lede] : []), el('div', { className: 'filters row' }, q, csv), tableBox, moreBox,
    el('p', { className: 'foot-note', textContent: idle ? `A case without points does not have an opinion, an order since Sept. 17, 2026, or a hearing in the last 60 days on file; ${plural(idle, 'case')} of Judge ${name}'s ${idle === 1 ? 'is' : 'are'} in that group.` : '' }));
  draw();
}
const ordinal = (n) => { const v = n % 100; return n + (['th', 'st', 'nd', 'rd'][(v - 20) % 10] || ['th', 'st', 'nd', 'rd'][v] || 'th'); };
function pointsText(r) {
  const parts = [[r.ops, 'written opinion'], [r.trial, 'trial day'], [r.hearings, 'hearing'], [r.rulings, 'ruling'], [r.orders, 'other order']].filter(([n]) => n).map(([n, w]) => plural(n, w));
  return plural(r.score, 'point') + (r.orders > PTS.orderCap ? ' (other orders count for at most ' + PTS.orderCap + ')' : '') + ' from ' + (parts.length > 2 ? parts.slice(0, -1).join(', ') + ', and ' + parts[parts.length - 1] : parts.join(' and '));
}
function pendingCsv(code) {
  const S = state.stats; const list = judgePending(code);
  return [['Place', 'Case', 'Case name', 'Judge', 'Filed or reopened', 'Involvement points', 'Written opinions', 'Rulings', 'Other orders', 'Hearings and conferences', 'Trial days', 'Last action', 'Last action entry', 'Next setting', 'Motions awaiting a ruling', 'MDL', 'Source'],
    ...list.map((r) => [r.rank, r.case, r.title, S.names[r.judge] || '', r.filed, r.score, r.ops, r.rulings, r.orders, r.hearings, r.trial, r.last, r.lastWhat, r.next, r.awaiting, r.mdl || '',
      r.src === 'f' ? 'FJC pending list' : r.src === 'r' ? 'Reopened since the FJC list' : 'Filed since the FJC list'])];
}
export { PTS, drawJudgePending, isRuling, judgePending, pendingByJudge, pendingCount, pendingCsv, pendingNoJudge, pendingRows, pendingSource };
