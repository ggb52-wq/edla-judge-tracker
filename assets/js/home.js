import { $, ACTIVE_DAYS, DAYS_LONG, FEW, GROUPS, JRANKS, TABLES, VIEWS, activeByJudge, addDays, axisStyle, cap, category, css, ctToday, drawTable, el, emptyChart, findHref, fmt, fmtDate, fmtMonth, fmtShort, frame, groupedColumns, hashFor, hourClock, inkOn, isWorkday, iso, joinAnd, judgeHref, judgesAlpha, kpi, legendItem, medFoot, median, meritsOf, monthColumns, ocBar, ord, plural, sectionOf, setHead, sinceWhen, sparkline, state, sumFoot, tipHide, tipShow, todayIso, utc, writeHash } from './shared.js';
import { caseIndex, holidays } from './judge.js';
import { drawHomeMotions } from './motions.js';
import { TR_KIND, TR_RANK, cjraData, cjraJudge, fmtDays, idbAll, stackCols, trData, trialStatus } from './trials.js';
import { actItems, activity } from './activity.js';
import { caseHref, caseNumLink, drawHomeCases } from './cases.js';
import { noticeItem, noticeRows, yearTag } from './notices.js';
import { magOf } from './magistrates.js';
function renderJudges() {
  const S = state.stats; const T = S.totals;
  document.title = 'EDLA Analyzer · Judges of the Eastern District of Louisiana';
  $('court-kpis').replaceChildren(
    kpi({ label: 'Written opinions', value: fmt.int(T.opinions), sub: 'since ' + fmtDate(S.since.opinions), href: findHref({}) }),
    kpi({ label: 'Dispositive rulings', value: fmt.int(T.merits), sub: 'Rule 12, Rule 56, and trial rulings', href: findHref({ type: 'merits' }) }),
    kpi({ label: 'Civil orders', value: fmt.int(T.orders), sub: 'since ' + fmtDate(S.since.orders), href: hashFor('judges', { view: 'orders' }) }),
    kpi({ label: 'Current through', value: fmtShort(S.through), sub: (S.opThrough < S.through ? 'opinions ' + fmtShort(S.opThrough) + ' · ' : '') + lastRunText(), href: '#log' }),
  );
  // The court chart, the motion strip, and the side panels move to Today (today.js); the index draws the grid and
  // the tables for all judges.
  drawHomeCases();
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
// Orders per working day stop at the last complete day (compute(), rateThrough); these say so while a later day's orders are in the totals.
function rateText() {
  const S = state.stats;
  return S.rateThrough < S.through ? ` Orders per working day run through ${fmtDate(S.rateThrough)}. Orders entered since that day are in the totals.` : '';
}
const rateNote = (S) => (S.rateThrough < S.through ? '; orders per working day through ' + fmtDate(S.rateThrough) : '');
// The chart at the top of Home: civil orders per working day, a trailing five-working-day average. The bold line is
// the average judge; behind it, faintly, one line per judge. The judge nearest the pointer lights up and opens on click.
function drawHero() {
  const S = state.stats; const D = state.data; const H = holidays(); const judges = judgesAlpha();
  const days = []; for (let d = S.since.orders; d <= S.rateThrough; d = addDays(d, 1)) if (isWorkday(d, H) && !S.feedGap.has(d)) days.push(d);
  const win = Math.max(1, Math.min(5, Math.floor(days.length / 4)));
  const bench = Object.fromEntries(D.judges.map((j) => [j.code, j.bench_start || '']));
  const at = new Map(days.map((d, i) => [d, i])); const counts = Object.fromEntries(judges.map((j) => [j.code, new Array(days.length).fill(0)]));
  D.orders.forEach((o) => { const i = at.get(o.date); if (i != null && counts[o.judge] && o.date >= bench[o.judge]) counts[o.judge][i] += 1; });
  const roll = (a, code) => a.map((_, i) => { if (i < win - 1 || days[i - win + 1] < bench[code]) return null; let t = 0; for (let k = i - win + 1; k <= i; k += 1) t += a[k]; return t / win; });
  const series = judges.map((j) => ({ code: j.code, name: j.name, v: roll(counts[j.code], j.code) }));
  const avg = days.map((_, i) => { const v = series.map((q) => q.v[i]).filter((x) => x != null); return v.length ? d3.mean(v) : null; });
  const mean = d3.mean(S.orders, (r) => r.per_day) || 0;
  $('hero-num').textContent = fmt.d1(mean); $('hero-num-l').textContent = 'per working day, average judge';
  setHead('h-hero', cap(sinceWhen(S.since.orders)) + ', the average district judge has issued ' + fmt.d1(mean) + ' civil orders per working day.');
  $('hero-sub').textContent = `The ${judges.length} judges issued ${fmt.int(S.totals.orders)} civil orders in all. Each gray line is one judge's ${win > 1 ? win + '-working-day average' : 'daily count'}.` + rateText() + (gapText() ? ' ' + gapText() : '');
  $('hero-legend').replaceChildren(legendItem('var(--judge)', 'Average judge', 'line'), legendItem('var(--ink-3)', 'Each judge', 'line'));
  const box = $('hero-chart'); const first = win - 1;
  if (days.length - first < 3) { emptyChart(box, 200, 'Not enough working days in this period'); return; }
  const W0 = Math.max(300, Math.floor(box.clientWidth || 900)); const Hh = W0 < 620 ? 220 : 320; const m = { t: 18, r: W0 < 620 ? 14 : 118, b: 28, l: 34 };
  const { svg, W } = frame(box, Hh, 'Civil orders per working day since ' + fmtDate(S.since.orders) + ': the average judge and each of ' + judges.length + ' judges');
  const x = d3.scaleLinear([first, days.length - 1], [m.l, W - m.r]);
  const y = d3.scaleLinear([0, (d3.max(series, (q) => d3.max(q.v)) || 1) * 1.04], [Hh - m.b, m.t]).nice(5);
  const grad = svg.append('defs').append('linearGradient').attr('id', 'hero-grad').attr('x1', 0).attr('x2', 0).attr('y1', 0).attr('y2', 1);
  grad.append('stop').attr('offset', '0%').style('stop-color', 'var(--judge)').attr('stop-opacity', 0.32);
  grad.append('stop').attr('offset', '100%').style('stop-color', 'var(--judge)').attr('stop-opacity', 0);
  svg.append('g').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(5).tickSize(-(W - m.l - m.r)).tickPadding(8).tickFormat(d3.format('~g'))).call(axisStyle);
  const mondays = days.map((d, i) => ({ d, i })).filter((q) => q.i >= first && (q.i === 0 || utc(q.d).getUTCDay() < utc(days[q.i - 1]).getUTCDay()));
  const every = Math.max(1, Math.ceil(mondays.length / Math.max(2, Math.floor((W - m.l - m.r) / 84))));
  mondays.filter((_, k) => k % every === 0).forEach((q) => { svg.append('text').attr('x', x(q.i)).attr('y', Hh - 8).attr('text-anchor', 'middle').text(fmtShort(q.d)); });
  const line = d3.line().defined((v) => v != null).x((_, i) => x(i)).y((v) => y(v)).curve(d3.curveMonotoneX);
  const area = d3.area().defined((v) => v != null).x((_, i) => x(i)).y0(y(0)).y1((v) => y(v)).curve(d3.curveMonotoneX);
  svg.append('path').attr('class', 'hero-area').attr('d', area(avg)).attr('fill', 'url(#hero-grad)');
  const jg = svg.append('g').attr('class', 'hero-judges');
  const paths = new Map(series.map((q) => [q.code, jg.append('path').attr('class', 'hero-j').attr('d', line(q.v))]));
  svg.append('path').attr('class', 'hero-avg').attr('d', line(avg));
  const lastI = days.length - 1; const endY = y(avg[lastI]);
  svg.append('circle').attr('class', 'hero-end').attr('cx', x(lastI)).attr('cy', endY).attr('r', 4.5);
  const wide = m.r > 60;
  if (wide) { svg.append('text').attr('class', 'hero-lbl').attr('x', x(lastI) + 12).attr('y', endY - 2).text('Average judge'); svg.append('text').attr('class', 'hero-val').attr('x', x(lastI) + 12).attr('y', endY + 13).text(fmt.d1(avg[lastI]) + ' a day'); }
  const rule = svg.append('line').attr('class', 'hero-rule').attr('y1', m.t).attr('y2', Hh - m.b).attr('opacity', 0);
  const dot = svg.append('circle').attr('class', 'hero-dot').attr('r', 4).attr('opacity', 0);
  const tag = svg.append('text').attr('class', 'hero-tag').attr('opacity', 0);
  let cur = '';
  const clear = () => { cur = ''; jg.classed('has-on', false); paths.forEach((pth) => pth.classed('on', false)); rule.attr('opacity', 0); dot.attr('opacity', 0); tag.attr('opacity', 0); tipHide(); };
  svg.append('rect').attr('x', m.l).attr('y', m.t).attr('width', W - m.l - m.r).attr('height', Hh - m.t - m.b).attr('fill', 'transparent').style('cursor', 'pointer')
    .on('pointermove', (e) => {
      const [px, py] = d3.pointer(e); const i = Math.max(first, Math.min(lastI, Math.round(x.invert(px))));
      const near = series.filter((q) => q.v[i] != null).reduce((b, q) => (!b || Math.abs(y(q.v[i]) - py) < Math.abs(y(b.v[i]) - py) ? q : b), null);
      if (!near) return;
      if (near.code !== cur) { cur = near.code; jg.classed('has-on', true); paths.forEach((pth, code) => pth.classed('on', code === cur)); paths.get(cur).raise(); }
      rule.attr('x1', x(i)).attr('x2', x(i)).attr('opacity', 1); dot.attr('cx', x(i)).attr('cy', y(near.v[i])).attr('opacity', 1);
      const right = x(i) < W - m.r - 110;
      tag.attr('x', x(i) + (right ? 9 : -9)).attr('y', y(near.v[i]) - 9).attr('text-anchor', right ? 'start' : 'end').attr('opacity', 1).text('Judge ' + near.name);
      tipShow([(win > 1 ? win + ' working days to ' : '') + fmtDate(days[i]), { color: 'var(--judge)', value: fmt.d1(avg[i]), label: 'average judge' }, { color: 'var(--ink)', value: fmt.d1(near.v[i]), label: 'Judge ' + near.name }, 'Click to open Judge ' + near.name], e.clientX, e.clientY);
    })
    .on('pointerleave', clear)
    .on('click', () => { if (cur) location.hash = judgeHref(cur); });
}
// One card per judge: name and section, written opinions by month for the last 12 months (merits rulings and the
// rest), three figures, and the latest opinion. Every chart shares one scale, so a bar's height means the same count
// on every card.
// The judges index (redesign, Dec. 19, 2026): one compact tile per judge, alphabetical or in order on any measure
// of the "Judges in order" view. Each tile: name, section, written opinions by month for 12 months (dispositive rulings
// blue), and three figures; ordered by a measure, the tile leads with the judge's figure and place on it.
const JX_FIGS = ['days', 'r12', 'perday'];
const JX_LABEL = { days: 'days to rule', r12: 'Rule 12 granted', perday: 'orders a day' };
let jxBy = '';
function drawJudgeCards() {
  const today = ctToday(); const judges = judgesAlpha();
  const months = d3.range(11, -1, -1).map((i) => { const d = utc(today.slice(0, 8) + '01'); d.setUTCMonth(d.getUTCMonth() - i); return iso(d).slice(0, 7); });
  const ops = state.data.opinions.filter((o) => !Number(o.rr) && o.date.slice(0, 7) >= months[0]);
  const byMonth = d3.rollup(ops, (v) => ({ n: v.length, merits: v.filter((o) => category(o) !== 'other').length }), (o) => o.judge, (o) => o.date.slice(0, 7));
  const top = d3.max([...byMonth.values()].flatMap((m) => [...m.values()].map((x) => x.n))) || 1;
  const fullName = (code) => ((state.pages[code] || {}).title || '').replace(/^The Honorable\s+/i, '').replace(/,\s*Chief Judge$/i, '');
  const sel = $('jx-by');
  if (!sel.options.length) { sel.append(new Option('Name', ''), ...[['r12', 'Rule 12 motions granted in full'], ['r56', 'Rule 56 motions granted in full'], ...JRANKS].map(([v, l]) => new Option(l, v)));
    sel.addEventListener('change', () => { jxBy = sel.value; drawJudgeCards(); }); }
  sel.value = jxBy;
  const calc = Object.fromEntries([...new Set([...JX_FIGS, jxBy].filter(Boolean))].map((k) => [k, jrankCalc(k)]));
  const figOf = (k, code) => { const R = calc[k]; const r = R.rows.find((x) => x.code === code) || {}; return { R, r, text: r.few || r.val == null ? null : R.f(r.val) }; };
  const spark = (code) => {
    const W = 120; const H = 34; const bw = W / 12; const m = byMonth.get(code) || new Map();
    const svg = d3.create('svg').attr('class', 'jx-spark').attr('viewBox', `0 0 ${W} ${H}`).attr('preserveAspectRatio', 'none').attr('aria-hidden', 'true');
    months.forEach((mo, i) => { const c = m.get(mo) || { n: 0, merits: 0 }; const h = (c.n / top) * (H - 2); const hm = (c.merits / top) * (H - 2);
      svg.append('rect').attr('x', i * bw + 1).attr('width', bw - 2).attr('y', H - h).attr('height', Math.max(0, h - hm));
      svg.append('rect').attr('class', 'm').attr('x', i * bw + 1).attr('width', bw - 2).attr('y', H - hm).attr('height', hm); });
    return svg.node();
  };
  let order = judges;
  if (jxBy) { const R = calc[jxBy]; const rank = new Map(R.ranked.map((r, i) => [r.code, i])); order = judges.slice().sort((x, y) => (rank.has(x.code) ? rank.get(x.code) : 99) - (rank.has(y.code) ? rank.get(y.code) : 99) || x.name.localeCompare(y.name)); }
  const tiles = order.map((j) => {
    const sec = sectionOf(j.code); const n12 = d3.sum([...(byMonth.get(j.code) || new Map()).values()], (x) => x.n);
    const lead = jxBy ? figOf(jxBy, j.code) : null;
    const corner = lead ? el('div', { className: 'jx-rank' }, el('b', { textContent: lead.text == null ? '—' : lead.text }), el('small', { textContent: lead.r.rank ? ord(lead.r.rank) + ' of ' + lead.R.ranked.length : 'Too few' }))
      : sec ? el('span', { className: 'jx-sec', title: 'Section ' + sec, textContent: sec }) : null;
    const figs = JX_FIGS.map((k) => { const f = figOf(k, j.code); return el('div', { className: 'jx-fig' + (k === jxBy ? ' on' : '') }, el('b', { className: f.text == null ? 'few' : '', textContent: f.text == null ? 'Too few' : f.text.replace(/ days$/, '') }), el('span', { textContent: JX_LABEL[k] })); });
    const card = el('a', { className: 'jcard jx', href: judgeHref(j.code), id: 'card-' + j.code },
      el('span', { className: 'jx-name', textContent: j.name }), corner, el('span', { className: 'jx-full', textContent: fullName(j.code) || 'Judge ' + j.name }),
      spark(j.code), el('div', { className: 'jx-figs' }, ...figs));
    card.dataset.tip = 'Judge ' + j.name + '\n' + plural(n12, 'written opinion') + ' in the last 12 months';
    card.dataset.code = j.code; card.dataset.find = (j.name + ' ' + fullName(j.code)).toLowerCase();
    return card;
  });
  $('cards').replaceChildren(...tiles);
  const R = jxBy ? calc[jxBy] : calc.days;
  $('jx-lede').textContent = R.head || '';
  $('jlegend').replaceChildren(legendItem('var(--judge)', 'Dispositive rulings'), legendItem('var(--judge-2)', 'Other written opinions, last 12 months'), el('a', { href: 'methodology.html#home', textContent: 'How we count' }));
  findJudges();
}
// "Find a judge" fades the cards that do not match.
function findJudges() {
  const q = $('jfind').value.trim().toLowerCase();
  $('cards').querySelectorAll('.jcard').forEach((c) => c.classList.toggle('miss', !!q && !c.dataset.find.includes(q)));
}
// The card under the pointer stays lit until the pointer reaches another card or leaves the grid, so crossing the
// gaps between cards never flashes the whole grid back to full brightness.
const spot = { code: '' };
function spotlight(card) {
  const grid = $('cards'); grid.querySelectorAll('.jcard.lit').forEach((c) => { if (c !== card) c.classList.remove('lit'); });
  if (card) card.classList.add('lit');
  grid.classList.toggle('spot', !!card); spot.code = card ? card.dataset.code : '';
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
function lastRunText() {
  const c = lastCheck();
  return c ? (c.stale ? 'last feed check ' : c.refused ? 'feed did not answer at ' : 'feed checked ') + c.stamp + ' CT' : '';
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
  { k: 'working_days', label: 'Working days', f: fmt.int, num: true, title: 'Weekdays other than court holidays, from the judge\'s first day on the bench' },
  { k: 'orders', label: 'Orders', f: fmt.int, num: true, bar: true, sum: true, title: 'Civil orders entered in the period' },
  { k: 'per_day', label: 'Per working day', f: fmt.d1, num: true, bar: true, title: 'Orders per working day' },
  { k: 'cases', label: 'Cases', f: fmt.int, num: true, sum: true, title: 'Distinct cases with at least one order' },
  { k: 'per_case', label: 'Per case', f: fmt.d1, num: true, title: 'Orders per case with orders' },
  { k: 'last10', label: 'Last 10 days', f: fmt.int, num: true, sum: true, title: 'Orders in the last 10 working days' },
  { k: 'text_orders', label: 'Text orders', f: fmt.int, num: true, sum: true, title: 'Orders whose docket event begins "Text Order"' },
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

// The tables for all judges, at the bottom of Home (the Court page until Nov. 10, 2026).
function drawCourt() {
  const S = state.stats; const v = state.view;
  $('court-nav').replaceChildren(...VIEWS.map(([k, label]) => { const a = el('a', { href: hashFor('judges', { view: k }), textContent: label }); if (k === v) a.setAttribute('aria-current', 'page');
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
    const C = cjraData();
    $('cjra-asof').textContent = C.period ? 'Civil Justice Reform Act report' : 'Report not read yet';
    const cj = judgesAlpha().map((j) => cjraJudge(j.code) || {});
    if (C.period) setHead('h-t-cjra', `As of ${fmtDate(C.period)}, the judges reported ${fmt.int(d3.sum(cj, (r) => r.motions || 0))} motions pending more than six months and ${fmt.int(d3.sum(cj, (r) => r.cases || 0))} civil cases pending more than three years.`);
    drawTable('t-cjra');
  } else if (v === 'ranked') {
    drawJudgeOrder();
  } else if (v === 'appeals') {
    const R = ca5Rows(); const from = ca5Since();
    $('ca5-n').textContent = R.length ? plural(R.length, 'decision') + ' on file' : 'None on file';
    if (R.length) setHead('h-t-ca5', `Since ${fmtDate(from)}, the Fifth Circuit has decided ${plural(R.length, 'civil appeal')} from this court: ${ca5Mix(R)}.`);
    $('t-ca5-note').textContent = R.length ? `Each decision is listed under the judge who signed the ruling appealed: the latest dispositive ruling on file in the case before the Fifth Circuit's decision, or the latest written opinion when the case does not have a dispositive ruling on file. The decisions on file begin on ${fmtDate(from)}. A judge's row holds few decisions, so the table gives counts and does not give a rate.` : 'The Fifth Circuit\'s opinions feed has not shown a civil decision from this court yet.';
    drawTable('t-ca5');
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
const ca5Who = (a) => { const S = state.stats; if (a.mj) { const m = magOf(a.signer); return 'Magistrate Judge ' + (m ? m.short : a.signer) + ', by consent'; } return S.names[a.signer] ? 'Judge ' + S.names[a.signer] : ''; };
const ca5Count = (list) => Object.fromEntries(CA5_CLASSES.map(([k]) => [k, list.filter((a) => a.cls === k).length]));
TABLES['t-ca5'] = { rows: () => { const R = ca5Rows(); return judgesAlpha().map((j) => { const L = R.filter((a) => !a.mj && a.signer === j.code); return { code: j.code, name: j.name, n: L.length, ...ca5Count(L) }; }); },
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
  ['active', 'Active cases', ['most', 'fewest'], (v) => `has ${v} active civil cases`],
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

function renderLog() {
  document.title = 'Update log · EDLA Analyzer';
  const runs = state.data.runs.slice().sort((a, b) => String(b.at).localeCompare(String(a.at))).slice(0, 80);
  const c = lastCheck();
  $('log-status').textContent = (c ? (c.stale ? `Last feed check ${c.stamp} CT (overdue). ` : c.refused ? `The court's feed did not answer the check at ${c.stamp} CT. ` : `Feed checked ${c.stamp} CT`
    + (c.rss ? ` (${plural(c.rss, 'item', 'items')})` : '') + '. ') : '')
    + `Counts through ${fmtDate(state.stats.through)}` + rateNote(state.stats) + (state.stats.opThrough < state.stats.through ? `; written opinions through ${fmtDate(state.stats.opThrough)}` : '')
    + (c && c.paused && c.paused > c.at ? `; CourtListener lookups paused until ${ctStamp(c.paused)} CT.` : '.') + (gapText() ? ' ' + gapText() : '');
  $('t-log').replaceChildren(el('thead', {}, el('tr', {}, ...['Run (Central)', 'Orders added', 'Opinions added', 'Note'].map((c, i) => el('th', { textContent: c, className: i === 1 || i === 2 ? 'r' : '' })))),
    el('tbody', {}, ...runs.map((r) => el('tr', {}, el('td', { className: 'mono', textContent: String(r.at).slice(0, 16).replace('T', ' ') }), el('td', { className: 'num', textContent: fmt.int(+r.orders_added || 0) }),
      el('td', { className: 'num', textContent: fmt.int(+r.opinions_added || 0) }), el('td', { className: 'wrap', textContent: r.note || '' })))));
}
// Home: civil trials under way or set, from the court's calendar and the feed. The Trials page has every trial.
function drawHomeTrials() {
  const S = state.stats; const today = todayIso();
  const live = trData().trials.map((t) => ({ t, st: trialStatus(t, today), first: (t.days || [])[0] || ((t.set_for || [])[0] || {}).date || '' }))
    .filter((x) => x.first && (x.st === 'underway' || x.st === 'set')).sort((a, b) => TR_RANK[a.st] - TR_RANK[b.st] || a.first.localeCompare(b.first)).slice(0, 5);
  $('home-trials').closest('.panel').hidden = !live.length;
  $('home-trials').replaceChildren(...live.map(({ t, st, first }) => el('li', {},
    el('span', { className: 'd', textContent: st === 'underway' ? 'Now' : fmtShort(first) }, st === 'underway' ? null : yearTag(first)),
    el('span', { className: 'h' }, el('span', { className: 'kind k-notice', textContent: (TR_KIND[t.kind] ? TR_KIND[t.kind] + ' trial' : 'Trial') }), el('a', { className: 'nt', href: caseHref(t.case), textContent: t.title || t.case })),
    el('span', { className: 'c', textContent: [(t.days || []).length ? fmtDays(t.days) : 'Set for ' + fmtDate(t.set_for[0].date), S.names[t.judge] ? 'Judge ' + S.names[t.judge] : '', t.room ? 'Courtroom ' + t.room : ''].filter(Boolean).join(' · ') }))));
}
function drawHomeNotices() {
  const rows = noticeRows().filter((r) => r.date >= addDays(ctToday(), -90)).slice(0, 5);
  $('home-notices').closest('.panel').hidden = !rows.length;
  $('home-notices').replaceChildren(...rows.map(noticeItem));
}
function renderNotices() {
  document.title = 'Court notices · EDLA Analyzer';
  const N = state.data.notices || {}; const A = (state.data.appeals || {}).appeals || [];
  $('nt-news').replaceChildren(...((N.news || []).length ? N.news.slice(0, 30).map((n) => noticeItem({ date: n.date, kind: 'News', title: n.title, url: n.url, sub: n.summary, fresh: n.first_seen }))
    : [el('li', {}, el('span', { className: 'empty', textContent: 'The court\'s news feed has not been read yet.' }))]));
  // General Orders: a column per year, then each category newest first, the latest six shown until opened.
  const orders = (N.orders || []).filter((o) => /^\d{4}-/.test(o.date || ''));
  const yNow = +todayIso().slice(0, 4); const y0 = yNow - 15;
  const ybins = d3.range(y0, yNow + 1).map((y) => (y === y0 ? '≤’' + String(y).slice(2) : '’' + String(y).slice(2)));
  const ycount = ybins.map(() => 0); orders.forEach((o) => { ycount[Math.max(0, +o.date.slice(0, 4) - y0)] += 1; });
  if (orders.length) stackCols($('c-nt-years'), { bins: ybins, jury: ycount, single: 'var(--judge)', noun: 'General Orders', H: 132, label: 'General Orders on the court\'s page, by year issued' });
  $('c-nt-years').closest('.pb').hidden = !orders.length;
  $('nt-years-n').textContent = orders.length ? plural(orders.length, 'order') + ' on the court\'s page' : '';
  if (orders.length) { const yi = ycount.indexOf(d3.max(ycount)); setHead('nt-h-years', `The court's page lists ${fmt.int(orders.length)} General Orders; the most in one year was ${fmt.int(ycount[yi])}, in ${y0 + yi}${yi === 0 ? ' or earlier' : ''}.`); }
  const open = state.ntOpen || (state.ntOpen = new Set());
  const groups = d3.groups(N.orders || [], (o) => o.category).map(([cat, list]) => [cat, list.slice().sort((x, y) => (y.date || '').localeCompare(x.date || ''))])
    .sort((x, y) => ((y[1][0] || {}).date || '').localeCompare((x[1][0] || {}).date || ''));
  $('nt-orders').replaceChildren(...(groups.length ? groups.flatMap(([cat, list]) => { const all = open.has(cat) || list.length <= 7;
    return [el('li', { className: 'grp' }, el('span', { textContent: cat || 'General orders' }), el('span', { className: 'n', textContent: plural(list.length, 'order') + (list[0] && list[0].date ? ' · latest ' + fmtDate(list[0].date) : '') })),
      ...(all ? list : list.slice(0, 6)).map((o) => noticeItem({ date: o.date, kind: 'Order', title: o.title, url: o.url, fresh: o.first_seen })),
      all ? null : el('li', { className: 'more' }, el('button', { type: 'button', className: 'linklike', textContent: 'Show all ' + fmt.int(list.length) + ' in ' + (cat || 'General orders'), onclick: () => { open.add(cat); renderNotices(); } }))].filter(Boolean); })
    : [el('li', {}, el('span', { className: 'empty', textContent: 'The General Orders page has not been read yet.' }))]));
  $('nt-appeals').replaceChildren(...(A.length ? ca5Rows().slice().sort((a, b) => b.date.localeCompare(a.date)).map((a) => el('li', {}, el('span', { className: 'd', textContent: fmtShort(a.date) }, yearTag(a.date)),
    el('span', { className: 'h' }, el('b', { textContent: a.disposition || 'Decided' }), el('a', { className: 'nt', href: a.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: a.caption + ' ↗' })),
    el('span', { className: 'c' }, 'Fifth Circuit No. ' + a.ca5 + ' · ' + (a.kind || 'Opinion') + ' · from ', caseNumLink(a.case, '', 'case'), ca5Who(a) ? ' · ' + ca5Who(a) : '')))
    : [el('li', {}, el('span', { className: 'empty', textContent: 'None yet.' }))]));
  if (A.length) setHead('h-nt-ap', `The Fifth Circuit has decided ${plural(A.length, 'civil appeal')} from this court since ${fmtDate(ca5Since())}: ${ca5Mix(ca5Rows())}.`);
  $('nt-checked').textContent = N.checked ? 'Court pages read ' + ctStamp(N.checked) + ' CT' : '';
}

export { FINGERPRINT, judgePlaces, ca5Mix, ca5Rows, ca5Since, ctStamp, drawCourt, drawHours, drawJudgeOrder, drawLive, findJudges, fitNav, gapText, jrankCalc, lastCheck, rateNote, renderJudges, renderLog, renderNotices, spotlight };
