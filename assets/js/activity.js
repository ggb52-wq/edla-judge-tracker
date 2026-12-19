import { $, ACT_KINDS, MCATS, RELIEF_RE, addDays, dayColumns, el, emptyChart, fmt, fmtDate, hourClock, judgeHref, judgesAlpha, legendItem, linkKind, outcomePill, plural, setHead, splitEvents, state, utc, writeHash } from './shared.js';
import { gapText, lastCheck } from './home.js';
import { hourHeat } from './judge.js';
import { caseNumLink } from './cases.js';
// ------------------------------------------------------------ docket activity: the court's feed, cleaned up
// Rows come from data/feed.json (every civil entry the RSS feed showed) merged with the orders, written opinions, and
// motions already on file, so the page has history from before the feed was kept and opinions carry their links.
const ACT_DAYS = 14;
const ACT_LABEL = { opinion: 'Opinion', order: 'Order', motion: 'Motion', newcase: 'New case', hearing: 'Hearing', filing: 'Filing' };
const ORDER_PREFIXES = ['order', 'text order', 'scheduling order', 'judgment', 'set hearings', 'set/reset', '~util', 'terminate hearings', 'terminate deadlines',
  'case transferred out', 'report and recommendations', 'pauper order', 'contempt order', 'certificate of appealability'];
// "Judgment on the Pleadings" alone is the feed's name for the motion, not a judgment.
const isOrderEvent = (t) => splitEvents(t).some((e) => !/^judgment on the pleadings/i.test(e) && ORDER_PREFIXES.some((p) => e.toLowerCase().startsWith(p)));
const isMotionEvent = (t) => (/^(?:[\w./-]+\s){0,2}motion\s+(?:to|for|in)\b/i.test(t || '') || splitEvents(t).some((e) => RELIEF_RE.test(e)))
  && !/order|judgment entered|^(?:response|reply|opposition|notice|memorand)/i.test(t || '');  // as NOT_MOTION_RE in scripts/update.py
const KIND_LABEL = { ...Object.fromEntries(MCATS), r12: 'motions to dismiss and other Rule 12 motions', r56: 'summary judgment motions', discovery: 'discovery motions',
  daubert: 'Daubert and expert motions', limine: 'motions in limine', injunction: 'injunction and TRO motions', remand: 'motions to remand', reconsideration: 'motions for reconsideration',
  stay: 'motions to stay', arbitration: 'motions concerning arbitration', default: 'default judgment motions', fees: 'attorney fee motions', procedural: 'scheduling and procedural motions', othermotion: 'other motions' };
const cleanEvent = (t) => splitEvents(t).map((e) => e.replace(/\s*~Util\s*-\s*/gi, ' · ').replace(/^ · /, '')).join(' · ') || 'Docket entry';
const actKind = (r) => (r.opinion ? 'opinion' : r.isOrder || isOrderEvent(r.event) ? 'order' : isMotionEvent(r.event) ? 'motion'
  : /^(?:(?:verified|class action|amended)\s+)?complaint\b|^notice of removal|^petition\b/i.test(r.event || '') && !/amended/i.test(r.event || '') ? 'newcase'
    : /hearing|conference|\btrial\b|minute entry|oral argument/i.test(r.event || '') ? 'hearing' : 'filing');  // not "Proposed Pretrial Order"
let actCache = null; function resetActCache() { actCache = null; }

