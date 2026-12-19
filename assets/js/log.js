import { $, addDays, ctToday, el, fmt, fmtDate, fmtShort, plural, state } from './shared.js';
import { drawer, factTile, findingHead, sparkCols } from './components.js';
import { ctStamp, gapText, lastCheck, rateNote } from './home.js';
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

  const tiles = el('div', { className: 'tiles' },
    factTile({ label: 'Orders added', value: fmt.int(sum(inWeek, 'orders_added')), count: 'Last seven days' }),
    factTile({ label: 'Written opinions added', value: fmt.int(sum(inWeek, 'opinions_added')), count: 'Last seven days' }),
    factTile({ label: 'Runs logged', value: fmt.int(inWeek.length), count: 'Last seven days' }),
    factTile({ label: 'Last data added', value: lastAdd ? lgTime(lastAdd.at) : '–', count: lastAdd ? fmtDate(String(lastAdd.at).slice(0, 10)) : 'None in the log' }));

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
  page.replaceChildren(head, chart, tiles, el('section', { className: 'ad-list' }, el('div', { className: 'ad-bar' }, pick), list));
}

export { renderLog };
