// ---- Today: the landing page (#today, and an empty address)
// What changed since the reader's last visit: the cases, judges, attorneys, and firms the reader follows first; then the
// trials and hearings of the next seven days; then the written opinions worth reading; the court's pace as a strip.
import { $, addDays, ctToday, el, family, fmt, fmtDate, fmtShort, hashFor, isWorkday, judgeHref, nowStamp, outcomePill, linkKind, plural, sectionOf, state, store, utc } from './shared.js';
import { ctStamp } from './home.js';
import { caseData, caseHref } from './cases.js';
import { cleanEvent } from './activity.js';
import { calEvents, capShort, fmtTime } from './calendar.js';
import { chip, drawer, factTile, findingHead, infoPop } from './components.js';
import { follows } from './follow.js';

const NUMW = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten'];
const count = (n, one, many) => (n <= 10 ? NUMW[n] + ' ' + (n === 1 ? one : many || one + 's') : plural(n, one, many));
const lower = (s) => s.charAt(0).toLowerCase() + s.slice(1);
const since = (st) => ctStamp(st).replace(/\.$/, '');
const stampOf = (r) => r.date + 'T' + (r.time || '00:00');

// The last visit: read once per page load, then moved to now, so a reload within the visit keeps the same "since".
let visit = null;
function lastVisit() {
  if (visit) return visit;
  let prev = ''; try { prev = store.get('edla-last-visit') || ''; } catch (e) { /* private mode */ }
  visit = { prev, now: nowStamp() };
  store.set('edla-last-visit', visit.now);
  return visit;
}

// ---- the court's pace: civil orders per working day, the last 30 working days, as a strip of columns
function pulse() {
  const S = state.stats; const D = state.data;
  const H = new Set(D.calendar.filter((r) => r.kind === 'holiday').map((r) => r.date));
  const days = []; for (let d = S.rateThrough; days.length < 30 && d >= S.since.orders; d = addDays(d, -1)) if (isWorkday(d, H) && !S.feedGap.has(d)) days.unshift(d);
  const by = new Map(days.map((d) => [d, 0]));
  D.orders.forEach((o) => { if (by.has(o.date) && S.names[o.judge]) by.set(o.date, by.get(o.date) + 1); });
  const judges = D.judges.length;
  const vals = days.map((d) => by.get(d) / judges);
  const max = Math.max(...vals, 1);
  const last = days[days.length - 1]; const avg = vals.reduce((a, b) => a + b, 0) / (vals.length || 1);
  const bars = el('div', { className: 'td-pulse-bars' }, ...days.map((d, i) => {
    const b = el('i', { title: d3.utcFormat('%a, %b %-d')(utc(d)) + ': ' + fmt.d1(vals[i]) + ' civil orders per judge (' + fmt.int(by.get(d)) + ' in all)' });
    b.style.height = Math.max(4, (vals[i] / max) * 100) + '%'; if (d === last) b.className = 'last'; return b;
  }));
  bars.setAttribute('role', 'img'); bars.setAttribute('aria-label', 'Civil orders per judge on each of the last ' + days.length + ' working days');
  const avgLine = el('span', { className: 'td-pulse-avg' }); avgLine.style.bottom = (avg / max) * 100 + '%';
  bars.append(avgLine);
  return { el: el('div', { className: 'td-pulse' }, bars, el('div', { className: 'td-pulse-axis' }, el('span', { textContent: fmtShort(days[0]) }), el('span', { textContent: fmtShort(last) }))),
    last, lastVal: by.get(last), avg, days: days.length, perJudgeLast: vals[vals.length - 1] };
}

