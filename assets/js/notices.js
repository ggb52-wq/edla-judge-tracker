import { $, ctToday, el, fmtDate, fmtShort, isFresh, judgeHref, judgesAlpha, state, todayIso, utc } from './shared.js';
import { caseNumLink } from './cases.js';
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

export { appealsOf, docketOf, drawSubTable, nextSubDates, noticeItem, noticeRows, subDates, subDatesItem, to24, yearTag };
