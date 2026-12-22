import { $, ACT_KINDS, MCATS, RELIEF_RE, addDays, cssIn, daysBetween, el, fmt, fmtDate, fmtShort, judgeHref, judgesAlpha, linkKind, mcatLabel, motionKind, outcomePill, plural, splitEvents, state, utc, writeHash } from './shared.js';
import { chip, drawer, findingHead } from './components.js';
import { docketOf } from './notices.js';
import { downloadCsv } from './csv.js';
import { gapText, lastCheck } from './home.js';
import { caseHref, caseNumLink } from './cases.js';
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
// "16:54" reads "4:54 p.m." (site style).
const clock = (t) => { const m = /^(\d\d):(\d\d)/.exec(t || ''); return m ? (+m[1] % 12 || 12) + ':' + m[2] + (+m[1] < 12 ? ' a.m.' : ' p.m.') : (t || ''); };
function actRowsEl(rows, opts = {}) {
  if (!rows.length) return [el('li', { className: 'none' }, el('span', { className: 'empty', textContent: opts.empty || 'No docket activity matches.' }))];
  const S = state.stats;
  return rows.map((r) => {
    const ev = el('span', { className: 'ev', textContent: cleanEvent(r.event) });
    if (r.opinion) { const p = outcomePill(r.opinion); if (p) ev.append(p); }
    const pdf = r.opinion && linkKind(r.opinion) === 'pdf' ? el('a', { className: 'tag', href: r.opinion.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF', title: 'Open the opinion (PDF)' }) : null;
    return el('li', {},
      el('span', { className: 'tm', textContent: opts.dates ? fmtShort(r.date) + (r.time ? ', ' + clock(r.time) : '') : (clock(r.time) || '—'), title: fmtDate(r.date) }),
      el('span', { className: 'kind k-' + r.kind, textContent: ACT_LABEL[r.kind] }),
      ev, el('span', { className: 'cs' }, opts.noCase ? el('span', { className: 'docn', textContent: r.doc ? 'doc ' + r.doc : '' }) : caseNumLink(r.case, r.doc), pdf),
      opts.noCase ? null : el('span', { className: 'nm', textContent: r.title || '', title: r.title || '' }),
      opts.noCase ? null : el('span', { className: 'jg' }, S.names[r.judge] ? el('a', { href: judgeHref(r.judge), textContent: S.names[r.judge] }) : el('span', { className: 'dim', textContent: r.judge || '—', title: r.judge ? 'Not one of the 16 district judges the site covers' : 'Judge not yet known' })));
  });
}
// The day the Activity page shows: the one in the address when entries exist for it, else the latest day on file.
function actDays(A) {
  const have = new Set(A.rows.map((r) => r.date)); const out = [];
  for (let d = A.floor; d <= A.latest; d = addDays(d, 1)) { const w = utc(d).getUTCDay(); if ((w > 0 && w < 6) || have.has(d)) out.push(d); }
  return out;
}
const actDay = (A) => (state.act.date && state.act.date >= A.floor && state.act.date <= A.latest ? state.act.date : A.latest);
// Every row for the search and judge, all days (the day picker counts them); the page then keeps one day.
function actBase(A) {
  const F = state.act; const q = F.q.trim().toLowerCase();
  return A.rows.filter((r) => (!F.judge || r.judge === F.judge) && (!q || q.split(/\s+/).every((w) => r.lt.includes(w))));
}
// The rows the CSV exports: the day shown, under the search and judge.
function actFilter(A) { const d = actDay(A); return actBase(A).filter((r) => r.date === d); }

const clock12 = (hm) => { const [h, m] = String(hm || '').split(':').map(Number); return Number.isFinite(h) && Number.isFinite(m) ? (h % 12 || 12) + ':' + String(m).padStart(2, '0') + ' ' + (h < 12 ? 'a.m.' : 'p.m.') : ''; };
const LEAD = (r) => r.kind === 'order' || r.kind === 'opinion';
const reAct = (patch) => { Object.assign(state.act, patch); renderActivity(); writeHash(); };

// The Activity page (redesign, Dec. 19, 2026): one day at a time. A finding for the day, a day picker that is also the
// chart of entries by day, the day's rulings, contested motions, and new cases, and the day's entries, filtered by kind, judge,
// and words, in a drawer.
function renderActivity() {
  const S = state.stats; const A = activity(); const F = state.act; const page = $('page-activity');
  document.title = 'Docket activity · EDLA Analyzer';
  const base = actBase(A); const days = actDays(A); const day = actDay(A);
  const byDay = d3.group(base, (r) => r.date);
  const dayRows = byDay.get(day) || [];
  const n = (k, rows = dayRows) => rows.filter((r) => r.kind === k).length;
  const who = F.judge && S.names[F.judge] ? ' in Judge ' + S.names[F.judge] + '\'s cases' : '';
  const words = F.q.trim() ? ' matching “' + F.q.trim() + '”' : '';
  const dayLong = d3.utcFormat('%A')(utc(day)) + ', ' + fmtDate(day);
  const chk = lastCheck();
  const info = ['Every civil docket entry the court\'s RSS feed showed, merged with the orders, written opinions, and motions on file. The feed gives the name of each docket event and does not give the docket text. Times are Central.',
    A.feedStart ? 'Every civil entry since ' + fmtDate(A.feedStart) + '; before that, orders, opinions, and motions only.' : '', gapText() || '',
    chk ? (chk.stale ? 'Last feed check ' : 'Feed checked ') + chk.stamp + ' CT.' : '', el('p', {}, el('a', { href: 'methodology.html#activity', textContent: 'How we count' }))];
  const head = findingHead({ eyebrow: 'Docket activity', level: 1, id: 'ad-title', info,
    finding: dayRows.length
      ? ['On ' + dayLong + ', the docket shows ', el('b', { textContent: fmt.int(dayRows.length) }), ' civil ' + (dayRows.length === 1 ? 'entry' : 'entries') + who + words + ': ' + plural(n('order'), 'order') + ', ' + plural(n('opinion'), 'written opinion') + ', and ' + plural(n('motion'), 'motion') + '.']
      : 'On ' + dayLong + ', the docket does not show a civil entry' + who + words + '.' });

  // Day picker: one column a day, orders and opinions in blue, everything else in gray; the picked day is outlined.
  const max = Math.max(1, ...days.map((d) => (byDay.get(d) || []).length));
  const picker = el('div', { className: 'ad-days' }); picker.setAttribute('role', 'group'); picker.setAttribute('aria-label', 'Pick a day');
  days.forEach((d) => {
    const rows = byDay.get(d) || []; const lead = rows.filter(LEAD).length;
    const b = el('button', { type: 'button', className: 'ad-day' + (d === day ? ' on' : '') });
    b.setAttribute('aria-pressed', String(d === day)); b.setAttribute('aria-label', d3.utcFormat('%A')(utc(d)) + ', ' + fmtDate(d) + ': ' + plural(rows.length, 'entry', 'entries'));
    b.dataset.date = d;
    const col = el('span', { className: 'ad-col' }, el('i', { className: 'rest' }), el('i', { className: 'lead' }));
    col.children[0].style.height = ((rows.length - lead) / max) * 100 + '%'; col.children[1].style.height = (lead / max) * 100 + '%';
    b.append(el('span', { className: 'ad-n mono', textContent: fmt.int(rows.length) }), col, el('span', { className: 'ad-w', textContent: d3.utcFormat('%a')(utc(d)) }), el('span', { className: 'ad-d mono', textContent: d3.utcFormat('%-m/%-d')(utc(d)) }));
    b.addEventListener('click', () => reAct({ date: d === A.latest ? '' : d }));
    picker.append(b);
  });
  picker.addEventListener('keydown', (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (!step) return;
    const i = days.indexOf(day); const j = Math.min(days.length - 1, Math.max(0, i + step)); if (j === i) return;
    e.preventDefault(); reAct({ date: days[j] === A.latest ? '' : days[j] });
    const nb = $('page-activity').querySelector('.ad-day[data-date="' + days[j] + '"]'); if (nb) nb.focus();
  });
  const pickBox = el('section', { className: 'ad-pick' },
    el('div', { className: 'ad-pick-h' }, el('span', { textContent: 'Civil docket entries by day' + who + ', ' + fmtShort(days[0]) + ' to ' + fmtShort(days[days.length - 1]) }),
      el('span', { className: 'ad-key' }, el('i', { className: 'lead' }), 'Orders and opinions', el('i', { className: 'rest' }), 'Other entries')),
    picker);

  // What a lawyer reads the day for: the rulings, the contested motions filed, and the new cases (Dec. 22, 2026; these
  // replace four tiles that set each count beside the median day).
  const digest = dayDigest(dayRows, day);

  // Filters for the list: kind, judge, words.
  const kinds = el('div', { className: 'ad-kinds' }); kinds.setAttribute('role', 'group'); kinds.setAttribute('aria-label', 'Kind of entry');
  [['', 'All', dayRows.length], ...ACT_KINDS.map(([k, l]) => [k, l, n(k)])].forEach(([k, l, c]) => {
    const b = el('button', { type: 'button', className: 'ad-kind' }, l, el('b', { className: 'mono', textContent: fmt.int(c) }));
    b.setAttribute('aria-pressed', String(F.kind === k)); b.addEventListener('click', () => reAct({ kind: k })); kinds.append(b);
  });
  const judgeSel = el('select', { className: 'ad-sel', 'aria-label': 'Judge' }); judgeSel.setAttribute('aria-label', 'Judge');
  judgeSel.append(new Option('All judges', ''), ...judgesAlpha().map((j) => new Option('Judge ' + j.name, j.code))); judgeSel.value = F.judge;
  judgeSel.addEventListener('change', () => reAct({ judge: judgeSel.value }));
  const q = el('input', { type: 'search', className: 'ad-q', placeholder: 'Party, case number, or event', value: F.q, autocomplete: 'off' }); q.setAttribute('aria-label', 'Search the entries');
  let qt; q.addEventListener('input', () => { clearTimeout(qt); qt = setTimeout(() => { const pos = q.selectionStart; reAct({ q: q.value }); const nq = $('page-activity').querySelector('.ad-q'); if (nq) { nq.focus(); nq.setSelectionRange(pos, pos); } }, 250); });
  const csv = el('button', { type: 'button', className: 'ad-csv', textContent: 'Export CSV' }); csv.addEventListener('click', () => downloadCsv('act'));

  // The day's entries, newest first.
  const shown = dayRows.filter((r) => !F.kind || r.kind === F.kind);
  const row = (r) => {
    const pdf = r.opinion && linkKind(r.opinion) === 'pdf' ? el('a', { className: 'ad-pdf', href: r.opinion.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF' }) : null;
    const pill = r.opinion ? outcomePill(r.opinion) : null;
    return el('div', { className: 'ad-row k-' + r.kind },
      el('span', { className: 'ad-t mono', textContent: clock12(r.time) || '–' }),
      el('span', { className: 'ad-k', textContent: ACT_LABEL[r.kind] }),
      el('span', { className: 'ad-e' }, el('span', { className: 'ad-ev' }, cleanEvent(r.event), pill, pdf), el('span', { className: 'ad-ti', textContent: r.title || '' })),
      chip('case', { id: r.case, label: r.case, href: caseHref(r.case), note: r.doc ? 'doc ' + r.doc : '' }),
      S.names[r.judge] ? chip('judge', { id: r.judge, label: S.names[r.judge], href: judgeHref(r.judge) }) : el('span', { className: 'ad-nj', textContent: r.judge || 'Judge not on file' }));
  };
  const list = shown.length ? drawer(shown.map(row), { limit: 12, more: (c) => 'Show all ' + fmt.int(c) + ' entries' })
    : el('p', { className: 'ad-empty', textContent: F.q || F.judge || F.kind ? 'Nothing on this day matches.' : 'Nothing on file for this day.' });

  docketCss();
  page.replaceChildren(head, pickBox, digest,
    el('section', { className: 'ad-list' },
      el('h2', { className: 'ad-list-h', textContent: 'Every civil docket entry on ' + fmtDate(day) }),
      el('div', { className: 'ad-bar' }, kinds, el('div', { className: 'ad-tools' }, judgeSel, q, csv)),
      list));
  // On a narrow screen the picker scrolls: bring the picked day into view.
  const on = picker.querySelector('.ad-day.on');
  if (on && picker.scrollWidth > picker.clientWidth) picker.scrollLeft = Math.max(0, on.offsetLeft - picker.offsetLeft - picker.clientWidth / 2 + on.offsetWidth / 2);
}
// ---- the day's digest: rulings, contested motions filed, new cases
// Motions of these kinds are contested practice; scheduling, procedural, and other motions are left to the full list.
const SUBST = new Set(['r12', 'r56', 'discovery', 'daubert', 'limine', 'injunction', 'remand', 'arbitration', 'reconsideration', 'stay', 'default', 'fees']);
const orderKind = (ev) => { const e = splitEvents(ev).find((x) => /^order on motion/i.test(x)); return e ? motionKind(e.replace(/^order on motion\s+/i, 'Motion ')) : ''; };
const JUDGMENT_RE = /^(?:judgment|order dismissing|findings of fact|order adopting report|order remanding|order transferring case to another district)/i;
const isJudgment = (ev) => splitEvents(ev).some((e) => JUDGMENT_RE.test(e) && !/^judgment on the pleadings/i.test(e));
// A docket entry is a ruling worth reading when it is a written opinion, an order on a contested motion, or a judgment.
const isRulingRow = (r) => !!r.opinion || (r.kind === 'order' && (SUBST.has(orderKind(r.event)) || isJudgment(r.event)));
let motionMap = null;
function motionsBy() {
  const S = state.stats; if (motionMap && motionMap.S === S) return motionMap;
  const byDoc = new Map(); const byRuling = new Map();
  (S.allMotions || []).forEach((m) => { byDoc.set(m.case + '|' + m.doc, m); if (m.ruling && m.ruling.doc) { const k = m.case + '|' + m.ruling.doc; (byRuling.get(k) || byRuling.set(k, []).get(k)).push(m); } });
  motionMap = { S, byDoc, byRuling };
  return motionMap;
}
function dayDigest(dayRows, day) {
  const S = state.stats; const M = motionsBy();
  const rulings = dayRows.filter(isRulingRow).sort((a, b) => !!b.opinion - !!a.opinion);  // written opinions first; sort is stable, so newest first within each
  const motions = dayRows.filter((r) => r.kind === 'motion' && SUBST.has(motionKind(r.event)));
  const filed = dayRows.filter((r) => r.kind === 'newcase');
  const judgeChip = (r) => (S.names[r.judge] ? chip('judge', { id: r.judge, label: S.names[r.judge], href: judgeHref(r.judge) }) : el('span', { className: 'dg-nj', textContent: 'Judge not on file' }));
  const caseLine = (r) => el('span', { className: 'dg-case' }, el('a', { href: caseHref(r.case), textContent: r.title || r.case }), el('small', { className: 'mono', textContent: ' ' + r.case + (r.doc ? ' · doc. ' + r.doc : '') }));
  const rulingRow = (r) => {
    const decided = M.byRuling.get(r.case + '|' + r.doc) || [];
    const m = decided.slice().sort((a, b) => a.date.localeCompare(b.date))[0];
    const pdf = r.opinion && linkKind(r.opinion) === 'pdf' ? el('a', { className: 'ad-pdf', href: r.opinion.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF' }) : null;
    return el('li', { className: 'dg-row' }, caseLine(r),
      el('span', { className: 'dg-ev' }, r.opinion ? el('b', { className: 'dg-tag', textContent: 'Written opinion' }) : null, cleanEvent(r.event), r.opinion ? outcomePill(r.opinion) : null, pdf),
      el('span', { className: 'dg-meta' }, m ? 'Decides the motion filed ' + fmtDate(m.date) + (m.doc ? ' (doc. ' + m.doc + ')' : '') + ': ' + plural(daysBetween(m.date, day), 'day') + ' from filing to ruling' : '', judgeChip(r)));
  };
  const motionRow = (r) => {
    const m = M.byDoc.get(r.case + '|' + r.doc); const k = motionKind(r.event);
    return el('li', { className: 'dg-row' }, caseLine(r),
      el('span', { className: 'dg-ev' }, el('b', { className: 'dg-tag', textContent: mcatLabel[k] || 'Motion' }), cleanEvent(r.event)),
      el('span', { className: 'dg-meta' }, m && m.submit ? (m.subEst ? 'Submission date (estimated) ' : 'Submission date ') + fmtDate(m.submit) : '', judgeChip(r)));
  };
  const caseRow = (r) => { const K = docketOf(r.case) || {};
    return el('li', { className: 'dg-row' }, caseLine(r), el('span', { className: 'dg-ev' }, cleanEvent(r.event), K.nos ? el('span', { className: 'dg-nos', textContent: ' · ' + K.nos }) : null), el('span', { className: 'dg-meta' }, judgeChip(r))); };
  const nOps = rulings.filter((r) => r.opinion).length; const nJ = rulings.filter((r) => !r.opinion && isJudgment(r.event)).length;
  const col = (id, head, sub, rows, draw, empty) => el('section', { className: 'dg-col', id },
    el('h2', { className: 'dg-h' }, head), sub ? el('p', { className: 'dg-sub', textContent: sub }) : null,
    rows.length ? drawer(rows.map(draw), { limit: 6, tag: 'ol', className: 'dg-list', more: (c) => 'Show all ' + fmt.int(c) }) : el('p', { className: 'dg-empty', textContent: empty }));
  return el('div', { className: 'dg' },
    col('dg-rulings', [el('b', { textContent: fmt.int(rulings.length) }), ' ' + (rulings.length === 1 ? 'ruling' : 'rulings') + ' on contested motions and judgments'],
      rulings.length ? plural(nOps, 'written opinion') + ', ' + plural(nJ, 'judgment or closing order', 'judgments or closing orders') + ', and ' + plural(rulings.length - nOps - nJ, 'order on a motion', 'orders on motions') + '.' : '',
      rulings, rulingRow, 'The docket does not show a ruling on a contested motion on this day.'),
    col('dg-motions', [el('b', { textContent: fmt.int(motions.length) }), ' contested ' + (motions.length === 1 ? 'motion' : 'motions') + ' filed'],
      motions.length ? 'Rule 12, Rule 56, discovery, expert, in limine, injunction, remand, and other contested motions; scheduling and procedural motions are in the full list.' : '',
      motions, motionRow, 'The docket does not show a contested motion filed on this day.'),
    col('dg-new', [el('b', { textContent: fmt.int(filed.length) }), ' new ' + (filed.length === 1 ? 'case' : 'cases')], filed.length ? 'Complaints, notices of removal, and petitions.' : '', filed, caseRow, 'The docket does not show a new case on this day.'));
}
// Styles for the Activity, Court notices, and Update log pages' additions of Dec. 22, 2026, loaded with the module so
// the module's stamp carries to the sheet.
let docketCssDone = false;
function docketCss() { if (docketCssDone) return; docketCssDone = true; const href = new URL('../docket.css', import.meta.url); href.search = new URL(import.meta.url).search; cssIn(el('link', { rel: 'stylesheet', href: href.href })); }

// Panels on the home and judge pages: a date beside each entry rather than day headings.
const actItems = (rows, opts = {}) => actRowsEl(rows, { ...opts, dates: true });

export { ACT_DAYS, ACT_LABEL, KIND_LABEL, actFilter, actItems, actRowsEl, activity, cleanEvent, docketCss, isOrderEvent, mergeEntries, renderActivity, resetActCache };