// ---- following: cases, judges, attorneys, firms
function followCases(since) {
  const S = state.stats;
  return follows('case').map((f) => { const C = caseData(f.id); const seen = f.seen || (f.added ? f.added + 'T00:00' : '');
    const fresh = seen ? C.entries.filter((e) => stampOf(e) > seen) : [];
    return { C, fresh, pending: C.motions.filter((m) => !m.ruled).length, next: C.upcoming[0], since };
  }).sort((a, b) => b.fresh.length - a.fresh.length || b.C.latest.localeCompare(a.C.latest)).map((x) => {
    const { C, fresh, pending, next } = x;
    const bits = [fresh.length ? el('span', { className: 'td-new', textContent: fresh.length + ' new' }) : null,
      el('span', { className: 'td-what', textContent: fresh.length ? cleanEvent(fresh[0].event) + ', ' + fmtShort(fresh[0].date) : C.entries.length ? 'Latest: ' + cleanEvent(C.entries[0].event) + ', ' + fmtShort(C.entries[0].date) : 'Nothing on file yet' })];
    const side = [pending ? count(pending, 'motion') + ' awaiting a ruling' : '', next ? 'Next: ' + next.what.toLowerCase() + ', ' + fmtShort(next.date) + (next.time ? ' ' + fmtTime(next.time) : '') : ''].filter(Boolean).join(' · ');
    return el('li', { className: 'td-row' + (fresh.length ? ' hot' : '') },
      el('div', { className: 'td-row-main' }, chip('case', { id: C.id, label: C.title ? capShort(C.title) : C.id, href: caseHref(C.id) }),
        el('span', { className: 'td-sub' }, el('span', { className: 'mono', textContent: C.id }), S.names[C.judge] ? ' · Judge ' + S.names[C.judge] : '')),
      el('div', { className: 'td-row-body' }, ...bits, side ? el('span', { className: 'td-side', textContent: side }) : null));
  });
}
function followJudges(since) {
  const S = state.stats;
  return follows('judge').filter((f) => S.names[f.id]).map((f) => {
    const from = (f.seen || since || '').slice(0, 10) || addDays(ctToday(), -7);
    const ops = S.allOpinions.filter((o) => o.judge === f.id && o.date > from);
    const ords = state.data.orders.filter((o) => o.judge === f.id && o.date > from).length;
    return el('li', { className: 'td-row' + (ops.length ? ' hot' : '') },
      el('div', { className: 'td-row-main' }, chip('judge', { id: f.id, label: 'Judge ' + S.names[f.id], href: judgeHref(f.id) }), el('span', { className: 'td-sub', textContent: sectionOf(f.id) ? 'Section ' + sectionOf(f.id) : '' })),
      el('div', { className: 'td-row-body' }, ops.length ? el('span', { className: 'td-new', textContent: count(ops.length, 'written opinion') }) : null,
        el('span', { className: 'td-what', textContent: (ops.length ? 'and ' : '') + plural(ords, 'civil order') + ' since ' + fmtShort(from) }),
        ops[0] ? el('a', { className: 'td-side', href: caseHref(ops[0].case), textContent: 'Latest: ' + cleanEvent(ops[0].event) + ' in ' + capShort(ops[0].title || ops[0].case) }) : null));
  });
}
function followCounsel() {
  return ['attorney', 'firm'].flatMap((k) => follows(k).map((f) => el('li', { className: 'td-row' },
    el('div', { className: 'td-row-main' }, chip(k, { id: f.id, label: f.label || f.id, href: hashFor('counsel', { cn: k === 'attorney' ? { atty: f.id } : { firm: f.id } }) }), el('span', { className: 'td-sub', textContent: k === 'attorney' ? 'Attorney' : 'Firm' })))));
}

// Busy civil cases this week, offered to a reader who follows nothing yet.
function suggestions() {
  const S = state.stats; const from = addDays(ctToday(), -7);
  return state.cases.filter((c) => S.names[c.judge] && /-cv-/.test(c.case) && c.last >= from && c.title).sort((a, b) => (b.orders + b.opinions) - (a.orders + a.opinions)).slice(0, 4)
    .map((c) => chip('case', { id: c.case, label: capShort(c.title), href: caseHref(c.case), note: 'Judge ' + S.names[c.judge] }));
}

