import { $, ACTIVE_DAYS, DAYS_LONG, FEW, GROUPS, JRANKS, TABLES, VIEWS, activeByJudge, cap, category, css, ctToday, drawTable, el, emptyChart, findHref, fmt, fmtDate, fmtShort, groupedColumns, hashFor, hourClock, inkOn, iso, joinAnd, judgeHref, judgesAlpha, legendItem, medFoot, median, meritsOf, monthColumns, ocBar, ord, plural, sectionOf, setHead, sinceWhen, sparkline, state, sumFoot, utc, writeHash } from './shared.js';
import { caseIndex } from './judge.js';
import { cjraData, cjraJudge, idbAll } from './trials.js';
import { followStar } from './follow.js';
import { pendingByJudge, pendingCount, pendingNoJudge, pendingSource } from './pending.js';
function renderJudges() {
  const S = state.stats; const T = S.totals;
  document.title = 'EDLA Analyzer · Judges of the Eastern District of Louisiana';
  // The court chart, the motion strip, and the side panels move to Today (today.js); the index draws the grid and
  // the tables for all judges.
  drawJudgeCards();
  drawCourt();
}
// Days the checks did not read the docket (S.feedGaps), stated for the reader: which days, where their entries come
// from, and what the site leaves out meanwhile. Empty when no such stretch falls in the period shown.
function gapText() {
  const S = state.stats;
  return (S.feedGaps || []).filter((g) => g.to >= S.since.orders).map((g) => {
    const span = g.date === g.to ? 'on ' + fmtDate(g.date) : 'from ' + fmtDate(g.date) + ' to ' + fmtDate(g.to);
    const head = `The site's checks of the docket did not run ${span}.`;
    const src = 'CourtListener\u2019s record of the court\u2019s feed';
    const rest = ' Other filings entered on those days are not on file.';
    if (g.filled) return head + (g.motions_refused ? ` Orders entered on those days come from ${src}. Motions and other filings entered on those days are not on file.` : ` Orders and motions entered on those days come from ${src}.` + rest);
    if (g.gave_up) return head + ' CourtListener did not supply the orders entered on those days. The site leaves those days out of orders per working day.';
    if (g.orders && g.orders >= g.to) return head + ` Orders entered on those days come from ${src}. Motions entered on those days are being read${g.motions ? ' (read through ' + fmtDate(g.motions) + ')' : ''}.` + rest;
    return head + ` Orders and motions entered on those days are being read from ${src}${g.orders ? ' (orders read through ' + fmtDate(g.orders) + ')' : ''}. The site leaves each day out of orders per working day until the day\u2019s orders have been read.`;
  }).join(' ');
}
const rateNote = (S) => (S.rateThrough < S.through ? '; orders per working day through ' + fmtDate(S.rateThrough) : '');
// The judges index (Dec. 21, 2026): one comparison table, a row per district judge and a column per measure. Each figure
// sits beside a bar on the column's shared scale with a tick at the median judge; a figure resting on fewer than FEW
// rulings is gray, with an outline bar, and has no place. A header sorts the table (jxBy, "" for name); the sorted
// column's bars turn blue. A checkbox on each row picks up to four judges for Compare. The row opens the judge's page.
const JM_COLS = [
  ['days', 'Median days', 'to ruling'], ['r12', 'Rule 12', 'granted in full'], ['r56', 'Rule 56', 'granted in full'], ['granted', 'All motions', 'granted in full'],
  ['perday', 'Civil orders', 'per working day'], ['perweek', 'Opinions', 'per week'], ['pending', 'Pending', 'civil cases'], ['awaiting', 'Motions', 'awaiting ruling'],
];
// Each figure opens the list behind it (Dec. 22, 2026): the rulings, the pending cases, or the motions awaiting a ruling.
const JM_HREF = {
  days: (c) => hashFor('motions', { mo: { type: 'r12', who: c, rank: 'days' } }),
  r12: (c) => hashFor('motions', { mo: { type: 'r12', who: c } }), r56: (c) => hashFor('motions', { mo: { type: 'r56', who: c } }),
  granted: (c) => findHref({ judge: c, type: 'motion', oc: 'granted', by: 'dj' }), perweek: (c) => findHref({ judge: c }),
  perday: (c) => hashFor('activity', { act: { judge: c, kind: 'order', days: 14 } }),
  pending: (c) => judgeHref(c) + '?view=docket', awaiting: (c) => hashFor('motions', { mt: { judge: c, view: 'pending' }, mo: { type: 'pending' } }),
};
let jxBy = ''; let jxDir = 0; const jmPick = new Set();
function drawJudgeCards() {
  const today = ctToday(); const judges = judgesAlpha();
  const months = d3.range(11, -1, -1).map((i) => { const d = utc(today.slice(0, 8) + '01'); d.setUTCMonth(d.getUTCMonth() - i); return iso(d).slice(0, 7); });
  const ops = state.data.opinions.filter((o) => !Number(o.rr) && o.date.slice(0, 7) >= months[0]);
  const byMonth = d3.rollup(ops, (v) => ({ n: v.length, merits: v.filter((o) => category(o) !== 'other').length }), (o) => o.judge, (o) => o.date.slice(0, 7));
  const top = d3.max([...byMonth.values()].flatMap((m) => [...m.values()].map((x) => x.n))) || 1;
  const fullName = (code) => ((state.pages[code] || {}).title || '').replace(/^The Honorable\s+/i, '').replace(/,\s*Chief Judge$/i, '');
  const calc = Object.fromEntries(JM_COLS.map(([k]) => [k, jrankCalc(k)]));
  const spark = (code) => {
    const W = 100; const H = 24; const bw = W / 12; const m = byMonth.get(code) || new Map();
    const svg = d3.create('svg').attr('class', 'jm-spark').attr('viewBox', `0 0 ${W} ${H}`).attr('preserveAspectRatio', 'none').attr('aria-hidden', 'true');
    months.forEach((mo, i) => { const c = m.get(mo) || { n: 0, merits: 0 }; const h = (c.n / top) * (H - 1); const hm = (c.merits / top) * (H - 1);
      svg.append('rect').attr('x', i * bw + 0.8).attr('width', bw - 1.6).attr('y', H - h).attr('height', Math.max(0, h - hm));
      svg.append('rect').attr('class', 'm').attr('x', i * bw + 0.8).attr('width', bw - 1.6).attr('y', H - hm).attr('height', hm); });
    return svg.node();
  };
  const cell = (k, code) => {
    const R = calc[k]; const r = R.rows.find((x) => x.code === code) || {};
    const few = !!r.few || r.val == null; const top2 = R.share ? 1 : R.max;
    const bar = el('span', { className: 'jm-bar' });
    if (r.val != null && Number.isFinite(r.val)) { const i = el('i', { className: k === jxBy ? 'hi' : '' }); i.style.width = Math.min(100, (r.val / top2) * 100) + '%'; bar.append(i); }
    if (R.med != null) { const t = el('s'); t.style.left = Math.min(100, (R.med / top2) * 100) + '%'; bar.append(t); }
    const href = r.val == null ? '' : JM_HREF[k] ? JM_HREF[k](code) : '';
    const v = el(href ? 'a' : 'span', { className: 'jm-v' + (few ? ' few' : '') }, el('b', { textContent: r.val == null ? '—' : R.d.f(r.val) }), bar);
    if (href) v.href = href;
    v.title = r.val == null ? 'No figure on file' : (R.d.f(r.val) + (R.d.unit || '') + (r.n ? ' (' + r.n + ')' : '') + (r.rank ? ' · ' + ord(r.rank) + ' of ' + R.ranked.length : '') + (few ? ' · fewer than ' + FEW + ' rulings behind this figure' : '') + ' · median judge ' + R.f(R.med));
    return v;
  };
  // order
  let order = judges.slice();
  if (jxBy) {
    const R = calc[jxBy] || jrankCalc(jxBy); const val = new Map(R.rows.map((r) => [r.code, r.few || r.val == null ? null : r.val]));
    const dir = jxDir || (R.d.asc ? 1 : -1);
    order.sort((x, y) => { const a = val.get(x.code); const b = val.get(y.code); if (a == null && b == null) return x.name.localeCompare(y.name); if (a == null) return 1; if (b == null) return -1; return (a - b) * dir || x.name.localeCompare(y.name); });
  } else if (jxDir < 0) order.reverse();
  const sortState = (k) => (k === jxBy ? ((jxDir || (k && calc[k] && calc[k].d.asc ? 1 : k ? -1 : 1)) > 0 ? 'ascending' : 'descending') : 'none');
  const th = (k, label, sub, cls = '') => { const t = el('th', { className: cls }); if (k != null) { t.setAttribute('aria-sort', sortState(k)); const b = el('button', { type: 'button' }, label, sub ? el('small', { textContent: sub }) : null); b.dataset.k = k; t.append(b); } else t.append(label, sub ? el('small', { textContent: sub }) : null); return t; };
  const head = el('thead', {}, el('tr', {}, el('th', { className: 'l', title: 'Pick up to four judges to compare' }), th('', 'Judge', 'section', 'l nmh'), th(null, 'Written opinions', 'by month, 12 months', 'l sp'),
    ...JM_COLS.map(([k, l, sub]) => th(k, l, sub)), el('th', { className: 'fl', title: 'Follow' })));
  const body = el('tbody', {}, ...order.map((j) => {
    const sec = sectionOf(j.code);
    const box = el('input', { type: 'checkbox', checked: jmPick.has(j.code), title: 'Compare Judge ' + j.name });
    box.setAttribute('aria-label', 'Pick Judge ' + j.name + ' to compare');
    const tr = el('tr', { className: jmPick.has(j.code) ? 'sel' : '' },
      el('td', { className: 'pick' }, box),
      el('td', { className: 'nm' }, el('a', { href: judgeHref(j.code), textContent: j.name }), el('small', { textContent: (fullName(j.code) || 'Judge ' + j.name) + (sec ? ' · Section ' + sec : '') })),
      el('td', { className: 'sp' }, spark(j.code)),
      ...JM_COLS.map(([k]) => el('td', {}, cell(k, j.code))),
      el('td', { className: 'fl' }, followStar('judge', j.code, { label: 'Judge ' + j.name })));
    tr.dataset.code = j.code; tr.dataset.find = (j.name + ' ' + fullName(j.code) + ' ' + (sec ? 'section ' + sec : '')).toLowerCase(); tr.setAttribute('href', judgeHref(j.code));
    return tr;
  }));
  const foot = el('tfoot', {}, el('tr', {}, el('td'), el('td', { className: 'nm', textContent: 'Median judge' }), el('td', { className: 'sp' }),
    ...JM_COLS.map(([k]) => el('td', {}, el('b', { textContent: calc[k].med == null ? '—' : calc[k].d.f(calc[k].med) }))), el('td')));
  const table = el('table', { className: 'jm', id: 'jm' }, head, body, foot);
  const wrap = el('div', { className: 'jm-wrap' }, table);
  $('cards').replaceChildren(wrap, el('div', { className: 'jm-key' },
    el('span', {}, el('i', { style: 'background:var(--judge)' }), 'Dispositive rulings'), el('span', {}, el('i', { style: 'background:var(--judge-2)' }), 'Other written opinions, by month'),
    el('span', {}, el('s'), 'Median judge'), el('span', {}, el('i', { style: 'box-shadow:inset 0 0 0 1px var(--court)' }), 'Fewer than ' + FEW + ' rulings: no place'),
    el('span', {}, 'Days to ruling and grant rates come from written opinions; ', el('a', { href: 'methodology.html#order', textContent: 'how each measure is counted' }))));
  table.addEventListener('click', (e) => {
    const b = e.target.closest('th button');
    if (b) { const k = b.dataset.k; if (k === jxBy) jxDir = -(jxDir || (k && calc[k].d.asc ? 1 : k ? -1 : 1)); else { jxBy = k; jxDir = 0; } drawJudgeCards(); return; }
    const box = e.target.closest('td.pick input');
    if (box) { const code = box.closest('tr').dataset.code; if (box.checked) { if (jmPick.size >= 4) { box.checked = false; return; } jmPick.add(code); } else jmPick.delete(code); box.closest('tr').classList.toggle('sel', box.checked); drawCompareBtn(); return; }
    const tr = e.target.closest('tbody tr');
    if (tr && !e.target.closest('a,button,input,td.pick')) location.hash = tr.getAttribute('href');
  });
  const R = calc[jxBy] || calc.days;
  $('jx-lede').textContent = R.head || '';
  drawCompareBtn();
  findJudges();
}
function drawCompareBtn() {
  const b = $('jm-cmp'); if (!b) return; const n = jmPick.size;
  b.textContent = n >= 2 ? 'Compare ' + n + ' judges' : 'Compare judges';
  b.classList.toggle('primary', n >= 2);
  b.href = n >= 2 ? '#compare/' + [...jmPick].join(',') : '#compare';
  $('jm-hint').textContent = n === 0 ? 'Tick up to four rows to compare them.' : n === 1 ? 'Tick at least one more.' : n === 4 ? 'Four is the most Compare shows.' : '';
}
// "Find a judge" fades the cards that do not match.
function findJudges() {
  const q = $('jfind').value.trim().toLowerCase();
  $('cards').querySelectorAll('tbody tr[data-find]').forEach((c) => c.classList.toggle('miss', !!q && !c.dataset.find.includes(q)));
}
// When the updater last read the court's feed: data/status.json, rewritten on every check (every 15 minutes), or
// failing that the latest run in the log. Times are Central, as written by the updater.
const STALE_MINUTES = 45;
const ctStamp = (iso) => {  // "10:46 AM", or "Oct 18, 10:46 PM" on another day
  const h = +iso.slice(11, 13);
  return (iso.slice(0, 10) === ctToday() ? '' : fmtShort(iso.slice(0, 10)) + ', ') + (h % 12 || 12) + ':' + iso.slice(14, 16) + (h < 12 ? ' a.m.' : ' p.m.');
};
function lastCheck() {
  const st = state.data.status || {};
  const at = st.checked || state.data.runs.map((r) => String(r.at)).reduce((a, b) => (b > a ? b : a), '');
  if (!at) return null;
  return { at, stamp: ctStamp(at), stale: (Date.now() - Date.parse(at)) / 60000 > STALE_MINUTES, paused: st.cl_paused_until || '', rss: st.rss_items,
    refused: st.checked === at && st.rss_ok === false };   // the check ran and the court's feed did not answer it
}
// Every tab in the header stays in view. On a wide screen the tabs share one row with the search box and the switches;
// when they do not fit, the words beside the logo go first, and then the tabs take a row of their own below the
// search box (style.css, .top.noname and .top.wrapnav). Sticky headings below the header follow its height (--top-h).
function fitNav() {
  const top = document.querySelector('.top'); const row = top && top.querySelector('.top-in'); if (!row || !top.querySelector('.nav')) return;
  const over = () => row.scrollWidth > row.clientWidth + 1;
  // With the tabs on their own row, the first row holds everything else; it fits when its last item sits beside the logo.
  const split = () => { const k = [...row.children].filter((n) => n.offsetParent !== null && !n.classList.contains('nav'));
    return k.length > 1 && Math.abs(k[k.length - 1].getBoundingClientRect().top - k[0].getBoundingClientRect().top) > 12; };
  top.classList.remove('wrapnav', 'noname');
  if (innerWidth > 980 && over()) {
    top.classList.add('noname');
    if (over()) { top.classList.replace('noname', 'wrapnav'); if (split()) top.classList.add('noname'); }
  }
  document.documentElement.style.setProperty('--top-h', (getComputedStyle(top).position === 'sticky' ? top.offsetHeight : 0) + 'px');
}
function drawLive() {
  const c = lastCheck(); const S = state.stats;
  $('live').classList.toggle('stale', !!(c && (c.stale || c.refused)));
  $('live-text').textContent = c ? (c.stale ? 'Last check ' : c.refused ? 'No answer ' : 'Checked ') + c.stamp : 'Through ' + fmtShort(S.through);
  $('live').title = (c ? (c.refused && !c.stale ? `The court's feed did not answer the check at ${c.stamp} CT. `
    : `Feed ${c.stale ? 'last ' : ''}checked ${c.stamp} CT` + (c.stale ? '; next check overdue. ' : '. ')) : '') + 'Counts through ' + fmtDate(S.through) + rateNote(S) + (S.opThrough < S.through ? '; written opinions through ' + fmtDate(S.opThrough) : '') + '.';
  fitNav();  // the header's text changed width
}