// Docket entries from every source, merged: the feed, orders, written opinions (with their outcome and links), and
// motions. keep(row) picks the rows (by date for the Activity page, by case for a case page).
const unEntity = (t) => (t && t.includes('&') ? new DOMParser().parseFromString(t, 'text/html').documentElement.textContent : t);
function mergeEntries(keep) {
  const D = state.data; const S = state.stats; const feed = D.feed || [];
  const rows = new Map();
  const keyOf = (r) => (r.doc ? r.case + '|' + r.doc : r.case + '||' + r.event + '|' + r.date + (r.time || ''));
  feed.forEach((f) => {
    const r = { date: f.at.slice(0, 10), time: f.notime ? '' : f.at.slice(11, 16), case: f.case, doc: f.doc, event: f.event, title: unEntity(f.title), judge: f.judge, feed: true };
    if (!keep(r)) return;
    // The feed lists each event of a docket entry as its own item ("Status Conference", then "Order on Motion ..."
    // for doc 380); they are one entry here, its events joined as CM/ECF joins them.
    const prev = rows.get(keyOf(r));
    if (!prev) rows.set(keyOf(r), r);
    else if (r.doc && r.event && !splitEvents(prev.event).includes(r.event)) prev.event = prev.event ? prev.event + ' AND ' + r.event : r.event;
  });
  D.orders.forEach((o) => {
    if (!keep(o)) return;
    const r = rows.get(keyOf(o));
    if (r) { r.isOrder = true; r.judge = r.judge || o.judge; r.title = r.title || o.title; if (!r.time && o.time) r.time = o.time; }
    else rows.set(keyOf(o), { date: o.date, time: o.time || '', case: o.case, doc: o.doc, event: o.event, title: o.title, judge: o.judge, isOrder: true });
  });
  const full = new Map(S.allOpinions.map((o) => [o.case + '|' + o.doc, o]));
  D.opinions.forEach((o) => {
    if (!keep(o)) return;
    const op = full.get(o.case + '|' + o.doc) || o; const r = rows.get(keyOf(o));
    if (r) { r.opinion = op; r.judge = r.judge || o.judge; } else rows.set(keyOf(o), { date: o.date, time: '', case: o.case, doc: o.doc, event: o.event, title: o.title, judge: o.judge, opinion: op });
  });
  (D.motions || []).forEach((m) => {
    if (keep(m) && !rows.has(keyOf(m))) rows.set(keyOf(m), { date: m.date, time: m.time || '', case: m.case, doc: m.doc, event: m.event, title: m.title, judge: m.judge });
  });
  const caseJudge = new Map(state.cases.map((c) => [c.case, c.judge]));
  return [...rows.values()].map((r) => ({ ...r, judge: r.judge || caseJudge.get(r.case) || '', kind: actKind(r),
    lt: (r.case + ' ' + (r.title || '') + ' ' + (r.event || '')).toLowerCase() }))
    .sort((a, b) => (b.date + (b.time || '00:00') + b.case + b.doc.padStart(6, '0')).localeCompare(a.date + (a.time || '00:00') + a.case + a.doc.padStart(6, '0')));
}
function activity() {
  const D = state.data; const S = state.stats; const feed = D.feed || [];
  if (actCache && actCache.stats === S && actCache.feed === feed) return actCache;
  const latest = [feed.length ? feed[0].at.slice(0, 10) : '', ...D.orders.map((o) => o.date), ...D.opinions.map((o) => o.date), ...(D.motions || []).map((m) => m.date)].reduce((a, b) => (b > a ? b : a), '');
  const floor = addDays(latest, 1 - ACT_DAYS);
  const out = mergeEntries((r) => r.date >= floor);
  const feedStart = feed.length ? feed[feed.length - 1].at.slice(0, 10) : '';
  actCache = { stats: S, feed, rows: out, latest, floor, feedStart };
  return actCache;
}
function actRowsEl(rows, opts = {}) {
  if (!rows.length) return [el('li', { className: 'none' }, el('span', { className: 'empty', textContent: opts.empty || 'No docket activity matches.' }))];
  const S = state.stats;
  return rows.map((r) => {
    const ev = el('span', { className: 'ev', textContent: cleanEvent(r.event) });
    if (r.opinion) { const p = outcomePill(r.opinion); if (p) ev.append(p); }
    const pdf = r.opinion && linkKind(r.opinion) === 'pdf' ? el('a', { className: 'tag', href: r.opinion.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF', title: 'Open the opinion (PDF)' }) : null;
    return el('li', {},
      el('span', { className: 'tm', textContent: opts.dates ? r.date.slice(5, 7) + '/' + r.date.slice(8, 10) + (r.time ? ' ' + r.time : '') : (r.time || '—'), title: fmtDate(r.date) }),
      el('span', { className: 'kind k-' + r.kind, textContent: ACT_LABEL[r.kind] }),
      ev, el('span', { className: 'cs' }, opts.noCase ? el('span', { className: 'docn', textContent: r.doc ? 'doc ' + r.doc : '' }) : caseNumLink(r.case, r.doc), pdf),
      opts.noCase ? null : el('span', { className: 'nm', textContent: r.title || '', title: r.title || '' }),
      opts.noCase ? null : el('span', { className: 'jg' }, S.names[r.judge] ? el('a', { href: judgeHref(r.judge), textContent: S.names[r.judge] }) : el('span', { className: 'dim', textContent: r.judge || '—', title: r.judge ? 'Not one of the 16 district judges the site covers' : 'Judge not yet known' })));
  });
}
function actFilter(A) {
  const F = state.act; const q = F.q.trim().toLowerCase(); const from = addDays(A.latest, 1 - Number(F.days));
  return A.rows.filter((r) => r.date >= from && (!F.judge || r.judge === F.judge) && (!q || q.split(/\s+/).every((w) => r.lt.includes(w))));
}
// The Activity page's two charts follow its search, judge, and range: entries by day (the picked kind in blue, or
// orders and opinions when none is picked) and entries by weekday and hour of entry.
function drawActCharts(base, F) {
  $('act-charts').hidden = !base.length; if (!base.length) return;
  const lead = F.kind ? (r) => r.kind === F.kind : (r) => r.kind === 'order' || r.kind === 'opinion';
  const leadLabel = F.kind ? ACT_KINDS.find(([k]) => k === F.kind)[1] : 'Orders and opinions';
  const by = d3.rollup(base, (v) => ({ lead: v.filter(lead).length, rest: v.filter((r) => !lead(r)).length }), (r) => r.date);
  const first = d3.min(base, (r) => r.date); const last = d3.max(base, (r) => r.date); const days = [];
  for (let d = first; d <= last; d = addDays(d, 1)) { const w = utc(d).getUTCDay(); if ((w > 0 && w < 6) || by.has(d)) days.push({ date: d, v: by.get(d) || {} }); }
  $('act-legend').replaceChildren(legendItem('var(--judge)', leadLabel), legendItem('var(--court)', F.kind ? 'Other entries' : 'Motions and other filings'));
  dayColumns($('c-act-days'), { rows: days, keys: [{ k: 'lead', label: leadLabel, color: 'var(--judge)' }, { k: 'rest', label: F.kind ? 'Other entries' : 'Motions and other filings', color: 'var(--court)' }],
    unit: 'entry', units: 'entries', label: 'Civil docket entries by day' });
  const nk = (x) => base.filter((r) => r.kind === x).length;
  setHead('h-act-charts', `The feed shows ${fmt.int(base.length)} docket entries in this range: ${fmt.int(nk('order'))} orders, ${fmt.int(nk('opinion'))} opinions, and ${fmt.int(nk('motion'))} motions.`);
  const dayTot = (d) => (by.get(d) ? by.get(d).lead + by.get(d).rest : 0); const pkAct = days.map((d) => d.date).reduce((a, b) => (dayTot(b) > dayTot(a) ? b : a));
  setHead('act-h-days', `The most entries in one day: ${fmt.int(dayTot(pkAct))}, on ${d3.utcFormat('%A')(utc(pkAct))}, ${fmtDate(pkAct)}.`);
  const timed = base.filter((r) => (!F.kind || r.kind === F.kind) && /^\d\d:\d\d/.test(r.time || ''));
  if (timed.length) { const hc = d3.rollup(timed, (v) => v.length, (r) => +r.time.slice(0, 2)); const [hh, hn] = [...hc].reduce((a, b) => (b[1] > a[1] ? b : a));
    setHead('act-h-hours', `Entries are docketed most often at ${hourClock(hh)} Central: ${fmt.pct0(hn / timed.length)} of the ${fmt.int(timed.length)} entries with a time.`); }
  if (timed.length) hourHeat($('c-act-hours'), { rows: timed, courtShare: [], label: 'Civil docket entries by weekday and hour of entry (Central)', noun: 'entry', nouns: 'entries' });
  else emptyChart($('c-act-hours'), 120, 'No timed entries in this range');
  $('act-hours-n').textContent = plural(timed.length, 'timed entry', 'timed entries') + (F.kind ? ' · ' + ACT_KINDS.find(([k]) => k === F.kind)[1].toLowerCase() : '');
}
function renderActivity() {
  const S = state.stats; const A = activity(); const F = state.act;
  document.title = 'Docket activity · EDLA Analyzer';
  const js = $('act-judge'); if (js.options.length < 2) js.append(new Option('All judges', ''), ...judgesAlpha().map((j) => new Option(j.name, j.code)));
  js.value = F.judge; $('act-days').value = F.days; if ($('act-q').value !== F.q) $('act-q').value = F.q;
  const base = actFilter(A);
  const counts = Object.fromEntries(ACT_KINDS.map(([k]) => [k, base.filter((r) => r.kind === k).length]));
  $('act-kinds').replaceChildren(...[['', 'All', base.length], ...ACT_KINDS.map(([k, l]) => [k, l, counts[k]])].map(([k, l, n]) => {
    const b = el('button', { type: 'button', className: 'quick' }, l, el('b', { textContent: fmt.int(n) }));
    b.setAttribute('aria-pressed', String(F.kind === k));
    b.addEventListener('click', () => { Object.assign(state.act, { kind: k, limit: 300 }); renderActivity(); writeHash(); });
    return b;
  }));
  drawActCharts(base, F);
  const rows = base.filter((r) => !F.kind || r.kind === F.kind);
  const shown = rows.slice(0, F.limit);
  const list = [];
  let day = '';
  const perDay = d3.rollup(rows, (v) => v.length, (r) => r.date);
  shown.forEach((r) => {
    if (r.date !== day) { day = r.date; list.push(el('li', { className: 'day' }, d3.utcFormat('%A, %B %-d')(utc(day)), el('span', { textContent: plural(perDay.get(day), 'entry', 'entries') }))); }
    list.push(...actRowsEl([r]));
  });
  $('act-list').replaceChildren(...(list.length ? list : actRowsEl([], { empty: F.q || F.judge || F.kind ? 'No matches.' : 'Nothing yet.' })));
  $('act-more').hidden = shown.length >= rows.length;
  const chk = lastCheck();
  $('act-live').textContent = chk ? (chk.stale ? 'Last feed check ' : 'Feed checked ') + chk.stamp + ' CT' : '';
  $('act-note').textContent = 'The feed gives the name of each docket event and does not give the docket text. Times are Central.'
    + (A.feedStart ? ` Every civil entry since ${fmtDate(A.feedStart)}; before that, orders, opinions, and motions only.` : '') + (gapText() ? ' ' + gapText() : '');
}
// Panels on the home and judge pages: a date beside each entry rather than day headings.
const actItems = (rows, opts = {}) => actRowsEl(rows, { ...opts, dates: true });

export { ACT_DAYS, ACT_LABEL, KIND_LABEL, actFilter, actItems, actRowsEl, activity, cleanEvent, mergeEntries, renderActivity, resetActCache };
