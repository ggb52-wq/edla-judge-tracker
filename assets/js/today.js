// Today: the landing page. STUB from the redesign foundation (Dec. 19, 2026); the case-dossier and Today builder
// replaces this file wholesale. It shows the shell's hooks: renderToday() fills <section id="page-today"> on its own,
// built from the shared components.
import { $, el, fmt, fmtDate, judgeHref, plural, state } from './shared.js';
import { chip, drawer, factTile, findingHead, infoPop } from './components.js';
import { follows } from './follow.js';
import { caseHref } from './cases.js';
import { cleanEvent } from './activity.js';

// "17:50" reads "5:50 p.m."
const clock = (hm) => { const [h, m] = hm.split(':').map(Number); return Number.isFinite(h) ? (h % 12 || 12) + ':' + String(m).padStart(2, '0') + ' ' + (h < 12 ? 'a.m.' : 'p.m.') : ''; };

function renderToday() {
  const D = state.data; const S = state.stats; const page = $('page-today');
  const feed = D.feed || [];
  const day = feed.length ? String(feed[0].at).slice(0, 10) : '';
  const rows = feed.filter((r) => String(r.at).slice(0, 10) === day);
  const cases = new Set(rows.map((r) => r.case)).size;
  const F = follows('case'); const FJ = follows('judge');
  const entryRow = (r) => el('div', { className: 'td-row' },
    el('span', { className: 'td-time mono', textContent: clock(String(r.at).slice(11, 16)) }),
    chip('case', { id: r.case, label: r.case, href: caseHref(r.case) }),
    el('span', { className: 'td-what' }, el('b', { textContent: cleanEvent(r.event) || r.event }), el('span', { className: 'td-title', textContent: r.title || '' })),
    r.judge && S.names[r.judge] ? chip('judge', { id: r.judge, label: S.names[r.judge], href: judgeHref(r.judge) }) : el('span'));
  page.replaceChildren(
    findingHead({ eyebrow: 'Today' + (day ? ' · ' + fmtDate(day) : ''), level: 1,
      finding: day ? ['The court\'s feed shows ', el('b', { textContent: fmt.int(rows.length) }), ' civil docket entries on ' + fmtDate(day) + ', in ' + plural(cases, 'case') + '.'] : 'The court\'s feed has not shown a civil docket entry yet.',
      info: ['Counts every civil docket entry the court\'s RSS feed showed that day. The feed keeps 24 hours; the site keeps 14 days of it.'] }),
    el('div', { className: 'tiles' },
      factTile({ label: 'Civil orders per working day, average judge', value: fmt.d1(S.totals.perDay / Math.max(1, S.orders.length)), count: plural(S.totals.orders, 'civil order') + ' since ' + fmtDate(S.since.orders), href: '#judges' }),
      factTile({ label: 'Written opinions on file', value: fmt.int(S.allOpinions.length), count: 'Since ' + fmtDate(S.since.opinions), href: '#opinions' }),
      factTile({ label: 'Cases you follow', value: fmt.int(F.length), count: FJ.length ? plural(FJ.length, 'judge') + ' followed' : 'Star a case to follow it', href: '#cases' })),
    el('section', { className: 'td-sec' },
      el('h2', { className: 'td-h' }, 'Latest docket entries', infoPop('Newest first, from the court\'s RSS feed. Each case and judge opens its page; hover for a summary.')),
      drawer(feed.slice(0, 40).map(entryRow), { more: (n) => 'Show ' + n + ' latest entries' })));
}

export { renderToday };
