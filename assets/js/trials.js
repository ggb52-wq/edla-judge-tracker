import { $, FEW, TABLES, addDays, axisStyle, css, daysBetween, el, emptyChart, fact, fmt, fmtDate, fmtMDY, fmtShort, frame, hashFor, inkOn, judgeHref, judgesAlpha, later, legendItem, linkKind, magData, median, opinionLink, ord, pctOf, plural, segBars, setHead, state, strip, sumFoot, tipHide, tipShow, todayIso, writeHash } from './shared.js';
import { binColumns, capKids, noteMark } from './judge.js';
import { factTile, infoPop, tabs } from './components.js';
import { cleanEvent } from './activity.js';
import { caseHref, caseNumLink } from './cases.js';
import { docketOf } from './notices.js';
import { drawTrialCounsel, trialCaseCounsel } from './trialcounsel.js';
// ------------------------------------------------------------ trade secrets and noncompetes (case page line only)
// data/trade_secrets.json, written by the updater (scripts/trade_secrets.py): civil cases with a trade-secret or
// noncompete signal, noted on the case's page. The Trade secrets page was removed Nov. 6, 2026.
const tsCases = () => ((state.data.trade_secrets || {}).cases || []);
const tsSignal = (s) => s.what + (s.doc ? ' (doc ' + s.doc + ')' : '') + (s.date ? ', ' + (s.date.slice(0, 4) === todayIso().slice(0, 4) ? fmtShort : fmtDate)(s.date) : '');

// ------------------------------------------------------------ page: trials
// data/trials.json, written by the updater (scripts/trials.py): civil trials from the court's seven-day calendar and its
// RSS feed, and findings of fact and conclusions of law after bench trials, with the witnesses each one names. Listed
// by case; nothing here is totaled by judge.
const trData = () => state.data.trials || { trials: [], decisions: [] };
const TR_KIND = { jury: 'Jury', bench: 'Bench' };
const TR_STATUS = { underway: 'Under way', set: 'Set', completed: 'Completed', held: 'Held', unconfirmed: 'Not confirmed' };
const TR_RANK = { underway: 0, set: 1, completed: 2, held: 2, unconfirmed: 2 };
const isVerdict = (e) => /jury verdict/i.test(e) && !/proposed/i.test(e);
// Completed: the feed shows "Trial - Completed" or a jury verdict, or a bench-trial decision is on file. Under way: a
// trial entry in the feed within the last week, or calendar days on both sides of today. Not confirmed: calendar days
// all past and no trial entry in the feed (the case may have settled or been continued that morning).
function trialStatus(t, today) {
  const ev = (t.events || []).map((e) => e.event);
  if (t.decision || ev.some((e) => /trial\s*-\s*completed/i.test(e) || isVerdict(e))) return 'completed';
  const days = t.days || [];
  const future = days.some((d) => d >= today) || (t.set_for || []).some((x) => x.date >= today);
  const heldEv = (t.events || []).filter((e) => /trial\s*-\s*(?:begun|held)/i.test(e.event));
  if (heldEv.length) return future || heldEv.some((e) => e.date >= addDays(today, -7)) || days.some((d) => d >= addDays(today, -7)) ? 'underway' : 'held';
  if (days.includes(today) || (future && days.some((d) => d < today))) return 'underway';
  if (days.some((d) => d < today)) return 'unconfirmed';
  return 'set';
}
// "Nov 2–5, Nov 9–10, Nov 12": runs of consecutive days.
function fmtDays(days) {
  if (!days.length) return '';
  const out = []; let run = [days[0]];
  const flush = () => { const a = run[0]; const b = run[run.length - 1]; out.push(a === b ? fmtShort(a) : fmtShort(a) + '–' + (a.slice(0, 7) === b.slice(0, 7) ? String(+b.slice(8)) : fmtShort(b))); };
  days.slice(1).forEach((d) => { if (d === addDays(run[run.length - 1], 1)) run.push(d); else { flush(); run = [d]; } });
  flush();
  const yr = days[days.length - 1].slice(0, 4);
  return out.join(', ') + (yr !== todayIso().slice(0, 4) ? ', ' + yr : '');
}
const trialWhen = (t) => (t.days || []).length ? fmtDays(t.days) + ' (' + plural(t.days.length, 'day') + ' on the calendar)'
  : (t.set_for || []).length ? 'set for ' + fmtDate(t.set_for[0].date) : '';
const counselOf = (id) => { const K = docketOf(id) || {}; return { firms: K.firms || [], attorneys: K.attorneys || [] }; };
function trRows() {
  const T = state.tr; const q = T.q.trim().toLowerCase(); const S = state.stats; const D = trData();
  const hit = (r, extra) => (!T.judge || r.judge === T.judge) && (!q || [r.case, r.title, S.names[r.judge], ...extra, ...counselOf(r.case).firms, ...counselOf(r.case).attorneys, ...counselNames(r.case)]
    .join(' ').toLowerCase().includes(q));
  const today = todayIso();
  const key = (t) => { const st = trialStatus(t, today); const next = [...(t.days || []), ...(t.set_for || []).map((x) => x.date)].filter((d) => d >= today).sort()[0];
    return [TR_RANK[st], st === 'set' ? next || '9999' : '', (t.days || []).slice(-1)[0] || ''] };
  const trials = D.trials.filter((t) => hit(t, (t.events || []).map((e) => e.event))).sort((a, b) => {
    const ka = key(a); const kb = key(b); return ka[0] - kb[0] || ka[1].localeCompare(kb[1]) || kb[2].localeCompare(ka[2]); });
  const decisions = D.decisions.filter((d) => hit(d, (d.witnesses || []).map((w) => w.name))).slice().sort((a, b) => b.date.localeCompare(a.date) || b.case.localeCompare(a.case));
  return { trials, decisions };
}
// Attorneys of record from the counsel data (trialcounsel.js), by side, linked to their Counsel pages; the attorneys
// and firms CourtListener lists for the case (dockets.json) when the counsel data has none or has not been read.
const counselNames = (id) => { const c = trialCaseCounsel(id); return c ? [...c.p, ...c.d].map(([, n]) => n) : []; };
function counselCell(id) {
  const k = trialCaseCounsel(id);
  if (k && (k.p.length || k.d.length)) {
    const side = (label, list) => (list.length ? el('div', { className: 'tc-side' }, el('span', { className: 'dim', textContent: label + ' ' }),
      ...list.slice(0, 3).flatMap(([key, name], i) => [i ? ', ' : '', el('a', { href: hashFor('counsel', { cn: { atty: key } }), textContent: name })]),
      list.length > 3 ? el('span', { className: 'dim', textContent: ' +' + (list.length - 3) + ' more' }) : null) : null);
    return el('td', { className: 'wrap tc-cell' }, side('Plaintiff:', k.p), side('Defense:', k.d));
  }
  const c = counselOf(id);
  if (!c.firms.length && !c.attorneys.length) return el('td', { className: 'txt dim', textContent: k ? 'Not on file' : '—' });
  const list = c.firms.length ? c.firms : c.attorneys;
  return el('td', { className: 'wrap', title: c.attorneys.length ? 'Attorneys: ' + c.attorneys.join(', ') : '' }, list.slice(0, 6).join('; ') + (list.length > 6 ? '; +' + (list.length - 6) + ' more' : ''));
}
// Trials in terminated cases, from the Federal Judicial Center's Integrated Database (data/idb_trials.json): the clerk's
// closing codes for each case, listed per case and totaled by judge. The public file has no judge; the judge
// comes from the site's own data by case number.
const idbData = () => ({ rows: [], ...(state.data.idb_trials || {}) });
const IDB_KIND = { jury: 'Jury verdict', bench: 'Bench trial', directed: 'Directed verdict' };
const IDB_FOR = { 1: 'Plaintiff', 2: 'Defendant', 3: 'Both', 4: 'Not recorded' };
// Code 0 is the file's "no monetary award", and also what a closing entry carries when the clerk enters no amount: 22 of the 36
// jury verdicts for a plaintiff in the first read carry it (Marcella v. Huntington Ingalls among them), so it is shown as unrecorded.
const IDB_NOJ = { 0: 'No amount recorded', 1: 'Monetary award', 2: 'Monetary award and other relief', 3: 'Injunction', 4: 'Forfeiture, foreclosure, or condemnation', 5: 'Costs only', 6: 'Costs and attorney fees' };
const IDB_JURY = { B: 'Both sides', P: 'Plaintiff', D: 'Defendant', N: 'None' };
const IDB_ORIGIN = { 2: 'Removed', 3: 'On remand', 4: 'Reopened', 5: 'Transferred in', 6: 'MDL', 8: 'Reopened', 9: 'Reopened', 10: 'Reopened', 11: 'Reopened', 12: 'Reopened', 13: 'MDL' };
const IDB_JURIS = [[3, 'Federal question'], [4, 'Diversity'], [2, 'United States defendant'], [1, 'United States plaintiff'], [5, 'Local question']];
const IDB_PROSE = { 1: 'Self-represented plaintiff', 2: 'Self-represented defendant', 3: 'Both sides self-represented' };
const IDB_TOP = 9999;  // the IDB's ceiling: amounts are in thousands of dollars, and 9999 stands for $9,999,000 or more
const idbMoney = (k) => (k >= IDB_TOP ? '$9,999,000 or more' : '$' + fmt.int(k * 1000));
const idbAward = (r) => (r.amount ? idbMoney(r.amount) + (r.noj === 2 ? ' and other relief' : '') : r.noj != null ? IDB_NOJ[r.noj] || '—' : '—');
// Amounts the court's own opinions state after trial (data/trials.json `awards`), read by pattern from the opinion text:
// the clerk's closing entry usually carries none. Each amount keeps the sentence it came from and links to the opinion.
const AWARD_KIND = { verdict: 'Jury awarded', judgment: 'Judgment', court: 'Court awarded', remitted: 'Remitted to', fees: 'Fees, costs, or interest' };
const AWARD_ORDER = ['verdict', 'court', 'judgment', 'remitted', 'fees'];
const fmtMoney = (n) => '$' + fmt.int(Math.round(n));
let awardMemo = null;
function awardsOf(id) {
  const D = state.data; const src = (D.trials || {}).awards || [];
  if (!awardMemo || awardMemo.src !== src || awardMemo.ops !== D.opinions) {
    const pdf = new Map(D.opinions.map((o) => [o.case + '|' + o.doc, o]));
    awardMemo = { src, ops: D.opinions, by: d3.group(src.map((a) => ({ ...a, op: pdf.get(a.case + '|' + a.doc) || null })), (a) => a.case) };
  }
  return awardMemo.by.get(id) || [];
}
// The amount a chart can place for a case: the clerk's entry, else the largest amount an opinion states as a verdict, a court award, or a judgment.
const bestAward = (r) => { if (r.amount) return { k: r.amount, src: 'clerk' };
  const a = awardsOf(r.case).filter((x) => ['verdict', 'court', 'judgment'].includes(x.kind)); return a.length ? { k: d3.max(a, (x) => x.amount) / 1000, src: 'opinion' } : null; };
