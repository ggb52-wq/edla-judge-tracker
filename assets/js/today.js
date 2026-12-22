// ---- Today: the landing page (#today, and an empty address)
// What changed since the reader's last visit: the cases, judges, attorneys, and firms the reader follows first; then the
// trials and hearings of the next seven days; then the written opinions worth reading; the court's pace as a strip.
import { $, addDays, ctToday, el, family, fmt, fmtDate, fmtShort, hashFor, isWorkday, judgeHref, nowStamp, outcomePill, linkKind, plural, sectionOf, state, store, utc } from './shared.js';
import { ctStamp, lastCheck } from './home.js';
import { caseData, caseHref, ensureCss, stampOf } from './cases.js';
import { cleanEvent } from './activity.js';
import { caseIndex } from './judge.js';
import { pendingRows } from './pending.js';
import { calEvents, capShort, fmtTime } from './calendar.js';
import { chip, drawer, factTile, findingHead, infoPop } from './components.js';
import { follows } from './follow.js';

const NUMW = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten'];
const count = (n, one, many) => (n <= 10 ? NUMW[n] + ' ' + (n === 1 ? one : many || one + 's') : plural(n, one, many));
const since = (st) => ctStamp(st).replace(/\.$/, '');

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
  return { last, lastVal: by.get(last), avg, days: days.length, days_: days, vals, max, by, perJudgeLast: vals[vals.length - 1] };
}

// ---- following: cases, judges, attorneys, firms, as table rows
function followCases(since) {
  const S = state.stats;
  return follows('case').map((f) => { const C = caseData(f.id); const seen = f.seen || (f.added ? f.added + 'T00:00' : '');
    const fresh = seen ? C.entries.filter((e) => stampOf(e) > seen) : [];
    return { C, fresh, pending: C.motions.filter((m) => !m.ruled).length, next: C.upcoming[0], since };
  }).sort((a, b) => b.fresh.length - a.fresh.length || b.C.latest.localeCompare(a.C.latest)).map((x) => {
    const { C, fresh, pending, next } = x;
    const what = fresh.length ? cleanEvent(fresh[0].event) + ', ' + fmtShort(fresh[0].date) : C.entries.length ? cleanEvent(C.entries[0].event) + ', ' + fmtShort(C.entries[0].date) : 'Nothing on file yet';
    const side = [pending ? count(pending, 'motion') + ' awaiting a ruling' : '', next ? 'Next: ' + next.what.toLowerCase() + ', ' + fmtShort(next.date) + (next.time ? ' ' + fmtTime(next.time) : '') : ''].filter(Boolean).join(' · ');
    x.node = el('tr', { className: fresh.length ? 'hot' : '' },
      el('td', {}, el('a', { className: 'ttl', href: caseHref(C.id), textContent: C.title ? capShort(C.title) : C.id }),
        el('span', { className: 's' }, el('span', { className: 'mono', textContent: C.id }), S.names[C.judge] ? ' · Judge ' + S.names[C.judge] : '')),
      el('td', {}, fresh.length ? el('span', { className: 'tb-tag new', textContent: fresh.length + ' new' }) : null, (fresh.length ? '' : 'Latest: ') + what, side ? el('span', { className: 's', textContent: side }) : null));
    return x;
  });
}
function followJudges(since) {
  const S = state.stats;
  return follows('judge').filter((f) => S.names[f.id]).map((f) => {
    const from = (f.seen || since || '').slice(0, 10) || addDays(ctToday(), -7);
    const ops = S.allOpinions.filter((o) => o.judge === f.id && o.date > from);
    const ords = state.data.orders.filter((o) => o.judge === f.id && o.date > from).length;
    return el('tr', { className: ops.length ? 'hot' : '' },
      el('td', {}, el('a', { className: 'ttl', href: judgeHref(f.id), textContent: 'Judge ' + S.names[f.id] }), el('span', { className: 's', textContent: sectionOf(f.id) ? 'Section ' + sectionOf(f.id) : '' })),
      el('td', {}, (ops.length ? count(ops.length, 'written opinion') + ' and ' : '') + plural(ords, 'civil order') + ' since ' + fmtShort(from),
        ops[0] ? el('span', { className: 's' }, 'Latest: ', el('a', { href: caseHref(ops[0].case), textContent: cleanEvent(ops[0].event) + ' in ' + capShort(ops[0].title || ops[0].case) })) : null));
  });
}
function followCounsel() {
  return ['attorney', 'firm'].flatMap((k) => follows(k).map((f) => el('tr', {},
    el('td', {}, el('a', { className: 'ttl', href: hashFor('counsel', { cn: k === 'attorney' ? { atty: f.id } : { firm: f.id } }), textContent: f.label || f.id }), el('span', { className: 's', textContent: k === 'attorney' ? 'Attorney' : 'Firm' })),
    el('td', { textContent: 'Open the ' + (k === 'attorney' ? 'attorney' : 'firm') + '\u2019s cases on the Counsel page' }))));
}