// ------------------------------------------------------------ page: court
const finderCount = (preset) => (r) => findHref({ judge: r.code, ...preset });
TABLES['t-orders'] = { rows: () => state.stats.orders, sort: { k: 'name', dir: 1 }, foot: [sumFoot, medFoot], cols: [
  { k: 'name', label: 'Judge', med: false },
  { k: 'orders', label: 'Orders', f: fmt.int, num: true, bar: true, sum: true, title: 'Civil orders entered in the period; opens the judge\'s orders of the last 14 days on the Activity page', href: (r) => hashFor('activity', { act: { judge: r.code, kind: 'order', days: 14 } }) },
  { k: 'per_day', label: 'Per working day', f: fmt.d1, num: true, bar: true, title: 'Orders per working day' },
  { k: 'cases', label: 'Cases', f: fmt.int, num: true, sum: true, title: 'Distinct cases with at least one order' },
  { k: 'per_case', label: 'Per case', f: fmt.d1, num: true, title: 'Orders per case with orders' },
  { k: 'last10', label: 'Last 10 days', f: fmt.int, num: true, sum: true, title: 'Orders in the last 10 working days' },
  { k: 'written_share', label: 'Marked as written opinions', f: fmt.pct0, num: true, title: 'Share of civil orders marked for the Written Opinions Report' },
  { k: 'spark', label: 'Weekly trend', nosort: true, render: (r) => sparkline(r.spark), title: 'Orders per working day, week by week' },
] };
TABLES['t-opinions'] = { rows: () => state.stats.opinions, sort: { k: 'name', dir: 1 }, foot: [sumFoot, medFoot], cols: [
  { k: 'name', label: 'Judge', med: false },
  { k: 'working_days', label: 'Working days', f: fmt.int, num: true },
  { k: 'total', label: 'Opinions', f: fmt.int, num: true, bar: true, sum: true, href: finderCount({}), title: 'Entries on PACER\'s Written Opinions Report' },
  { k: 'rr', label: 'R&Rs', f: fmt.int, num: true, sum: true, href: finderCount({ type: 'rr' }), title: 'Magistrate judges\' reports and recommendations in the judge\'s cases' },
  { k: 'per_week', label: 'Per week', f: fmt.d2, num: true, bar: true, title: 'Opinions by the judge (excluding R&Rs) per five working days' },
  { k: 'merits', label: 'Dispositive', f: fmt.int, num: true, sum: true, href: finderCount({ type: 'merits' }), title: 'Rule 12, Rule 56, and trial or post-trial rulings' },
  { k: 'merits_month', label: 'Dispositive a month', f: fmt.d2, num: true, bar: true, title: 'Dispositive rulings per 21 working days' },
  { k: 'r12', label: 'Rule 12', f: fmt.int, num: true, sum: true, href: finderCount({ type: 'r12' }), title: 'Rulings on motions to dismiss or for judgment on the pleadings' },
  { k: 'r56', label: 'Rule 56', f: fmt.int, num: true, sum: true, href: finderCount({ type: 'r56' }), title: 'Rulings on motions for summary judgment' },
  { k: 'cases', label: 'Cases', f: fmt.int, num: true, sum: true, title: 'Distinct cases with an opinion' },
  { k: 'pdf', label: 'With PDF', f: fmt.int, num: true, sum: true, href: (r) => findHref({ judge: r.code, pdf: true }), title: 'Opinions with a PDF on file' },
  { k: 'med_pages', label: 'Median pages', f: (v) => (v ? fmt.med(v) : '—'), num: true, title: 'Median PDF length of opinions with a page count on file', hide: (all) => all.filter((r) => r.n_pages >= FEW).length < 8 },
  { k: 'last', label: 'Latest', f: (v) => (v ? fmtShort(v) : '—'), num: true, med: false, title: 'Date of the most recent written opinion' },
] };
const ocTableCols = (g) => [
  { k: 'name', label: 'Judge' },
  { k: g + '_n', label: 'Rulings', f: fmt.int, num: true, sum: true, href: finderCount({ by: 'dj', type: g === 'all' ? 'motion' : g }) },
  { k: g + '_known', label: 'Known outcome', f: fmt.int, num: true, sum: true, href: finderCount({ by: 'dj', type: g === 'all' ? 'motion' : g, oc: 'known' }), title: 'Rulings whose outcome is known' },
  { k: g + '_granted', label: 'Granted', f: fmt.int, num: true, sum: true, gstart: true, href: finderCount({ by: 'dj', type: g === 'all' ? 'motion' : g, oc: 'granted' }) },
  { k: g + '_partial', label: 'In part', f: fmt.int, num: true, sum: true, href: finderCount({ by: 'dj', type: g === 'all' ? 'motion' : g, oc: 'partial' }) },
  { k: g + '_denied', label: 'Denied', f: fmt.int, num: true, sum: true, href: finderCount({ by: 'dj', type: g === 'all' ? 'motion' : g, oc: 'denied' }) },
  { k: g + '_rest', label: 'Other', f: fmt.int, num: true, sum: true, title: 'Mixed, moot, or other', href: finderCount({ by: 'dj', type: g === 'all' ? 'motion' : g, oc: 'rest' }) },
  { k: g + '_share', label: 'Outcome shares', nosort: true, cls: 'ocwrap', gstart: true,
    render: (r) => ocBar({ n: r[g + '_n'], known: r[g + '_known'], granted: r[g + '_granted'], partial: r[g + '_partial'], denied: r[g + '_denied'], rest: r[g + '_rest'] },
      { labels: true, who: 'Judge ' + r.name, href: (k) => findHref({ judge: r.code, type: g === 'all' ? 'motion' : g, oc: k, by: 'dj' }) }) },
];
TABLES['t-outcomes'] = { rows: () => state.stats.opinions, sort: { k: 'name', dir: 1 }, get cols() { return ocTableCols(state.ocGroup); },
  foot: [['All judges', (c, all) => (c.render ? ocBar(state.stats.pooled['g_' + state.ocGroup], { labels: true, who: 'All judges' }) : c.sum ? c.f(d3.sum(all, (r) => r[c.k])) : '')]] };