const awardLink = (a) => { const o = a.op; const href = o && linkKind(o) !== 'search' ? opinionLink(o, linkKind(o)) : caseHref(a.case);
  const n = el('a', { href, textContent: fmtMoney(a.amount), title: '“' + a.quote + '”\nOpinion of ' + fmtDate(a.date) + ', doc ' + a.doc });
  if (href !== caseHref(a.case)) { n.target = '_blank'; n.rel = 'noopener noreferrer'; } return n; };
function awardNodes(id) {
  const A = awardsOf(id); if (!A.length) return [];
  return AWARD_ORDER.filter((k) => A.some((a) => a.kind === k)).map((k) => el('div', { className: 'aw' }, el('span', { className: 'dim', textContent: AWARD_KIND[k] + ' ' }),
    ...A.filter((a) => a.kind === k).flatMap((a, i) => [i ? ' · ' : '', awardLink(a)])));
}
const awardText = (id) => AWARD_ORDER.flatMap((k) => { const v = awardsOf(id).filter((a) => a.kind === k); return v.length ? [AWARD_KIND[k] + ' ' + v.map((a) => fmtMoney(a.amount)).join(', ')] : []; }).join('; ');
const idbDates = (r) => (r.began && r.ended && r.began !== r.ended ? fmtShort(r.began) + ' to ' + fmtDate(r.ended) : r.began || r.ended ? fmtDate(r.began || r.ended) : '');
let idbMemo = null;
function idbAll() {
  const D = state.data;
  if (!idbMemo || idbMemo.src !== D.idb_trials || idbMemo.cases !== state.cases || idbMemo.dk !== D.dockets) {
    const info = new Map(state.cases.map((c) => [c.case, c])); const dk = new Map((D.dockets || []).map((k) => [k.case, k]));
    idbMemo = { src: D.idb_trials, cases: state.cases, dk: D.dockets, rows: idbData().rows.map((r) => { const c = info.get(r.case) || {}; const k = dk.get(r.case) || {};
      let judge = state.stats.names[c.judge] ? c.judge : state.stats.names[k.judge] ? k.judge : ''; let jname = ''; let jgroup = judge ? 'district' : '';
      const looked = ((D.trial_judges || {}).judges || {})[r.case];   // CourtListener's assigned judge, looked up once for cases the site had no judge for
      if (!judge && looked) { const dj = D.judges.find((j) => new RegExp('\\b' + j.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '$', 'i').test(looked)); const mj = magData().judges.find((j) => j.name === looked);
        if (dj) { judge = dj.code; jgroup = 'district'; } else if (mj) { jname = 'Magistrate Judge ' + mj.short; jgroup = 'magistrate'; } else { jname = 'Judge ' + looked.split(' ').slice(-1)[0]; jgroup = 'former'; } }
      return { ...r, judge, jname, jgroup, title: c.title || '', nosText: k.nos || (r.nos != null ? 'Nature of suit ' + r.nos : '') }; }) };
  }
  return idbMemo.rows;
}
function idbRows() {
  idbAll();
  const T = state.tr; const q = T.q.trim().toLowerCase(); const S = state.stats;
  return idbMemo.rows.filter((r) => (!T.judge || r.judge === T.judge) && (!q || [r.case, r.plt, r.def, r.title, S.names[r.judge] || r.jname, r.nosText, IDB_KIND[r.kind], ...counselNames(r.case)].join(' ').toLowerCase().includes(q)))
    .sort((a, b) => b.term.localeCompare(a.term) || a.case.localeCompare(b.case));
}
function drawIdb() {
  const D = idbData(); const S = state.stats; const rows = idbRows(); const tried = rows.filter((r) => r.trial); const other = rows.filter((r) => !r.trial);
  const cols = ['Closed', 'Case', 'Parties', 'Judge', 'Disposition', 'Trial', 'Judgment for', 'Award', 'Counsel', 'Nature of suit', 'Jury demand'];
  const head = () => el('thead', {}, el('tr', {}, ...cols.map((h) => el('th', { textContent: h }))));
  const tr = (r) => el('tr', {},
    el('td', { className: 'mono', textContent: fmtMDY(r.term) }),
    el('td', { className: 'txt' }, caseNumLink(r.case, '', 'case'), IDB_ORIGIN[r.origin] ? el('span', { className: 'tag', textContent: IDB_ORIGIN[r.origin], title: 'How the case came to the docket, per the clerk\'s code' }) : null,
      r.classact ? el('span', { className: 'tag', textContent: 'Class action', title: 'Filed as a class action, per the clerk\'s code' }) : null,
      IDB_PROSE[r.prose] ? el('span', { className: 'tag', textContent: 'Pro se', title: IDB_PROSE[r.prose] + ', per the clerk\'s code' }) : null),
    el('td', { className: 'ev', textContent: (r.plt || '—') + ' v. ' + (r.def || '—') }),
    el('td', { className: 'txt' }, S.names[r.judge] ? el('a', { className: 'judge', href: judgeHref(r.judge), textContent: S.names[r.judge] }) : el('span', { className: 'dim', textContent: r.jname || 'Not on file' })),
    el('td', { className: 'txt', textContent: IDB_KIND[r.kind] || '—' }),
    el('td', { className: 'wrap', textContent: idbDates(r) || (r.trial ? 'Date not recorded' : 'None recorded') }),
    el('td', { className: 'txt', textContent: IDB_FOR[r.judgment] || '—' }),
    (() => { const fromOps = awardNodes(r.case); const blank = !r.amount && !r.noj;
      return el('td', { className: 'wrap award' }, ...fromOps,
        blank && fromOps.length ? null : el('div', { className: blank ? 'dim' : '', title: blank ? 'Neither the clerk\'s closing entry nor a written opinion on file states an amount. That does not mean nothing was awarded; see the judgment on PACER.' : 'The clerk\'s closing entry' },
          fromOps.length ? el('span', { className: 'dim', textContent: 'Clerk\'s entry ' }) : null, blank && r.judgment === 2 ? '—' : idbAward(r))); })(),
    counselCell(r.case),
    el('td', { className: 'wrap', textContent: r.nosText || '—' }),
    el('td', { className: 'txt', textContent: IDB_JURY[r.jury] || '—' }));
  const none = (msg) => [el('tr', {}, el('td', { className: 'txt dim', colSpan: cols.length, textContent: msg }))];
  $('trh-table').replaceWith(el('table', { className: 't', id: 'trh-table' }, head(), el('tbody', {}, ...(tried.length ? tried.map(tr) : none(D.rows.length ? 'No matches.' : 'Not read yet.')))));
  $('trh-other').replaceWith(el('table', { className: 't', id: 'trh-other' }, head(), el('tbody', {}, ...other.map(tr))));
  $('trh-other-wrap').hidden = !other.length;
  $('trh-other-sum').textContent = plural(other.length, 'more case') + ' the clerk closed as a verdict or trial with no trial date or trial-stage code';
  return { tried, other };
}
// ---- Trials page charts. They cover every judge together until a judge is picked, then that judge's trials alone
// (since Nov. 10, 2026). Two series throughout: jury trials (a directed verdict
// is a jury trial that ended on a ruling) and bench trials.
const TR_VIEWS = [['closed', 'Closed since 2020'], ['feed', 'Calendar and feed'], ['decisions', 'Bench-trial decisions']];
const SERIES = { jury: { label: 'Jury trials', color: 'var(--judge)' }, bench: { label: 'Bench trials', color: 'var(--series-2)' } };
const seriesOf = (r) => (r.kind === 'bench' ? 'bench' : 'jury');
const monthsBetween = (a, b) => daysBetween(a, b) / 30.44;
const NOS_GROUPS = [['Maritime', (n) => n === 120 || n === 340 || n === 345], ['Insurance', (n) => n === 110], ['Contract', (n) => n >= 130 && n <= 196],
  ['Real property', (n) => n >= 210 && n <= 290], ['Personal injury', (n) => n >= 310 && n <= 368], ['Property damage and fraud', (n) => n >= 370 && n <= 385],
  ['Employment discrimination', (n) => n === 442 || n === 445], ['Civil rights', (n) => n >= 440 && n <= 448], ['Prisoner', (n) => n >= 510 && n <= 560],
  ['Labor', (n) => n >= 710 && n <= 791], ['Intellectual property', (n) => n >= 820 && n <= 840]];
