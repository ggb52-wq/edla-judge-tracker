import { $, addDays, ctToday, daysBetween, el, fmt, fmtDate, fmtShort, joinAnd, plural, state } from './shared.js';
import { drawer, findingHead, sparkCols } from './components.js';
import { activity, cleanEvent as cleanEv, docketCss, isOrderEvent } from './activity.js';
import { ctStamp, gapText, lastCheck, rateNote } from './home.js';
import { spLoad, splitsFor } from './splits.js';
// ------------------------------------------------------------ page: Update log (redesign, Dec. 19, 2026)
// The updater's run log (data/runs.json): a finding for the last check and the last week, data added by day, and the
// runs themselves, those that added data first, in a drawer. Every run note stays whole behind its row.
let lgAll = false;
const lgTime = (at) => { const s = String(at || ''); const h = +s.slice(11, 13); return Number.isFinite(h) && s.length >= 16 ? (h % 12 || 12) + ':' + s.slice(14, 16) + (h < 12 ? ' a.m.' : ' p.m.') : ''; };
const added = (r) => (+r.orders_added || 0) + (+r.opinions_added || 0);

function renderLog() {
  document.title = 'Update log · EDLA Analyzer';
  const page = $('page-log'); const S = state.stats; const c = lastCheck();
  const runs = state.data.runs.slice().sort((a, b) => String(b.at).localeCompare(String(a.at)));
  const today = ctToday(); const week = addDays(today, -6);
  const inWeek = runs.filter((r) => String(r.at).slice(0, 10) >= week);
  const sum = (rows, k) => rows.reduce((t, r) => t + (+r[k] || 0), 0);
  const lastAdd = runs.find((r) => added(r) > 0);
  const head = findingHead({ eyebrow: 'Update log', level: 1, id: 'h-log',
    finding: c ? [(c.refused ? 'The court\'s feed did not answer the check at ' : 'The feed was checked at ') + c.stamp + ' CT' + (c.rss && !c.refused ? ' (' + plural(c.rss, 'item') + ')' : '') + '. In the last seven days the updater added ',
      el('b', { textContent: fmt.int(sum(inWeek, 'orders_added')) }), ' civil ' + (sum(inWeek, 'orders_added') === 1 ? 'order' : 'orders') + ' and ' + plural(sum(inWeek, 'opinions_added'), 'written opinion') + '.']
      : 'The run log is empty.',
    info: ['The updater reads the court\'s RSS feed every 15 minutes and searches CourtListener and GovInfo on its own schedule. Each run that added data, or that a later run needs, writes a row here. Times are Central.',
      'Counts through ' + fmtDate(S.through) + rateNote(S) + (S.opThrough < S.through ? '; written opinions through ' + fmtDate(S.opThrough) : '') + '.',
      c && c.paused && c.paused > c.at ? 'CourtListener lookups paused until ' + ctStamp(c.paused) + ' CT.' : '', gapText() || '', el('p', {}, el('a', { href: 'methodology.html#unread-days', textContent: 'How we count' }))] });

  // Data added by day, last 14 days.
  const days = d3.range(13, -1, -1).map((i) => addDays(today, -i));
  const perDay = days.map((d) => runs.filter((r) => String(r.at).slice(0, 10) === d).reduce((t, r) => t + added(r), 0));
  const chart = el('section', { className: 'ad-pick lg-chart' },
    el('div', { className: 'ad-pick-h' }, el('span', { textContent: 'Orders and written opinions added by day, ' + fmtShort(days[0]) + ' to ' + fmtShort(days[13]) })),
    sparkCols(perDay, { label: 'Added', names: days.map(fmtShort), fmt: (v) => fmt.int(v) }),
    el('div', { className: 'nt-yx mono' }, el('span', { textContent: fmtShort(days[0]) }), el('span', { textContent: fmtShort(days[13]) })));

  const sources = sourcesSection();

  const shown = lgAll ? runs : runs.filter((r) => added(r) > 0);
  const pick = el('div', { className: 'ad-kinds' }); pick.setAttribute('role', 'group'); pick.setAttribute('aria-label', 'Runs shown');
  [[false, 'Runs that added data', runs.filter((r) => added(r) > 0).length], [true, 'Every run', runs.length]].forEach(([k, l, n]) => {
    const b = el('button', { type: 'button', className: 'ad-kind' }, l, el('b', { className: 'mono', textContent: fmt.int(n) }));
    b.setAttribute('aria-pressed', String(lgAll === k)); b.addEventListener('click', () => { lgAll = k; renderLog(); }); pick.append(b);
  });
  const row = (r) => {
    const note = String(r.note || ''); const first = note.split('; ')[0];
    return el('div', { className: 'lg-row' + (added(r) ? ' add' : '') },
      el('span', { className: 'lg-t mono' }, el('b', { textContent: lgTime(r.at) }), el('small', { textContent: fmtShort(String(r.at).slice(0, 10)) })),
      el('span', { className: 'lg-n mono' + (+r.orders_added ? ' on' : '') }, el('b', { textContent: '+' + fmt.int(+r.orders_added || 0) }), el('small', { textContent: 'orders' })),
      el('span', { className: 'lg-n mono' + (+r.opinions_added ? ' on' : '') }, el('b', { textContent: '+' + fmt.int(+r.opinions_added || 0) }), el('small', { textContent: 'opinions' })),
      note.length > first.length ? el('details', { className: 'lg-note' }, el('summary', { textContent: first }), el('p', { textContent: note })) : el('span', { className: 'lg-note', textContent: note }));
  };
  const list = shown.length ? drawer(shown.map(row), { limit: 10, more: (n) => 'Show all ' + fmt.int(n) + ' runs' })
    : el('p', { className: 'ad-empty', textContent: 'No run in the log added data.' });
  docketCss();
  page.replaceChildren(head, sources, chart, el('section', { className: 'ad-list' }, el('div', { className: 'ad-bar' }, pick), list));
}

