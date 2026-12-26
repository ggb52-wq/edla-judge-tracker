import { cssIn, $, cap, joinAnd, placeText, CL, FEW, KNOWN, LOCAL_RULES, OC_SEGS, OUTCOMES, addDays, axisStyle, blockEl, ctToday, daysBetween, el, family, findHref, fmt, fmtDate, fmtShort, frame, hashFor, isDate, isMotion, judgeHref, judgesAlpha, legendItem, linkKind, magData, mcatLabel, normCase, nowStamp, ocColor, ocVar, outcomePill, plural, readJson, saveWatch, sectionOf, segText, setHead, slug, state, store, tipHide, tipShow, todayIso, utc, watchList, wordPattern, words } from './shared.js';
import { ctStamp } from './home.js';
import { MO_NOUN, authCite, authHref, authName, citeCounts, citesLoad } from './motions.js';
import { judgePending, pendingByJudge } from './pending.js';
import { IDB_FOR, IDB_KIND, TR_KIND, TR_STATUS, awardNodes, awardsOf, cjraData, cjraMotion, idbData, idbDates, idbMoney, idbTip, trData, trialStatus, trialWhen, tsCases, tsSignal } from './trials.js';
import { KIND_LABEL, actRowsEl, cleanEvent, mergeEntries } from './activity.js';
import { CAL_SRC, calEvents, capShort, fmtTime, whatLabel } from './calendar.js';
import { appealsOf, docketOf, subDatesItem } from './notices.js';
import { SIGN_LABEL, magHref, magIndex, magOf } from './magistrates.js';
import { caseCounsel, cnxArgued, counselBrief, drawCaseCounsel } from './counsel.js';
import { caseQuery } from './command.js';
import { chip, drawer, factTile, findingHead, stripChart, tabs } from './components.js';
import { followStar } from './follow.js';
import { stdMotionSlot } from './standard.js';
const caseHref = (id) => '#case/' + id;
const caseNumLink = (id, doc, cls) => el('a', { className: cls || 'case', href: caseHref(id), textContent: id + (doc ? ' · ' + doc : ''), title: 'Open the case page' });
const clCase = (id) => CL + '?type=r&court=laed&docket_number=' + encodeURIComponent(id);
const judgePicks = () => readJson('edla-case-judge', {});
function setJudgePick(id, code) { const p = judgePicks(); if (code) p[id] = code; else delete p[id]; store.set('edla-case-judge', JSON.stringify(p)); caseCache = null; }
const stampOf = (r) => r.date + 'T' + (r.time || '00:00');
// Entries after this stamp are new. A case watched with nothing on file yet (or added from a shared link before this
// was stamped) counts from the day it was added.
const seenOf = (w) => (w ? w.seen || (w.added ? w.added + 'T00:00' : '') : '');
function toggleWatch(id) {
  const w = watchList(); const i = w.findIndex((x) => x.case === id);
  if (i >= 0) w.splice(i, 1); else w.unshift({ case: id, added: todayIso(), seen: caseData(id).latest || nowStamp() });
  saveWatch(w);
}
function markSeen(id, stamp) { const w = watchList(); const x = w.find((y) => y.case === id); if (x && stamp && stamp > (x.seen || '')) { x.seen = stamp; saveWatch(w); } }

// Everything on file for one case.
let caseCache = null; const caseMemo = new Map();

function caseData(id) {
  const D = state.data; const S = state.stats;
  const sig = S === (caseCache && caseCache.S) && D.feed === caseCache.feed && D.hearings === caseCache.h;
  if (!sig) { caseMemo.clear(); caseCache = { S, feed: D.feed, h: D.hearings }; }
  if (caseMemo.has(id)) return caseMemo.get(id);
  const info = state.cases.find((c) => c.case === id) || null;
  const entries = mergeEntries((r) => r.case === id);
  const feedRow = (D.feed || []).find((f) => f.case === id && S.names[f.judge]);
  const picked = judgePicks()[id] && S.names[judgePicks()[id]] ? judgePicks()[id] : '';
  const known = (info && info.judge) || (feedRow && feedRow.judge) || entries.map((e) => e.judge).find((j) => S.names[j]) || '';
  const cal = calEvents().events.filter((e) => e.case === id && e.src !== 'subs' && e.src !== 'subday');
  const today = ctToday();
  const status = caseStatus(id, docketOf(id) || {});
  const motions = S.allMotions.filter((m) => m.case === id).sort((a, b) => b.date.localeCompare(a.date) || (+b.doc || 0) - (+a.doc || 0));
  // A motion without a ruling found in a case that closed after the motion was filed is not awaiting a ruling: the
  // closing entry ended it (a judgment, a dismissal, a remand). It is listed apart, with the closing entry.
  const closedOut = (m) => !m.ruled && status.closed && m.date <= status.closed;
  const out = {
    status, open: motions.filter((m) => !m.ruled && !closedOut(m)), lapsed: motions.filter(closedOut),
    id, info, entries, judge: known || picked, judgePicked: !known && !!picked, title: (info && info.title) || (entries.find((e) => e.title) || {}).title || (cal.find((e) => e.title) || {}).title || '',
    motions,
    opinions: S.allOpinions.filter((o) => o.case === id).sort((a, b) => b.date.localeCompare(a.date) || (+b.doc || 0) - (+a.doc || 0)),
    upcoming: cal.filter((e) => e.date >= today && e.src !== 'held'), held: cal.filter((e) => e.date < today || e.src === 'held').reverse(),
    latest: entries.length ? stampOf(entries[0]) : '',
  };
  caseMemo.set(id, out);
  return out;
}

// Whether the case is pending or closed, from data/pending.json (the FJC's pending list carried forward with the closing
// and reopening entries since) and, failing that, CourtListener's termination date.
// { pending: true } | { closed: '2026-11-03', by: 'Judgment', doc } | {} when the files do not say.
function caseStatus(id, K) {
  const P = state.data.pending || {};
  if ((P.cases || []).some((r) => r[0] === id)) return { pending: true };
  const ev = (P.events || []).filter((e) => e[0] === id && (e[2] === 'c' || e[2] === 'r')).sort((a, b) => a[1].localeCompare(b[1]));
  const last = ev[ev.length - 1];
  if (last && last[2] === 'c') return { closed: last[1], by: last[3], doc: last[4] || '' };
  const c = (P.closed || []).find((r) => r[0] === id);
  if (c) return { closed: c[1], by: c[2] };
  if (isDate(K.terminated)) return { closed: K.terminated, by: '' };
  return {};
}

// How long past rulings took, from a motion's filing to the order deciding it: written opinions with the decided
// motion's filing date (from CourtListener) and motions seen in the feed with a later order on the same relief.
let waitCache = null;
function waitSamples() {
  const S = state.stats; if (waitCache && waitCache.S === S) return waitCache.rows;
  const rows = []; const cited = new Set();
  S.recent.forEach((o) => { if (isMotion(o) && o.days != null && o.days >= 0) { rows.push({ judge: o.judge, kind: o.mcat, days: o.days }); if (o.motionDoc) cited.add(o.case + '|' + o.motionDoc); } });
  S.allMotions.forEach((m) => { if (m.daysToRule != null && m.daysToRule >= 0 && S.names[m.judge] && !cited.has(m.case + '|' + m.doc)) rows.push({ judge: m.judge, kind: m.kind, days: m.daysToRule }); });
  waitCache = { S, rows };
  return rows;
}
function waitFor(judge, kind) {
  const R = waitSamples(); const sorted = (f) => R.filter(f).map((r) => r.days).sort((a, b) => a - b);
  const own = sorted((r) => r.judge === judge && r.kind === kind);
  const court = sorted((r) => r.kind === kind);
  const v = own.length >= FEW ? own : court;
  if (v.length < FEW) return { scope: 'none', own: own.length, n: court.length };
  return { scope: v === own ? 'judge' : 'court', own: own.length, n: v.length, med: d3.quantileSorted(v, 0.5), p25: d3.quantileSorted(v, 0.25), p75: d3.quantileSorted(v, 0.75), p90: d3.quantileSorted(v, 0.9) };
}
const dayWord = (n) => plural(Math.round(n), 'day');
function waitBar(age, w, judgeName) {
  const max = Math.max(14, w.p90 || 0, age) * 1.12;
  const pos = (d) => Math.min(100, (d / max) * 100) + '%';
  const track = el('div', { className: 'wb-track' });
  const band = el('i', { className: 'wb-band' + (w.scope === 'court' ? ' court' : '') }); band.style.left = pos(w.p25); band.style.width = 'calc(' + pos(w.p75) + ' - ' + pos(w.p25) + ')';
  const tick = el('i', { className: 'wb-med' + (w.scope === 'court' ? ' court' : '') }); tick.style.left = pos(w.med);
  const now = el('i', { className: 'wb-now' }); now.style.left = pos(age);
  const lab = el('span', { className: 'wb-lab', textContent: 'day ' + fmt.int(age) }); lab.style.left = pos(age);
  if (age / max < 0.06) lab.style.transform = 'translateX(-4px)'; else if (age / max > 0.94) lab.style.transform = 'translateX(-100%)';
  track.append(band, tick, now, lab);
  const who = w.scope === 'judge' ? 'Judge ' + judgeName : 'All judges';
  const tip = `${who}: median ${dayWord(w.med)} from filing; middle half ${fmt.int(Math.round(w.p25))}–${dayWord(w.p75)}. ${plural(w.n, 'ruling')}.`;
  track.dataset.tip = tip;
  return el('div', { className: 'wb' }, track, el('div', { className: 'wb-axis' }, el('span', { textContent: 'filed' }), el('span', { textContent: dayWord(max) })));
}