const nosGroup = (n) => { const g = NOS_GROUPS.find(([, f]) => n != null && f(n)); return g ? g[0] : 'Other'; };
const idbTip = (r) => [(r.plt || '—') + ' v. ' + (r.def || '—'), r.case + ' · ' + (IDB_KIND[r.kind] || ''), idbDates(r) ? 'Tried ' + idbDates(r) : 'Closed ' + fmtDate(r.term),
  IDB_FOR[r.judgment] && r.judgment !== 4 ? 'Judgment for ' + IDB_FOR[r.judgment].toLowerCase() : null,
  awardText(r.case) ? 'Opinion: ' + awardText(r.case) : null, r.amount || !awardText(r.case) ? 'Clerk\'s entry: ' + idbAward(r).toLowerCase() : null, r.demanded ? 'Demanded on the cover sheet: ' + idbMoney(r.demanded) : null].filter(Boolean).join('\n');

// One square per trial, stacked in the month (or quarter, on a narrow screen) the trial began. Open squares are trials
// on the calendar or in the feed whose cases have not closed.
function trialTimeline(box, items, today) {
  if (!items.length) { emptyChart(box, 120, 'No trials on file yet'); return; }
  const W = Math.max(280, Math.floor(box.clientWidth || 600)); const m = { l: 2, r: 2, t: 8, b: 34 };
  const y0 = +d3.min(items, (d) => d.date).slice(0, 4); const y1 = +later(d3.max(items, (d) => d.date), today).slice(0, 4);
  const nMonths = (y1 - y0 + 1) * 12; const inner = W - m.l - m.r;
  const per = inner / nMonths >= 9 ? 1 : inner / (nMonths / 3) >= 9 ? 3 : 6;
  const bw = inner / (nMonths / per); const sq = Math.max(5, Math.min(12, Math.floor(bw) - 2));
  const pos = (d) => ((+d.slice(0, 4) - y0) * 12 + (+d.slice(5, 7) - 1) + (+d.slice(8, 10) - 1) / 31) / per;
  const bins = d3.group(items, (d) => Math.floor(pos(d.date.slice(0, 7) + '-01') + 1e-9));
  const tall = d3.max([...bins.values()], (v) => v.length) || 1;
  const H = m.t + Math.max(4, tall) * (sq + 2) + m.b; const base = H - m.b;
  const { svg } = frame(box, H, 'Every trial since ' + y0 + ', one square per trial, by ' + (per === 1 ? 'month' : per === 3 ? 'quarter' : 'half year') + ' the trial began');
  const byYear = d3.rollup(items.filter((d) => !d.open), (v) => v.length, (d) => d.date.slice(0, 4));
  d3.range(y0, y1 + 1).forEach((y) => { const x = m.l + ((y - y0) * 12 / per) * bw; const yw = (12 / per) * bw;
    svg.append('line').attr('x1', x + 0.5).attr('x2', x + 0.5).attr('y1', m.t).attr('y2', base + 26).style('stroke', 'var(--line)');
    svg.append('text').attr('class', 'lbl').attr('x', x + 5).attr('y', base + 14).text(yw >= 44 ? y : '’' + String(y).slice(2));
    if (byYear.get(String(y)) && yw >= 44) svg.append('text').attr('x', x + 5).attr('y', base + 27).text(plural(byYear.get(String(y)), 'trial')); });
  svg.append('line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', base + 0.5).attr('y2', base + 0.5).style('stroke', 'var(--line-2)');
  const tx = m.l + pos(today) * bw;
  svg.append('line').attr('x1', tx).attr('x2', tx).attr('y1', m.t - 4).attr('y2', base).style('stroke', 'var(--ink-3)').attr('stroke-dasharray', '2 3');
  svg.append('text').attr('x', tx + (tx > W - 60 ? -4 : 4)).attr('y', m.t + 4).attr('text-anchor', tx > W - 60 ? 'end' : 'start').text('Today');
  const rank = (d) => (d.open ? 2 : d.series === 'jury' ? 0 : 1);
  bins.forEach((list, b) => list.slice().sort((p, q) => rank(p) - rank(q) || p.date.localeCompare(q.date)).forEach((d, i) => {
    const a = svg.append('a').attr('href', d.href).attr('aria-label', d.tip.split('\n').slice(0, 2).join(', '));
    a.append('rect').attr('x', m.l + b * bw + (bw - sq) / 2).attr('y', base - 1 - (i + 1) * (sq + 2) + 2).attr('width', sq).attr('height', sq).attr('rx', 2)
      .attr('class', 'unit' + (d.open ? ' open' : '')).style(d.open ? 'stroke' : 'fill', SERIES[d.series].color).attr('data-tip', d.tip + '\nClick to open the case');
  }));
}
// Stacked columns for ordered bins: two series, a 2px gap between them, the total above each column.
function stackCols(box, { bins, jury, bench, label, unit, H = 176, single, noun }) {
  const total = bins.map((_, i) => jury[i] + (bench ? bench[i] : 0));
  if (!d3.sum(total)) { emptyChart(box, H, 'No figures on file yet.'); return; }
  const m = { t: 16, r: 4, b: 22, l: 26 }; const { svg, W } = frame(box, H, label);
  const x = d3.scaleBand(bins, [m.l, W - m.r]).paddingInner(0.3).paddingOuter(0.15);
  const y = d3.scaleLinear([0, d3.max(total) || 1], [H - m.b, m.t]).nice(3);
  svg.append('g').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).tickSize(0).tickPadding(8)).call(axisStyle);
  svg.append('g').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(3).tickSize(-(W - m.l - m.r)).tickPadding(6).tickFormat(d3.format('d'))).call(axisStyle);
  const bw = Math.min(40, x.bandwidth()); const col = (x0, lo, hi, color, round) => { const h = y(lo) - y(hi); if (h <= 0) return; const r = Math.min(3, h) * (round ? 1 : 0);
    svg.append('path').style('fill', color).attr('d', `M${x0},${y(lo)}V${y(hi) + r}q0,${-r} ${r},${-r}H${x0 + bw - r}q${r},0 ${r},${r}V${y(lo)}Z`); };
  bins.forEach((b, i) => { const x0 = x(b) + (x.bandwidth() - bw) / 2; const gap = bench && jury[i] && bench[i] ? 2 / Math.abs(y(1) - y(0)) : 0;
    col(x0, 0, jury[i], single || SERIES.jury.color, !bench || !bench[i]);
    if (bench) col(x0, jury[i] + gap, jury[i] + bench[i] + gap * 0, SERIES.bench.color, true);
    if (total[i]) svg.append('text').attr('class', 'lbl').attr('x', x0 + bw / 2).attr('y', y(total[i]) - 4).attr('text-anchor', 'middle').text(total[i]);
    svg.append('rect').attr('x', x(b) - x.step() * x.paddingInner() / 2).attr('width', x.step()).attr('y', m.t).attr('height', H - m.t - m.b).attr('fill', 'transparent')
      .on('pointermove', (e) => tipShow([b + (unit ? ' ' + unit : ''), ...(bench ? [{ color: SERIES.jury.color, value: fmt.int(jury[i]), label: 'jury trials' }, { color: SERIES.bench.color, value: fmt.int(bench[i]), label: 'bench trials' }]
        : [{ color: single || SERIES.jury.color, value: fmt.int(jury[i]), label: single ? noun || 'decisions' : 'trials' }])], e.clientX, e.clientY)).on('pointerleave', tipHide); });
}
const binCount = (values, edges) => edges.map(([lo, hi]) => values.filter((v) => v >= lo && v < hi).length);
// Awards on a log scale, one dot per case, a lane for each kind of trial.
function awardStrip(box, rows) {
  const H = 176; if (!rows.length) { emptyChart(box, H, 'No award amounts on file'); return; }
  const m = { l: 48, r: 16, t: 10, b: 24 }; const { svg, W } = frame(box, H, 'Monetary awards after trial, one dot per case, on a logarithmic dollar scale');
  const x = d3.scaleLog([1, IDB_TOP], [m.l, W - m.r]).clamp(true); const lane = { jury: m.t + 30, bench: m.t + 100 };
  [[1, '$1K'], [10, '$10K'], [100, '$100K'], [1000, '$1M'], [IDB_TOP, '$10M+']].forEach(([v, t]) => { svg.append('line').attr('x1', x(v)).attr('x2', x(v)).attr('y1', m.t).attr('y2', H - m.b).style('stroke', 'var(--line)');
    svg.append('text').attr('x', x(v)).attr('y', H - 8).attr('text-anchor', v === IDB_TOP ? 'end' : v === 1 ? 'start' : 'middle').text(t); });
  Object.entries(lane).forEach(([k, yy]) => { svg.append('line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', yy).attr('y2', yy).style('stroke', 'var(--line-2)');
    svg.append('text').attr('class', 'lbl').attr('x', 0).attr('y', yy + 4).text(k === 'jury' ? 'Jury' : 'Bench'); });
  // Dots that would overlap step to the nearest free row above or below the lane's line, never into the other lane.
  ['jury', 'bench'].forEach((k) => { const placed = [];
    rows.filter((r) => seriesOf(r) === k).sort((a, b) => a.best.k - b.best.k).forEach((r) => { const cx = x(Math.max(1, r.best.k));
      const free = [0, -1, 1, -2, 2].find((l) => !placed.some((q) => q.l === l && Math.abs(q.x - cx) < 11)); const l = free === undefined ? 0 : free; placed.push({ x: cx, l });
      svg.append('a').attr('href', caseHref(r.case)).attr('aria-label', r.case + ', ' + idbMoney(r.best.k)).append('circle').attr('cx', cx).attr('cy', lane[k] + l * 10).attr('r', 4.5).attr('class', 'dot')
        .style('fill', SERIES[k].color).attr('data-tip', idbTip(r) + '\nClick to open the case'); }); });
}
const JSEGS = [[1, 'Plaintiff', 'var(--o-granted)'], [3, 'Both', 'var(--o-partial)'], [2, 'Defendant', 'var(--o-denied)'], [4, 'Not recorded', 'var(--o-other)']];
// One row: a label, its count, and a bar split by the side the judgment was for, with the count in each segment.
// With onPick, each segment is a button that hands the trials behind it to onPick(label, side, rows).
function judgmentBar(label, list, onPick) { const n = list.length; const of = (k) => list.filter((r) => (r.judgment || 4) === k); const c = (k) => of(k).length;
  return (
    el('div', { className: 'jb-bar' }, ...JSEGS.filter(([k]) => c(k)).map(([k, name, color]) => { const sp = el('span', { textContent: c(k) / n >= 0.09 ? String(c(k)) : '' }); sp.style.flex = c(k) + ' 0 0'; sp.style.background = color; sp.style.color = inkOn(css(color.slice(4, -1)));
      sp.dataset.tip = label + '\nJudgment for ' + name.toLowerCase() + ': ' + fmt.int(c(k)) + ' of ' + fmt.int(n) + ' (' + pctOf(c(k), n) + ')' + (onPick ? '\nClick to list the trials' : '');
      if (onPick) { sp.setAttribute('role', 'button'); sp.tabIndex = 0; sp.style.cursor = 'pointer'; sp.setAttribute('aria-label', label + ', judgment for ' + name.toLowerCase() + ': ' + c(k) + ' trials. List them');
        const go = () => onPick(label, name, of(k)); sp.addEventListener('click', go); sp.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } }); }
      return sp; }))); }