// ---- Is every source current? (Dec. 22, 2026, after the owner asked how a reader can be sure the data is all being
// updated.) One row per source the updater or a scheduled workflow reads: when it was last read, what it covers, how
// often it is read, and whether the last read is later than that schedule allows. A source whose file is rewritten only
// when the source changes (the court's General Orders, the Fifth Circuit, the FJC and AO files) is judged by its
// read stamp where the file keeps one and is otherwise listed without a judgment.
const hoursSince = (at) => { const t = Date.parse(at || ''); return Number.isFinite(t) ? (Date.now() - t) / 3.6e6 : null; };
const daysSince = (d) => (d ? daysBetween(d.slice(0, 10), ctToday()) : null);
const stampText = (at) => (!at ? '—' : at.length <= 10 && at === ctToday() ? 'Today' : at.length > 10 ? (at.slice(0, 10) === ctToday() ? 'Today, ' : fmtDate(at.slice(0, 10)) + ', ') + lgTime(at) : fmtDate(at));
// Entries the feed names as orders that the orders file does not hold: those after the last order search wait for the
// next one; older ones are orders the search did not return.
function feedOrdersWaiting() {
  const A = activity(); const searched = String((state.data.status || {}).searched || '').slice(0, 16);
  const all = A.rows.filter((r) => r.feed && !r.isOrder && !r.opinion && isOrderEvent(r.event));
  const after = (r) => (r.date + 'T' + (r.time || '23:59')) > searched;
  return { waiting: all.filter(after), missed: all.filter((r) => !after(r)) };
}
function sourceRows() {
  const D = state.data; const S = state.stats; const st = D.status || {};
  const runs = D.runs || [];
  const gov = runs.slice().reverse().find((r) => /GovInfo \d+ calls?/.test(r.note || ''));
  const calSeen = (D.hearings || []).filter((h) => h.src === 'court_calendar' && h.seen).reduce((m, h) => (h.seen > m ? h.seen : m), '');
  const { waiting } = feedOrdersWaiting();
  const ap = ((D.appeals || {}).appeals || []).reduce((m, a) => (a.seen > m ? a.seen : m), '');
  const P = D.pending || {}; const cj = D.cjra || {}; const idb = D.idb_trials || {}; const ao = D.ao_trials || {}; const bk = (D.appeals || {}).bulk || {};
  const SPL = splitsFor(); if (!SPL.length) spLoad().then((d) => { if (d.length && state.page === 'log') renderLog(); });
  const late = (age, max) => (age == null ? 'none' : age > max ? 'late' : 'ok');
  return [
    { name: 'The court\'s RSS feed', what: 'Every civil docket entry, motions filed, and the Activity page', at: st.checked, covers: st.rss_ok === false ? 'The feed did not answer the last check' : plural(st.rss_civil || 0, 'civil entry', 'civil entries') + ' in the feed\'s last 24 hours',
      every: 'Every 15 minutes', status: st.rss_ok === false ? 'late' : late(hoursSince(st.checked), 0.75) },
    { name: 'CourtListener order search', what: 'Orders, with docket numbers and times', at: st.searched, covers: 'Orders through ' + fmtDate(S.through) + (waiting.length ? '; ' + plural(waiting.length, 'order') + ' the feed named since the search await the next one' : ''),
      every: 'Every 12 hours', status: late(hoursSince(st.searched), 26) },
    { name: 'GovInfo', what: 'Written opinions and their text', at: gov ? gov.at : '', covers: 'Written opinions through ' + fmtDate(S.opThrough),
      every: 'Every pass; GovInfo posts an opinion about a day and a half after filing', status: late(daysSince(S.opThrough), 5) },
    { name: 'The court\'s calendar', what: 'Hearings, conferences, and trial days', at: calSeen, covers: 'The next seven days of settings', every: 'Every pass', status: late(daysSince(calSeen), 2) },
    { name: 'Submission dates', what: 'Each section\'s civil motion submission dates', at: (D.submission_dates || {}).checked, covers: Object.keys((D.submission_dates || {}).judges || {}).length + ' sections', every: 'Once a day', status: late(hoursSince((D.submission_dates || {}).checked), 36) },
    { name: 'Court news and General Orders', what: 'The Court notices page', at: (D.notices || {}).checked, covers: plural(((D.notices || {}).orders || []).length, 'General Order') + ', ' + plural(((D.notices || {}).news || []).length, 'news item'), every: 'Every six hours', status: late(hoursSince((D.notices || {}).checked), 24) },
    { name: 'Judges\' pages', what: 'Chambers and posted requirements', at: (D.judge_pages || {}).checked, covers: plural(((D.judge_pages || {}).judges || []).length, 'district judge'), every: 'Daily; the file is rewritten on a change or weekly', status: late(daysSince((D.judge_pages || {}).checked), 8) },
    { name: 'Magistrate judges\' pages', what: 'Chambers and posted requirements', at: (D.magistrate_pages || {}).checked, covers: plural(((D.magistrate_pages || {}).judges || []).length, 'magistrate judge'), every: 'Daily; the file is rewritten on a change or weekly', status: late(daysSince((D.magistrate_pages || {}).checked), 8) },
    { name: 'Pending civil cases', what: 'Pending cases by judge', at: P.built, covers: P.as_of ? 'The FJC list as of ' + fmtDate(P.as_of) + ', carried forward with closings since' : '', every: 'Every pass', status: late(daysSince(P.built), 2) },
    { name: 'Fifth Circuit opinions feed', what: 'Fifth Circuit decisions in civil appeals from this court', at: '', covers: ap ? 'Latest decision first seen ' + fmtDate(ap) : '', every: 'Every pass; the file is rewritten on a change', status: 'per' },
    { name: 'CourtListener bulk files', what: 'Docket and PACER numbers, judges, and case details; earlier Fifth Circuit decisions', at: bk.read, covers: bk.snapshot ? 'Snapshot of ' + fmtDate(bk.snapshot) + '; ' + fmt.int(bk.tried || 0) + ' of ' + fmt.int(bk.appeals || 0) + ' Louisiana appeals decided since ' + fmtDate(bk.since) + ' read' : '', every: 'Thursdays; CourtListener posts a snapshot quarterly', status: 'per' },
    { name: 'FJC Integrated Database', what: 'Closed trials and the pending-case list', at: idb.read, covers: idb.modified ? 'File of ' + fmtDate(new Date(Date.parse(idb.modified)).toISOString().slice(0, 10)) : '', every: 'Mondays; the FJC replaces the file about quarterly', status: 'per' },
    { name: 'CJRA report', what: 'Matters pending over six months and cases over three years', at: cj.read || cj.run, covers: cj.period ? 'Report as of ' + fmtDate(cj.period) : '', every: 'Tuesdays; the AO posts a report twice a year', status: 'per' },
    { name: 'Splits', what: 'Questions on which judges of this court disagree, read and quoted by hand; leads from each new opinion\'s text', at: SPL.reduce((m, e) => (e.last_verified > m ? e.last_verified : m), ''),
      covers: SPL.length ? plural(SPL.length, 'entry', 'entries') + ' verified; leads found in new opinions every pass, never published' : 'Leads found in new opinions every pass, never published', every: 'Every pass for leads; entries by hand', status: 'per' },
    { name: 'AO trial tables', what: 'Trials completed and time to trial', at: ao.read, covers: ao.period ? 'Twelve months to ' + fmtDate(ao.period) : '', every: 'Tuesdays; the AO posts the tables quarterly', status: 'per' },
  ];
}
function sourcesSection() {
  const rows = sourceRows(); const judged = rows.filter((r) => r.status !== 'per'); const lateRows = judged.filter((r) => r.status !== 'ok');
  const { missed } = feedOrdersWaiting();
  const finding = lateRows.length ? `${fmt.int(judged.length - lateRows.length)} of ${fmt.int(judged.length)} sources read on a schedule were read on time; ${joinAnd(lateRows.map((r) => r.name))} ${lateRows.length === 1 ? 'is' : 'are'} late.`
    : `Each of the ${fmt.int(judged.length)} sources read on a schedule was read on time.`;
  const ST = { ok: 'On time', late: 'Late', none: 'Not read', per: 'Periodic' };
  const table = el('table', {}, el('thead', {}, el('tr', {}, ...['Source', 'Last read', 'Covers', 'Read', 'Status'].map((t, i) => el('th', { className: i === 3 ? 'lg-hide' : '', textContent: t })))),
    el('tbody', {}, ...rows.map((r) => el('tr', {},
      el('td', {}, el('b', { textContent: r.name }), el('small', { textContent: r.what })),
      el('td', { className: 'mono', textContent: stampText(r.at) }),
      el('td', { textContent: r.covers || '—' }),
      el('td', { className: 'lg-hide', textContent: r.every }),
      el('td', {}, el('span', { className: 'lg-st ' + (r.status === 'none' ? 'late' : r.status), textContent: ST[r.status] }))))));
  return el('section', { className: 'lg-src', id: 'lg-sources' }, findingHead({ eyebrow: 'Sources', finding, id: 'h-lg-src',
    info: ['A source is late when its last read is older than its schedule allows: the feed 45 minutes, the order search 26 hours, written opinions five days behind, the court\'s calendar two days, submission dates 36 hours, court news six hours past a day, the judges\' pages eight days, and the pending list two days. Sources whose files change only when the source posts something new are listed as periodic. ',
      el('a', { href: 'methodology.html#log-sources', textContent: 'How we count' })] }),
  el('div', { className: 'scroll' }, table),
  missed.length ? missedNote(missed) : null);
}
function missedNote(missed) {
  const bare = missed.filter((r) => !r.doc); const num = missed.filter((r) => r.doc);
  const item = (r) => r.case + (r.doc ? ' doc. ' + r.doc : '') + ' (' + cleanEv(r.event) + ', ' + fmtShort(r.date) + ')';
  const listOf = (L) => L.slice(0, 30).map(item).join('; ') + (L.length > 30 ? '; and ' + fmt.int(L.length - 30) + ' more.' : '.');
  return el('details', { className: 'lg-note' }, el('summary', { textContent: plural(missed.length, 'entry', 'entries') + ' the feed named as orders before the last order search ' + (missed.length === 1 ? 'is' : 'are') + ' not in the order counts' }),
    bare.length ? el('p', { textContent: `${plural(bare.length, 'entry', 'entries')} without a docket number (text orders the feed lists without one): the order counts go by docket number and leave these out. ${listOf(bare)}` }) : null,
    num.length ? el('p', { textContent: `${plural(num.length, 'numbered entry', 'numbered entries')} did not come back from an order search: ${listOf(num)}` }) : null);
}

export { renderLog };
