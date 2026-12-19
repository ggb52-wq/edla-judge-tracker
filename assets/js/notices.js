import { $, addDays, ctToday, el, fmt, fmtDate, fmtShort, isFresh, joinAnd, judgeHref, judgesAlpha, plural, state, todayIso, utc } from './shared.js';
import { caseHref, caseNumLink } from './cases.js';
import { chip, drawer, factTile, findingHead, sparkCols, tabs } from './components.js';
import { CA5_CLASSES, ca5Rows, ca5Since, ctStamp } from './home.js';
import { magOf } from './magistrates.js';
// ------------------------------------------------------------ court information: submission days, notices, appeals
// data/submission_dates.json (each section's civil submission calendar, read daily), data/notices.json (the court's
// news feed and General Orders page), data/appeals.json (Fifth Circuit decisions in civil cases from this court), and
// data/dockets.json (docket details from CourtListener: magistrate judge, nature of suit, counsel when listed).
const to24 = (t) => { const m = String(t).match(/^(\d{1,2}):(\d\d)\s*([AP])M$/i); if (!m) return ''; const h = (+m[1] % 12) + (m[3].toUpperCase() === 'P' ? 12 : 0); return String(h).padStart(2, '0') + ':' + m[2]; };
const subDates = (code) => ((state.data.submission_dates || {}).judges || {})[code] || null;
const nextSubDates = (code, n) => { const r = subDates(code); return r ? (r.dates || []).filter((d) => d >= ctToday()).slice(0, n) : []; };
function subDatesItem(code) {
  const r = subDates(code); const next = nextSubDates(code, 4);
  if (!r || !next.length) return [];
  return [el('li', { className: 'subdays' }, el('span', { className: 'when', textContent: 'Submission' }),
    el('span', {}, el('span', { className: 'what', textContent: 'Next civil submission dates: ' + next.map((d) => d3.utcFormat('%b %-d')(utc(d))).join(' · ') }),
      el('p', { className: 'sub' }, (r.day ? r.day + (r.time ? ', ' + r.time : '') + ' · ' : '') + 'Section ' + r.section + ' · ', el('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', textContent: 'court\'s list ↗' }))))];
}
function drawSubTable() {
  const S = state.stats; const J = (state.data.submission_dates || {}).judges || {};
  const box = $('cal-subtable'); box.closest('.panel').hidden = !Object.keys(J).length;
  if (!Object.keys(J).length) return;
  const head = el('thead', {}, el('tr', {}, ...['Judge', 'Section', 'Day', 'Next civil submission dates', 'Court\'s list'].map((c) => el('th', { textContent: c }))));
  const body = el('tbody', {}, ...judgesAlpha().filter((j) => J[j.code]).map((j) => { const r = J[j.code];
    return el('tr', {}, el('td', {}, el('a', { className: 'judge', href: judgeHref(j.code), textContent: j.name })), el('td', { className: 'mono', textContent: r.section }),
      el('td', { className: 'mono', textContent: ((r.day || '').replace(/s$/, '') || (r.dates && r.dates[0] ? d3.utcFormat('%A')(utc(r.dates[0])) : '')) + (r.time ? ' ' + r.time : '') }),
      el('td', { className: 'mono', textContent: nextSubDates(j.code, 5).map((d) => d3.utcFormat('%b %-d')(utc(d))).join(' · ') || '—' }),
      el('td', { className: 'txt' }, el('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', textContent: 'Open ↗' }))); }));
  box.replaceChildren(head, body);
  const upd = Object.values(J).map((r) => r.updated).filter(Boolean)[0];
  $('cal-sub-note').textContent = 'Each section\'s civil motion submission dates, from the calendars the court posts for each judge' + (upd ? ' (court update ' + upd + ')' : '') + '. Under Local Rule 7.2 a civil motion is noticed for one of these dates. Read once a day; the court\'s list controls.';
}

// Docket details from CourtListener for one case.
const docketOf = (id) => (state.data.dockets || []).find((r) => r.case === id) || null;
const appealsOf = (id) => ((state.data.appeals || {}).appeals || []).filter((a) => a.case === id);