const judgmentRow = (label, list, onPick) => el('div', { className: 'jb-row' }, el('span', { className: 'jb-l' }, label, el('small', { textContent: plural(list.length, 'trial') })), judgmentBar(label, list, onPick));
// The trials behind a judgment segment, listed under the charts: case, parties, judge, trial dates, award.
function trialDrill(box, title, rows) {
  if (!rows) { box.replaceChildren(); box.hidden = true; return; }
  const S = state.stats; box.hidden = false;
  const list = rows.slice().sort((a, b) => (b.began || b.term).localeCompare(a.began || a.term));
  const body = el('tbody', {}, ...list.map((r) => el('tr', {},
    el('td', { className: 'txt' }, caseNumLink(r.case, '', 'case')),
    el('td', { className: 'ev', textContent: (r.plt || '—') + ' v. ' + (r.def || '—') }),
    el('td', { className: 'txt' }, S.names[r.judge] ? el('a', { className: 'judge', href: judgeHref(r.judge), textContent: S.names[r.judge] }) : el('span', { className: 'dim', textContent: r.jname || 'Not on file' })),
    el('td', { className: 'txt', textContent: IDB_KIND[r.kind] || '—' }),
    el('td', { className: 'wrap', textContent: idbDates(r) || 'Closed ' + fmtDate(r.term) }),
    el('td', { className: 'wrap', textContent: awardText(r.case) || (r.amount ? idbAward(r) : '—') }),
    el('td', { className: 'wrap', textContent: r.nosText || '—' }))));
  box.replaceChildren(el('div', { className: 'ph' }, el('h3', { textContent: title + ': ' + plural(list.length, 'trial') }),
    el('button', { type: 'button', className: 'btn sm', textContent: 'Close', onclick: () => trialDrill(box, '', null) })),
    el('div', { className: 'scroll' }, el('table', { className: 't' }, el('thead', {}, el('tr', {}, ...['Case', 'Parties', 'Judge', 'Disposition', 'Trial', 'Award', 'Nature of suit'].map((h) => el('th', { textContent: h })))), body)));
  if (body.children.length > 8) capKids(body, 8, 'Show all ' + fmt.int(body.children.length) + ' trials', box.querySelector('.scroll'));
  box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}
const judgmentLegend = () => el('div', { className: 'jlegend' }, ...JSEGS.map(([, name, color]) => legendItem(color, name)));
const trialFigures = (T) => { const dated = T.filter((r) => r.began && r.ended && r.ended >= r.began); const waits = T.filter((r) => r.began && r.filed && (r.origin === 1 || r.origin === 2) && r.began >= r.filed);
  return { dated, waits, lens: dated.map((r) => daysBetween(r.began, r.ended) + 1), wm: waits.map((r) => monthsBetween(r.filed, r.began)) }; };
// ---- Time from the last day of a bench trial to the findings of fact and conclusions of law (since Dec. 22, 2026).
// The last trial day is the Federal Judicial Center's trial end date for the case when it falls before the decision,
// else the last date the opinion's opening pages give for the trial ("March 9 through 11, 2022"). Opinions filed the same
// day by the same judge after the same trial (consolidated cases) count as one decision, and when one case has two
// decisions after the same trial (amended findings), the first counts.
const MONTH_NO = Object.fromEntries(['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'].map((m, i) => [m, i + 1]));
function lastTrialDay(text) {
  const spans = String(text || '').match(/\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b[^]*?\b(?:19|20)\d\d\b/gi);
  if (!spans) return '';
  const span = spans[spans.length - 1]; const year = span.slice(-4);
  const months = span.match(/\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b/gi);
  const days = (span.slice(0, span.lastIndexOf(year)).match(/\b\d{1,2}\b/g) || []).map(Number).filter((d) => d >= 1 && d <= 31);
  if (!days.length) return '';
  const iso0 = year + '-' + String(MONTH_NO[months[months.length - 1].toLowerCase()]).padStart(2, '0') + '-' + String(days[days.length - 1]).padStart(2, '0');
  return /^\d{4}-\d\d-\d\d$/.test(iso0) && !Number.isNaN(Date.parse(iso0)) ? iso0 : '';
}
let benchMemo = null;
function benchWaits() {
  const D = trData(); const idb = idbData().rows;
  if (benchMemo && benchMemo.src === D.decisions && benchMemo.idb === idb) return benchMemo.rows;
  const end = new Map(idb.filter((r) => r.kind === 'bench' || r.ended).map((r) => [r.case, r]));
  const out = []; const seen = new Set();
  D.decisions.slice().sort((a, b) => a.date.localeCompare(b.date) || a.case.localeCompare(b.case)).forEach((d) => {
    const r = end.get(d.case); const fromIdb = r && r.ended && r.ended <= d.date ? r.ended : '';
    const fromText = lastTrialDay(d.tried); const ended = fromIdb || (fromText && fromText <= d.date ? fromText : '');
    if (!ended || daysBetween(ended, d.date) > 1100) return;
    const k1 = d.case + '|' + ended; const k2 = d.judge + '|' + d.date + '|' + ended;
    if (seen.has(k1)) return;
    seen.add(k1);
    const twin = out.find((x) => x.key === k2); if (twin) { twin.also.push(d.case); return; }
    out.push({ key: k2, case: d.case, doc: d.doc, judge: d.judge, title: d.title || '', decided: d.date, ended, days: daysBetween(ended, d.date), src: fromIdb ? 'fjc' : 'text', pdf: d.pdf, url: d.url, pages: d.pages, also: [] });
  });
  benchMemo = { src: D.decisions, idb, rows: out }; return out;
}
const benchHref = (w) => (w.pdf ? w.pdf : w.url || caseHref(w.case));
const benchTip = (w) => [w.title || w.case, w.case + (w.also.length ? ' and ' + plural(w.also.length, 'consolidated case') : ''), 'Last trial day ' + fmtDate(w.ended) + (w.src === 'fjc' ? ' (Federal Judicial Center)' : ' (the opinion)'),
  'Findings filed ' + fmtDate(w.decided), plural(w.days, 'day') + ' after the last trial day'].join('\n');