// Busy civil cases this week, offered to a reader who follows nothing yet.
function suggestionRows() {
  const S = state.stats; const from = addDays(ctToday(), -7);
  return state.cases.filter((c) => S.names[c.judge] && /-cv-/.test(c.case) && c.last >= from && c.title).sort((a, b) => (b.orders + b.opinions) - (a.orders + a.opinions)).slice(0, 6)
    .map((c) => el('li', {}, el('a', { href: caseHref(c.case), textContent: capShort(c.title) }), el('span', { textContent: 'Judge ' + S.names[c.judge] })));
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
// ---- written opinions worth reading: dispositive rulings, long opinions, and the newest of each judge's
function worthReading() {
  const S = state.stats; const from = addDays(S.opThrough || ctToday(), -14);
  const pool = S.recent.filter((o) => o.date > from && !o.rr);
  const score = (o) => (o.merits ? 3 : 0) + (o.mcat && o.mcat !== 'othermotion' ? 1 : 0) + Math.min(3, (o.pages || 0) / 10) + (family(o.oc) === 'granted' && o.merits ? 0.5 : 0);
  return { rows: pool.slice().sort((a, b) => score(b) - score(a) || b.date.localeCompare(a.date)), all: pool, from };
}
// ---- the daily briefing (Dec. 21, 2026): a masthead that separates today's date from the last day on file, five
// figures with their change against a stated baseline, then the reader's cases, the new written opinions as a table,
// and a side column of the week ahead, the court's pace, the Fifth Circuit, notices, and court figures.
const wd = (d) => d3.utcFormat('%a')(utc(d)) + '., ' + fmtShort(d);
const pctChange = (v, base) => (base > 0 ? (v - base) / base : null);
function delta(v, base, label) {
  const c = pctChange(v, base); if (c == null) return null;
  const cls = Math.abs(c) < 0.05 ? 'flat' : c > 0 ? 'up' : 'down';
  const word = cls === 'flat' ? 'about the same as' : (c > 0 ? '+' : '−') + Math.round(Math.abs(c) * 100) + '% against';
  return el('span', { className: 'tb-ks' }, el('span', { className: 'tb-delta ' + cls, textContent: word }), ' ' + label);
}
function kpi({ label, value, unit, sub, href, spark, title }) {
  const n = el(href ? 'a' : 'div', { className: 'tb-kpi' });
  if (href) n.href = href; if (title) n.title = title;
  n.append(el('span', { className: 'tb-kl', textContent: label }), el('span', { className: 'tb-kv' }, value, unit ? el('small', { textContent: unit }) : null), ...[].concat(sub || []).filter(Boolean));
  if (spark) n.append(spark);
  return n;
}
// Written opinions on file in the seven days through d, and the mean of the eight weeks before.
function opinionWeeks() {
  const S = state.stats; const end = S.opThrough || ctToday();
  const ops = state.data.opinions.filter((o) => !Number(o.rr) && S.names[o.judge]);
  const inWin = (a, b) => ops.filter((o) => o.date > a && o.date <= b).length;
  const now = inWin(addDays(end, -7), end);
  const prior = d3.range(1, 9).map((i) => inWin(addDays(end, -7 * (i + 1)), addDays(end, -7 * i)));
  return { now, base: d3.mean(prior), end };
}
function opTable(rows) {
  const S = state.stats;
  const tr = (o) => {
    const kind = o.merits ? (o.r12 ? 'Rule 12' : o.r56 ? 'Rule 56' : 'After trial') : o.mcat ? 'Motion' : 'Order';
    return el('tr', {},
      el('td', { className: 'd', textContent: fmtShort(o.date) }),
      el('td', { className: 'k' }, el('span', { className: 'tb-k' + (o.merits ? ' m' : o.mcat ? '' : ' o'), textContent: kind })),
      el('td', { className: 'c' }, el('a', { className: 'ttl', href: caseHref(o.case), textContent: capShort(o.title || o.case) }), el('span', { className: 'ev', textContent: cleanEvent(o.event) })),
      el('td', { className: 'j' }, el('a', { href: judgeHref(o.judge), textContent: S.names[o.judge] || o.judge })),
      el('td', { className: 'o' }, outcomePill(o) || el('span', { className: 'dim', textContent: '—' })),
      el('td', { className: 'p r' }, o.pages ? plural(o.pages, 'p.', 'pp.') : '', linkKind(o) === 'pdf' ? el('a', { href: o.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF', title: 'Open the opinion (PDF)' }) : null));
  };
  const body = el('tbody', {}, ...rows.slice(0, 10).map(tr));
  const t = el('table', { className: 'tb-ops' }, el('thead', {}, el('tr', {}, ...['Date', 'Ruling', 'Case', 'Judge', 'Outcome', ''].map((h, i) => el('th', { className: i === 5 ? 'r' : '', textContent: h })))), body);
  const box = el('div', {}, t);
  if (rows.length > 10) {
    const b = el('button', { type: 'button', className: 'drawer-more tb-show', textContent: 'Show all ' + rows.length });
    b.setAttribute('aria-expanded', 'false');
    b.addEventListener('click', () => { const open = b.getAttribute('aria-expanded') !== 'true'; body.replaceChildren(...(open ? rows : rows.slice(0, 10)).map(tr)); b.setAttribute('aria-expanded', String(open)); b.textContent = open ? 'Show fewer' : 'Show all ' + rows.length; });
    box.append(b);
  }
  return box;
}
// ---- the briefing (Dec. 22, 2026): an open-weight model's account of the recent written opinions, from
// data/briefing.json (scripts/briefing.py). The lead names rulings by markers [n]; each marker links to the ruling's card
// below. Every field is set as text, never as markup: the model read court PDFs, and its words are data here.
const modelName = (m) => String(m || '').replace(/^.*\//, '') || 'an open-weight model';
function briefParas(text, num) {
  const p = el('p');
  String(text).split(/(\[\d{1,2}\])/).forEach((part) => {
    const m = /^\[(\d{1,2})\]$/.exec(part);
    if (m && num(+m[1])) { const n = +m[1]; p.append(el('a', { className: 'bf-mark', href: '#bf-' + n, textContent: String(n), title: 'Read the ruling below' })); }
    else if (!m) p.append(part);
  });
  return p;
}
function briefCard(it, n) {
  const S = state.stats;
  const op = S.allOpinions.find((o) => o.case === it.case && String(o.doc) === String(it.doc)) || {};
  const meta = el('p', { className: 'bf-meta' },
    el('a', { href: judgeHref(it.judge), textContent: it.judge_name || ('Judge ' + (S.names[it.judge] || it.judge)) }),
    ' · ' + fmtShort(it.date) + (op.pages ? ' · ' + plural(op.pages, 'page') : ''),
    ' · ', el('a', { href: caseHref(it.case), className: 'mono', textContent: it.case }),
    op.oc ? ' · ' : '', op.oc ? outcomePill(op) : null,
    linkKind(op) === 'pdf' ? ' · ' : '', linkKind(op) === 'pdf' ? el('a', { href: op.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'Read the opinion (PDF)' }) : null);
  return el('article', { className: 'bf-card', id: n ? 'bf-' + n : undefined, tabIndex: -1 },
    el('p', { className: 'bf-topic' }, n ? el('span', { className: 'bf-n', textContent: String(n) }) : null, it.topic || ''),
    el('h3', {}, el('a', { href: caseHref(it.case), textContent: it.headline })),
    el('p', { className: 'bf-case', textContent: capShort(it.title || it.case) }),
    meta,
    el('p', { className: 'bf-sum', textContent: it.summary }),
    it.quote ? el('blockquote', { className: 'bf-quote', textContent: '\u201c' + it.quote + '\u201d' }) : null,
    (it.authorities || []).length ? el('p', { className: 'bf-auth' }, el('span', { textContent: 'Authorities relied on: ' }), it.authorities.join('; ')) : null);
}
function briefing() {
  const B = state.data.briefing || {};
  // Digests written under a prompt since replaced (v below 2) stay out until the model writes them again.
  const items = Object.fromEntries(Object.entries(B.items || {}).filter(([, it]) => (it.v || 1) >= 2));
  const lead = B.lead && (B.lead.keys || []).every((k) => items[k]) ? B.lead : null;
  const S = state.stats;
  const inRoster = (it) => S.names[it.judge];
  const leadKeys = lead ? lead.keys : [];
  const latest = Object.values(items).reduce((a, it) => (it.date > a ? it.date : a), '');
  if (!latest) return null;
  const from = addDays(latest, -14);
  const rest = Object.entries(items).filter(([k, it]) => !leadKeys.includes(k) && !it.routine && it.date > from && inRoster(it))
    .sort((a, b) => b[1].significance - a[1].significance || b[1].date.localeCompare(a[1].date));
  const cards = leadKeys.map((k, i) => briefCard(items[k], i + 1));
  if (!lead) cards.push(...rest.splice(0, 5).map(([, it]) => briefCard(it, 0)));
  if (!cards.length) return null;
  const models = [...new Set([lead && lead.model, ...leadKeys.map((k) => items[k].model)].filter(Boolean).map(modelName))];
  const head = lead ? el('div', { className: 'bf-lead' },
    el('h3', { className: 'bf-title', textContent: lead.title }),
    lead.dek ? el('p', { className: 'bf-dek', textContent: lead.dek }) : null,
    ...lead.paragraphs.map((t) => briefParas(t, (n) => n >= 1 && n <= leadKeys.length))) : null;
  const more = rest.length ? el('div', { className: 'bf-rest' }, el('h4', { textContent: 'Other rulings of the last two weeks' }),
    drawer(rest.map(([, it]) => el('div', { className: 'bf-more' }, el('a', { href: caseHref(it.case), textContent: it.headline }),
      el('span', { className: 's', textContent: [it.topic, capShort(it.title || it.case), fmtShort(it.date)].filter(Boolean).join(' · ') }))), { limit: 4 })) : null;
  return sect(lead ? 'The briefing' : 'Rulings worth reading', lead ? fmtShort(lead.from) + (lead.to !== lead.from ? ' to ' + fmtShort(lead.to) : '') : '', moreLink('methodology.html#briefing', 'How it is written'),
    head, el('div', { className: 'bf-cards' }, ...cards), more,
    el('p', { className: 'bf-note' }, `Written by ${models.join(' and ') || 'an open-weight language model'} from the text of each opinion. Before publishing, the site checks every quotation, number, and judge\u2019s name against the opinion. Read the opinion before relying on a summary.`));
}

// ---- new civil cases (Dec. 22, 2026, replacing the court's pace on this page): complaints, notices of removal, and
// habeas petitions the court's feed has shown, one row per case, with the judge and nature of suit when on file.
const NEW_RE = /^(?:(?:verified|class action)\s+)?complaint\b|^notice of removal|^petition\b/i;
function newCases() {
  const feed = (state.data.feed || []).filter((r) => /-cv-/.test(r.case) && NEW_RE.test(r.event || '') && !/amended/i.test(r.event || ''));
  const CI = caseIndex(); const pend = new Map(pendingRows().map((r) => [r.case, r]));
  const seen = new Map();
  feed.slice().sort((a, b) => a.at.localeCompare(b.at)).forEach((r) => { if (!seen.has(r.case)) seen.set(r.case, r); });
  const S = state.stats;
  return [...seen.values()].map((r) => {
    const dk = CI.docket.get(r.case) || {}; const p = pend.get(r.case) || {};
    const judge = [r.judge, CI.owner.get(r.case), p.judge, dk.judge].find((j) => S.names[j]) || '';
    const kind = /^notice of removal/i.test(r.event) ? 'Removal' : /habeas|28:22/i.test(r.event) ? 'Habeas' : /^petition/i.test(r.event) ? 'Petition' : 'Complaint';
    return { case: r.case, title: r.title || dk.title || '', date: r.at.slice(0, 10), kind, judge, nos: dk.nos || p.nos || '' };
  }).sort((a, b) => b.date.localeCompare(a.date) || b.case.localeCompare(a.case));
}
function newCasesSect(rows) {
  const S = state.stats; const since = (state.data.feed || []).reduce((a, r) => (!a || r.at < a ? r.at : a), '').slice(0, 10);
  const rem = rows.filter((r) => r.kind === 'Removal').length; const hab = rows.filter((r) => r.kind === 'Habeas').length;
  const tr = (r) => el('tr', {},
    el('td', { className: 'd', textContent: fmtShort(r.date) }),
    el('td', { className: 'k' }, el('span', { className: 'tb-k' + (r.kind === 'Removal' ? ' m' : r.kind === 'Complaint' ? '' : ' o'), textContent: r.kind })),
    el('td', { className: 'c' }, el('a', { className: 'ttl', href: caseHref(r.case), textContent: capShort(r.title || r.case) }), el('span', { className: 'ev', textContent: r.case + (r.nos ? ' · ' + r.nos : '') })),
    el('td', { className: 'j' }, S.names[r.judge] ? el('a', { href: judgeHref(r.judge), textContent: S.names[r.judge] }) : el('span', { className: 'dim', textContent: '—' })));
  const body = el('tbody', {}, ...rows.slice(0, 10).map(tr));
  const box = el('div', {}, el('table', { className: 'tb-ops tb-new' }, el('thead', {}, el('tr', {}, ...['Filed', 'By', 'Case', 'Judge'].map((h) => el('th', { textContent: h })))), body));
  if (rows.length > 10) {
    const b = el('button', { type: 'button', className: 'drawer-more tb-show', textContent: 'Show all ' + rows.length }); b.setAttribute('aria-expanded', 'false');
    b.addEventListener('click', () => { const open = b.getAttribute('aria-expanded') !== 'true'; body.replaceChildren(...(open ? rows : rows.slice(0, 10)).map(tr)); b.setAttribute('aria-expanded', String(open)); b.textContent = open ? 'Show fewer' : 'Show all ' + rows.length; });
    box.append(b);
  }
  const noJ = rows.filter((r) => !r.judge).length;
  return sect('New civil cases since ' + fmtShort(since), plural(rows.length, 'case'), moreLink(hashFor('activity', { act: { judge: '', kind: 'newcase', days: 14 } }), 'All new filings'),
    el('p', { className: 'tb-sub' }, `The court's feed has shown ${plural(rows.length, 'new civil case')} since ${fmtDate(since)}: ${fmt.int(rows.length - rem - hab)} by complaint or petition, ${fmt.int(rem)} by notice of removal, and ${fmt.int(hab)} by habeas petition.` + (noJ ? ` The site does not have the assigned judge on file for ${fmt.int(noJ)} of them yet.` : '')),
    rows.length ? box : el('p', { className: 'tb-empty', textContent: 'The court\u2019s feed has not shown a new civil case in the last 14 days.' }));
}
// ---- motions longest under submission without a ruling found (the list behind the figure in the header row)
function ripeMotions() {
  const S = state.stats;
  return S.allMotions.filter((m) => m.past && S.names[m.judge] && m.kind !== 'procedural').sort((a, b) => b.daysPast - a.daysPast || a.case.localeCompare(b.case));
}
function ripeSect(rows, all) {
  const S = state.stats; const top = rows[0];
  const caseTitle = new Map(state.cases.map((c) => [c.case, c.title]));
  return sect('Longest under submission', plural(all, 'motion'), moreLink(hashFor('motions', { mt: { judge: '', view: 'past' }, mo: { type: 'pending' } }), 'All'),
    el('p', { className: 'tb-sub' }, top ? `${plural(rows.length, 'contested motion')} filed since ${fmtDate(S.motionsSince)} ${rows.length === 1 ? 'is' : 'are'} past the submission date without a ruling found; the motion under submission longest has waited ${plural(top.daysPast, 'day')}. "est." marks a submission date estimated from the judge's calendar.` : 'Every motion past its submission date has a ruling matched to it.'),
    rows.length ? el('ol', { className: 'tb-list tb-ripe' }, ...rows.slice(0, 8).map((m) => el('li', {},
      el('b', { textContent: plural(m.daysPast, 'day') }), ' ', el('a', { href: caseHref(m.case), textContent: capShort(caseTitle.get(m.case) || m.title || m.case) }),
      el('span', { className: 's', textContent: [cleanEvent(m.event), 'Judge ' + S.names[m.judge], 'submitted ' + fmtShort(m.submit) + (m.subEst ? ' (est.)' : '')].join(' · ') })))) : null);
}

function sect(title, n, more, ...body) {
  return el('section', { className: 'tb-sec' }, el('header', {}, el('h2', {}, title, n != null && n !== '' ? el('span', { className: 'n', textContent: n }) : null), more || null), ...body.filter(Boolean));
}
const moreLink = (href, text) => el('a', { className: 'tb-more', href, textContent: text });

function renderToday() {
  const S = state.stats; const V = lastVisit(); const today = ctToday();
  document.title = 'Today · EDLA Analyzer';
  ensureCss();
  const P = pulse();
  const judges = state.data.judges.length;
  const chk = lastCheck();

  // Masthead: today's date apart from the last full day on file and the last check of the feed.
  const mast = el('header', { className: 'tb-mast' },
    el('div', {}, el('h1', { id: 'td-title', textContent: 'Daily briefing' }),
      el('p', { className: 'tb-dates' },
        el('span', {}, el('b', { textContent: d3.utcFormat('%A')(utc(today)) + ', ' + fmtDate(today) })),
        el('span', {}, 'Last full day of orders: ', el('b', { textContent: wd(P.last) })),
        el('span', {}, 'Written opinions on file through ', el('b', { textContent: fmtShort(S.opThrough) })),
        chk ? el('span', { className: chk.stale ? 'warn' : '' }, 'Feed checked ' + chk.stamp) : null)),
    el('p', { className: 'tb-mast-r' }, el('a', { href: 'methodology.html#today-page', textContent: 'How this page is built' })));

  // Five figures, each against a stated baseline.
  const W = weekAhead(); const trials = W.rows.filter((e) => e.cat === 'trial'); const hearings = W.rows.filter((e) => e.cat === 'hearing');
  const trialCases = new Set(trials.map((e) => e.case)).size;
  const OW = opinionWeeks();
  const NC = newCases(); const RM = ripeMotions(); const awaiting = RM.length;
  const fc = followCases(V.prev); const fj = followJudges(V.prev); const fn = followCounsel();
  const anyFollow = fc.length + fj.length + fn.length;
  const hot = fc.filter((r) => r.fresh.length).length;
  const ap = ((state.data.appeals || {}).appeals || []).filter((a) => a.date >= addDays(today, -60));
  const kpis = el('div', { className: 'tb-kpis' },
    kpi({ label: 'New civil cases, 7 days', value: fmt.int(NC.filter((r) => r.date > addDays(today, -7)).length), sub: el('span', { className: 'tb-ks', textContent: fmt.int(NC.filter((r) => r.date > addDays(today, -7) && r.kind === 'Removal').length) + ' removed from state court' }), href: '#td-new',
      title: 'Complaints, notices of removal, and petitions that opened a civil case, from the court\'s feed' }),
    kpi({ label: 'Written opinions, 7 days to ' + fmtShort(OW.end), value: fmt.int(OW.now), sub: delta(OW.now, OW.base, '8-week average of ' + fmt.d1(OW.base || 0)), href: '#opinions' }),
    kpi({ label: 'Contested motions under submission, no ruling found', value: fmt.int(awaiting), sub: el('span', { className: 'tb-ks', textContent: RM.length ? 'longest ' + plural(RM[0].daysPast, 'day') + ' · filed since ' + fmtDate(S.motionsSince) : 'filed since ' + fmtDate(S.motionsSince) }), href: '#td-ripe' }),
    kpi({ label: 'Civil trials and hearings, next 7 days', value: fmt.int(trialCases + hearings.length), sub: el('span', { className: 'tb-ks', textContent: plural(trialCases, 'trial') + ' · ' + plural(hearings.length, 'hearing') + ' through ' + fmtShort(addDays(W.end, -1)) }), href: '#calendar' }),
    anyFollow ? kpi({ label: 'Your cases with new entries', value: fmt.int(hot), unit: 'of ' + fmt.int(fc.length), sub: el('span', { className: 'tb-ks', textContent: V.prev ? 'since your last visit, ' + since(V.prev) : 'since you started following' }), href: '#cases' })
      : kpi({ label: 'Fifth Circuit decisions, 60 days', value: fmt.int(ap.length), sub: el('span', { className: 'tb-ks', textContent: 'in appeals from this court' }), href: '#notices' }));

  // Main column: the reader's cases, then the new written opinions.
  const main = [];
  const brief = briefing(); if (brief) main.push(brief);
  if (anyFollow) {
    const rows = [...fc.map((r) => r.node), ...fj, ...fn];
    main.push(sect('Following', plural(fc.length, 'case') + (fj.length ? ' · ' + plural(fj.length, 'judge') : '') + (fn.length ? ' · ' + fmt.int(fn.length) + ' counsel' : ''), moreLink('#cases', 'My cases'),
      el('table', { className: 'tb-follow' }, el('tbody', {}, ...rows))));
  }
  const O = worthReading(); const merits = O.all.filter((o) => o.merits).length;
  let opFilter = 'all';
  const opBox = el('div');
  const drawOps = () => { const rows = (opFilter === 'merits' ? O.all.filter((o) => o.merits) : O.all); opBox.replaceChildren(rows.length ? opTable(rows) : el('p', { className: 'tb-empty', textContent: 'The site does not have a written opinion of this kind from the last 14 days.' })); };
  const seg = el('div', { className: 'seg', role: 'group', ariaLabel: 'Which opinions' }, ...[['all', 'All ' + O.all.length], ['merits', 'Dispositive ' + merits]].map(([k, t]) => {
    const b = el('button', { type: 'button', textContent: t }); b.setAttribute('aria-pressed', String(k === opFilter));
    b.addEventListener('click', () => { opFilter = k; seg.querySelectorAll('button').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); drawOps(); }); return b; }));
  drawOps();
  main.push(sect('Written opinions since ' + fmtShort(addDays(O.from, 1)), '', el('span', { style: 'display:flex;gap:12px;align-items:center' }, seg, moreLink('#opinions', 'Search all opinions')),
    el('p', { className: 'tb-sub' }, `${plural(O.all.length, 'written opinion')} by the district judges in the last 14 days, newest first; ${merits === 1 ? 'one decides' : fmt.int(merits) + ' decide'} a Rule 12 or Rule 56 motion or follow a trial. Reports and recommendations are left out.`),
    opBox));
  const ncs = newCasesSect(NC); ncs.id = 'td-new'; main.push(ncs);

  // Side column.
  const side = [];
  const days = []; for (let i = 0; i < 7; i += 1) days.push(addDays(today, i));
  const KINDTAG = (e) => el('span', { className: 'tb-tag ' + e.cat, textContent: e.cat === 'trial' ? 'Trial' : 'Hearing' });
  side.push(sect('Next seven days', plural(W.rows.length, 'setting'), moreLink('#calendar', 'Calendar'),
    el('ol', { className: 'tb-days' }, ...days.filter((d) => W.rows.some((e) => e.date === d)).map((d) => {
      const R = W.rows.filter((e) => e.date === d);
      return el('li', { className: 'tb-day' + (d === today ? ' now' : '') },
        el('span', { className: 'tb-dl' }, d === today ? 'Today' : d3.utcFormat('%a')(utc(d)), el('small', { textContent: fmtShort(d) })),
        el('ol', { className: 'tb-evs' }, ...R.slice(0, 6).map((e) => el('li', { className: 'tb-ev' },
          el('span', { className: 't', textContent: e.time ? fmtTime(e.time) : '' }),
          el('span', { className: 'w' }, KINDTAG(e), el('a', { href: caseHref(e.case), textContent: e.name || capShort(e.title || e.case) }),
            el('span', { className: 's', textContent: [state.stats.names[e.judge] ? 'Judge ' + state.stats.names[e.judge] : '', e.room ? 'Courtroom ' + e.room : '', e.what && e.what !== KIND[e.cat] ? e.what : ''].filter(Boolean).join(' · ') })))),
        R.length > 6 ? el('li', {}, el('a', { href: hashFor('calendar', { cal: { date: d, judge: '' } }), textContent: (R.length - 6) + ' more' })) : null));
    })),
    el('p', { className: 'tb-sub' }, W.rows.length ? 'The calendar does not show another civil trial or hearing through ' + fmtShort(addDays(W.end, -1)) + '. Settlement conferences and criminal matters are left off.' : 'The court\'s calendar does not show a civil trial or hearing through ' + fmtShort(addDays(W.end, -1)) + '.')));

  const rs = ripeSect(RM, RM.length); rs.id = 'td-ripe'; side.push(rs);

  // Fifth Circuit and notices
  const apList = ap.slice().sort((a, b) => b.date.localeCompare(a.date)).slice(0, 5);
  if (apList.length) side.push(sect('Fifth Circuit', plural(ap.length, 'decision') + ', 60 days', moreLink('#notices', 'All'),
    el('ol', { className: 'tb-list' }, ...apList.map((a) => el('li', {}, el('b', { textContent: a.disposition || 'Decided' }), ' ', a.case ? el('a', { href: caseHref(a.case), textContent: capShort(a.caption || a.case) }) : capShort(a.caption || ''), el('span', { className: 's', textContent: fmtShort(a.date) + (a.ca5 ? ' · No. ' + a.ca5 : '') }))))));
  const N = state.data.notices || {};
  const notes = [...(N.news || []).map((n) => ({ ...n, kind: 'News' })), ...(N.orders || []).map((n) => ({ ...n, kind: 'General Order' }))]
    .filter((n) => (n.first_seen || n.date || '') >= addDays(today, -30)).sort((a, b) => (b.first_seen || b.date || '').localeCompare(a.first_seen || a.date || '')).slice(0, 4);
  if (notes.length) side.push(sect('Court notices', '30 days', moreLink('#notices', 'All'),
    el('ol', { className: 'tb-list' }, ...notes.map((n) => el('li', {}, n.url ? el('a', { href: n.url, target: '_blank', rel: 'noopener noreferrer', textContent: n.title }) : n.title, el('span', { className: 's', textContent: n.kind + (n.date ? ', ' + fmtShort(n.date) : '') }))))));
  if (!anyFollow) {
    const sug = suggestionRows();
    side.push(sect('Busiest civil cases this week', '', moreLink('#cases', 'My cases'),
      el('p', { className: 'tb-sub' }, 'Follow a case, judge, or attorney with its star; its new entries then lead this page.'),
      sug.length ? el('ol', { className: 'tb-sugg' }, ...sug) : null));
  }
  $('page-today').replaceChildren(el('div', { className: 'tb' }, mast, kpis,
    el('div', { className: 'tb-grid' }, el('div', { className: 'tb-main' }, ...main), el('aside', { className: 'tb-side' }, ...side))));
}

export { renderToday };