// Court notices: news, general orders, and Fifth Circuit decisions, newest first.
function noticeRows() {
  const N = state.data.notices || {};
  const rows = (N.news || []).map((n) => ({ date: n.date, kind: 'News', title: n.title, url: n.url, sub: n.summary, fresh: n.first_seen }))
    .concat((N.orders || []).map((o) => ({ date: o.date, kind: 'General order', title: o.title, url: o.url, sub: o.category, fresh: o.first_seen })))
    .concat(((state.data.appeals || {}).appeals || []).map((a) => ({ date: a.date, kind: 'Fifth Circuit', title: (a.disposition || 'Decided') + ' · ' + a.caption, url: a.pdf,
      sub: 'No. ' + a.ca5 + ' · ' + (a.kind || 'Opinion') + ' · from ', caseId: a.case })));
  return rows.filter((r) => r.date).sort((a, b) => b.date.localeCompare(a.date) || a.kind.localeCompare(b.kind));
}
// Notices run back decades (General Orders from 1987), so a date outside this year carries its year.
const yearTag = (d) => (d.slice(0, 4) !== todayIso().slice(0, 4) ? el('small', { textContent: d.slice(0, 4) }) : null);
function noticeItem(r) {
  return el('li', {}, el('span', { className: 'd', textContent: fmtShort(r.date), title: fmtDate(r.date) }, yearTag(r.date)),
    el('span', { className: 'h' }, el('span', { className: 'kind k-notice', textContent: r.kind }),
      el('a', { className: 'nt', href: r.url, target: '_blank', rel: 'noopener noreferrer', textContent: r.title }), isFresh(r.fresh) ? el('span', { className: 'badge', textContent: 'New' }) : null),
    r.sub ? el('span', { className: 'c' }, (r.sub || '').slice(0, 220), r.caseId ? caseNumLink(r.caseId, '', 'case') : null) : null);
}

// ------------------------------------------------------------ page: Court notices (redesign, Dec. 19, 2026)
// One finding for the last 90 days, three tabs (court news, General Orders, Fifth Circuit), each list five rows with a
// drawer for the rest. General Orders open on the latest category picked from chips; the Fifth Circuit tab leads with
// its judgments by kind.
const NT_TABS = [['news', 'Court news'], ['orders', 'General Orders'], ['ca5', 'Fifth Circuit']];
let ntTab = 'news'; let ntCat = '';
const newsText = (t) => String(t || '').replace(/^\s*Release Date:\s*\n[^\n]*\n/i, '').replace(/\s+/g, ' ').trim();
const ntDate = (d) => el('span', { className: 'nt-d mono', title: fmtDate(d) }, fmtShort(d), yearTag(d));
const ntLink = (href, text) => el('a', { className: 'nt-t', href, target: '_blank', rel: 'noopener noreferrer', textContent: text });
const ntNew = (r) => (isFresh(r) ? el('span', { className: 'badge', textContent: 'New' }) : null);
const ntRow = (date, body, side) => el('div', { className: 'nt-row' }, ntDate(date), el('div', { className: 'nt-b' }, ...body.filter(Boolean)), side || el('span'));
const ca5Signer = (a) => { const S = state.stats;
  if (a.mj) { const m = magOf(a.signer); return chip('magistrate', { id: a.signer, label: (m ? m.short : a.signer) + ', by consent', href: '#magistrate/' + a.signer }); }
  return S.names[a.signer] ? chip('judge', { id: a.signer, label: S.names[a.signer], href: judgeHref(a.signer) }) : null; };