// One row a judge: a dot a decision on a shared scale of days, the median marked when five or more decisions stand behind it.
function benchChart(box, rows, J) {
  const S = state.stats; if (!rows.length) { emptyChart(box, 120, 'No bench-trial decisions with a trial date on file'); return []; }
  const nameOf = (c) => (S.names[c] ? 'Judge ' + S.names[c] : magData().judges.some((m) => m.code === c) ? 'Magistrate judges, by consent' : 'Former judges');
  const groups = d3.groups(rows, (w) => nameOf(w.judge)).map(([label, v]) => ({ label, v, code: S.names[v[0].judge] ? v[0].judge : '', med: v.length >= FEW ? median(v.map((w) => w.days)) : null }))
    .sort((a, b) => (b.med != null) - (a.med != null) || (b.med || 0) - (a.med || 0) || d3.max(b.v, (w) => w.days) - d3.max(a.v, (w) => w.days));
  const rowH = 28; const m = { l: 170, r: 110, t: 8, b: 26 }; const H = m.t + groups.length * rowH + m.b;
  const { svg, W } = frame(box, H, 'Days from the last trial day to the findings of fact and conclusions of law, one dot per bench trial, by judge');
  const narrow = W < 560; if (narrow) { m.l = 104; m.r = 64; }
  const x = d3.scaleLinear([0, d3.max(rows, (w) => w.days) || 1], [m.l, W - m.r]).nice();
  svg.append('g').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(narrow ? 4 : 8).tickSize(-(H - m.t - m.b)).tickPadding(6)).call(axisStyle);
  groups.forEach((g, i) => { const y = m.t + i * rowH + rowH / 2; const on = J && g.code === J;
    const lab = svg.append('text').attr('class', 'lbl').attr('x', 0).attr('y', y + 4).text(narrow ? g.label.replace(/^Judge /, '').replace('Magistrate judges, by consent', 'Magistrates') : g.label);
    if (on) lab.style('font-weight', 700);
    svg.append('line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y).attr('y2', y).style('stroke', 'var(--line)');
    if (g.med != null) svg.append('line').attr('x1', x(g.med)).attr('x2', x(g.med)).attr('y1', y - 10).attr('y2', y + 10).style('stroke', 'var(--ink)').style('stroke-width', 2).attr('data-tip', g.label + '\nMedian ' + plural(Math.round(g.med), 'day') + ' across ' + plural(g.v.length, 'bench trial'));
    g.v.forEach((w) => svg.append('a').attr('href', benchHref(w)).attr('target', w.pdf || w.url ? '_blank' : null).attr('rel', 'noopener noreferrer').attr('aria-label', (w.title || w.case) + ', ' + w.days + ' days')
      .append('circle').attr('cx', x(w.days)).attr('cy', y).attr('r', 5).attr('class', 'dot').style('fill', J && !on ? 'var(--court)' : 'var(--series-2)').style('fill-opacity', 0.85).attr('data-tip', benchTip(w) + '\nClick to open the opinion'));
    svg.append('text').attr('x', W).attr('y', y + 4).attr('text-anchor', 'end').text(g.med != null ? (narrow ? fmt.int(Math.round(g.med)) + ' d' : 'median ' + fmt.int(Math.round(g.med)) + ' days') : plural(g.v.length, narrow ? 'trial' : 'bench trial')); });
  svg.append('text').attr('x', W - m.r).attr('y', H - 2).attr('text-anchor', 'end').text('days after the last trial day');
  return groups;
}
function drawBenchWait(J) {
  const S = state.stats; const all = benchWaits(); const box = $('tr-decyears');
  benchChart(box, all, J);
  const mine = J ? all.filter((w) => w.judge === J) : all; const med = mine.length ? median(mine.map((w) => w.days)) : null;
  const longest = mine.slice().sort((a, b) => b.days - a.days)[0];
  const who = (c) => (S.names[c] ? 'Judge ' + S.names[c] : 'a magistrate judge by consent');
  if (mine.length) setHead('h-tr-decyears', (J ? `Judge ${S.names[J]} filed findings of fact and conclusions of law ` : 'The court filed findings of fact and conclusions of law ')
    + (mine.length >= FEW ? `a median of ${fmt.int(Math.round(med))} days after the last trial day, across ${fmt.int(mine.length)} bench trials decided since 2022.` : `after ${plural(mine.length, 'bench trial')} decided since 2022.`)
    + (longest ? ` The longest wait was ${fmt.int(longest.days)} days, in ${capTitle(longest.title) || longest.case}${J ? '' : ' (' + who(longest.judge) + ')'}.` : ''));
  else setHead('h-tr-decyears', J ? `The site does not have a bench-trial decision since 2022 with a trial date for Judge ${S.names[J]}.` : 'Days from bench trial to findings of fact');
  $('tr-decyears-n').textContent = plural(all.length, 'bench trial') + ' decided since 2022';
  // Under submission now: bench trials the CJRA report lists as submitted more than six months.
  const C = (state.data.cjra || {}); const pend = (C.bench || []).filter((r) => !J || r.judge === J);
  const cjraLine = C.period ? el('p', { className: 'foot-note', style: 'margin-top:10px' }, pend.length ? `As of ${fmtDate(C.period)}, the judges reported ${plural(pend.length, 'bench trial')} under submission more than six months: ` : `As of ${fmtDate(C.period)}, the judges reported no bench trial under submission more than six months${J ? ' before Judge ' + S.names[J] : ''}.`,
    ...pend.flatMap((r, i) => [i ? '; ' : '', caseNumLink(r.case, '', 'case'), ' ' + (capTitle(r.title) || '') + (S.names[r.judge] ? ' (Judge ' + S.names[r.judge] + (r.note ? ', “' + r.note + '”' : '') + ')' : '')]), pend.length ? '.' : '') : null;
  const list = mine.slice().sort((a, b) => b.days - a.days);
  const body = el('tbody', {}, ...list.map((w) => el('tr', {},
    el('td', { className: 'txt' }, caseNumLink(w.case, w.doc, 'case'), w.also.length ? el('span', { className: 'tag', textContent: '+' + w.also.length + ' consolidated', title: w.also.join(', ') }) : null),
    el('td', { className: 'ev', textContent: w.title }),
    el('td', { className: 'txt' }, S.names[w.judge] ? el('a', { className: 'judge', href: judgeHref(w.judge), textContent: S.names[w.judge] }) : el('span', { className: 'dim', textContent: w.judge })),
    el('td', { className: 'mono', textContent: fmtMDY(w.ended) }),
    el('td', { className: 'mono', textContent: fmtMDY(w.decided) }),
    el('td', { className: 'num', textContent: fmt.int(w.days) }),
    el('td', { className: 'txt' }, w.pdf || w.url ? el('a', { href: benchHref(w), target: '_blank', rel: 'noopener noreferrer', textContent: w.pdf ? 'PDF ↗' : 'Docket ↗' }) : '—', w.pages ? el('span', { className: 'dim', textContent: ' ' + w.pages + ' pp.' }) : null))));
  const table = el('div', { className: 'scroll', style: 'margin-top:12px' }, el('table', { className: 't' }, el('thead', {}, el('tr', {}, ...['Case · doc', 'Name', 'Judge', 'Last trial day', 'Findings filed', 'Days', 'Opinion'].map((h) => el('th', { textContent: h })))), body));
  $('tr-decyears-list').replaceChildren(...[cjraLine, list.length ? table : null].filter(Boolean));
  if (body.children.length > 6) capKids(body, 6, 'Show all ' + fmt.int(body.children.length) + ' bench trials, longest first', table);
  return { mine, med };
}
const capTitle = (t) => String(t || '').replace(/,?\s*\bet\.?\s*al\b\.?,?/gi, ' ').replace(/\s+/g, ' ').trim();
const legendSeries = () => [legendItem(SERIES.jury.color, SERIES.jury.label), legendItem(SERIES.bench.color, SERIES.bench.label)];
function drawTrialCharts() {
  const today = todayIso(); const D0 = trData(); const S = state.stats; const J = S.names[state.tr.judge] ? state.tr.judge : '';
  const all = idbAll().filter((r) => r.trial); const T = J ? all.filter((r) => r.judge === J) : all;
  const D = { trials: D0.trials.filter((t) => !J || t.judge === J), decisions: D0.decisions.filter((d) => !J || d.judge === J) };
  const jury = T.filter((r) => seriesOf(r) === 'jury'); const bench = T.filter((r) => seriesOf(r) === 'bench');
  const closedCases = new Set(T.map((r) => r.case));
  const live = D.trials.map((t) => ({ t, st: trialStatus(t, today), first: (t.days || [])[0] || ((t.set_for || [])[0] || {}).date || '' })).filter((x) => x.first);
  const { dated, waits, lens, wm } = trialFigures(T);
  const won = (a) => a.filter((r) => r.judgment === 1).length;
  $('h-trials').firstChild.textContent = (J ? 'Trials · Judge ' + S.names[J] : 'Trials') + ' ';
  // Trials by judge: every judge, alphabetically; a row picks that judge for the whole page.
  const jrows = judgesAlpha().map((j) => { const v = all.filter((r) => r.judge === j.code); return { code: j.code, label: 'Judge ' + j.name, jury: v.filter((r) => seriesOf(r) === 'jury').length, bench: v.filter((r) => seriesOf(r) === 'bench').length }; })
    .concat([['magistrate', 'Magistrate judges'], ['former', 'Former judges'], ['', 'Judge not on file']].map(([g, label]) => { const v = all.filter((r) => !r.judge && r.jgroup === g);
      return { code: '', label, jury: v.filter((r) => seriesOf(r) === 'jury').length, bench: v.filter((r) => seriesOf(r) === 'bench').length }; }).filter((r) => r.jury + r.bench));
  const jmax = d3.max(jrows, (r) => r.jury + r.bench) || 1;
  $('tr-byjudge').replaceChildren(el('div', { className: 'jlegend' }, ...legendSeries()), ...jrows.map((g) => { const row = el(g.code ? 'a' : 'div', { className: 'hb-row' + (g.code && g.code === J ? ' on' : '') + (g.code ? '' : ' dim') },
    el('span', { className: 'sb-l', textContent: g.label }), el('span', { className: 'hb-track' }, ...['jury', 'bench'].filter((k) => g[k]).map((k) => { const i = el('i'); i.style.width = (g[k] / jmax) * 100 + '%'; i.style.background = SERIES[k].color; return i; })),
    el('span', { className: 'sb-v', textContent: fmt.int(g.jury + g.bench) }));
    if (g.code) row.href = hashFor('trials', { tr: { ...state.tr, judge: g.code === J ? '' : g.code } });
    row.dataset.tip = g.label + '\n' + fmt.int(g.jury) + ' jury trials · ' + fmt.int(g.bench) + ' bench trials' + (g.code ? '\n' + (g.code === J ? 'Click to show all judges' : 'Click to show this judge') : ''); return row; }));
  $('tr-byjudge-n').textContent = plural(all.length, 'trial') + ', cases closed since 2020';
  const inCases = J ? ` in Judge ${S.names[J]}'s cases` : '';
  setHead('h-tr-time', `${J ? 'Judge ' + S.names[J] + ' presided over' : 'The court held'} ${fmt.int(T.length)} trials in cases closed since 2020: ${fmt.int(jury.length)} jury and ${fmt.int(bench.length)} bench.`);
  const tj = jrows.filter((g) => g.code).reduce((a, b) => (b.jury + b.bench > a.jury + a.bench ? b : a));
  if (tj.jury + tj.bench) setHead('h-tr-byjudge', `${tj.label} presided over the most trials in cases closed since 2020: ${fmt.int(tj.jury + tj.bench)}.`);
  if (T.length) setHead('h-tr-judgment', `${J ? 'In Judge ' + S.names[J] + '\'s trials, plaintiffs' : 'Plaintiffs'} won ${fmt.int(won(jury))} of ${fmt.int(jury.length)} jury trials and ${fmt.int(won(bench))} of ${fmt.int(bench.length)} bench trials.`);
  if (wm.length) setHead('h-tr-wait', `The median time from filing to trial${inCases} is ${fmt.d1(median(wm))} months across ${fmt.int(wm.length)} trials.`);
  if (lens.length) { const ml = median(lens); setHead('h-tr-length', `The median trial${inCases} lasts ${fmt.med(ml)} ${ml === 1 ? 'day' : 'days'} across ${fmt.int(lens.length)} trials.`); }
  const nowN = live.filter((x) => x.st === 'underway').length; const setN = live.filter((x) => x.st === 'set').length;
  const scope = J ? 'Judge ' + S.names[J] + '\'s trials' : 'All judges';
  $('tr-kpis').replaceChildren(
    factTile({ label: 'Trials, cases closed since 2020', value: fmt.int(T.length), count: fmt.int(jury.length) + ' jury · ' + fmt.int(bench.length) + ' bench', few: !T.length }),
    factTile({ label: 'Median, filing to trial', value: wm.length ? fmt.d1(median(wm)) : null, unit: wm.length ? ' months' : '', count: plural(wm.length, 'trial') + ' in original and removed cases', few: wm.length < 5 }),
    factTile({ label: 'Median trial length', value: lens.length ? fmt.med(median(lens)) : null, unit: lens.length ? ' days' : '', count: 'first to last trial day, ' + plural(lens.length, 'trial'), few: lens.length < 5 }),
    factTile({ label: 'On the calendar now', value: fmt.int(nowN + setN), count: fmt.int(nowN) + ' under way · ' + fmt.int(setN) + ' set' }),
    (() => { const bw = benchWaits().filter((w) => !J || w.judge === J); const bm = bw.length ? median(bw.map((w) => w.days)) : null;
      return factTile({ label: 'Median, bench trial to findings', value: bw.length >= FEW ? fmt.int(Math.round(bm)) : bw.length ? fmt.int(bw.length) : null, unit: bw.length >= FEW ? ' days' : bw.length ? ' decisions' : '',
        count: bw.length >= FEW ? plural(bw.length, 'bench trial') + ' decided since 2022' : 'fewer than five decisions: no median', few: bw.length < FEW }); })());
  $('tr-kpis').setAttribute('aria-label', 'Trial figures, ' + scope.toLowerCase());
  // The lede: the court's pace to trial and what is on the calendar now.
  $('tr-lede').textContent = [wm.length ? `${J ? 'In Judge ' + S.names[J] + '\'s cases, the' : 'The'} median civil case closed since 2020 reached trial ${fmt.d1(median(wm))} months after filing (${plural(wm.length, 'trial')}).` : '',
    jury.length ? `Plaintiffs won ${fmt.int(won(jury))} of ${fmt.int(jury.length)} jury trials.` : '',
    nowN + setN ? `${plural(nowN + setN, 'trial')} ${nowN + setN === 1 ? 'is' : 'are'} under way or set on the court's calendar.` : 'The court\'s calendar does not show a trial under way or set.'].filter(Boolean).join(' ');
  // Now and next: trials under way, set, or finished in the last two weeks.
  const recent = live.filter((x) => x.st === 'underway' || x.st === 'set' || ((x.t.days || []).slice(-1)[0] || '') >= addDays(today, -14))
    .sort((a, b) => TR_RANK[a.st] - TR_RANK[b.st] || a.first.localeCompare(b.first));
  $('tr-now-wrap').hidden = !recent.length;
  $('tr-now-count').textContent = 'From the court\'s calendar and feed';
  $('tr-now').replaceChildren(...recent.map(({ t, st }) => el('a', { className: 'tcard', href: caseHref(t.case) },
    el('span', { className: 'tc-top' }, el('span', { className: 'pill' + (st === 'unconfirmed' || st === 'set' ? ' none' : st === 'underway' ? ' warn' : '') }, el('i'), TR_STATUS[st]), el('span', { className: 'dim', textContent: TR_KIND[t.kind] ? TR_KIND[t.kind] + ' trial' : 'Trial' })),
    el('b', { textContent: t.title || t.case }),
    el('span', { className: 'tc-when', textContent: (t.days || []).length ? fmtDays(t.days) : 'Set for ' + fmtDate(t.set_for[0].date) }),
    el('span', { className: 'dim', textContent: [S.names[t.judge] ? 'Judge ' + S.names[t.judge] : '', t.room ? 'Courtroom ' + t.room : '', t.case].filter(Boolean).join(' · ') }))));
  capKids($('tr-now'), 5, 'Show all ' + recent.length + ' trials');
  { const u = recent.filter((x) => x.st === 'underway').length; const st = recent.filter((x) => x.st === 'set').length;
    if (recent.length) setHead('h-tr-now', [u ? `${plural(u, 'trial')} ${u === 1 ? 'is' : 'are'} under way${J ? ' before Judge ' + S.names[J] : ''}.` : '', st ? `${plural(st, 'trial')} ${st === 1 ? 'is' : 'are'} set on the court's calendar${J && !u ? ' before Judge ' + S.names[J] : ''}.` : ''].filter(Boolean).join(' ') || 'Trials ended in the last 14 days.'); }
  // Timeline
  const items = T.map((r) => ({ date: r.began || r.ended || r.term, series: seriesOf(r), open: false, href: caseHref(r.case), tip: idbTip(r) }))
    .concat(live.filter((x) => !closedCases.has(x.t.case)).map(({ t, st, first }) => ({ date: first, series: t.kind === 'bench' ? 'bench' : 'jury', open: true, href: caseHref(t.case),
      tip: [t.title || t.case, t.case + ' · ' + (TR_KIND[t.kind] ? TR_KIND[t.kind] + ' trial' : 'Trial') + ' · ' + TR_STATUS[st], trialWhen(t), 'Case not closed: from the court\'s calendar and feed'].join('\n') })));
  trialTimeline($('tr-timeline'), items, today);
  const openKey = legendItem('transparent', 'Case still open'); openKey.firstChild.style.boxShadow = 'inset 0 0 0 1.5px var(--judge)';
  $('tr-legend').replaceChildren(...legendSeries(), openKey);
  // Judgment for, by kind of trial and by type of case
  const drill = $('tr-drill'); trialDrill(drill, '', null);
  const pick = (label, side, rows) => trialDrill(drill, label + (J ? ' before Judge ' + S.names[J] : '') + ', judgment for ' + side.toLowerCase(), rows);
  $('tr-judgment').replaceChildren(...(T.length ? [jury.length ? judgmentRow('Jury trials', jury, pick) : null, bench.length ? judgmentRow('Bench trials', bench, pick) : null, judgmentLegend()].filter(Boolean) : [el('p', { className: 'empty', textContent: 'No trials on file for this selection.' })]));
  const byNos = d3.groups(T, (r) => nosGroup(r.nos)).sort((a, b) => (a[0] === 'Other') - (b[0] === 'Other') || b[1].length - a[1].length);
  $('tr-jnos').replaceChildren(...(T.length ? [...byNos.map(([label, list]) => judgmentRow(label, list, pick)), judgmentLegend()] : [el('p', { className: 'empty', textContent: 'No trials on file for this selection.' })]));
  // Filing to trial, trial length
  const wEdges = [[0, 12], [12, 18], [18, 24], [24, 36], [36, 48], [48, 1e9]]; const wBins = ['Under 12', '12–18', '18–24', '24–36', '36–48', '48+'];
  const ws = (k) => binCount(waits.filter((r) => seriesOf(r) === k).map((r) => monthsBetween(r.filed, r.began)), wEdges);
  $('tr-wait-n').textContent = plural(waits.length, 'trial'); $('tr-length-n').textContent = plural(dated.length, 'trial');
  stackCols($('tr-wait'), { bins: wBins, jury: ws('jury'), bench: ws('bench'), unit: 'months', label: 'Months from filing to the first day of trial' });
  const lEdges = [[1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 11], [11, 1e9]]; const lBins = ['1', '2', '3', '4', '5', '6–10', '11+'];
  const ls = (k) => binCount(dated.filter((r) => seriesOf(r) === k).map((r) => daysBetween(r.began, r.ended) + 1), lEdges);
  stackCols($('tr-length'), { bins: lBins, jury: ls('jury'), bench: ls('bench'), unit: 'days', label: 'Calendar days from the first to the last trial day' });
  const g2 = byNos.filter(([label]) => label !== 'Other').slice(0, 2);
  if (g2.length === 2) { const wn = (list) => list.filter((r) => r.judgment === 1).length;
    setHead('h-tr-jnos', `Plaintiffs won ${fmt.int(wn(g2[0][1]))} of ${fmt.int(g2[0][1].length)} ${g2[0][0].toLowerCase()} trials and ${fmt.int(wn(g2[1][1]))} of ${fmt.int(g2[1][1].length)} ${g2[1][0].toLowerCase()} trials.`); }
  // Awards, decisions by year
  const awards = T.map((r) => ({ ...r, best: bestAward(r) })).filter((r) => r.best);
  awardStrip($('tr-awards'), awards);
  $('tr-awards-n').textContent = fmt.int(awards.length) + ' of ' + plural(T.length, 'trial');
  if (awards.length) setHead('h-tr-awards', `${fmt.int(awards.length)} of ${fmt.int(T.length)} trials have an award amount on file; the largest is ${idbMoney(d3.max(awards, (r) => r.best.k))}.`);
  drawBenchWait(J);
}
// A judge's page: the judge's trials in cases closed since 2020, with the same figures the Trials page shows.
function drawJudgeTrials(code, name) {
  const T = idbAll().filter((r) => r.trial && r.judge === code); const jury = T.filter((r) => seriesOf(r) === 'jury'); const bench = T.filter((r) => seriesOf(r) === 'bench');
  const { lens, wm } = trialFigures(T); const amounts = T.map((r) => bestAward(r)).filter(Boolean).map((b) => b.k);
  $('j-trials-link').href = hashFor('trials', { tr: { q: '', judge: code, view: 'closed' } });
  if (T.length) setHead('h-jtr', `Judge ${name} presided over ${fmt.int(T.length)} trials in cases closed since 2020: ${fmt.int(jury.length)} jury and ${fmt.int(bench.length)} bench.`);
  $('j-trials').replaceChildren(...(T.length ? [el('div', { className: 'facts two' },
    fact('Trials', fmt.int(T.length), fmt.int(jury.length) + ' jury · ' + fmt.int(bench.length) + ' bench'),
    fact('Median filing to trial', wm.length ? fmt.d1(median(wm)) + ' mo' : '—', plural(wm.length, 'trial')),
    fact('Median trial length', lens.length ? fmt.med(median(lens)) + ' days' : '—', plural(lens.length, 'trial')),
    fact('Largest award on file', amounts.length ? idbMoney(d3.max(amounts)) : '—', plural(amounts.length, 'trial') + ' with an amount')),
    el('div', { className: 'jtr-bars' }, jury.length ? judgmentRow('Jury trials', jury) : null, bench.length ? judgmentRow('Bench trials', bench) : null, judgmentLegend())]
    : [el('p', { className: 'empty', textContent: 'No trials on file for Judge ' + name + ' in cases closed since 2020.' })]));
}
// ---- Civil Justice Reform Act report (data/cjra.json): what each judge reported to the Administrative Office as pending
// on the report date. Counts are the report's own totals; the rows are the report's rows for this court.
const cjraData = () => ({ judges: [], cases: [], motions: [], bench: [], ...(state.data.cjra || {}) });
const cjraJudge = (code) => cjraData().judges.find((j) => j.code === code) || null;
const cjraTitle = (r) => { const c = state.cases.find((x) => x.case === r.case); return (c && c.title) || r.title || ''; };
const cjraMotion = (t) => String(t || '').replace(/\bMOTION\b/g, 'Motion');
TABLES['t-cjra'] = { rows: () => judgesAlpha().map((j) => { const r = cjraJudge(j.code) || {}; return { code: j.code, name: j.name, motions: r.motions || 0, cases: r.cases || 0, bench: r.bench || 0 }; }),
  sort: { k: 'name', dir: 1 }, foot: [sumFoot], cols: [
    { k: 'name', label: 'Judge' },
    { k: 'motions', label: 'Motions pending over six months', f: fmt.int, num: true, sum: true, bar: true, title: 'Table 8 of the report' },
    { k: 'cases', label: 'Civil cases pending over three years', f: fmt.int, num: true, sum: true, title: 'Table 7 of the report; multidistrict litigation member cases are counted one by one' },
    { k: 'bench', label: 'Bench trials submitted over six months', f: fmt.int, num: true, sum: true, title: 'Table 9 of the report' },
  ] };