// ---- the next seven days in court
const KIND = { trial: 'Trial', hearing: 'Hearing' };
function weekAhead() {
  const today = ctToday(); const end = addDays(today, 7);
  const ev = calEvents().events.filter((e) => e.civil !== false && e.case && (e.cat === 'trial' || e.cat === 'hearing') && !e.cancelled && e.src !== 'held' && e.date >= today && e.date < end);
  // One proceeding a day per case and kind; a trial's days stay separate.
  const seen = new Set(); const rows = ev.filter((e) => { const k = e.case + e.date + e.cat; if (seen.has(k)) return false; seen.add(k); return true; })
    .sort((a, b) => (a.date + (a.time || '99')).localeCompare(b.date + (b.time || '99')));
  return { rows, today, end };
}
function weekRibbon(rows, today) {
  const days = []; for (let i = 0; i < 7; i += 1) days.push(addDays(today, i));
  return el('ol', { className: 'td-week' }, ...days.map((d) => {
    const R = rows.filter((e) => e.date === d); const t = R.filter((e) => e.cat === 'trial').length; const h = R.length - t;
    const w = utc(d).getUTCDay(); const off = w === 0 || w === 6;
    return el('li', { className: (off ? 'off' : '') + (d === today ? ' now' : '') },
      el('a', { href: hashFor('calendar', { cal: { date: d, judge: '' } }), title: d3.utcFormat('%A, %B %-d')(utc(d)) + ': ' + plural(t, 'trial') + ', ' + plural(h, 'hearing') },
        el('span', { className: 'td-wd', textContent: d3.utcFormat('%a')(utc(d)) }), el('span', { className: 'td-wn', textContent: d3.utcFormat('%-d')(utc(d)) }),
        el('span', { className: 'td-wmarks' }, ...Array.from({ length: Math.min(t, 6) }, () => el('i', { className: 't' })), ...Array.from({ length: Math.min(h, 12) }, () => el('i', { className: 'h' })))));
  }));
}
function eventRow(e) {
  const S = state.stats;
  return el('li', { className: 'td-ev ' + e.cat },
    el('span', { className: 'td-evd' }, el('b', { textContent: d3.utcFormat('%a %-d')(utc(e.date)) }), el('small', { textContent: e.time ? fmtTime(e.time) : '' })),
    el('span', { className: 'td-evm' }, el('span', { className: 'td-kind', textContent: KIND[e.cat] || 'Setting' }), chip('case', { id: e.case, label: e.name || capShort(e.title || e.case), href: caseHref(e.case) }),
      el('span', { className: 'td-sub', textContent: [e.what !== KIND[e.cat] ? e.what : '', S.names[e.judge] ? 'Judge ' + S.names[e.judge] : '', e.room ? 'Courtroom ' + e.room : ''].filter(Boolean).join(' · ') })));
}