function renderNotices() {
  document.title = 'Court notices · EDLA Analyzer';
  const page = $('page-notices'); const N = state.data.notices || {};
  const news = (N.news || []).filter((n) => n.date).slice().sort((a, b) => b.date.localeCompare(a.date));
  const orders = (N.orders || []).filter((o) => /^\d{4}-/.test(o.date || '')).slice().sort((a, b) => b.date.localeCompare(a.date));
  const ap = ca5Rows().slice().sort((a, b) => b.date.localeCompare(a.date));
  const from = addDays(ctToday(), -90); const recent = (l) => l.filter((r) => r.date >= from).length;
  const parts = [plural(recent(news), 'news item'), plural(recent(orders), 'General Order')];
  const head = findingHead({ eyebrow: 'Court notices', level: 1, id: 'h-notices',
    finding: ['In the last 90 days the court posted ' + joinAnd(parts) + ', and the Fifth Circuit decided ', el('b', { textContent: fmt.int(recent(ap)) }), ' civil ' + (recent(ap) === 1 ? 'appeal' : 'appeals') + ' from this court.'],
    info: ['Court news comes from the court\'s news feed and General Orders from the court\'s General Orders page, read every six hours. Fifth Circuit decisions come from that court\'s opinions feed: Louisiana appeals whose first page names the Eastern District of Louisiana and a civil case number.',
      N.checked ? 'Court pages read ' + ctStamp(N.checked) + ' CT.' : '', el('p', {}, el('a', { href: 'methodology.html#ca5-by-judge', textContent: 'How we count' }))] });

  let body;
  if (ntTab === 'news') {
    body = news.length ? drawer(news.map((n) => ntRow(n.date, [el('span', { className: 'nt-h' }, ntLink(n.url, n.title), ntNew(n.first_seen)), newsText(n.summary) ? el('p', { className: 'nt-s', textContent: newsText(n.summary).slice(0, 260) + (newsText(n.summary).length > 260 ? '…' : '') }) : null])),
      { more: (c) => 'Show all ' + fmt.int(c) }) : el('p', { className: 'nt-empty', textContent: 'The court\'s news feed has not been read yet.' });
  } else if (ntTab === 'orders') {
    const cats = d3.groups(orders, (o) => o.category || 'General orders').sort((x, y) => y[1][0].date.localeCompare(x[1][0].date));
    if (ntCat && !cats.some(([c]) => c === ntCat)) ntCat = '';
    const yNow = +todayIso().slice(0, 4); const ys = d3.range(yNow - 15, yNow + 1);
    const yc = ys.map((y, i) => orders.filter((o) => (i ? +o.date.slice(0, 4) === y : +o.date.slice(0, 4) <= y)).length);
    const chips = el('div', { className: 'ad-kinds nt-cats' }); chips.setAttribute('role', 'group'); chips.setAttribute('aria-label', 'Category');
    [['', 'Every category', orders.length], ...cats.map(([c, l]) => [c, c, l.length])].forEach(([k, l, c]) => {
      const b = el('button', { type: 'button', className: 'ad-kind' }, l, el('b', { className: 'mono', textContent: fmt.int(c) }));
      b.setAttribute('aria-pressed', String(ntCat === k)); b.addEventListener('click', () => { ntCat = k; renderNotices(); }); chips.append(b);
    });
    const list = orders.filter((o) => !ntCat || (o.category || 'General orders') === ntCat);
    const yi = yc.indexOf(d3.max(yc));
    body = el('div', {},
      el('div', { className: 'nt-years' }, el('p', { className: 'nt-yh', textContent: orders.length ? 'The court\'s page lists ' + fmt.int(orders.length) + ' General Orders; the most in one year was ' + fmt.int(yc[yi]) + ', in ' + ys[yi] + (yi === 0 ? ' or earlier' : '') + '.' : '' }),
        sparkCols(yc, { label: 'General Orders', names: ys.map((y, i) => (i ? String(y) : y + ' or earlier')), fmt: (v) => fmt.int(v) }),
        el('div', { className: 'nt-yx mono' }, el('span', { textContent: (ys[0]) + ' or earlier' }), el('span', { textContent: String(yNow) }))),
      chips,
      list.length ? drawer(list.map((o) => ntRow(o.date, [el('span', { className: 'nt-h' }, ntLink(o.url, o.title), ntNew(o.first_seen))], ntCat ? null : chip('tag', { label: o.category || 'General orders' }))), { more: (c) => 'Show all ' + fmt.int(c) })
        : el('p', { className: 'nt-empty', textContent: 'The General Orders page has not been read yet.' }),
      el('p', { className: 'nt-src' }, el('a', { href: 'https://www.laed.uscourts.gov/attorney-information/rules-and-orders/general-orders', target: '_blank', rel: 'noopener noreferrer', textContent: 'The court\'s General Orders page ↗' })));
  } else {
    const n = (k) => ap.filter((a) => a.cls === k).length;
    const tiles = el('div', { className: 'tiles' }, ...CA5_CLASSES.filter(([k]) => k !== 'other' || n(k)).map(([k, l]) => factTile({ label: l, value: fmt.int(n(k)), count: ap.length ? Math.round((100 * n(k)) / ap.length) + '% of ' + fmt.int(ap.length) : '', few: ap.length < 5 })));
    body = el('div', {},
      ap.length ? el('p', { className: 'nt-yh', textContent: 'Decisions since ' + fmtDate(ca5Since()) + ', each listed under the judge who signed the latest dispositive ruling on file before the decision.' }) : null,
      tiles,
      ap.length ? drawer(ap.map((a) => ntRow(a.date, [el('span', { className: 'nt-h' }, el('b', { className: 'nt-disp c5-' + a.cls, textContent: a.disposition || 'Decided' }), ntLink(a.pdf, a.caption)),
        el('p', { className: 'nt-s' }, 'Fifth Circuit No. ' + a.ca5 + ' · ' + (a.kind || 'Opinion'))],
      el('span', { className: 'nt-side' }, chip('case', { id: a.case, label: a.case, href: caseHref(a.case) }), ca5Signer(a)))), { more: (c) => 'Show all ' + fmt.int(c) })
        : el('p', { className: 'nt-empty', textContent: 'The Fifth Circuit feed has not shown a civil appeal from this court yet.' }),
      el('p', { className: 'nt-src' }, el('a', { href: '#judges/appeals', textContent: 'Fifth Circuit decisions by judge →' }), ' ', el('a', { href: 'https://www.ca5.uscourts.gov/opinions', target: '_blank', rel: 'noopener noreferrer', textContent: 'Fifth Circuit opinions ↗' })));
  }
  const counts = { news: news.length, orders: orders.length, ca5: ap.length };
  const t = tabs({ items: NT_TABS.map(([k, l]) => [k, l + ' ' + fmt.int(counts[k])]), active: ntTab, label: 'Kind of notice', onChange: (k) => { ntTab = k; renderNotices(); } });
  const wrap = el('section', { className: 'ad-list nt-wrap' }, t.el, body);
  page.replaceChildren(head, wrap);
}

export { appealsOf, docketOf, drawSubTable, nextSubDates, noticeItem, noticeRows, subDates, renderNotices, subDatesItem, to24, yearTag };