function drawJudgeCjra(code, name) {
  const C = cjraData(); const J = cjraJudge(code); const box = $('j-cjra');
  $('j-cjra-src').href = 'https://www.uscourts.gov/data-news/reports/statistical-reports/civil-justice-reform-act-report';
  $('j-cjra-n').textContent = C.period ? 'as of ' + fmtDate(C.period) : '';
  if (!C.period || !J) { box.replaceChildren(el('p', { className: 'empty', textContent: C.period ? `The report does not list Judge ${name}.` : 'The report has not been read yet.' })); return; }
  const motions = C.motions.filter((r) => r.judge === code); const cases = C.cases.filter((r) => r.judge === code);
  const th = (cols) => el('thead', {}, el('tr', {}, ...cols.map((h) => el('th', { textContent: h }))));
  const listed = motions.filter((r) => !r.part).length;
  setHead('h-jcjra', `As of ${fmtDate(C.period)}, Judge ${name} reported ${fmt.int(J.motions || 0)} motions pending more than six months and ${fmt.int(J.cases || 0)} civil cases pending more than three years.`);
  const mt = motions.length ? el('div', { className: 'scroll tall', style: 'margin-top:12px' }, el('table', { className: 't' }, th(['Case', 'Name', 'Motion', 'Report deadline', 'Status reported']),
    el('tbody', {}, ...motions.map((r) => el('tr', {}, el('td', { className: 'txt' }, caseNumLink(r.case, '', 'case')), el('td', { className: 'ev', textContent: cjraTitle(r) }),
      el('td', { className: 'wrap' }, cjraMotion(r.motion), r.part ? el('span', { className: 'tag', textContent: 'Same filing', title: 'Filed with the motion above; the report counts them as one' }) : null),
      el('td', { className: 'mono', textContent: r.deadline ? fmtMDY(r.deadline) : '—' }), el('td', { className: 'wrap', textContent: r.note || '' })))))) : null;
  const lim = state.cjraAll === code ? cases.length : 12;
  const ct = cases.length ? el('details', { className: 'explain', open: cases.length <= 12 }, el('summary', { textContent: plural(cases.length, 'civil case') + ' pending more than three years' }),
    el('div', { className: 'scroll' }, el('table', { className: 't' }, th(['Case', 'Name', 'Report deadline', 'Status reported']),
      el('tbody', {}, ...cases.slice(0, lim).map((r) => el('tr', {}, el('td', { className: 'txt' }, caseNumLink(r.case, '', 'case')), el('td', { className: 'ev', textContent: cjraTitle(r) }),
        el('td', { className: 'mono', textContent: r.deadline ? fmtMDY(r.deadline) : '—' }), el('td', { className: 'wrap', textContent: r.note || '' })))))),
    cases.length > lim ? el('button', { type: 'button', className: 'btn more', textContent: 'Show all ' + fmt.int(cases.length), onclick: () => { state.cjraAll = code; drawJudgeCjra(code, name); } }) : null) : null;
  box.replaceChildren(el('div', { className: 'facts three' },
    fact('Motions over six months', fmt.int(J.motions || 0), listed !== (J.motions || 0) ? fmt.int(listed) + ' listed below' : 'Table 8'),
    fact('Civil cases over three years', fmt.int(J.cases || 0), 'Table 7'),
    fact('Bench trials over six months', fmt.int(J.bench || 0), 'Table 9')), ...[mt, ct].filter(Boolean));   // replaceChildren prints a null as the word "null"
}
// Administrative Office trial tables (data/ao_trials.json): this court beside the other districts. The AO counts
// every contested proceeding where evidence is taken, so its counts run above the trials listed on this page.
function drawAoTrials() {
  const A = state.data.ao_trials || {}; const ok = !!(A.t1 && A.t1.court);
  $('tr-ao').hidden = !ok; $('tr-ao-none').hidden = ok; if (!ok) return;
  const T = A.t1; const n = A.districts; const who = ['This court', 'median district', 'districts'];
  $('tr-ao-period').textContent = '12 months to ' + fmtDate(A.period);
  setHead('h-tr-ao1', `In the 12 months to ${fmtDate(A.period)}, this court completed ${fmt.int(T.court.civil)} civil trials and evidentiary hearings, ranking ${ord(T.rank.civil)} of ${n} districts.`);
  const item = (label, k) => { const f = fact(label, fmt.int(T.court[k]), 'rank ' + T.rank[k] + ' of ' + n + ' · median district ' + fmt.med(T.median[k]));
    const st = T.values && T.values[k] ? strip(T.values[k], T.court[k], fmt.int, label + ', ' + n + ' districts', who) : null; if (st) f.append(st); return f; };
  $('tr-ao-rank').replaceChildren(item('Civil, all', 'civil'), item('Civil jury', 'civil_jury'), item('Civil nonjury', 'civil_nonjury'), fact('Criminal, all', fmt.int(T.court.criminal), 'rank ' + T.rank.criminal + ' of ' + n + ' · median district ' + fmt.med(T.median.criminal)));
  const W = A.t3 || {}; const places = [['This court', W.court, 'var(--judge)'], ['Fifth Circuit', W.circuit, 'var(--court)'], ['All districts', W.national, 'var(--court)']].filter(([, r]) => r);
  const kinds = [['All civil trials', 'months', 'trials'], ['Jury trials', 'jury_months', 'jury_trials'], ['Nonjury trials', 'nonjury_months', 'nonjury_trials']];
  const max = d3.max(places.flatMap(([, r]) => kinds.map(([, mk]) => r[mk] || 0))) || 1;
  $('tr-ao-n').textContent = W.court ? plural(W.court.trials, 'trial') + ' in this court' : '';
  if (W.court && W.circuit && W.national && W.court.months != null) setHead('h-tr-ao2', `The median civil case reaches trial in ${fmt.d1(W.court.months)} months here, against ${fmt.d1(W.circuit.months)} in the Fifth Circuit and ${fmt.d1(W.national.months)} nationally.`);
  $('tr-ao-wait').replaceChildren(...(places.some(([, r]) => r.months != null) ? kinds.flatMap(([kl, mk, nk], ki) => [el('h3', { className: ki ? 'mt' : '', textContent: kl }),
    ...places.map(([label, r, color]) => { const v = r[mk]; const i = el('i'); i.style.width = ((v || 0) / max) * 100 + '%'; i.style.background = color;
      const row = el('div', { className: 'hb-row' }, el('span', { className: 'sb-l', textContent: label }), el('span', { className: 'hb-track' }, v != null ? i : null), el('span', { className: 'sb-v', textContent: v != null ? fmt.d1(v) : '—' }));
      row.dataset.tip = label + ' · ' + kl.toLowerCase() + '\n' + (v != null ? 'Median ' + fmt.d1(v) + ' months from filing to the start of trial' : 'Fewer than 10 trials: no median published') + '\n' + plural(r[nk] || 0, 'trial'); return row; })])
    : [el('p', { className: 'empty', textContent: 'Fewer than 10 trials: no median published.' })]));
  const L = A.t2 || {};
  $('tr-ao-legend').replaceChildren(legendItem('var(--judge)', 'This court'), legendItem('var(--court)', 'All districts', 'line'));
  if (L.court && L.national && d3.sum(L.court.civil) && d3.sum(L.national.civil)) setHead('h-tr-ao3', `${fmt.pct0(L.court.civil[0] / d3.sum(L.court.civil))} of this court's civil trials last one day, against ${fmt.pct0(L.national.civil[0] / d3.sum(L.national.civil))} in all districts.`);
  if (L.court && L.national) binColumns($('tr-ao-length'), { bins: L.bins, mine: L.court.civil, court: L.national.civil, unit: 'days', H: 176, who: ['this court', 'all districts'],
    label: 'Share of civil trials and evidentiary hearings by length in days, this court and all districts' });
}
const TR_CHARTS = [['judges', 'By judge'], ['judgment', 'Judgment'], ['time', 'Time to trial'], ['awards', 'Awards'], ['decisions', 'Time to findings'], ['districts', 'Among districts']];
let trTabs = null; let trTab = 'judges';
function showTrPane() { trTabs.set(trTab); document.querySelectorAll('#page-trials .tr-pane').forEach((p) => { p.hidden = p.dataset.tab !== trTab; p.setAttribute('aria-labelledby', trTabs.panelId(p.dataset.tab)); }); }
const TR_RULE = ['Trials in closed cases come from the Federal Judicial Center\'s public database, which the clerk\'s closing codes feed and which runs months behind. Trial days come from the court\'s seven-day calendar, and trial entries from its RSS feed, both read every 15 minutes since Oct. 2026. Witnesses come from the text of findings of fact and conclusions of law after a bench trial, read automatically; each name shows the sentence it came from. Jury-trial witnesses, minute entries, and verdicts are PACER documents and are not shown. ', null];
function renderTrials() {
  document.title = 'Trials · EDLA Analyzer';
  if (!trTabs) { trTabs = tabs({ items: TR_CHARTS, active: trTab, label: 'Trial charts', onChange: (k) => { trTab = k; showTrPane(); } }); $('tr-ctabs').replaceChildren(trTabs.el);
    TR_RULE[1] = el('a', { href: 'methodology.html#trials', textContent: 'How we find them' });
    $('tr-rule-i').replaceChildren(infoPop(TR_RULE, { label: 'Where the trials come from' })); }
  // Every pane is shown while the charts draw, so each chart takes its real width; then the picked tab alone stays.
  document.querySelectorAll('#page-trials .tr-pane').forEach((p) => { p.hidden = false; });
  drawTrialCharts();
  drawAoTrials();
  const tcRedraw = () => { if (state.page !== 'trials') return; drawTrialCounsel($('tr-counsel'), { judge: state.tr.judge, redraw: tcRedraw }); drawTrialLists(); };
  drawTrialCounsel($('tr-counsel'), { judge: state.tr.judge, redraw: tcRedraw });
  showTrPane();
  noteMark('h-tr-time', 'One square per trial, by the month the trial began. Filled squares are trials in cases closed since 2020, from the Federal Judicial Center\'s database; open squares are trials from the court\'s calendar and feed in cases not yet closed. A directed verdict counts as a jury trial.');
  noteMark('h-tr-awards', 'Amounts come from the clerk\'s closing entry or, where an opinion after trial states one, from the opinion. A sentence can state one part of an award, so amounts are never summed. Amounts at $9,999,000 or more are the database\'s ceiling.', 'trials');
  noteMark('h-tr-ao1', 'The Administrative Office counts every contested evidentiary proceeding as a trial, so its figures run above the site\'s own trial counts. These tables cover the whole court and do not follow the judge picker.', 'trials');
  drawTrialLists();
}
function drawTrialLists() {
  const T = state.tr; const S = state.stats; const today = todayIso(); const D = trData();
  const js = $('tr-judge'); if (js.options.length < 2) js.append(new Option('All judges', ''), ...judgesAlpha().map((j) => new Option(j.name, j.code)));
  js.value = T.judge; if ($('tr-q').value !== T.q) $('tr-q').value = T.q;
  const R = trRows();
  const judgeCell = (code) => el('td', { className: 'txt' }, S.names[code] ? el('a', { className: 'judge', href: judgeHref(code), textContent: S.names[code] }) : (code || '—'));
  const none = (n, msg) => [el('tr', {}, el('td', { className: 'txt dim', colSpan: n, textContent: msg }))];
  const thead = (cols) => el('thead', {}, el('tr', {}, ...cols.map((h) => el('th', { textContent: h }))));
  const tcols = ['Case', 'Name', 'Judge', 'Trial', 'Days', 'Courtroom', 'Status', 'Counsel', 'Docket entries'];
  const tbody = el('tbody', {}, ...(R.trials.length ? R.trials.map((t) => { const st = trialStatus(t, today); const ev = t.events || [];
    return el('tr', {},
      el('td', { className: 'txt' }, caseNumLink(t.case, '', 'case')),
      el('td', { className: 'ev', textContent: t.title || '' }),
      judgeCell(t.judge),
      el('td', { className: 'txt', textContent: TR_KIND[t.kind] || '—' }),
      el('td', { className: 'wrap', textContent: (t.days || []).length ? fmtDays(t.days) : (t.set_for || []).length ? 'Set for ' + fmtDate(t.set_for[0].date) : '—' }),
      el('td', { className: 'mono', textContent: t.room || '—' }),
      el('td', { className: 'txt' }, el('span', { className: 'pill' + (st === 'unconfirmed' || st === 'set' ? ' none' : st === 'underway' ? ' warn' : '') }, el('i'), TR_STATUS[st]),
        t.decision ? el('div', { className: 'dim', textContent: 'decision doc ' + t.decision.doc }) : null),
      counselCell(t.case),
      el('td', { className: 'wrap' }, ev.length ? el('details', {}, el('summary', { textContent: plural(ev.length, 'entry', 'entries') }),
        ...ev.slice().reverse().map((e) => el('div', { className: 'dim', textContent: fmtShort(e.date) + ' · doc ' + e.doc + ' · ' + cleanEvent(e.event) }))) : el('span', { className: 'dim', textContent: '—' }))); })
    : none(tcols.length, D.trials.length ? 'No matches.' : 'None on file yet.')));
  $('tr-table').replaceWith(el('table', { className: 't', id: 'tr-table' }, thead(tcols), tbody));
  const dcols = ['Decided', 'Case · doc', 'Name', 'Judge', 'Tried', 'Witnesses named', 'Counsel', 'Opinion'];
  const dbody = el('tbody', {}, ...(R.decisions.length ? R.decisions.map((d) => { const w = d.witnesses || [];
    return el('tr', {},
      el('td', { className: 'mono', textContent: fmtMDY(d.date) }),
      el('td', { className: 'txt' }, caseNumLink(d.case, d.doc, 'case')),
      el('td', { className: 'ev', textContent: d.title || '' }),
      judgeCell(d.judge),
      el('td', { className: 'wrap', textContent: d.tried || '—' }),
      el('td', { className: 'wrap' }, w.length ? el('details', {},
        el('summary', { textContent: w.map((x) => x.name + (x.expert ? ' (expert)' : '')).join(' · ') }),
        ...w.map((x) => el('p', { className: 'dim', textContent: x.name + ': “' + x.quote + '”' })))
        : el('span', { className: 'dim', textContent: d.text ? 'None found in the text' : 'Text not read yet' })),
      counselCell(d.case),
      el('td', { className: 'txt' }, d.pdf ? el('a', { href: d.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF ↗' }) : (d.url ? el('a', { href: d.url, target: '_blank', rel: 'noopener noreferrer', textContent: 'Docket ↗' }) : '—'),
        d.pages ? el('span', { className: 'dim', textContent: ' ' + d.pages + ' pp.' }) : null)); })
    : none(dcols.length, D.decisions.length ? 'No matches.' : 'None on file yet.')));
  $('trd-table').replaceWith(el('table', { className: 't', id: 'trd-table' }, thead(dcols), dbody));
  const nw = R.decisions.reduce((n, d) => n + (d.witnesses || []).length, 0);
  const X = drawIdb(); const I = idbData(); const view = TR_VIEWS.some(([k]) => k === T.view) ? T.view : 'closed';
  const counts = { closed: X.tried.length, feed: R.trials.length, decisions: R.decisions.length };
  const lt = tabs({ items: TR_VIEWS.map(([k, label]) => [k, label + ' · ' + fmt.int(counts[k])]), active: view, label: 'Lists of trials', onChange: (k) => { state.tr.view = k; drawTrialLists(); writeHash(); } });
  $('tr-tabs').replaceChildren(lt.el);
  [['trh-table', 'closed cases'], ['tr-table', 'trials'], ['trd-table', 'decisions']].forEach(([id, w]) => { const b = $(id).querySelector('tbody'); if (b && b.children.length > 5) capKids(b, 5, 'Show all ' + fmt.int(b.children.length) + ' ' + w, $(id).parentNode); });
  TR_VIEWS.forEach(([k]) => { $('trv-' + k).hidden = k !== view; });
  $('tr-count').textContent = view === 'closed' ? plural(X.tried.length, 'case') : view === 'feed' ? plural(R.trials.length, 'trial') : plural(R.decisions.length, 'decision') + ' · ' + plural(nw, 'witness', 'witnesses') + ' named';
  $('tr-cap').hidden = !(view === 'closed' && !I.rows.length); $('tr-cap').textContent = 'The Federal Judicial Center\'s database has not been read yet.';
}

export { IDB_FOR, IDB_JURY, IDB_KIND, IDB_NOJ, IDB_ORIGIN, TR_KIND, TR_RANK, TR_STATUS, awardNodes, awardText, awardsOf, binCount, cjraData, cjraJudge, cjraMotion, counselOf, drawJudgeCjra, drawJudgeTrials, drawTrialLists, fmtDays, idbAll, idbData, idbDates, idbMoney, idbRows, idbTip, judgmentBar, renderTrials, seriesOf, stackCols, trData, trRows, trialFigures, trialStatus, trialWhen, tsCases, tsSignal };