const dayCols = [['mon', 'Mon'], ['tue', 'Tue'], ['wed', 'Wed'], ['thu', 'Thu'], ['fri', 'Fri']];
const heatCell = (v) => { const sp = el('span', { className: 'heat', textContent: fmt.pct0(v) }); const c = d3.interpolateRgb(css('--panel'), css('--heat-hi'))(Math.max(0, Math.min(1, (v - 0.05) / 0.35))); sp.style.background = c; sp.style.color = inkOn(c); return sp; };
TABLES['t-dow'] = { rows: () => state.stats.orders, sort: { k: 'name', dir: 1 },
  foot: [['All judges', (c, all) => (c.k === 'orders' ? fmt.int(d3.sum(all, (r) => r.orders)) : c.k in state.stats.dowCourt ? fmt.pct0(state.stats.dowCourt[c.k]) : '')]],
  cols: [{ k: 'name', label: 'Judge' }, ...dayCols.map(([k, label]) => ({ k, label, r: true, render: (r) => heatCell(r[k]) })), { k: 'orders', label: 'Orders', f: fmt.int, num: true }] };
TABLES['mj-table'] = { rows: () => state.stats.motionsByJudge, sort: { k: 'name', dir: 1 }, foot: [sumFoot], cols: [
  { k: 'name', label: 'Judge' },
  { k: 'seen', label: 'Motions recorded', f: fmt.int, num: true, sum: true, title: 'Civil motions recorded from the feed' },
  { k: 'dated', label: 'With date', f: fmt.int, num: true, sum: true, title: 'Motions with a submission date, read from the docket text or estimated' },
  { k: 'ruled', label: 'Ruling found', f: fmt.int, num: true, sum: true, title: 'Motions matched to a later order or opinion in the same case' },
  { k: 'awaiting', label: 'Awaiting', f: fmt.int, num: true, sum: true, title: 'Motions with no ruling found yet, whether or not past submission' },
  { k: 'past', label: 'Under submission', f: fmt.int, num: true, sum: true, title: 'Past the submission date with no ruling found' },
  { k: 'med_past', label: 'Median days past', f: (v) => (v ? fmt.med(v) : '—'), num: true, title: 'Median days since the submission date, for motions past it' },
] };