// Local Rules 7.2 and 7.5: a motion noticed for a submission date is filed at least 15 days before it, and the
// opposition is due eight days before it.
const OPP_LEAD = 8;
function ruleDates(m, today) {
  if (!m.submit) return [];
  const sub = m.submit; const opp = addDays(sub, -OPP_LEAD);
  const rel = (d) => (d === today ? 'today' : d > today ? 'in ' + dayWord(daysBetween(today, d)) : dayWord(daysBetween(d, today)) + ' ago');
  return [{ key: 'opp', date: opp, label: 'Opposition due', rule: 'Local Rule 7.5', rel: rel(opp), past: opp < today, est: m.subEst },
    { key: 'sub', date: sub, label: m.subEst ? 'Submission date (estimated)' : 'Submission date', rule: 'Local Rule 7.2', rel: rel(sub), past: sub < today, est: m.subEst }];
}
// A motion awaiting a ruling, with where its age falls among past rulings and the window those rulings suggest.
function motionCard(m, C, today) {
  const S = state.stats; const name = S.names[C.judge] || '';
  const age = daysBetween(m.date, today);
  const card = el('li', { className: 'cd-motion' + (m.ruled ? ' done' : '') });
  card.append(el('div', { className: 'cd-mhead' },
    el('span', { className: 'cd-mev', textContent: cleanEvent(m.event) }),
    el('span', { className: 'cd-mmeta', textContent: (m.doc ? 'Doc. ' + m.doc + ' · ' : '') + 'filed ' + fmtDate(m.date) + (m.time ? ', ' + fmtTime(m.time) : '') })));
  if (m.ruled) {
    const r = m.ruling; const op = r && C.opinions.find((o) => o.doc === r.doc);
    // A ruling on several motions: this motion's own outcome, where the site read one for it.
    const own = op && op.ocBy && op.ocBy[m.doc] ? { ...op, oc: op.ocBy[m.doc] } : op;
    card.append(el('p', { className: 'cd-mline' }, 'Ruled ' + fmtDate(m.ruled) + ', ' + dayWord(m.daysToRule) + ' after filing' + (r && r.raw ? ': ' + cleanEvent(r.raw) : '') + '. ',
      own ? outcomePill(own) : null, op && linkKind(op) === 'pdf' ? el('a', { className: 'cd-pdf', href: op.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF ↗' }) : null));
    return card;
  }
  if (C.lapsed.includes(m)) {
    card.classList.add('done');
    card.append(el('p', { className: 'cd-mline' }, `No ruling on this motion is on file. The case closed ${dayWord(daysBetween(m.date, C.status.closed))} after the motion was filed${C.status.by ? ', by ' + cleanEvent(C.status.by).toLowerCase() + (C.status.doc ? ' (doc. ' + C.status.doc + ')' : '') : ''}, on ${fmtDate(C.status.closed)}.`));
    return card;
  }
  const dates = ruleDates(m, today);
  if (dates.length) card.append(el('ol', { className: 'cd-rules' }, ...dates.map((d) => el('li', { className: d.past ? 'past' : 'ahead' },
    el('span', { className: 'cd-rd', textContent: fmtShort(d.date) }), el('span', { className: 'cd-rl' }, d.label, el('small', { textContent: ' ' + d.rule + ' · ' + d.rel }))))));
  if (!C.judge) { card.append(el('p', { className: 'cd-mline dim', textContent: 'Pick the judge above to compare this motion with past rulings.' })); return card; }
  // A motion awaiting a ruling: the draft of the judge's legal standard for it, when the judge's rulings recite one.
  if (S.names[C.judge]) { const slot = stdMotionSlot(C.judge, m); if (slot) card.firstChild.append(slot); }
  const w = waitFor(C.judge, m.kind);
  if (w.scope === 'none') {
    card.append(el('p', { className: 'cd-mline dim', textContent: `Filed ${age === 0 ? 'today' : dayWord(age) + ' ago'}. The site has ${plural(w.n, 'past ruling')} on this kind of motion, fewer than the ${FEW} a comparison needs.` }));
    return card;
  }
  const who = w.scope === 'judge' ? 'Judge ' + name + '\'s' : 'the court\'s';
  const from = addDays(m.date, Math.round(w.p25)); const to = addDays(m.date, Math.round(w.p75));
  const verdict = age > w.p75 ? `Filed ${dayWord(age)} ago, longer than three in four of ${who} past rulings on ${KIND_LABEL[m.kind]} took.`
    : age < w.p25 ? `Filed ${age === 0 ? 'today' : dayWord(age) + ' ago'}. The middle half of ${who} past rulings on ${KIND_LABEL[m.kind]} came ${fmtShort(from)} to ${fmtShort(to)} on this motion's calendar.`
      : `Filed ${dayWord(age)} ago, inside the middle half of ${who} past rulings on ${KIND_LABEL[m.kind]}, which runs to ${fmtShort(to)}.`;
  card.append(el('p', { className: 'cd-mline' }, el('b', { textContent: verdict })), waitBar(age, w, name),
    el('p', { className: 'cd-mfoot' }, `Median ${dayWord(w.med)} from filing to ruling; ${plural(w.n, 'ruling')}${w.scope === 'court' ? ', all judges, because Judge ' + name + ' has fewer than ' + FEW : ''}. `,
      MO_NOUN[m.kind] && m.kind !== 'othermotion' ? el('a', { href: hashFor('motions', { mo: { type: m.kind, who: m.kind === 'discovery' ? '' : C.judge } }), textContent: 'Outcomes and rulings on ' + MO_NOUN[m.kind] + ' →' }) : null));
  return card;
}

// Passages of the judge's posted requirements that bear on the case's motions.
const REQ_TERMS = { r56: ['summary judgment', 'statement of uncontested', 'oral argument', 'page limit'], r12: ['dismiss', 'oral argument', 'page limit'],
  discovery: ['discovery', 'magistrate'], daubert: ['daubert', 'expert'], limine: ['limine'], injunction: ['injunction', 'restraining order'],
  procedural: ['continuance', 'extension', 'proposed order'], reconsideration: ['reconsider'], remand: ['remand'], arbitration: ['arbitration'] };
const REQ_ALWAYS = ['courtesy cop', 'oral argument', 'proposed order', 'memoranda'];
function reqPassages(code, kinds) {
  const P = state.pages[code]; if (!P) return { hits: [], re: null };
  const terms = [...new Set(kinds.flatMap((k) => REQ_TERMS[k] || []).concat(REQ_ALWAYS))];
  const res = terms.map((t) => new RegExp(words(t).map(wordPattern).join('\\W+'), 'i'));
  const out = [];
  (P.sections || []).forEach((x) => x.blocks.forEach((b) => { if (b.k !== 'h' && res.some((re) => re.test(segText(b.s)))) out.push({ section: x.title, block: b }); }));
  return { hits: out, re: new RegExp(terms.map((t) => words(t).map(wordPattern).join('\\W+')).join('|'), 'gi') };
}

// A calendar file (.ics) for settings, which Outlook, Google Calendar, and Apple Calendar all open.
const ICS_TZ = ['BEGIN:VTIMEZONE', 'TZID:America/Chicago', 'BEGIN:DAYLIGHT', 'TZOFFSETFROM:-0600', 'TZOFFSETTO:-0500', 'TZNAME:CDT', 'DTSTART:19700308T020000',
  'RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU', 'END:DAYLIGHT', 'BEGIN:STANDARD', 'TZOFFSETFROM:-0500', 'TZOFFSETTO:-0600', 'TZNAME:CST', 'DTSTART:19701101T020000',
  'RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU', 'END:STANDARD', 'END:VTIMEZONE'];
const icsText = (t) => String(t || '').replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\r?\n/g, '\\n');
// Lines fold at 75 octets (RFC 5545), counted in UTF-8 so "·" and accented names stay within it, never splitting a character.
const utf8 = new TextEncoder();
const icsFold = (line) => { const out = []; let cur = ''; let n = 0; for (const ch of line) { const b = utf8.encode(ch).length; if (n + b > 75) { out.push(cur); cur = ' '; n = 1; } cur += ch; n += b; } out.push(cur); return out.join('\r\n'); };
function icsFile(events, name) {
  const S = state.stats; const stamp = new Date().toISOString().replace(/[-:]/g, '').slice(0, 15) + 'Z';
  const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//EDLA Analyzer//Case settings//EN', 'CALSCALE:GREGORIAN', ...ICS_TZ];
  events.forEach((e) => {
    const d = e.date.replace(/-/g, '');
    const when = e.time ? ['DTSTART;TZID=America/Chicago:' + d + 'T' + e.time.replace(':', '') + '00', 'DURATION:PT1H'] : ['DTSTART;VALUE=DATE:' + d, 'DTEND;VALUE=DATE:' + addDays(e.date, 1).replace(/-/g, '')];
    const src = e.src === 'court' ? 'the court\'s calendar' : 'docket entry' + (e.doc ? ' ' + e.doc : '');
    lines.push('BEGIN:VEVENT', 'UID:' + (e.case + '-' + e.date + '-' + (e.time || '') + '-' + e.what).replace(/[^\w-]/g, '') + '@edla-analyzer', 'DTSTAMP:' + stamp, ...when,
      'SUMMARY:' + icsText((e.title ? capShort(e.title) + ' · ' : '') + whatLabel(e.what) + ' (No. ' + (e.short || e.case) + ')'),
      'LOCATION:' + icsText((e.room ? 'Courtroom ' + e.room + ', ' : '') + 'U.S. District Court, 500 Poydras St., New Orleans'),
      'DESCRIPTION:' + icsText((S.names[e.judge] ? 'Judge ' + S.names[e.judge] + '. ' : '') + 'From ' + src + ' via EDLA Analyzer. Confirm on the docket.'), 'END:VEVENT');
  });
  lines.push('END:VCALENDAR');
  const a = el('a', { href: URL.createObjectURL(new Blob([lines.map(icsFold).join('\r\n') + '\r\n'], { type: 'text/calendar' })), download: name + '.ics' });
  document.body.append(a); a.click(); a.remove();
}

function settingRow(e, opts = {}) {
  return el('li', {}, el('span', { className: 'when', textContent: d3.utcFormat(e.date.slice(0, 4) === todayIso().slice(0, 4) ? '%a %-m/%-d' : '%a %-m/%-d/%y')(utc(e.date)) }),   // a setting in another year carries the year
    el('span', {}, el('span', { className: 'what', textContent: e.what }), e.time ? el('span', { className: 'dim', textContent: ' · ' + fmtTime(e.time) }) : null,
      el('p', { className: 'sub', textContent: [e.room ? 'Courtroom ' + e.room : '', CAL_SRC[e.src] + (e.src === 'docket' && e.doc ? ', doc ' + e.doc : '')].filter(Boolean).join(' · ') }),
      opts.ics ? el('p', { className: 'sub' }, el('button', { type: 'button', className: 'linklike', textContent: '+ Add to calendar', title: 'Download a calendar file (.ics) for this setting', onclick: () => icsFile([e], 'setting-' + e.date + '-' + slug(e.what)) })) : null));
}

// One picture of a case: everything on file placed in time, from filing to today or closing. A lane each for motions,
// orders and opinions, hearings and trial days, and other filings; dated flags for filing, closing, and a Fifth
// Circuit decision. A motion with no ruling found is an open circle; a written opinion takes its outcome's color.
const TL_LANES = [['motion', 'Motions'], ['ruling', 'Orders and opinions'], ['court', 'Hearings and trial'], ['filing', 'Other filings']];
function caseTimeline(C, K, today) {
  const panel = $('c-time-panel'); const box = $('c-timeline');
  const idb = idbData().rows.find((r) => r.case === C.id) || null; const ap = appealsOf(C.id);
  const filed = isDate(K.filed) ? K.filed : idb && isDate(idb.filed) ? idb.filed : '';
  const closed = isDate(K.terminated) ? K.terminated : idb && isDate(idb.term) ? idb.term : '';
  const mot = new Map(C.motions.map((m) => [m.doc, m]));
  const marks = [];
  C.entries.forEach((e) => {
    const what = cleanEvent(e.event) + (e.doc ? ' · doc ' + e.doc : ''); const m = mot.get(e.doc);
    if (e.kind === 'motion') marks.push({ date: e.date, lane: 'motion', open: !!m && C.open.includes(m), color: 'var(--judge)', tip: [what, m ? (m.ruled ? 'Ruling found ' + fmtShort(m.ruled) : C.lapsed.includes(m) ? 'No ruling found; the case closed ' + fmtShort(C.status.closed) : 'No ruling found yet') : 'Motion'] });
    else if (e.opinion) marks.push({ date: e.date, lane: 'ruling', big: true, color: KNOWN.includes(e.opinion.oc) ? ocColor(e.opinion.oc) : 'var(--judge)',
      tip: [what, 'Written opinion' + (KNOWN.includes(e.opinion.oc) ? ' · ' + OUTCOMES[e.opinion.oc] : '')] });
    else if (e.kind === 'order') marks.push({ date: e.date, lane: 'ruling', color: 'var(--court)', tip: [what, 'Order'] });
    else if (e.kind === 'hearing') marks.push({ date: e.date, lane: 'court', color: 'var(--court)', tip: [what, 'Docket entry'] });
    else marks.push({ date: e.date, lane: 'filing', color: 'var(--tick)', tip: [what, e.kind === 'newcase' ? 'Case opened' : 'Filing'] });
  });
  const heldDays = new Set(marks.filter((x) => x.lane === 'court').map((x) => x.date));
  [...C.upcoming, ...C.held].forEach((e) => { if (e.src === 'held' && heldDays.has(e.date)) return;
    const ahead = e.date >= today && e.src !== 'held';
    marks.push({ date: e.date, lane: 'court', big: /trial/i.test(e.what || ''), color: ahead ? 'var(--judge)' : 'var(--court)', tip: [(e.what || 'Proceeding') + (e.time ? ' · ' + fmtTime(e.time) : ''), (ahead ? 'Set · ' : '') + (CAL_SRC[e.src] || '')] }); });
  const band = idb && idb.trial && isDate(idb.began) ? { from: idb.began, to: isDate(idb.ended) && idb.ended >= idb.began ? idb.ended : idb.began, tip: idbTip(idb).split('\n') } : null;
  const flags = [filed && { date: filed, label: 'Filed' }, closed && { date: closed, label: 'Closed' },
    ...ap.map((a) => ({ date: a.date, label: 'Fifth Circuit', noun: 'a Fifth Circuit decision' + (a.disposition ? ': ' + a.disposition.toLowerCase() : '') })), (!closed || closed >= today) && { date: today, label: 'Today', now: true }].filter((f) => f && isDate(f.date));
  const dates = [...marks.map((x) => x.date), ...flags.map((f) => f.date), ...(band ? [band.from, band.to] : [])].filter(isDate).sort();
  panel.hidden = marks.length + (band ? 1 : 0) < 2 || dates.length < 2;
  if (panel.hidden) return;
  const nMot = C.motions.length; const nOpen = C.open.length;
  setHead('h-ctime', `This docket has ${fmt.int(C.entries.length)} entries on file${nMot ? `; ${fmt.int(nOpen)} of ${fmt.int(nMot)} recorded motions ${nOpen === 1 ? 'awaits' : 'await'} a ruling` : ''}.`);
  let lo = dates[0]; let hi = dates[dates.length - 1];
  // The site holds every entry only since the feed was first kept, so a case filed long before its first entry here
  // would squeeze everything against the right edge. The axis then starts at the first entry and says when the case was filed.
  const firstMark = [...marks.map((x) => x.date), ...(band ? [band.from] : [])].sort()[0];
  let cut = '';
  if (filed && filed === lo && daysBetween(filed, firstMark) > 2 * Math.max(21, daysBetween(firstMark, hi))) { cut = filed; lo = addDays(firstMark, -Math.max(3, Math.round(daysBetween(firstMark, hi) * 0.08))); }
  const span = daysBetween(lo, hi); if (span < 14) { lo = addDays(lo, -Math.ceil((14 - span) / 2)); hi = addDays(hi, Math.ceil((14 - span) / 2)); }
  const lanes = TL_LANES.filter(([k]) => marks.some((x) => x.lane === k) || (k === 'court' && band));
  const narrow = (box.clientWidth || 600) < 560;
  const rowH = 30; const m = { t: 34, b: 24, l: narrow ? 6 : 176, r: 16 }; const laneT = narrow ? 13 : 0;
  const Hh = m.t + lanes.length * (rowH + laneT) + m.b;
  const { svg, W } = frame(box, Hh, 'Timeline of case ' + C.id + ': ' + plural(marks.length, 'entry', 'entries') + ' from ' + fmtDate(lo) + ' to ' + fmtDate(hi));
  const x = d3.scaleUtc([utc(lo), utc(addDays(hi, 1))], [m.l, W - m.r]);
  const long = daysBetween(lo, hi) > 300;
  svg.append('g').attr('transform', `translate(0,${Hh - m.b})`).call(d3.axisBottom(x).ticks(Math.max(2, Math.floor((W - m.l - m.r) / 96))).tickFormat(d3.utcFormat(long ? '%b %Y' : '%b %-d')).tickSize(-(Hh - m.b - m.t)).tickPadding(7)).call(axisStyle);
  const mid = (d) => (x(utc(d)) + x(utc(addDays(d, 1)))) / 2;
  // Flags: a hairline through every lane, its label on one of two rows so neighbors do not collide.
  let lastX = [-999, -999];
  if (cut) svg.append('text').attr('class', 'lbl').attr('x', m.l).attr('y', 12).text('← Filed ' + fmtDate(cut) + (narrow ? '' : ', ' + plural(daysBetween(cut, firstMark), 'day') + ' before the first entry on file here'));
  if (cut) lastX[0] = m.l + (narrow ? 150 : 420);
  flags.filter((f) => f.date >= lo).sort((a, b) => a.date.localeCompare(b.date)).forEach((f) => {
    const fx = mid(f.date); const text = f.label + (f.now ? '' : ' ' + (long ? fmtDate(f.date) : fmtShort(f.date))); const w = text.length * 6.4 + 8;
    const end = fx + w > W - 2; const left = end ? fx - w : fx; const rowI = left > lastX[0] ? 0 : left > lastX[1] ? 1 : 0; lastX[rowI] = left + w;
    svg.append('line').attr('x1', fx).attr('x2', fx).attr('y1', rowI ? 20 : 8).attr('y2', Hh - m.b).style('stroke', f.now ? 'var(--ink-3)' : 'var(--line-2)').attr('stroke-dasharray', f.now ? '2 3' : null);
    svg.append('text').attr('class', 'lbl').attr('x', end ? fx - 4 : fx + 4).attr('y', rowI ? 26 : 12).attr('text-anchor', end ? 'end' : 'start').text(text);
  });
  lanes.forEach(([k, label], i) => {
    const y = m.t + i * (rowH + laneT) + laneT + rowH / 2;
    svg.append('text').attr('class', 'lbl').attr('x', narrow ? m.l : 0).attr('y', narrow ? y - rowH / 2 - 2 : y + 4).text(label + ' · ' + fmt.int(marks.filter((q) => q.lane === k).length + (k === 'court' && band ? 1 : 0)));
    svg.append('line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y).attr('y2', y).style('stroke', 'var(--line)');
    if (k === 'court' && band) svg.append('rect').attr('x', x(utc(band.from))).attr('width', Math.max(6, x(utc(addDays(band.to, 1))) - x(utc(band.from)))).attr('y', y - 8).attr('height', 16).attr('rx', 3)
      .style('fill', 'var(--series-2)').on('pointermove', (e) => tipShow(['Trial', ...band.tip], e.clientX, e.clientY)).on('pointerleave', tipHide);
    const seen = new Map();
    marks.filter((q) => q.lane === k).sort((a, b) => a.date.localeCompare(b.date)).forEach((q) => {
      const cx = mid(q.date); const b = Math.round(cx / 8); const c = seen.get(b) || 0; seen.set(b, c + 1);
      const dy = c === 0 ? 0 : (c % 2 ? -1 : 1) * Math.ceil(c / 2) * 5;
      const dot = svg.append('circle').attr('cx', cx).attr('cy', y + Math.max(-11, Math.min(11, dy))).attr('r', q.big ? 5.5 : 4).attr('stroke-width', q.open ? 2 : 1.5)
        .style('fill', q.open ? 'var(--panel)' : q.color).style('stroke', q.open ? q.color : 'var(--panel)');
      dot.on('pointermove', (e) => tipShow([d3.utcFormat('%a, %b %-d, %Y')(utc(q.date)), ...q.tip.filter(Boolean)], e.clientX, e.clientY)).on('pointerleave', tipHide);
    });
  });
  const open = el('i', { className: 'dot' }); open.style.background = 'transparent'; open.style.boxShadow = 'inset 0 0 0 2px var(--judge)';
  const has = (f) => marks.some(f); const ocs = new Set(C.entries.filter((e) => e.opinion && KNOWN.includes(e.opinion.oc)).map((e) => { const f = family(e.opinion.oc); return ['granted', 'partial', 'denied'].includes(f) ? f : 'rest'; }));
  $('c-time-legend').replaceChildren(...[has((q) => q.open) && el('span', {}, open, 'Motion, no ruling found'),
    has((q) => q.lane === 'motion' && !q.open) && legendItem('var(--judge)', 'Motion', 'dot'),
    ...OC_SEGS.filter(([k]) => ocs.has(k)).map(([k, l]) => legendItem(`var(${ocVar(k)})`, 'Opinion: ' + l.toLowerCase(), 'dot')),
    has((q) => q.lane === 'ruling' && q.big && q.color === 'var(--judge)') && legendItem('var(--judge)', 'Opinion, outcome unknown', 'dot'),
    has((q) => q.color === 'var(--court)') && legendItem('var(--court)', 'Order or proceeding', 'dot'),
    has((q) => q.lane === 'court' && q.color === 'var(--judge)') && legendItem('var(--judge)', 'Setting ahead', 'dot'), band && legendItem('var(--series-2)', 'Trial')].filter(Boolean));
}
// ---- the case dossier: #case/2:24-cv-01933
// One page a lawyer opens before a status conference: where the case stands, the motions awaiting a ruling and the
// window past rulings suggest, the dates Local Rules 7.2 and 7.5 set, the judge as the case meets the judge, the
// counsel on each side, the settings, the requirements that apply, and the rulings to read.
const sect = (id, head, ...body) => el('section', { className: 'cd-sect', id }, head, ...body);
const pdfLink = (o) => (linkKind(o) === 'pdf' ? el('a', { className: 'cd-pdf', href: o.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF ↗' }) : null);
function caseLede(C, pending, today, name) {
  const parts = [];
  if (C.status.closed) parts.push(`The case closed on ${fmtDate(C.status.closed)}${C.status.by ? ' (' + cleanEvent(C.status.by).toLowerCase() + ')' : ''}.`);
  if (pending.length) {
    const oldest = pending[pending.length - 1];
    parts.push(`${pending.length === 1 ? 'One motion awaits' : cap(numWord(pending.length)) + ' motions await'} ${name ? 'Judge ' + name + '\'s' : 'a'} ruling; the ${pending.length === 1 ? 'motion' : 'oldest'} was filed ${dayWord(daysBetween(oldest.date, today))} ago.`);
  } else if (C.motions.length && !C.lapsed.length) parts.push(`Every motion on file has a ruling.`);
  const nx = C.upcoming[0];
  if (nx) parts.push(`Next setting: ${nx.what.toLowerCase().replace(/^./, (c) => c.toUpperCase())}, ${fmtDate(nx.date)}${nx.time ? ' at ' + fmtTime(nx.time) : ''}.`);
  else if (C.entries.length) parts.push(`The latest entry on file is from ${fmtDate(C.entries[0].date)}.`);
  return parts.join(' ') || 'The site does not have any docket entries for this case yet.';
}
const NUMW = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten'];
const numWord = (n) => NUMW[n] || fmt.int(n);
const count = (n, one, many) => (n <= 10 ? numWord(n) + ' ' + (n === 1 ? one : many || one + 's') : plural(n, one, many));

// The judge as this case meets the judge: the measures that bear on the case's motions, each placed among the 16.
function judgeSection(C, kinds) {
  const S = state.stats; const code = C.judge; const name = S.names[code];
  if (!code) return sect('cd-judge', findingHead({ eyebrow: 'The judge', finding: 'The site does not know the judge for this case yet.' }), el('div', { className: 'cd-pad' }, judgePicker(C.id)));
  const ops = S.opinions; const row = ops.find((r) => r.code === code) || {};
  const mk = ['r12', 'r56'].filter((k) => kinds.includes(k));
  const use = mk.length ? mk : ['all'];
  const label = { r12: 'Rule 12 motions', r56: 'Rule 56 motions', all: 'motions' };
  const tiles = [];
  use.forEach((k) => {
    const share = (r) => (r[k + '_known'] ? r[k + '_granted'] / r[k + '_known'] : null);
    const rows = ops.map((r) => ({ code: r.code, name: r.name, v: share(r), few: r[k + '_known'] < FEW }));
    const me = share(row);
    if (me != null) tiles.push(tileWithStrip({ value: fmt.pct0(me), label: cap(label[k]) + ' granted in full', count: plural(row[k + '_known'], 'ruling') + ' with a known outcome',
      place: row[k + '_known'] >= FEW ? placeText(rows.filter((r) => !r.few).map((r) => r.v), me) : 'Fewer than ' + FEW + ' rulings', few: row[k + '_known'] < FEW }, rows, code, fmt.pct0, false, label[k] + ' granted in full, by judge'));
    const days = (r) => (r[k + '_nDays'] >= FEW ? r[k + '_medDays'] : null);
    const drows = ops.map((r) => ({ code: r.code, name: r.name, v: days(r) }));
    if (days(row) != null) tiles.push(tileWithStrip({ value: fmt.med(days(row)), unit: 'days', label: 'Median from filing to ruling, ' + label[k], count: plural(row[k + '_nDays'], 'ruling') + ' with a filing date',
      place: placeText(drows.map((r) => r.v), days(row), ['shortest', 'longest'], true) }, drows, code, (v) => fmt.med(v) + ' d', true, 'Median days to rule on ' + label[k] + ', by judge'));
  });
  // The judge's docket and this case's place in it: pending civil cases by judge, and this case ranked among the judge's
  // pending cases by involvement points (pending.js), in place of orders per working day and active cases.
  const pend = (state.data.pending || {}).as_of ? pendingByJudge() : [];
  const pme = pend.find((r) => r.code === code);
  if (pme && pme.n) {
    const rows = pend.map((r) => ({ code: r.code, name: r.name, v: r.n }));
    const list = judgePending(code); const mine = list.find((r) => r.case === C.id);
    const t = tileWithStrip({ value: fmt.int(pme.n), label: 'Pending civil cases', count: fmt.int(pme.acted) + ' with the judge\'s action on file', place: placeText(rows.map((r) => r.v), pme.n) }, rows, code, fmt.int, false, 'Pending civil cases, by judge');
    t.append(el('p', { className: 'cd-meas-c' }, mine
      ? [`This case ranks ${mine.rank === 1 ? 'first' : ordinalOf(mine.rank)} of ${fmt.int(list.length)} by the judge's involvement: ${plural(mine.score, 'point')}${mine.score ? ' (' + involvementText(mine) + ')' : ''}. `]
      : [C.status.closed ? 'This case closed on ' + fmtDate(C.status.closed) + '. ' : ''],
    el('a', { href: pme.href, textContent: 'All ' + fmt.int(pme.n) + ' of Judge ' + name + '\'s pending cases, ranked →' })));
    tiles.push(t);
  }
  const days0 = use.map((k) => (row[k + '_nDays'] >= FEW ? row[k + '_medDays'] : null)).find((v) => v != null);
  const finding = days0 != null ? `Judge ${name} decides ${label[use[0]]} in a median of ${fmt.med(days0)} days.` : `Judge ${name} presides over this case.`;
  return sect('cd-judge', findingHead({ eyebrow: 'The judge' + (sectionOf(code) ? ' · Section ' + sectionOf(code) : ''), finding, id: 'cd-judge-h',
    info: ['Figures count written opinions with a known outcome and, for time to ruling, a filing date for the motion decided. A figure resting on fewer than ' + FEW + ' rulings is drawn as an open dot and given no place. ', el('a', { href: 'methodology.html#outcomes', textContent: 'How we count' })] }),
  el('div', { className: 'cd-meases' }, ...tiles), el('p', { className: 'cd-go' }, el('a', { href: judgeHref(code), textContent: 'Judge ' + name + '\'s full profile →' })));
}
const ordinalOf = (n) => { const v = n % 100; return fmt.int(n) + (v >= 11 && v <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th'); };
// "2 written opinions, 3 rulings, 1 hearing": what a pending case's involvement points rest on.
const involvementText = (r) => [[r.ops, 'written opinion'], [r.trial, 'trial day'], [r.hearings, 'hearing'], [r.rulings, 'ruling'], [r.orders, 'other order']]
  .filter(([n]) => n).map(([n, w]) => plural(n, w)).join(', ');
function tileWithStrip(t, rows, code, f, lowFirst, label) {
  return el('div', { className: 'cd-meas' + (t.few ? ' few' : '') }, stripChart(rows, { subject: code, fmt: f, lowFirst, label: t.label }),
    el('p', { className: 'cd-meas-c' }, [t.count, t.place].filter(Boolean).join(' · ')));
}

// Written rulings to read: by this judge, on the kinds of motion in this case.
const SUBSTANTIVE = ['r12', 'r56', 'discovery', 'daubert', 'limine', 'injunction', 'remand', 'arbitration', 'reconsideration', 'stay', 'default', 'fees'];
function readSection(C, kinds, id, K) {
  const S = state.stats; const name = S.names[C.judge] || '';
  const opts = kinds.filter((k) => SUBSTANTIVE.includes(k));
  if (!C.judge || !opts.length) return null;
  if (!opts.includes(state.caseKind)) state.caseKind = opts[0];
  const nos = K.nos || '';
  const sameNos = (o) => !!nos && (docketOf(o.case) || {}).nos === nos;
  // The judge's rulings on this kind of motion, those in cases of the same nature of suit first.
  const pool = S.recent.filter((o) => o.judge === C.judge && !o.mj && o.mcat === state.caseKind && o.case !== id)
    .sort((a, b) => sameNos(b) - sameNos(a) || b.date.localeCompare(a.date));
  const nNos = pool.filter(sameNos).length;
  const pick = (f) => pool.find(f);
  const picks = [['Latest grant', pick((o) => family(o.oc) === 'granted')], ['Latest denial', pick((o) => family(o.oc) === 'denied')],
    ['Longest', pool.filter((o) => o.pages > 0 && (!nNos || sameNos(o))).sort((a, b) => b.pages - a.pages)[0]]].filter(([, o]) => o);
  const used = new Set(picks.map(([, o]) => o));
  const row = (o, tag) => el('li', { className: 'cd-op' },
    el('span', { className: 'cd-opd', textContent: fmtShort(o.date) }),
    el('span', { className: 'cd-opm' }, tag || sameNos(o) ? el('span', { className: 'cd-optag', textContent: [tag, sameNos(o) ? nos : ''].filter(Boolean).join(' · ') }) : null, chip('case', { id: o.case, label: capShort(o.title || o.case), href: caseHref(o.case) }),
      el('span', { className: 'cd-ope', textContent: cleanEvent(o.event) })),
    el('span', { className: 'cd-opr' }, outcomePill(o), o.pages ? el('span', { className: 'cd-pages', textContent: plural(o.pages, 'page') }) : null, pdfLink(o)));
  const tb = tabs({ items: opts.map((k) => [k, mcatLabel[k]]), active: state.caseKind, label: 'Kind of motion', onChange: (k) => { state.caseKind = k; renderCase(); } });
  const noun = MO_NOUN[state.caseKind] || 'such motions';
  const finding = pool.length ? `Judge ${name} has decided ${plural(pool.length, 'written ruling')} on ${noun} since ${fmtDate(S.since.opinions)}${nNos ? `, ${fmt.int(nNos)} in ${nos} cases` : ''}.`
    : `Judge ${name} does not have a written ruling on ${noun} on file since ${fmtDate(S.since.opinions)}.`;
  return sect(id, findingHead({ eyebrow: 'Rulings to read', finding }), opts.length > 1 ? tb.el : null,
    pool.length ? el('ol', { className: 'cd-ops' }, ...picks.map(([t, o]) => row(o, t))) : null,
    pool.length > used.size ? drawer(pool.filter((o) => !used.has(o)).slice(0, 40).map((o) => row(o)), { limit: 2, tag: 'ol', className: 'cd-ops', more: () => 'More of Judge ' + name + '\'s rulings' }) : null,
    el('p', { className: 'cd-go' }, el('a', { href: findHref({ judge: C.judge, type: state.caseKind }), textContent: 'Search all of them →' })));
}

// The court's written rulings in this case, newest first, with their outcomes, and the authorities those rulings cite
// most often (data/citations.json, read the first time a case page with opinions opens).
function opinionsSection(C) {
  const S = state.stats; const L = C.opinions;
  if (!L.length) return null;
  const n = (f) => L.filter((o) => family(o.oc) === f).length;
  const known = L.filter((o) => KNOWN.includes(o.oc)).length;
  // Every known outcome is named, so a case whose only ruling was moot does not read "1 written opinion: ."
  const mix = known ? ': ' + joinAnd([['granted', 'granted'], ['partial', 'granted in part'], ['denied', 'denied'], ['mixed', 'mixed'], ['moot', 'moot'], ['other', 'other']]
    .filter(([k]) => n(k)).map(([k, w]) => fmt.int(n(k)) + ' ' + w)) + (known < L.length ? ', ' + fmt.int(L.length - known) + ' without a known outcome' : '') : '';
  const signers = [...new Set(L.map((o) => (o.mj ? (magOf(o.mj) || {}).short || o.mj : S.names[o.judge] || '')).filter(Boolean))];
  const finding = `The court has issued ${plural(L.length, 'written opinion')} in this case since ${fmtDate(S.since.opinions)}${mix}.`;
  const row = (o) => el('li', { className: 'cd-op' },
    el('span', { className: 'cd-opd', textContent: fmtShort(o.date) + (o.date.slice(0, 4) !== todayIso().slice(0, 4) ? ', ' + o.date.slice(0, 4) : '') }),
    el('span', { className: 'cd-opm' }, el('span', { className: 'cd-ope', textContent: cleanEvent(o.event) + (o.doc ? ' · doc. ' + o.doc : '') }),
      signers.length > 1 || o.mj ? el('span', { className: 'cd-optag', textContent: o.mj ? 'Magistrate Judge ' + ((magOf(o.mj) || {}).short || o.mj) : 'Judge ' + (S.names[o.judge] || o.judge) }) : null,
      // A ruling on several motions lists each motion's own outcome; the pill gives the outcome the ruling is counted for.
      o.ocBy && Object.keys(o.ocBy).length > 1 ? el('span', { className: 'cd-opby', textContent: 'Motions decided: ' + Object.entries(o.ocBy).map(([d, v]) => 'doc. ' + d + ' ' + (OUTCOMES[v] || v).toLowerCase()).join('; ') }) : null),
    el('span', { className: 'cd-opr' }, outcomePill(o), o.pages ? el('span', { className: 'cd-pages', textContent: plural(o.pages, 'page') }) : null, pdfLink(o)));
  const cites = el('div', { className: 'cd-cites' });
  const drawCites = () => {
    const { list, read } = citeCounts(L);
    if (!read) { cites.replaceChildren(); return; }
    if (!list.length) { cites.replaceChildren(el('p', { className: 'cd-go', textContent: 'The text of the rulings in this case does not contain a case citation the site can read.' })); return; }
    const top = list[0];
    cites.replaceChildren(el('p', { className: 'cd-sub', textContent: `Authorities cited: ${authName(CITES_AUTH()[top.i])} appears in ${fmt.int(top.n)} of the ${plural(read, 'ruling')} read.` }),
      drawer(list.slice(0, 30).map((e) => { const a = CITES_AUTH()[e.i];
        return el('li', { className: 'cd-au' }, el('a', { href: authHref(a), target: '_blank', rel: 'noopener noreferrer', textContent: authName(a) }), el('small', { textContent: ' ' + authCite(a) }), el('span', { className: 'cd-au-n', textContent: fmt.int(e.n) + ' of ' + fmt.int(read) })); }),
      { limit: 5, tag: 'ol', className: 'cd-aus', more: (c) => 'Show all ' + fmt.int(c) + ' authorities' }),
      el('p', { className: 'cd-go dim', textContent: 'The count is the number of this case\'s rulings that cite the authority. The list does not check whether an authority remains good law.' }));
  };
  citesLoad().then((X) => { if (X && cites.isConnected) { citesAuth = X.auth; drawCites(); } });
  return sect('cd-ops', findingHead({ eyebrow: 'Written rulings in this case', finding, id: 'cd-ops-h',
    info: ['Written opinions are the rulings the court marks as written opinions, on file since ' + fmtDate(S.since.opinions) + '. Outcomes are read from the docket text or the order. ', el('a', { href: 'methodology.html#case-rulings', textContent: 'How we count' })] }),
  drawer(L.map(row), { limit: 5, tag: 'ol', className: 'cd-ops', more: (c) => 'Show all ' + fmt.int(c) + ' written opinions' }), cites);
}
let citesAuth = null;
const CITES_AUTH = () => citesAuth;

function renderCase() {
  const S = state.stats; const id = state.caseId; const C = caseData(id); const today = ctToday();
  const name = S.names[C.judge] || '';
  const w = watchList().find((x) => x.case === id);
  if (!state.caseSeen || state.caseSeen.id !== id) state.caseSeen = { id, prev: seenOf(w) };
  const prev = state.caseSeen.prev;
  if (w) markSeen(id, C.latest);
  document.title = (C.title || id) + ' · EDLA Analyzer';
  const K = docketOf(id) || {};
  const pending = C.open; const decided = C.motions.filter((m) => m.ruled);
  const kinds = [...new Set((pending.length ? pending : C.motions).map((m) => m.kind))].filter((k) => mcatLabel[k] && k !== 'othermotion');

  // Header
  const star = followStar('case', id, { label: C.title ? capShort(C.title) : id, seen: C.latest || undefined });
  star.addEventListener('click', () => { state.caseSeen = null; setTimeout(renderCase, 0); });
  const copy = el('button', { type: 'button', className: 'cd-btn', textContent: 'Copy link' });
  copy.addEventListener('click', () => { const done = () => { copy.textContent = 'Link copied'; setTimeout(() => { copy.textContent = 'Copy link'; }, 1600); };
    if (navigator.clipboard) navigator.clipboard.writeText(location.href).then(done, () => window.prompt('Copy this link:', location.href)); else window.prompt('Copy this link:', location.href); });
  const print = el('button', { type: 'button', className: 'cd-btn', textContent: 'Print' }); print.addEventListener('click', () => window.print());
  const mjc = K.referred ? (magData().names || {})[K.referred] : ''; const mj = mjc ? magOf(mjc) : null;
  const chips = [C.judge ? chip('judge', { id: C.judge, label: 'Judge ' + name, href: judgeHref(C.judge), note: sectionOf(C.judge) ? 'Section ' + sectionOf(C.judge) : '' }) : null,
    C.judgePicked ? el('button', { type: 'button', className: 'cd-link', textContent: 'picked by you; change', onclick: () => { setJudgePick(id, ''); renderCase(); } }) : null,
    mj ? chip('magistrate', { id: mj.code, label: 'Magistrate Judge ' + mj.name, href: magHref(mj.code) }) : K.referred ? chip('magistrate', { label: 'Magistrate Judge ' + K.referred.replace(/^(?:magistrate\s+judge\s+)/i, '') }) : null,
    K.nos ? chip('tag', { label: K.nos }) : null, K.jury ? chip('tag', { label: 'Jury demand: ' + K.jury }) : null,
    K.filed ? chip('tag', { label: 'Filed ' + fmtDate(K.filed) }) : null, C.status.closed ? chip('tag', { label: 'Closed ' + fmtDate(C.status.closed) }) : C.status.pending ? chip('tag', { label: 'Pending' }) : null].filter(Boolean);
  const head = el('header', { className: 'cd-hero' },
    el('div', { className: 'cd-hero-main' },
      el('p', { className: 'cd-crumb' }, el('a', { href: '#cases', textContent: 'My cases' }), ' / ', el('span', { className: 'mono', textContent: id })),
      el('h1', { id: 'c-title', textContent: C.title ? capShort(C.title) : 'Case ' + id }),
      el('p', { className: 'cd-lede', textContent: caseLede(C, pending, today, name) }),
      el('div', { className: 'cd-chips' }, ...(C.judge ? chips : [judgePicker(id), ...chips]))),
    el('div', { className: 'cd-actions' }, star, copy, print, el('a', { className: 'cd-btn', href: K.docket_id ? CL + 'docket/' + K.docket_id + '/' : clCase(id), target: '_blank', rel: 'noopener noreferrer', textContent: 'CourtListener ↗' })));

  // Figures
  const next = C.upcoming[0];
  const newCount = prev ? C.entries.filter((e) => stampOf(e) > prev).length : 0;
  const tiles = el('div', { className: 'cd-facts' }, ...[
    C.motions.length ? factTile({ value: fmt.int(pending.length), label: pending.length === 1 ? 'Motion awaiting a ruling' : 'Motions awaiting a ruling', count: plural(decided.length, 'other') + ' ruled' + (C.lapsed.length ? '; ' + fmt.int(C.lapsed.length) + ' ended by the closing' : ''), href: '#cd-motions' }) : null,
    next ? factTile({ value: d3.utcFormat('%b %-d')(utc(next.date)), label: 'Next setting', count: next.what + (next.time ? ', ' + fmtTime(next.time) : ''), href: '#cd-settings' }) : null,
    w ? factTile({ value: fmt.int(newCount), label: 'New since your last look', count: prev ? 'after ' + ctStamp(prev) : 'your first look', href: '#cd-docket' })
      : C.entries.length ? factTile({ value: d3.utcFormat('%b %-d')(utc(C.entries[0].date)), label: 'Latest entry', count: cleanEvent(C.entries[0].event), href: '#cd-docket' }) : null,
    C.opinions.length ? factTile({ value: fmt.int(C.opinions.length), label: C.opinions.length === 1 ? 'Written opinion' : 'Written opinions', count: 'latest ' + fmtDate(C.opinions[0].date), href: '#cd-ops' }) : null].filter(Boolean));

  // Pending motions
  const mfind = pending.length ? (pending.length === 1 ? 'One motion awaits a ruling.' : cap(numWord(pending.length)) + ' motions await a ruling.')
    : C.lapsed.length ? `${cap(count(C.lapsed.length, 'motion'))} without a ruling on file ${C.lapsed.length === 1 ? 'was' : 'were'} pending when the case closed on ${fmtDate(C.status.closed)}.`
      : C.motions.length ? 'Every motion on file has a ruling.' : 'The site does not have a motion on file in this case.';
  const motions = sect('cd-motions', findingHead({ eyebrow: 'Motions', finding: mfind, id: 'cd-motions-h',
    info: ['Ruling windows come from past rulings on the same kind of motion: the judge\'s own when the judge has at least ' + FEW + ', and otherwise all judges\'. The band is the middle half; the tick, the median. Submission dates the docket does not state are estimated from the judge\'s posted submission dates under Local Rule 7.2. ', el('a', { href: 'methodology.html#case-page', textContent: 'How we count' })] }),
  pending.length ? el('ol', { className: 'cd-motions' }, ...pending.map((m) => motionCard(m, C, today))) : null,
  C.lapsed.length ? el('details', { className: 'cd-decided', open: !pending.length && C.lapsed.length <= 3 }, el('summary', { textContent: plural(C.lapsed.length, 'motion') + ' pending when the case closed' }), el('ol', { className: 'cd-motions' }, ...C.lapsed.map((m) => motionCard(m, C, today)))) : null,
  decided.length ? el('details', { className: 'cd-decided' }, el('summary', { textContent: plural(decided.length, 'motion') + ' with a ruling' }), el('ol', { className: 'cd-motions' }, ...decided.map((m) => motionCard(m, C, today)))) : null);

  const counsel = counselSection(C, id);

  // Settings and dates
  const settings = sect('cd-settings', findingHead({ eyebrow: 'Calendar', finding: C.upcoming.length ? plural(C.upcoming.length, 'setting') + ' ahead; the first is ' + fmtDate(C.upcoming[0].date) + '.' : 'The docket does not show any upcoming setting.', id: 'cd-settings-h' }),
    el('ol', { className: 'cal-list cd-cal' }, ...C.upcoming.map((e) => settingRow(e, { ics: true })), ...(C.judge ? subDatesItem(C.judge) : [])),
    C.held.length ? el('details', { className: 'cd-decided' }, el('summary', { textContent: plural(C.held.length, 'earlier proceeding') }), el('ol', { className: 'cal-list cd-cal' }, ...C.held.slice(0, 20).map((e) => settingRow(e)))) : null,
    el('p', { className: 'cd-go' }, C.upcoming.length ? el('button', { type: 'button', className: 'cd-link', textContent: 'Add ' + (C.upcoming.length === 1 ? 'it' : 'all ' + C.upcoming.length) + ' to your calendar (.ics)', onclick: () => icsFile(C.upcoming, 'settings-' + id.replace(/:/g, '-')) }) : null,
      C.upcoming.length ? ' · ' : null, el('a', { href: hashFor('calendar', { cal: { judge: C.judge } }), textContent: (name ? 'Judge ' + name + '\'s' : 'The court\'s') + ' calendar →' })));

  // Requirements
  const P = C.judge ? state.pages[C.judge] : null;
  let req;
  if (!P) req = sect('cd-req', findingHead({ eyebrow: 'Requirements', finding: C.judge ? 'The site has not read Judge ' + name + '\'s page yet.' : 'Pick the judge to see the requirements.' }));
  else {
    const c = P.contact || {};
    let { hits, re } = (P.sections || []).length ? reqPassages(C.judge, kinds.concat(pending.map((m) => m.kind))) : { hits: [] };
    hits = hits.filter((h) => !/\bcriminal\b/i.test(segText(h.block.s)));
    const contact = el('p', { className: 'cd-contact' }, ...[c.section && ('Section ' + c.section), c.phone && el('a', { href: 'tel:' + c.phone.replace(/[^\d]/g, ''), textContent: c.phone }), c.email && el('a', { href: 'mailto:' + c.email, textContent: c.email }),
      el('a', { href: P.url, target: '_blank', rel: 'noopener noreferrer', textContent: 'Court\'s page ↗' })].filter(Boolean).flatMap((n, i) => (i ? [' · ', n] : [n])));
    const finding = !(P.sections || []).length ? `Judge ${name} does not post requirements beyond the Local Rules.` : hits.length ? `${plural(hits.length, 'passage')} of Judge ${name}'s posted requirements bear${hits.length === 1 ? 's' : ''} on this case's motions.` : `Judge ${name} posts requirements in ${plural(P.sections.length, 'section')}.`;
    req = sect('cd-req', findingHead({ eyebrow: 'Requirements', finding, id: 'cd-req-h' }), contact,
      hits.length ? drawer(hits.map((h) => el('div', { className: 'rq-hit cd-rq' }, el('small', {}, el('a', { href: hashFor('judge', { judge: C.judge, tab: slug(h.section) }), textContent: h.section })), blockEl(h.block, re))), { limit: 3, more: () => 'All ' + hits.length + ' passages' }) : null,
      (P.sections || []).length ? el('div', { className: 'cd-chips' }, ...(P.sections || []).map((x) => chip('tag', { label: x.title, href: hashFor('judge', { judge: C.judge, tab: slug(x.title) }) }))) : el('p', { className: 'cd-go' }, el('a', { href: LOCAL_RULES, target: '_blank', rel: 'noopener noreferrer', textContent: 'Local Rules ↗' })));
  }

  // On the record: trial, appeal, reported pending matters, settlement conference, trade secret signals, reassignment.
  const notes = recordNotes(C, K, id, mj);
  const record = notes.length ? sect('cd-record', findingHead({ eyebrow: 'On the record', finding: 'The record also shows ' + joinAnd([...new Set(notes.map((n) => n.noun))]) + '.' }),
    el('ul', { className: 'cd-notes' }, ...notes.map((n) => el('li', {}, el('b', { textContent: n.label }), el('span', {}, ...n.body))))) : null;

  // Docket
  const shown = C.entries.slice(0, state.caseAll ? 2000 : 8);
  const items = []; let day = '';
  shown.forEach((r) => {
    if (r.date !== day) { day = r.date; items.push(el('li', { className: 'day' }, d3.utcFormat('%A, %B %-d, %Y')(utc(day)))); }
    const li = actRowsEl([r], { noCase: true })[0];
    if (prev && stampOf(r) > prev) { li.classList.add('new'); li.querySelector('.ev').append(el('span', { className: 'badge', textContent: 'New' })); }
    items.push(li);
  });
  const more = el('button', { type: 'button', className: 'drawer-more', textContent: 'Show all ' + fmt.int(C.entries.length) + ' entries' }); more.addEventListener('click', () => { state.caseAll = true; renderCase(); });
  const docket = sect('cd-docket', findingHead({ eyebrow: 'Docket', finding: C.entries.length ? `${plural(C.entries.length, 'entry', 'entries')} on file; the latest is ${cleanEvent(C.entries[0].event).toLowerCase()} on ${fmtDate(C.entries[0].date)}.` : 'The site does not have a docket entry for this case.', id: 'cd-docket-h',
    info: ['The site holds the entries the court\'s RSS feed showed since Oct. 18, 2026, and the orders, opinions, and motions on file. PACER and CourtListener hold the full record. ', el('a', { href: 'methodology.html#case-page', textContent: 'How we count' })] }),
  el('ol', { className: 'act incase cd-docket' }, ...items), shown.length < C.entries.length ? more : null);

  // Timeline
  const time = el('section', { className: 'cd-sect cd-time', id: 'c-time-panel' }, el('div', { className: 'cd-timehead' }, el('h2', { id: 'h-ctime', className: 'fd-finding', textContent: 'Case timeline' })), el('div', { className: 'chart', id: 'c-timeline' }), el('div', { className: 'legend cd-legend', id: 'c-time-legend' }));

  ensureCss();
  $('page-case').replaceChildren(el('div', { className: 'cd' }, head, tiles, time,
    el('div', { className: 'cd-grid' },
      el('div', { className: 'cd-main' }, motions, opinionsSection(C), readSection(C, kinds, 'cd-read', K), docket),
      el('aside', { className: 'cd-side' }, judgeSection(C, kinds), counsel, settings, req, record))));
  caseTimeline(C, K, today);
  drawCaseCounsel(id);
}

// Counsel: the reader says which side the reader represents, and the other side reads as opposing counsel. Each
// attorney carries one line from the Counsel index (matters in this court, cases before this judge) linked to the
// attorney's page; the full record stays on the Counsel page.
const sidePicks = () => readJson('edla-case-side', {});
function counselSection(C, id) {
  const S = state.stats; const name = S.names[C.judge] || ''; const mine = sidePicks()[id] || '';
  const body = el('div', { className: 'cd-cn' }, el('p', { className: 'dim', textContent: 'Reading counsel of record…' }));
  const pick = el('div', { className: 'cd-mine', role: 'group' }, el('span', { textContent: 'I represent the' }),
    ...[['p', 'plaintiff'], ['d', 'defense'], ['', 'neither side']].map(([k, l]) => { const b = el('button', { type: 'button', className: 'cd-seg', textContent: l });
      b.setAttribute('aria-pressed', String(mine === k)); b.addEventListener('click', () => { const P = sidePicks(); if (k) P[id] = k; else delete P[id]; store.set('edla-case-side', JSON.stringify(P)); renderCase(); }); return b; }));
  pick.setAttribute('aria-label', 'The side you represent');
  const head = el('div', { id: 'cd-counsel-hd' }, findingHead({ eyebrow: 'Counsel', finding: 'Counsel of record, by side', id: 'cd-counsel-h' }));
  const full = el('details', { className: 'cd-decided' }, el('summary', { textContent: 'Every entry with its source' }), el('div', { className: 'cd-counsel counsel', id: 'c-counsel' }));
  const sec = sect('cd-counsel', head, pick, body, full, el('p', { className: 'cd-go' }, el('a', { href: hashFor('counsel', {}), textContent: 'The Counsel page →' })));
  caseCounsel(id).then((R) => {
    if (state.page !== 'case' || state.caseId !== id || !body.isConnected) return;
    const sides = (R && R.sides) || [];
    if (!sides.length) { sec.classList.add('cd-thin'); sec.replaceChildren(el('p', { className: 'cd-oneline' }, el('b', { textContent: 'Counsel. ' }), R ? 'The site does not have counsel of record for this case yet. ' : 'The counsel index did not load. Reload the page to try again. ', el('a', { href: hashFor('counsel', {}), textContent: 'The Counsel page →' })), full); full.hidden = true; return; }
    const opp = mine === 'p' ? 'd' : mine === 'd' ? 'p' : '';
    const order = sides.slice().sort((a, b) => (b.side === opp) - (a.side === opp));
    const firmsOf = (s) => new Set(s.attorneys.filter((a) => !a.ended && a.firm).map((a) => a.firm));
    const O = sides.find((s) => s.side === opp);
    const finding = O ? `${count(O.attorneys.filter((a) => !a.ended).length, 'attorney')}${firmsOf(O).size ? ' from ' + count(firmsOf(O).size, 'firm') : ''} appear${O.attorneys.filter((a) => !a.ended).length === 1 ? 's' : ''} for the ${opp === 'p' ? 'plaintiffs' : 'defendants'}.`
      : opp ? `The site does not have counsel of record for the ${opp === 'p' ? 'plaintiffs' : 'defendants'}.` : sides.map((s) => count(s.attorneys.length, 'attorney') + ' for the ' + s.label.toLowerCase()).join('; ') + '.';
    head.replaceChildren(findingHead({ eyebrow: opp ? 'Opposing counsel' : 'Counsel', finding: cap(finding), id: 'cd-counsel-h',
      info: ['An entry shows that the attorney appeared for the party on the date given. It does not show who represents the party today; the docket controls. ', el('a', { href: 'methodology.html#counsel', textContent: 'How we find counsel' })] }));
    body.replaceChildren(...order.map((s) => {
      const rows = s.attorneys.map((a) => { const B = counselBrief('attorney', a.key, C.judge);
        const others = B && C.judge ? Math.max(0, B.before - 1) : 0;
        const line = B ? `${plural(B.matters, 'matter')} in this court${C.judge ? (others ? '; ' + plural(others, 'other case') + ' before Judge ' + name : '; this is the only case before Judge ' + name) : ''}` : '';
        return el('li', { className: a.ended ? 'ended' : '' }, el('div', { className: 'cd-cn-who' }, chip('attorney', { id: a.key, label: a.name, href: B ? B.href : hashFor('counsel', { cn: { atty: a.key } }) }),
          a.firm ? el('span', { className: 'cd-cn-firm', textContent: a.firm }) : null),
        el('div', { className: 'cd-cn-line' }, line ? el('a', { href: B.href, textContent: line }) : null, a.ended ? el('span', { className: 'dim', textContent: (line ? ' · ' : '') + (a.status || 'Withdrawn') }) : null)); });
      return el('div', { className: 'cd-cn-side' + (s.side === opp ? ' opp' : s.side === mine ? ' mine' : '') },
        el('h3', {}, s.side === opp ? 'Opposing: ' + s.label.toLowerCase() : s.side === mine ? 'Your side' : s.label, el('span', { className: 'n', textContent: ' · ' + plural(s.attorneys.length, 'attorney') + (s.proSe ? ' · ' + fmt.int(s.proSe) + ' pro se' : '') })),
        drawer(rows, { limit: s.side === opp || !opp ? 5 : 3, tag: 'ul', className: 'cd-cn-list', more: () => 'All ' + rows.length + ' attorneys' }));
    }));
  });
  return sec;
}

function recordNotes(C, K, id, mj) {
  const S = state.stats; const out = [];
  const trial = trData().trials.find((r) => r.case === id); const decs = trData().decisions.filter((r) => r.case === id);
  if (trial) out.push({ label: 'Trial', noun: 'a trial', title: (TR_KIND[trial.kind] || '') + ' trial: ' + trialWhen(trial) + '.', body: [el('a', { href: hashFor('trials', { tr: { q: id, judge: '', view: 'feed' } }), textContent: (TR_KIND[trial.kind] ? TR_KIND[trial.kind] + ' trial' : 'Trial') }), ': ' + trialWhen(trial) + ' · ' + TR_STATUS[trialStatus(trial, todayIso())]] });
  decs.forEach((d) => out.push({ label: 'Bench-trial decision', noun: 'a bench-trial decision', title: 'Bench-trial decision of ' + fmtDate(d.date) + '.', body: [el('a', { href: hashFor('trials', { tr: { q: id, judge: '', view: 'decisions' } }), textContent: fmtDate(d.date) + ' (doc. ' + d.doc + ')' }), (d.witnesses || []).length ? '; witnesses named: ' + d.witnesses.map((x) => x.name).join(', ') : ''] }));
  idbData().rows.filter((r) => r.case === id).forEach((r) => out.push({ label: 'Closing record', noun: 'a closing record', title: 'Closing record of ' + fmtDate(r.term) + '.', body: [(IDB_KIND[r.kind] || '') + (idbDates(r) ? ', tried ' + idbDates(r) : '') + (IDB_FOR[r.judgment] && r.judgment !== 4 ? '; judgment for ' + IDB_FOR[r.judgment].toLowerCase() : '')
    + (r.amount ? '; clerk\'s entry ' + idbMoney(r.amount) : '') + '; closed ' + fmtDate(r.term)] }));
  if (awardsOf(id).length) out.push({ label: 'Amounts in opinions', noun: 'amounts awarded', title: 'Opinions in this case state amounts awarded.', body: awardNodes(id).flatMap((n, i) => [i ? '; ' : '', ...n.childNodes]) });
  appealsOf(id).forEach((a) => out.push({ label: 'Fifth Circuit', noun: 'a Fifth Circuit decision', title: 'The Fifth Circuit decided an appeal on ' + fmtDate(a.date) + '.', body: [el('b', { textContent: (a.disposition || 'Decided') + ' ' }), fmtDate(a.date) + ', No. ' + a.ca5 + ' ', a.pdf ? el('a', { href: a.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: (a.kind || 'Opinion') + ' ↗' }) : null, cnxArgued(id, a.ca5)].filter(Boolean) }));
  const cj = cjraData(); const cjm = cj.motions.filter((r) => r.case === id && !r.part); const cjc = cj.cases.filter((r) => r.case === id);
  if (cjm.length || cjc.length) out.push({ label: 'Reported pending', noun: 'a matter reported pending', title: 'The court reported a matter in this case pending as of ' + fmtDate(cj.period) + '.', body: ['As of ' + fmtDate(cj.period) + ': ' + [...cjm.map((r) => cjraMotion(r.motion) + ', over six months'), ...cjc.map(() => 'case over three years')].join('; ') + ' ', el('a', { href: 'methodology.html#cjra', textContent: '(CJRA report)' })] });
  magIndex().confs.filter((c) => c.case === id).forEach((c) => out.push({ label: 'Settlement conference', noun: 'a settlement conference', title: 'Settlement conference entry of ' + fmtDate(c.date) + '.', body: [el('a', { href: mj ? magHref(mj.code) : '#magistrates', textContent: fmtDate(c.date) + ' (doc. ' + c.doc + ')' }),
    c.after.length ? '; afterward: ' + c.after.map((s) => (SIGN_LABEL[s.sign] || s.sign).toLowerCase() + ' ' + fmtShort(s.date)).join(', ') : ''] }));
  const tsr = tsCases().find((r) => r.case === id);
  if (tsr) out.push({ noun: 'trade secret signals', label: tsr.level === 'possible' ? 'Possible trade secret case' : 'Trade secret case', title: 'Signals of a trade secret or noncompete claim.', body: [tsr.signals.map(tsSignal).join(' · ')] });
  (K.reassigned || []).filter((x) => S.names[x.from] || S.names[x.to]).forEach((x) => out.push({ label: 'Reassigned', noun: 'a reassignment', title: 'Reassigned to Judge ' + (S.names[x.to] || x.to) + '.', body: ['From Judge ' + (S.names[x.from] || x.from) + ' to Judge ' + (S.names[x.to] || x.to) + ', seen ' + fmtDate(x.date)] }));
  return out;
}
// The dossier's styles load with the module, so the shell does not need to know about them.
let cssDone = false;
function ensureCss() { if (cssDone) return; cssDone = true; const href = new URL('../dossier.css', import.meta.url); href.search = new URL(import.meta.url).search; cssIn(el('link', { rel: 'stylesheet', href: href.href })); }
function judgePicker(id) {
  const sel = el('select', {}, new Option('Judge not yet known: pick one', ''), ...judgesAlpha().map((j) => new Option('Judge ' + j.name, j.code)));
  sel.setAttribute('aria-label', 'Pick the judge');
  sel.addEventListener('change', () => { setJudgePick(id, sel.value); renderCase(); });
  return el('span', { className: 'pick' }, sel);
}

// ---- the My cases page: look up a case, and the watchlist
function caseMatches(q) {
  const t = q.trim(); if (!t) return [];
  const cq = caseQuery(t); const lc = t.toLowerCase();
  let list = cq ? state.cases.filter((c) => c.num === cq.num && (!cq.yy || c.yy === cq.yy)) : [];
  if (!list.length && cq && cq.num.length >= 3) list = state.cases.filter((c) => c.num.startsWith(cq.num) && (!cq.yy || c.yy === cq.yy));
  if (!cq && lc.length >= 2) list = state.cases.filter((c) => lc.split(/\s+/).every((w) => c.lt.includes(w)));
  list = list.slice().sort((a, b) => b.last.localeCompare(a.last)).slice(0, 8);
  const id = /\D/.test(t.replace(/\s/g, '')) ? normCase(t) : '';  // a bare "1933" is a docket number to match above, not 2:19-cv-00033
  if (id && !list.some((c) => c.case === id)) list.push({ case: id, title: '', judge: '', last: '', missing: true });
  return list;
}
function drawLookup() {
  const S = state.stats; const q = $('cl-q').value; const list = caseMatches(q);
  state.lookActive = Math.min(state.lookActive || 0, Math.max(0, list.length - 1));
  $('cl-results').hidden = !q.trim();
  $('cl-results').replaceChildren(...(list.length ? list.map((c, i) => {
    const a = el('a', { className: 'opt', href: caseHref(c.case) }, el('span', { className: 'k', textContent: 'Case' }),
      el('span', {}, el('span', { className: 'l' }, el('code', { textContent: c.case }), c.title ? ' ' + c.title : ''),
        el('span', { className: 's', textContent: c.missing ? 'Not on file' : (S.names[c.judge] ? 'Judge ' + S.names[c.judge] : 'Judge not yet known') + ' · latest entry ' + fmtShort(c.last) })));
    a.setAttribute('aria-selected', String(i === state.lookActive));
    return a;
  }) : [el('div', { className: 'opt-empty', textContent: 'No matching case.' })]));
  state.lookList = list;
}
function renderCases() {
  const S = state.stats; const W = watchList(); const today = ctToday();
  document.title = 'My cases · EDLA Analyzer';
  ensureCss();
  const note = state.importNote; state.importNote = '';
  // The lookup box keeps its element across redraws, so typing is not interrupted.
  if (!lookBox) lookBox = buildLookup();
  const cards = W.map((w) => boardCard(w, today));
  cards.sort((a, b) => (b.fresh > 0) - (a.fresh > 0) || b.fresh - a.fresh || (a.nextDate || '9999').localeCompare(b.nextDate || '9999') || b.longest - a.longest);
  const nNew = cards.filter((c) => c.fresh).length; const nWait = cards.reduce((n, c) => n + c.pending, 0);
  const upcoming = cards.flatMap((c) => c.C.upcoming).sort((a, b) => (a.date + (a.time || '99')).localeCompare(b.date + (b.time || '99')));
  const share = el('button', { type: 'button', className: 'cd-link', textContent: 'Copy a link to this list' });
  share.addEventListener('click', () => { const url = location.origin + location.pathname + '#cases?w=' + watchList().map((x) => x.case).join(',');
    const done = () => { share.textContent = 'Link copied'; setTimeout(() => { share.textContent = 'Copy a link to this list'; }, 1600); };
    if (navigator.clipboard) navigator.clipboard.writeText(url).then(done, () => window.prompt('Copy this link:', url)); else window.prompt('Copy this link:', url); });
  const ics = upcoming.length ? el('button', { type: 'button', className: 'cd-link', textContent: 'Add ' + plural(upcoming.length, 'setting') + ' to your calendar', onclick: () => icsFile(upcoming, 'my-cases-settings') }) : null;
  const seen = nNew ? el('button', { type: 'button', className: 'cd-link', textContent: 'Mark all as seen', onclick: () => { watchList().forEach((x) => markSeen(x.case, caseData(x.case).latest)); renderCases(); } }) : null;
  const finding = !W.length ? 'Follow a case to keep it on this board.'
    : cap([nNew ? `${count(nNew, 'case')} ${nNew === 1 ? 'has' : 'have'} new entries` : 'The cases you follow do not have a new entry', nWait ? `${count(nWait, 'motion')} ${nWait === 1 ? 'awaits' : 'await'} a ruling` : ''].filter(Boolean).join('; ') + '.');
  // Masthead (Dec. 21, 2026): the title, the state of the list in one line, the list's actions, then the lookup.
  const head = el('header', { className: 'mc-mast' },
    el('div', { className: 'mast' }, el('div', {}, el('h1', { id: 'h-cases', textContent: 'My cases' }), el('p', { className: 'mast-sub', textContent: W.length ? plural(W.length, 'case') + ' followed. ' + finding : finding }),
      W.length ? el('p', { className: 'mc-keep' }, keepNote()) : null),
      W.length ? el('div', { className: 'mast-tools mc-actions' }, ...[ics, share, seen].filter(Boolean)) : null),
    lookBox);
  const empty = !W.length ? el('div', { className: 'td-empty' }, el('p', {}, 'Look up a case above, open it, and press Follow. ', keepNote(), ' Cases busy this week:'),
    el('div', { className: 'td-chips' }, ...state.cases.filter((c) => S.names[c.judge] && /-cv-/.test(c.case) && c.title && c.last >= addDays(today, -7)).sort((a, b) => (b.orders + b.opinions) - (a.orders + a.opinions)).slice(0, 4)
      .map((c) => chip('case', { id: c.case, label: capShort(c.title), href: caseHref(c.case), note: 'Judge ' + S.names[c.judge] })))) : null;
  // New entries across the list, newest first.
  const fresh = cards.flatMap((c) => c.freshRows.map((e) => ({ ...e, C: c.C }))).sort((a, b) => stampOf(b).localeCompare(stampOf(a)));
  const feed = fresh.length ? el('section', { className: 'td-sect' }, findingHead({ eyebrow: 'New since your last look', finding: plural(fresh.length, 'new entry', 'new entries') + ' across ' + plural(nNew, 'case') + '.' }),
    drawer(actRowsEl(fresh.slice(0, 60), { dates: true }), { limit: 6, tag: 'ol', className: 'act mc-feed' })) : null;
  $('page-cases').replaceChildren(el('div', { className: 'td mc' }, head, note ? el('p', { className: 'notice', textContent: note }) : null,
    W.length ? el('ol', { className: 'mc-board' }, el('li', { className: 'mc-hd', ariaHidden: 'true' }, ...['Case', 'Next date', 'Motions awaiting a ruling'].map((t) => el('span', { textContent: t }))), ...cards.map((c) => c.node)) : empty, feed));
  drawLookup();
}
let lookBox = null;
// Where the list is kept: the account once the reader signs in (account.js), else this browser.
function keepNote() {
  let s = null; try { s = JSON.parse(store.get('edla-session') || 'null'); } catch (e) { /* none */ }
  if (s && s.email) return el('span', { textContent: 'The list is kept in your account.' });
  if (!$('acct') || $('acct').hidden) return el('span', { textContent: 'The list is kept in this browser only.' });
  return el('span', {}, 'The list is kept in this browser only. ', el('button', { type: 'button', className: 'cd-link', textContent: 'Sign in', onclick: () => document.dispatchEvent(new Event('edla-account')) }), ' to keep the list on every device.');
}
function buildLookup() {
  const input = el('input', { id: 'cl-q', type: 'search', placeholder: 'Case number (24-1933) or a party\'s name', autocomplete: 'off', spellcheck: false });
  input.setAttribute('aria-label', 'Look up a case by number or party name'); input.setAttribute('aria-controls', 'cl-results');
  input.addEventListener('input', () => { state.lookActive = 0; drawLookup(); });
  input.addEventListener('keydown', (e) => {
    const L = state.lookList || [];
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && L.length) { e.preventDefault(); state.lookActive = (state.lookActive + (e.key === 'ArrowDown' ? 1 : -1) + L.length) % L.length; drawLookup(); }
    else if (e.key === 'Enter') { e.preventDefault(); const c = L[state.lookActive || 0]; if (c) location.hash = caseHref(c.case); }
    else if (e.key === 'Escape') { e.target.value = ''; drawLookup(); }
  });
  const res = el('div', { className: 'lookup-list mc-results', id: 'cl-results', role: 'listbox' }); res.setAttribute('aria-label', 'Matching cases'); res.hidden = true;
  return el('div', { className: 'mc-look', role: 'search' }, el('div', { className: 'omni big lookup' }, input), res);
}
// One followed case on the board: what is new, the next date (a setting or a Local Rule date), and each motion awaiting
// a ruling with the days it has waited against the judge's median for that kind of motion.
function boardCard(w, today) {
  const S = state.stats; const C = caseData(w.case); const seen = seenOf(w);
  const freshRows = seen ? C.entries.filter((e) => stampOf(e) > seen) : [];
  const pending = C.open;
  const dates = [...C.upcoming.map((e) => ({ date: e.date, time: e.time, what: e.what })),
    ...pending.flatMap((m) => ruleDates(m, today).filter((d) => !d.past).map((d) => ({ date: d.date, what: d.label + ' (' + d.rule + '), ' + cleanEvent(m.event) })))]
    .sort((a, b) => (a.date + (a.time || '99')).localeCompare(b.date + (b.time || '99')));
  const nx = dates[0];
  const waits = pending.map((m) => { const age = daysBetween(m.date, today); const wf = C.judge ? waitFor(C.judge, m.kind) : { scope: 'none' }; return { m, age, wf, over: wf.scope !== 'none' && age > wf.p75 }; })
    .sort((a, b) => b.age - a.age);
  const longest = waits.length ? waits[0].age : 0;
  const name = S.names[C.judge] || '';
  const unfollow = el('button', { type: 'button', className: 'mc-x', textContent: '×', title: 'Stop following ' + w.case, onclick: (e) => { e.preventDefault(); toggleWatch(w.case); renderCases(); } });
  unfollow.setAttribute('aria-label', 'Stop following ' + w.case);
  const node = el('li', { className: 'mc-card' + (freshRows.length ? ' hot' : '') },
    el('div', { className: 'mc-top' }, el('a', { className: 'mc-title', href: caseHref(C.id), textContent: C.title ? capShort(C.title) : C.id }), freshRows.length ? el('span', { className: 'td-new', textContent: freshRows.length + ' new' }) : null, unfollow),
    el('div', { className: 'mc-meta' }, el('span', { className: 'mono', textContent: C.id }), C.judge ? chip('judge', { id: C.judge, label: 'Judge ' + name, href: judgeHref(C.judge) }) : el('span', { className: 'dim', textContent: 'Judge not on file' }),
      C.status.closed ? el('span', { className: 'dim', textContent: 'Closed ' + fmtDate(C.status.closed) }) : null),
    el('div', { className: 'mc-next' + (nx ? '' : ' none') }, el('span', { className: 'mc-k', textContent: 'Next date' }),
      nx ? el('span', {}, el('b', { textContent: d3.utcFormat('%a, %b %-d')(utc(nx.date)) + (nx.time ? ', ' + fmtTime(nx.time) : '') }), ' ' + nx.what + ' · ' + (nx.date === today ? 'today' : 'in ' + dayWord(daysBetween(today, nx.date)))) : el('span', { className: 'dim', textContent: 'The docket does not show a date ahead.' })),
    waits.length ? el('ul', { className: 'mc-waits' }, ...waits.slice(0, 3).map(({ m, age, wf, over }) => el('li', { className: over ? 'over' : '' },
      el('span', { className: 'mc-wev', textContent: cleanEvent(m.event) }),
      el('span', { className: 'mc-wd' }, el('b', { textContent: dayWord(age) }), wf.scope !== 'none' ? ' waiting · median ' + dayWord(wf.med) + (wf.scope === 'judge' ? '' : ', all judges') : ' waiting'),
      wf.scope !== 'none' ? miniWait(age, wf) : null)), waits.length > 3 ? el('li', { className: 'dim', textContent: '+ ' + plural(waits.length - 3, 'more motion') }) : null)
      : el('p', { className: 'mc-none', textContent: C.status.closed ? 'The case closed on ' + fmtDate(C.status.closed) + '; no motion awaits a ruling.' : C.motions.length ? 'Every motion on file has a ruling.' : 'The site does not have a motion on file in this case.' }),
    freshRows[0] ? el('p', { className: 'mc-latest' }, 'Latest new: ' + cleanEvent(freshRows[0].event) + ', ' + fmtShort(freshRows[0].date)) : null);
  return { node, C, fresh: freshRows.length, freshRows, nextDate: nx ? nx.date : '', longest, pending: pending.length };
}
// A small bar: the middle half of past rulings shaded, the median ticked, today's age as a dot.
function miniWait(age, w) {
  const max = Math.max(w.p90 || 0, age, 7) * 1.08; const pos = (d) => Math.min(100, (d / max) * 100) + '%';
  const band = el('i', { className: 'mw-band' }); band.style.left = pos(w.p25); band.style.width = 'calc(' + pos(w.p75) + ' - ' + pos(w.p25) + ')';
  const med = el('i', { className: 'mw-med' }); med.style.left = pos(w.med);
  const now = el('i', { className: 'mw-now' }); now.style.left = pos(age);
  const bar = el('span', { className: 'mw', title: `Middle half of past rulings ${fmt.int(Math.round(w.p25))} to ${dayWord(w.p75)}; median ${fmt.med(w.med)} days; this motion ${dayWord(age)}.` }, band, med, now);
  return bar;
}

export { REQ_TERMS, caseData, caseHref, caseNumLink, dayWord, drawLookup, ensureCss, stampOf, icsFile, markSeen, renderCase, renderCases, reqPassages, toggleWatch, waitSamples };