// ---- written opinions worth reading: dispositive rulings, long opinions, and the newest of each judge's
function worthReading() {
  const S = state.stats; const from = addDays(S.opThrough || ctToday(), -14);
  const pool = S.recent.filter((o) => o.date > from && !o.rr);
  const score = (o) => (o.merits ? 3 : 0) + (o.mcat && o.mcat !== 'othermotion' ? 1 : 0) + Math.min(3, (o.pages || 0) / 10) + (family(o.oc) === 'granted' && o.merits ? 0.5 : 0);
  return { rows: pool.slice().sort((a, b) => score(b) - score(a) || b.date.localeCompare(a.date)), all: pool, from };
}
function opinionRow(o) {
  const S = state.stats;
  const why = o.merits ? (o.r12 ? 'Rule 12' : o.r56 ? 'Rule 56' : 'Dispositive') : o.pages >= 20 ? 'Long opinion' : o.mcat ? 'Motion ruling' : 'Opinion';
  return el('li', { className: 'td-op' },
    el('span', { className: 'td-opwhy', textContent: why }),
    el('div', { className: 'td-opm' }, el('a', { className: 'td-optitle', href: caseHref(o.case), textContent: capShort(o.title || o.case) }),
      el('span', { className: 'td-sub' }, cleanEvent(o.event) + ' · ', el('a', { href: judgeHref(o.judge), textContent: 'Judge ' + (S.names[o.judge] || o.judge) }), ' · ' + fmtShort(o.date))),
    el('span', { className: 'td-opr' }, outcomePill(o), o.pages ? el('span', { className: 'td-pages', textContent: plural(o.pages, 'page') }) : null,
      linkKind(o) === 'pdf' ? el('a', { className: 'td-pdf', href: o.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF ↗' }) : null));
}

// ---- the side column: Fifth Circuit decisions and court notices
function sideNotes() {
  const D = state.data; const from = addDays(ctToday(), -60);
  const ap = ((D.appeals || {}).appeals || []).filter((a) => a.date >= from).sort((a, b) => b.date.localeCompare(a.date)).slice(0, 4);
  const N = D.notices || {};
  const notes = [...(N.news || []).map((n) => ({ ...n, kind: 'News' })), ...(N.orders || []).map((n) => ({ ...n, kind: 'General Order' }))]
    .filter((n) => (n.first_seen || n.date || '') >= addDays(ctToday(), -30)).sort((a, b) => (b.first_seen || b.date || '').localeCompare(a.first_seen || a.date || '')).slice(0, 4);
  return [ap.length ? el('section', { className: 'td-card' }, findingHead({ eyebrow: 'Fifth Circuit', finding: count(ap.length, 'decision') + ' in appeals from this court since ' + fmtShort(from) + '.', level: 3 }),
    el('ol', { className: 'td-mini' }, ...ap.map((a) => el('li', {}, el('b', { textContent: a.disposition || 'Decided' }), ' ', a.case ? el('a', { href: caseHref(a.case), textContent: capShort(a.caption || a.case) }) : capShort(a.caption || ''), el('span', { className: 'td-sub', textContent: ' · ' + fmtShort(a.date) })))),
    el('a', { className: 'td-go', href: '#notices', textContent: 'All decisions and notices →' })) : null,
  notes.length ? el('section', { className: 'td-card' }, findingHead({ eyebrow: 'Court notices', finding: count(notes.length, 'notice') + ' in the last 30 days.', level: 3 }),
    el('ol', { className: 'td-mini' }, ...notes.map((n) => el('li', {}, n.url ? el('a', { href: n.url, target: '_blank', rel: 'noopener noreferrer', textContent: n.title }) : n.title, el('span', { className: 'td-sub', textContent: ' · ' + n.kind + (n.date ? ', ' + fmtShort(n.date) : '') }))))) : null].filter(Boolean);
}

function renderToday() {
  const S = state.stats; const V = lastVisit(); const today = ctToday();
  document.title = 'Today · EDLA Analyzer';
  ensureCss();
  const P = pulse();
  const fc = followCases(V.prev); const fj = followJudges(V.prev); const fn = followCounsel();
  const newEntries = fc.filter((li) => li.classList.contains('hot')).length;
  const anyFollow = fc.length + fj.length + fn.length;

  // Hero: the date, one sentence on what changed, the pace strip.
  const lede = anyFollow ? (newEntries ? `${count(newEntries, 'case')} you follow ${newEntries === 1 ? 'has' : 'have'} new docket entries${V.prev ? ' since your last visit, ' + since(V.prev) : ''}.` : `The cases you follow do not have a new entry${V.prev ? ' since your last visit, ' + since(V.prev) : ''}.`)
    : `The court's 16 district judges entered ${plural(P.lastVal, 'civil order')} on ${fmtDate(P.last)}.`;
  const hero = el('header', { className: 'td-hero' },
    el('div', { className: 'td-hero-main' },
      el('p', { className: 'td-date', textContent: d3.utcFormat('%A, %B %-d, %Y')(utc(today)) }),
      el('h1', { id: 'td-title', textContent: lede })),
    el('div', { className: 'td-hero-pulse' },
      el('p', { className: 'td-pulse-label' }, el('b', { textContent: fmt.d1(P.avg) }), ' civil orders per judge per working day over the last ' + P.days + ' working days ', infoPop(['Civil orders the court\'s RSS feed showed for the 16 district judges, divided by 16, for each working day through ' + fmtDate(S.rateThrough) + '. Days the feed was not read are left out. ', el('a', { href: 'methodology.html#rates', textContent: 'How we count' })])),
      P.el));

  // Following
  const followSect = anyFollow ? el('section', { className: 'td-sect', id: 'td-follow' },
    findingHead({ eyebrow: 'Following', finding: plural(fc.length, 'case') + (fj.length ? ', ' + plural(fj.length, 'judge') : '') + (fn.length ? ', ' + plural(fn.length, 'attorney or firm', 'attorneys and firms') : '') + ' you follow.', id: 'td-follow-h' }),
    fc.length ? drawer(fc, { limit: 5, tag: 'ol', className: 'td-rows', more: () => 'All ' + fc.length + ' cases' }) : null,
    fj.length ? drawer(fj, { limit: 5, tag: 'ol', className: 'td-rows' }) : null,
    fn.length ? drawer(fn, { limit: 5, tag: 'ol', className: 'td-rows' }) : null,
    el('p', { className: 'td-go' }, el('a', { href: '#cases', textContent: 'My cases: look up a case and manage the list →' })))
    // A new reader: one line of busy cases, below the court's own news.
    : el('section', { className: 'td-sect td-follow-new', id: 'td-follow' },
      el('div', { className: 'td-follow-line' }, el('span', { className: 'td-follow-k', textContent: 'Follow a case, judge, or attorney with the star. Busy this week:' }), ...suggestions()));

  // The next seven days
  const W = weekAhead(); const trials = W.rows.filter((e) => e.cat === 'trial'); const hearings = W.rows.filter((e) => e.cat === 'hearing');
  const trialCases = new Set(trials.map((e) => e.case)).size;
  const weekSect = el('section', { className: 'td-sect', id: 'td-week' },
    findingHead({ eyebrow: 'The next seven days', finding: W.rows.length ? `${trialCases ? count(trialCases, 'civil trial') : 'No civil trial'} and ${hearings.length ? count(hearings.length, 'hearing').toLowerCase() : 'no hearing'} ${trialCases + hearings.length === 1 ? 'is' : 'are'} set through ${fmtDate(addDays(W.end, -1))}.` : 'The court\'s calendar does not show a civil trial or hearing in the next seven days.', id: 'td-week-h',
      info: ['From the court\'s seven-day calendar and settings stated in docket text. Settlement conferences and criminal matters are left off. ', el('a', { href: 'methodology.html#calendar', textContent: 'How we count' })] }),
    W.rows.length >= 3 ? weekRibbon(W.rows, W.today) : null,
    W.rows.length ? drawer([...trials, ...hearings].sort((a, b) => (a.cat === 'trial') === (b.cat === 'trial') ? (a.date + (a.time || '99')).localeCompare(b.date + (b.time || '99')) : a.cat === 'trial' ? -1 : 1).map(eventRow), { limit: 5, tag: 'ol', className: 'td-evs', more: () => 'All ' + W.rows.length + ' settings' }) : null,
    el('p', { className: 'td-go' }, el('a', { href: '#calendar', textContent: 'The calendar →' })));

  // Opinions worth reading
  const O = worthReading(); const merits = O.all.filter((o) => o.merits).length;
  const opSect = el('section', { className: 'td-sect', id: 'td-read' },
    findingHead({ eyebrow: 'Worth reading', finding: O.all.length ? `The judges issued ${plural(O.all.length, 'written opinion')} since ${fmtDate(O.from)}; ${merits === 1 ? 'one decides' : fmt.int(merits) + ' decide'} a Rule 12 or Rule 56 motion or follow a trial.` : 'The site does not have a written opinion from the last 14 days yet.', id: 'td-read-h',
      info: ['Ordered by weight: rulings on Rule 12 and Rule 56 motions and after trial first, then other motion rulings, then length. Reports and recommendations are left out. ', el('a', { href: 'methodology.html#today-page', textContent: 'How we count' })] }),
    O.rows.length ? drawer(O.rows.slice(0, 40).map(opinionRow), { limit: 5, tag: 'ol', className: 'td-ops', more: () => 'More opinions' }) : null,
    el('p', { className: 'td-go' }, el('a', { href: '#opinions', textContent: 'Search every opinion →' })));

  // Court figures
  const perJudge = S.totals.perDay / Math.max(1, state.data.judges.length);
  const figs = el('section', { className: 'td-card td-figs' }, findingHead({ eyebrow: 'The court', finding: `The average district judge has entered ${fmt.d1(perJudge)} civil orders per working day since ${fmtDate(S.since.orders)}, and ${fmt.d1(P.avg)} over the last ${P.days} working days.`, level: 3 }),
    el('div', { className: 'td-figgrid' },
      factTile({ value: fmt.int(S.totals.opinions), label: 'Written opinions', count: 'since ' + fmtDate(S.since.opinions), href: '#opinions' }),
      factTile({ value: fmt.int(S.allMotions.filter((m) => !m.ruled && m.past).length), label: 'Motions under submission without a ruling found', count: 'filed since ' + fmtDate(S.motionsSince), href: '#motions/pending' })));

  $('page-today').replaceChildren(el('div', { className: 'td' }, hero,
    el('div', { className: 'td-grid' }, el('div', { className: 'td-main' }, ...(anyFollow ? [followSect, weekSect] : [weekSect, followSect]), opSect), el('aside', { className: 'td-aside' }, figs, ...sideNotes()))));
}

let cssDone = false;
function ensureCss() { if (cssDone) return; cssDone = true; const href = new URL('../dossier.css', import.meta.url); href.search = new URL(import.meta.url).search; document.head.append(el('link', { rel: 'stylesheet', href: href.href })); }

export { renderToday };