// The weekday and hour-of-entry views were cut on Dec. 22, 2026 (the owner: "surface level"): when a clerk enters an
// order does not bear on how or how soon a judge rules. Their addresses open the civil orders table.
const CUT_VIEWS = ['weekdays', 'hours'];
// The tables for all judges, at the bottom of Home (the Court page until Nov. 10, 2026).
function drawCourt() {
  const S = state.stats;
  if (CUT_VIEWS.includes(state.view)) state.view = 'orders';
  const v = state.view;
  $('court-nav').replaceChildren(...VIEWS.filter(([k]) => !CUT_VIEWS.includes(k)).map(([k, label]) => { const a = el('a', { href: hashFor('judges', { view: k }), textContent: label }); if (k === v) a.setAttribute('aria-current', 'page');
    a.addEventListener('click', (e) => { e.preventDefault(); state.view = k; drawCourt(); writeHash(); }); return a; }));
  document.querySelectorAll('.cview').forEach((n) => { n.hidden = n.dataset.view !== v; });
  const blue = 'var(--judge)'; const gray = 'var(--court)';
  const T = S.totals; const nJ = state.data.judges.length;
  if (v === 'orders') {
    drawTable('t-orders');
    // Orders on file outside every judge's row: the case does not have an assigned judge on file, or has a judge outside the 16.
    const inP = state.data.orders.filter((o) => o.date >= S.since.orders && o.date <= S.through);
    const none = inP.filter((o) => !o.judge).length; const off = inP.filter((o) => o.judge && !S.names[o.judge]).length;
    $('t-orders-note').textContent = none || off ? `The table counts civil orders in cases assigned to the ${nJ} district judges. Of the ${fmt.int(inP.length)} civil orders on file ${sinceWhen(S.since.orders)}, ${fmt.int(none)} ${none === 1 ? 'is in a case that does' : 'are in cases that do'} not have an assigned judge on file, and ${fmt.int(off)} ${off === 1 ? 'is in a case' : 'are in cases'} assigned to a magistrate judge or another judge. The court's RSS feed does not name the judge, and CourtListener does not list a judge for those cases.` : '';
  } else if (v === 'opinions') {
    drawTable('t-opinions');
    setHead('h-t-monthly', `The ${nJ} judges issued ${fmt.int(T.opinions)} written opinions ${sinceWhen(S.since.opinions)}; ${fmt.int(T.merits)} were Rule 12, Rule 56, or trial rulings.`);
    monthColumns($('c-court-monthly'), { rows: S.monthly, H: 220, label: 'Written opinions by month, all judges',
      keys: [{ k: 'merits', label: 'Dispositive rulings', color: blue }, { k: 'rest', label: 'Other opinions and R&Rs', color: gray }],
      get: (r, k) => (k === 'merits' ? meritsOf(r.all) : r.all.other + r.all.rr), href: (r) => findHref({ month: r.month }) });
  } else if (v === 'outcomes') {
    document.querySelectorAll('#oc-seg button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.g === state.ocGroup)));
    const g = state.ocGroup; const pool = S.pooled['g_' + g];
    const what = g === 'all' ? 'motion rulings' : GROUPS[g] + ' rulings';
    $('oc-cap').textContent = `${fmt.int(pool.known)} of ${fmt.int(pool.n)} ${what} have a known outcome. An outlined bar rests on fewer than ${FEW} rulings.`;
    if (pool.known) setHead('h-t-outcomes', `The judges granted ${fmt.pct0(pool.granted / pool.known)} of the ${fmt.int(pool.known)} ${what} with a known outcome.`);
    drawTable('t-outcomes');
  } else if (v === 'pending') {
    const P = pendingByJudge(); const tot = d3.sum(P, (r) => r.n); const acted = d3.sum(P, (r) => r.acted); const nj = pendingNoJudge();
    if (tot) setHead('h-t-pend', `The ${nJ} district judges have ${fmt.int(tot)} pending civil cases; their own opinions, orders, or hearings are on file in ${fmt.int(acted)} of them.`);
    $('pend-asof').textContent = (state.data.pending || {}).as_of ? 'through ' + fmtDate(S.through) : 'Not built yet';
    $('t-pend-note').textContent = [pendingSource(), nj ? `${fmt.int(nj)} more pending ${nj === 1 ? 'case does' : 'cases do'} not have a district judge on file.` : '', 'A row opens the judge\'s cases, ranked by the judge\'s involvement.'].filter(Boolean).join(' ');
    drawTable('t-pend');
    drawCjraList();
  } else if (v === 'ranked') {
    drawJudgeOrder();
  } else if (v === 'appeals') {
    const R = ca5Rows(); const from = ca5Since();
    $('ca5-n').textContent = R.length ? plural(R.length, 'decision') + ' on file' : 'None on file';
    if (R.length) setHead('h-t-ca5', `Since ${fmtDate(from)}, the Fifth Circuit has decided ${plural(R.length, 'civil appeal')} from this court: ${ca5Mix(R)}.`);
    $('t-ca5-note').textContent = R.length ? `Each decision is listed under the judge who signed the ruling appealed: the latest dispositive ruling on file in the case before the Fifth Circuit's decision, or the latest written opinion when the case does not have a dispositive ruling on file. The decisions on file begin on ${fmtDate(from)}. A judge's row holds few decisions, so the table gives counts and does not give a rate.` : 'The Fifth Circuit\'s opinions feed has not shown a civil decision from this court yet.';
    drawTable('t-ca5');
    drawCa5List(R);
  } else if (v === 'weekdays') {
    $('dow-days').textContent = 'Based on ' + plural(S.workingDays, 'working day') + ' since ' + fmtShort(S.since.orders);
    const top = Object.entries(S.dowCourt).reduce((a, b) => (b[1] > a[1] ? b : a));
    setHead('h-t-dow', `${DAYS_LONG[['mon', 'tue', 'wed', 'thu', 'fri'].indexOf(top[0]) + 1].replace(/s$/, '')} is the busiest day for civil orders, with ${fmt.pct0(top[1])} of the court's orders.`);
    drawTable('t-dow');
  } else if (v === 'hours') {
    const js = $('hours-judge'); if (js.options.length < 2) js.append(new Option('No judge', ''), ...judgesAlpha().map((j) => new Option(j.name, j.code)));
    js.value = state.hoursJudge; drawHours();
  }
}
function drawHours() {
  const S = state.stats; const sel = state.hoursJudge; const blue = 'var(--judge)'; const gray = 'var(--court)';
  const share = (a) => { const t = d3.sum(a); return a.map((x) => (t ? x / t : 0)); };
  const series = [{ label: 'All judges', color: gray, values: share(S.hours.all), counts: S.hours.all }];
  if (sel) series.push({ label: 'Judge ' + S.names[sel], color: blue, values: share(S.hours.by[sel]), counts: S.hours.by[sel] });
  const allN = d3.sum(S.hours.all); const topH = S.hours.all.indexOf(d3.max(S.hours.all));
  $('hours-cap').textContent = `Based on ${fmt.int(allN)} civil orders with an entry time since ${fmtDate(S.since.orders)}. Pick a judge to add that judge's hours.`;
  if (allN) setHead('h-t-hours', `The court enters the most civil orders at ${hourClock(topH)} Central: ${fmt.pct0(S.hours.all[topH] / allN)} of orders with an entry time.`);
  $('hours-legend').replaceChildren(...series.map((s) => legendItem(s.color, s.label)));
  const used = d3.range(24).filter((h) => series.some((s) => s.counts[h]));
  if (!used.length) { emptyChart($('c-hours'), 260, 'No entry times on file'); return; }
  const hrs = d3.range(Math.min(...used), Math.max(...used) + 1);
  const hourName = (h) => (h % 12 || 12) + (h < 12 ? 'a' : 'p');
  const hourLong = (h) => (h % 12 || 12) + (h < 12 ? ' a.m.' : ' p.m.');
  groupedColumns($('c-hours'), { cats: hrs, catLabel: hourName, H: 260, fmtY: fmt.pct0, label: 'Share of civil orders by hour of entry', tipTitle: (h) => hourLong(h) + ' to ' + hourLong((h + 1) % 24),
    series: series.map((s) => ({ ...s, values: hrs.map((h) => s.values[h]), counts: hrs.map((h) => s.counts[h]) })) });
}

// ------------------------------------------------------------ Fifth Circuit decisions by judge; the judges in order
// Added Dec. 14, 2026, when the owner removed what was left of the neutrality rule ("add some things that we have been
// holding off on"). The Fifth Circuit's opinion names the district court case and does not name the judge, and a case
// can change judges after the ruling appealed (Seacor Marine v. GOL: Judge Vance ruled, and the case then went to
// Judge Crain). So each decision goes to the judge who signed the latest dispositive ruling on file in the case before
// the Fifth Circuit decided; without one, the latest written opinion; without one, the judge assigned. A report and
// recommendation and a magistrate judge's order on referral are passed over; a magistrate judge presiding by consent
// is the signer (`mj`). Counts only: a judge's row holds a handful of decisions.
const CA5_CLASSES = [['affirmed', 'Affirmed'], ['part', 'Affirmed in part'], ['reversed', 'Reversed or vacated'], ['dismissed', 'Appeal dismissed'], ['other', 'Other']];
const ca5Class = (d) => { const t = String(d || '').toLowerCase(); const aff = /affirm/.test(t); const rev = /revers|vacat/.test(t); return aff && rev ? 'part' : aff ? 'affirmed' : rev ? 'reversed' : /dismiss/.test(t) ? 'dismissed' : 'other'; };
let ca5Memo = null;
function ca5Rows() {
  const D = state.data; const A = (D.appeals || {}).appeals || [];
  if (ca5Memo && ca5Memo.src === A && ca5Memo.ops === D.opinions && ca5Memo.S === state.stats) return ca5Memo.rows;
  const MJ = new Map((((D.magistrates || {}).opinions) || []).map((r) => [r.case + '|' + r.doc, r]));
  const mags = new Set((((D.magistrates || {}).judges) || []).map((j) => j.code));
  const byCase = d3.group(D.opinions.filter((o) => A.some((a) => a.case === o.case)), (o) => o.case);
  const owner = caseIndex().owner;
  const rows = A.map((a) => {
    const cand = (byCase.get(a.case) || []).filter((o) => o.date < a.date && !Number(o.rr)).map((o) => { const m = MJ.get(o.case + '|' + o.doc); return { o, m }; })
      .filter(({ o, m }) => !m || Number(m.consent) || mags.has(o.judge)).sort((x, y) => x.o.date.localeCompare(y.o.date));
    const pick = cand.filter(({ o }) => Number(o.merits)).pop() || cand[cand.length - 1];
    const signer = pick ? (pick.m ? pick.m.mj : pick.o.judge) : owner.get(a.case) || '';
    return { ...a, cls: ca5Class(a.disposition), signer, mj: mags.has(signer), ruling: pick ? pick.o : null };
  });
  ca5Memo = { src: A, ops: D.opinions, S: state.stats, rows };
  return rows;
}
const ca5Since = () => d3.min(ca5Rows(), (a) => a.date) || '';
// "2 affirmed, 1 reversed or vacated, and 1 dismissed": the results in a list of decisions, in the order of CA5_CLASSES.
const CA5_WORDS = { affirmed: 'affirmed', part: 'affirmed in part', reversed: 'reversed or vacated', dismissed: 'dismissed', other: 'with another disposition or none read' };
const ca5Mix = (list) => joinAnd(CA5_CLASSES.map(([k]) => [k, list.filter((a) => a.cls === k).length]).filter(([, n]) => n).map(([k, n]) => fmt.int(n) + ' ' + CA5_WORDS[k]));
const ca5Count = (list) => Object.fromEntries(CA5_CLASSES.map(([k]) => [k, list.filter((a) => a.cls === k).length]));
TABLES['t-pend'] = { rows: () => pendingByJudge(), sort: { k: 'n', dir: -1 }, foot: [sumFoot], cols: [
  { k: 'name', label: 'Judge' },
  { k: 'n', label: 'Pending', f: fmt.int, num: true, sum: true, bar: true, title: 'Civil cases pending before the judge' },
  { k: 'acted', label: 'With the judge\'s action', f: fmt.int, num: true, sum: true, title: 'Pending cases with a written opinion the judge signed, an order since Sept. 17, 2026, or a hearing in the last 60 days on file' },
  { k: 'idle', label: 'Without', f: fmt.int, num: true, sum: true, title: 'Pending cases without any of those on file' },
  { k: 'hearings', label: 'With a hearing', f: fmt.int, num: true, sum: true, title: 'Pending cases with a hearing, conference, or trial day held in the last 60 days' },
  { k: 'new12', label: 'Filed in 12 months', f: fmt.int, num: true, sum: true, title: 'Filed or reopened in the last 12 months' },
  { k: 'old3', label: 'Over three years', f: fmt.int, num: true, sum: true, title: 'Filed or reopened more than three years ago' },
  { k: 'medAge', label: 'Median age, months', f: (v) => (v == null ? '—' : fmt.d1(v)), num: true },
  { k: 'awaiting', label: 'Motions awaiting', f: fmt.int, num: true, sum: true, title: 'Motions in the pending cases with no ruling matched to them' },
] };
TABLES['t-ca5'] = { rows: () => { const R = ca5Rows(); return judgesAlpha().map((j) => { const L = R.filter((a) => !a.mj && a.signer === j.code); return { code: j.code, name: j.name, n: L.length, ...ca5Count(L) }; }).filter((r) => r.n); },
  sort: { k: 'name', dir: 1 },
  get foot() {
    const R = ca5Rows(); const names = state.stats.names; const cell = (L) => (c) => (c.k === 'n' ? fmt.int(L.length) : fmt.int(ca5Count(L)[c.k] || 0));
    const mj = R.filter((a) => a.mj); const rest = R.filter((a) => !a.mj && !names[a.signer]); const out = [];
    if (mj.length) out.push(['Magistrate judges presiding by consent', cell(mj)]);
    if (rest.length) out.push(['Another judge, or a ruling not on file', cell(rest)]);
    out.push(['All decisions', cell(R)]);
    return out;
  },
  cols: [{ k: 'name', label: 'Judge' }, { k: 'n', label: 'Decisions', f: fmt.int, num: true, bar: true, title: 'Fifth Circuit decisions on appeal from a ruling the judge signed' },
    ...CA5_CLASSES.map(([k, label]) => ({ k, label, f: fmt.int, num: true }))] };
// The decisions themselves (Dec. 22, 2026), newest first: the case, the judge the decision is listed under, the ruling
// appealed with its link, and the Fifth Circuit's judgment.
function drawCa5List(R) {
  const box = $('ca5-list'); if (!box) return; const S = state.stats;
  const mags = Object.fromEntries((((state.data.magistrates || {}).judges) || []).map((j) => [j.code, j.short || j.name]));
  const rows = R.slice().sort((a, b) => b.date.localeCompare(a.date));
  box.replaceChildren(...(rows.length ? [el('table', { className: 't' }, el('thead', {}, el('tr', {}, ...['Decided', 'Case', 'Judge', 'Ruling appealed', 'Judgment'].map((h) => el('th', { textContent: h })))),
    el('tbody', {}, ...rows.map((a) => el('tr', {},
      el('td', { className: 'mono', textContent: fmtDate(a.date) }),
      el('td', { className: 'wrap' }, a.case ? el('a', { href: '#case/' + a.case, textContent: a.caption || a.case }) : (a.caption || ''), el('small', { className: 'dim', textContent: ' ' + [a.case, a.ca5 ? 'No. ' + a.ca5 : ''].filter(Boolean).join(' · ') })),
      el('td', {}, S.names[a.signer] ? el('a', { href: judgeHref(a.signer), textContent: S.names[a.signer] }) : a.mj ? (mags[a.signer] || a.signer) + ' (consent)' : el('span', { className: 'dim', textContent: '—' })),
      el('td', { className: 'wrap' }, a.ruling ? (a.ruling.pdf ? el('a', { href: a.ruling.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: (a.ruling.event || 'Ruling') + ', ' + fmtDate(a.ruling.date) }) : (a.ruling.event || 'Ruling') + ', ' + fmtDate(a.ruling.date)) : el('span', { className: 'dim', textContent: 'Not on file' })),
      el('td', {}, a.pdf ? el('a', { href: a.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: a.disposition || CA5_CLASSES.find(([k]) => k === a.cls)[1] }) : el('b', { textContent: a.disposition || CA5_CLASSES.find(([k]) => k === a.cls)[1] })))))) ] : []));
}
// The matters each judge reported pending past the Civil Justice Reform Act's marks (Dec. 22, 2026, in place of a table of
// counts that read zero for most judges): every motion and bench trial listed, and whether a written opinion in the case
// is on file from after the report's date.
function drawCjraList() {
  const C = cjraData(); const S = state.stats; const table = $('t-cjra');
  $('cjra-asof').textContent = C.period ? 'Civil Justice Reform Act report' : 'Report not read yet';
  if (!C.period) { table.replaceChildren(); return; }
  const cj = judgesAlpha().map((j) => cjraJudge(j.code) || {});
  const items = [...(C.motions || []).filter((r) => !r.part).map((r) => ({ ...r, what: r.motion })), ...(C.bench || []).map((r) => ({ ...r, what: 'Bench trial submitted' }))]
    .filter((r) => S.names[r.judge]);
  const later = (c) => S.allOpinions.filter((o) => o.case === c && o.date > C.period && !Number(o.rr)).sort((a, b) => b.date.localeCompare(a.date));
  const cases = [...new Set(items.map((r) => r.case))]; const ruled = cases.filter((c) => later(c).length).length;
  const nMo = d3.sum(cj, (r) => r.motions || 0); const nCases = d3.sum(cj, (r) => r.cases || 0);
  setHead('h-t-cjra', `As of ${fmtDate(C.period)}, the judges reported ${fmt.int(nMo)} motions pending more than six months and ${fmt.int(nCases)} civil cases pending more than three years; a written opinion dated after that day is on file in ${fmt.int(ruled)} of the ${fmt.int(cases.length)} cases with a reported motion.`);
  items.sort((a, b) => (S.names[a.judge] || '').localeCompare(S.names[b.judge] || '') || (a.deadline || '').localeCompare(b.deadline || ''));
  const titles = new Map(state.cases.map((c) => [c.case, c.title]));
  table.replaceChildren(el('thead', {}, el('tr', {}, ...['Judge', 'Case', 'Matter reported', 'Report deadline', 'Status reported', 'Written opinion since ' + fmtShort(C.period)].map((h) => el('th', { textContent: h })))),
    el('tbody', {}, ...items.map((r) => { const L = later(r.case);
      return el('tr', {},
        el('td', {}, el('a', { href: judgeHref(r.judge), textContent: S.names[r.judge] })),
        el('td', { className: 'wrap' }, el('a', { href: '#case/' + r.case, textContent: titles.get(r.case) || r.title || r.case }), el('small', { className: 'dim', textContent: ' ' + r.case })),
        el('td', { className: 'wrap', textContent: r.what || '' }),
        el('td', { className: 'mono', textContent: r.deadline ? fmtDate(r.deadline) : '—' }),
        el('td', { className: 'wrap', textContent: r.note || '' }),
        el('td', { className: 'wrap' }, L.length ? (L[0].pdf ? el('a', { href: L[0].pdf, target: '_blank', rel: 'noopener noreferrer', textContent: (L[0].event || 'Opinion') + ', ' + fmtShort(L[0].date) }) : (L[0].event || 'Opinion') + ', ' + fmtShort(L[0].date)) : el('span', { className: 'dim', textContent: 'None on file' })));
    })));
}
function jrankCalc(k0) {
  const S = state.stats;
  const active = activeByJudge(); const feedMo = (c) => S.motionsByJudge.find((r) => r.code === c) || { seen: 0, awaiting: 0 };
  const tr = idbAll().filter((r) => r.trial); const C = cjraData();
  const sinceO = sinceWhen(S.since.orders); const sinceP = sinceWhen(S.since.opinions);
  const defs = {
    perday: { what: 'the number of civil orders per working day', f: fmt.d1, get: (o, r) => ({ val: r.per_day, n: fmt.int(r.orders) + ' orders' }), cap: `Civil orders ${sinceO}, divided by the working days in that period.` },
    orders: { what: 'the number of civil orders', f: fmt.int, get: (o, r) => ({ val: r.orders }), cap: `Civil orders ${sinceO}.` },
    perweek: { what: 'the number of written opinions per week', f: fmt.d2, get: (o) => ({ val: o.per_week, n: fmt.int(o.district) + ' opinions' }), cap: `Written opinions ${sinceP}, leaving out magistrate judges' reports and recommendations, per five working days.` },
    merits: { what: 'the number of dispositive rulings per month', f: fmt.d2, get: (o) => ({ val: o.merits_month, n: fmt.int(o.merits) + ' rulings' }), cap: `Rule 12, Rule 56, and trial rulings ${sinceP}, per 21 working days.` },
    written: { what: 'the share of civil orders marked as written opinions', f: fmt.pct0, get: (o, r) => ({ val: r.written_share, n: 'of ' + fmt.int(r.orders) }), cap: `The share of each judge's civil orders ${sinceO} that the court marked for its Written Opinions Report.` },
    granted: { what: 'the share of motions granted in full', f: fmt.pct0, get: (o) => ({ val: o.motions.known ? o.motions.granted / o.motions.known : null, n: 'of ' + fmt.int(o.motions.known), few: o.motions.known < FEW }),
      cap: `Motion rulings the judge signed ${sinceP} with a known outcome. The Motions page gives the same figure for each kind of motion.`, href: (c) => hashFor('motions', { mo: { type: 'r12', who: c } }) },
    denied: { what: 'the share of motions denied', f: fmt.pct0, get: (o) => ({ val: o.motions.known ? o.motions.denied / o.motions.known : null, n: 'of ' + fmt.int(o.motions.known), few: o.motions.known < FEW }),
      cap: `Motion rulings the judge signed ${sinceP} with a known outcome.`, href: (c) => hashFor('motions', { mo: { type: 'r12', who: c } }) },
    days: { what: 'the median time from a motion\'s filing to the ruling', f: fmt.med, asc: true, get: (o) => ({ val: o.motions.nDays ? o.motions.medDays : null, n: 'n=' + fmt.int(o.motions.nDays), few: o.motions.nDays < FEW }),
      cap: 'Written opinions deciding a motion whose filing date is on file. Filing dates are on file for rulings since Sept. 2025. The shortest time is first.', unit: ' days' },
    pages: { what: 'the median length of a written opinion', f: fmt.med, get: (o) => ({ val: o.n_pages ? o.med_pages : null, n: 'n=' + fmt.int(o.n_pages), few: o.n_pages < FEW }), cap: `Written opinions ${sinceP} with a PDF on file.`, unit: ' pages' },
    pending: { what: 'the number of pending civil cases', f: fmt.int, get: (o) => ({ val: state.data.pending && state.data.pending.as_of ? pendingCount(o.code) : null }),
      cap: 'Civil cases pending before the judge today: the Federal Judicial Center\'s list of pending cases, with the cases filed and closed since. The 30 and 90 day switch does not change this figure.',
      href: (c) => judgeHref(c) + '?view=docket' },
    active: { what: 'the number of active civil cases', f: fmt.int, get: (o) => ({ val: active.get(o.code) || 0 }), cap: `Civil cases with a docket entry in the last ${ACTIVE_DAYS} days. The 30 and 90 day switch does not change this figure.` },
    awaiting: { what: 'the number of motions awaiting a ruling', f: fmt.int, get: (o) => ({ val: feedMo(o.code).awaiting, n: 'of ' + fmt.int(feedMo(o.code).seen) }),
      cap: 'Civil motions the court\'s feed has shown' + (S.motionsSince ? ' since ' + fmtDate(S.motionsSince) : '') + ' with no later order matched to them.', href: (c) => hashFor('motions', { mt: { judge: c, view: 'pending' }, mo: { type: 'pending' } }) },
    cjra: { what: 'the number of motions reported pending more than six months', f: fmt.int, get: (o) => ({ val: C.period ? (cjraJudge(o.code) || {}).motions || 0 : null }),
      cap: C.period ? `Each judge's own report under the Civil Justice Reform Act, as of ${fmtDate(C.period)}. The 30 and 90 day switch does not change this figure.` : 'The report has not been read yet.' },
    r12: { what: 'the share of Rule 12 motions granted in full', f: fmt.pct0, get: (o) => { const c = o.cats.r12; return { val: c.known ? c.granted / c.known : null, n: 'of ' + fmt.int(c.known), few: c.known < FEW }; },
      cap: `Rule 12 rulings the judge signed ${sinceP} with a known outcome.`, href: (c) => hashFor('motions', { mo: { type: 'r12', who: c } }) },
    r56: { what: 'the share of Rule 56 motions granted in full', f: fmt.pct0, get: (o) => { const c = o.cats.r56; return { val: c.known ? c.granted / c.known : null, n: 'of ' + fmt.int(c.known), few: c.known < FEW }; },
      cap: `Rule 56 rulings the judge signed ${sinceP} with a known outcome.`, href: (c) => hashFor('motions', { mo: { type: 'r56', who: c } }) },
    trials: { what: 'the number of trials in cases closed since 2020', f: fmt.int, get: (o) => ({ val: tr.filter((r) => r.judge === o.code).length }),
      cap: 'Jury and bench trials in closed civil cases, from the Federal Judicial Center\'s file, under the judge now assigned to the case. The 30 and 90 day switch does not change this figure.', href: (c) => hashFor('trials', { tr: { q: '', judge: c, view: 'closed' } }) },
  };
  const k = JRANKS.some(([x]) => x === k0) || ['r12', 'r56'].includes(k0) ? k0 : 'perday';
  const d = defs[k]; const ors = new Map(S.orders.map((r) => [r.code, r]));
  const rows = S.opinions.map((o) => ({ code: o.code, name: o.name, ...d.get(o, ors.get(o.code) || {}) }));
  const ranked = rows.filter((r) => !r.few && r.val != null && Number.isFinite(r.val)).sort((a, b) => (d.asc ? a.val - b.val : b.val - a.val) || a.name.localeCompare(b.name));
  ranked.forEach((r, i) => { r.rank = i && ranked[i - 1].val === r.val ? ranked[i - 1].rank : i + 1; });
  const rest = rows.filter((r) => !ranked.includes(r)).sort((a, b) => a.name.localeCompare(b.name));
  const f = (v) => (v == null ? '—' : d.f(v) + (d.unit || ''));
  const med = ranked.length ? median(ranked.map((r) => r.val)) : null;
  let head = '';
  if (ranked.length >= 2) { const a = ranked[0]; const z = ranked[ranked.length - 1];
    head = a.val === z.val ? `Every district judge has the same figure for ${d.what}: ${f(a.val)}.`
      : `Among the ${ranked.length} district judges${ranked.length < rows.length ? ' with enough rulings' : ''}, ${d.what} runs from ${f(a.val)} (Judge ${a.name}) to ${f(z.val)} (Judge ${z.name}); the median is ${f(med)}.`; }
  return { k, d, rows, ranked, rest, f, med, head, max: d3.max(rows, (r) => r.val || 0) || 1, share: ['written', 'granted', 'denied', 'r12', 'r56'].includes(k) };
}
// The judge dossier's fingerprint (Dec. 19, 2026): eight measures on which every district judge has a place, each with
// a short label for the strip chart, the words for the judge's place, and a clause for the dossier's opening sentence.
// lowFirst: the smallest figure takes first place (days to ruling).
const FINGERPRINT = [
  ['days', 'Median days to ruling', ['shortest', 'longest'], (v) => `takes a median of ${v} from a motion's filing to the ruling`],
  ['r12', 'Rule 12 granted in full', ['highest', 'lowest'], (v) => `grants ${v} of Rule 12 motions in full`],
  ['r56', 'Rule 56 granted in full', ['highest', 'lowest'], (v) => `grants ${v} of Rule 56 motions in full`],
  ['pages', 'Median opinion length', ['longest', 'shortest'], (v) => `writes opinions of a median ${v}`],
  ['perday', 'Civil orders per working day', ['highest', 'lowest'], (v) => `issues ${v} civil orders per working day`],
  ['perweek', 'Written opinions per week', ['highest', 'lowest'], (v) => `issues ${v} written opinions a week`],
  ['pending', 'Pending civil cases', ['most', 'fewest'], (v) => `has ${v} pending civil cases`],
  ['trials', 'Trials since 2020', ['most', 'fewest'], (v) => `has tried ${v} cases closed since 2020`],
];
// A judge's place on each fingerprint measure: [{key, label, value, text, place, rank, of, med, medText, few, rows,
// lowFirst, cap, href, say, z}]. rows feed the strip chart ({code, name, v, few}); z is how far the judge stands from
// the median judge, in places (0 at the median, 1 at either end), for picking the facts the dossier leads with. The
// case dossier reads the same function, so the two pages state the same place.
function judgePlaces(code) {
  return FINGERPRINT.map(([key, label, words, say]) => {
    const R = jrankCalc(key); const me = R.rows.find((r) => r.code === code) || {};
    const asc = !!R.d.asc; const n = R.ranked.length; const rank = me.rank || 0;
    const value = me.few || me.val == null ? null : me.val;
    const tiedN = rank ? R.ranked.filter((r) => r.rank === rank).length : 0;
    const first = rank === 1;
    // A place in the lower half reads from the bottom: "3rd lowest of 16 judges," not "14th highest."
    const fromEnd = rank ? n - (rank + tiedN - 1) + 1 : 0;
    const word = first ? words[0] : fromEnd === 1 ? words[1] : rank <= n / 2 ? ord(rank) + ' ' + words[0] : ord(fromEnd) + ' ' + words[1];
    const place = !rank || n < 3 ? '' : (tiedN > 1 ? 'tied for ' : '') + word + ' of ' + n + ' judges';
    const z = rank && n > 1 ? Math.abs((rank - 1) / (n - 1) - 0.5) * 2 : 0;
    return { key, label, value, text: value == null ? '—' : R.f(value), num: value == null ? '—' : R.d.f(value), unit: (R.d.unit || '').trim(), place, rank, of: n, med: R.med, medText: R.med == null ? '—' : R.f(R.med),
      few: !!me.few, count: me.n || '', lowFirst: asc, cap: R.d.cap, href: R.d.href ? R.d.href(code) : hashFor('judges', { view: 'ranked' }),
      say: value == null ? '' : say(R.f(value)), z, fmt: R.f,
      rows: R.rows.map((r) => ({ code: r.code, name: r.name, v: r.val == null || !Number.isFinite(r.val) ? null : r.val, few: !!r.few })) };
  });
}
function drawJudgeOrder() {
  const R = jrankCalc(state.rankBy); const { d, ranked, rest, f, med, max, share } = R;
  const pick = $('jr-by'); if (!pick.options.length) pick.append(...JRANKS.map(([v, l]) => new Option(l, v))); pick.value = R.k;
  const line = (r, pool) => {
    const tr = el('span', { className: 'sb-track' + (r.few ? ' few' : '') }); const top = share ? Math.max(max, 0.0001) : max;
    if (r.val) { const i = el('i'); i.style.width = Math.max(0, Math.min(100, (r.val / top) * 100)) + '%'; tr.append(i); }
    if (!pool && med) { const b = el('b'); b.style.left = Math.min(100, (med / top) * 100) + '%'; tr.append(b); }
    const row = el(pool ? 'div' : 'a', { className: 'rk-row' + (r.few ? ' few' : '') + (pool ? ' pool' : '') },
      el('span', { className: 'rk-n', textContent: pool ? '' : r.rank ? String(r.rank) : '—' }), el('span', { className: 'rk-name', textContent: pool ? 'Median judge' : r.name }),
      el('span', { className: 'rk-bar' }, tr), el('span', { className: 'rk-v' }, el('b', { textContent: f(r.val) }), r.n ? el('small', { textContent: r.n }) : null));
    if (!pool) row.href = d.href ? d.href(r.code) : judgeHref(r.code);
    row.dataset.tip = [(pool ? 'Median judge' : 'Judge ' + r.name) + ': ' + f(r.val), cap(d.what)].concat(r.rank ? [ord(r.rank) + ' of ' + ranked.length] : [], r.few ? ['Fewer than ' + FEW + ' rulings behind this figure'] : []).join('\n');
    return row;
  };
  $('jr-list').replaceChildren(...(med == null ? [] : [line({ val: med }, true)]), ...ranked.map((r) => line(r)),
    ...(rest.length ? [el('div', { className: 'rk-sep', textContent: rest.some((r) => r.few) ? 'Fewer than ' + FEW + ' rulings behind the figure' : 'No figure on file' })] : []), ...rest.map((r) => line(r)));
  $('jr-cap').textContent = d.cap;
  $('jr-n').textContent = d.asc ? 'lowest first' : 'highest first';
  const h = $('h-t-ranked'); if (R.head) setHead('h-t-ranked', R.head); else { h.classList.remove('finding'); if (h.firstChild && h.firstChild.nodeType === 3) h.firstChild.nodeValue = 'District judges in order'; }
}

export { CA5_CLASSES, FINGERPRINT, judgePlaces, ca5Mix, ca5Rows, ca5Since, ctStamp, drawCourt, drawHours, drawJudgeOrder, drawLive, findJudges, fitNav, gapText, jrankCalc, lastCheck, rateNote, renderJudges };
