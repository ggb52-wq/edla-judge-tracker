import { $, CL, FEW, JUDGE_LIST, KNOWN, LOCAL_RULES, OC_SEGS, OUTCOMES, addDays, axisStyle, blockEl, caseLink, ctToday, daysBetween, el, family, findHref, fmt, fmtDate, fmtShort, frame, hashFor, isDate, isMotion, judgeHref, judgesAlpha, kpi, legendItem, linkKind, magData, mcatLabel, normCase, nowStamp, ocColor, ocVar, outcomePill, plural, readJson, saveWatch, sectionOf, segText, setHead, slug, state, store, tipHide, tipShow, todayIso, utc, watchList, wordPattern, words } from './shared.js';
import { ctStamp } from './home.js';
import { MO_NOUN } from './motions.js';
import { IDB_FOR, IDB_KIND, TR_KIND, TR_STATUS, awardNodes, awardsOf, cjraData, cjraMotion, idbData, idbDates, idbMoney, idbTip, trData, trialStatus, trialWhen, tsCases, tsSignal } from './trials.js';
import { KIND_LABEL, actRowsEl, cleanEvent, mergeEntries } from './activity.js';
import { CAL_SRC, calEvents, capShort, fmtTime, whatLabel } from './calendar.js';
import { appealsOf, docketOf, subDatesItem } from './notices.js';
import { SIGN_LABEL, magHref, magIndex, magOf } from './magistrates.js';
import { cnxArgued, drawCaseCounsel } from './counsel.js';
import { caseQuery } from './command.js';
const caseHref = (id) => '#case/' + id;
const caseNumLink = (id, doc, cls) => el('a', { className: cls || 'case', href: caseHref(id), textContent: id + (doc ? ' · ' + doc : ''), title: 'Open the case page' });
const clCase = (id) => CL + '?type=r&court=laed&docket_number=' + encodeURIComponent(id);
const isWatched = (id) => watchList().some((x) => x.case === id);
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
  const out = {
    id, info, entries, judge: known || picked, judgePicked: !known && !!picked, title: (info && info.title) || (entries.find((e) => e.title) || {}).title || (cal.find((e) => e.title) || {}).title || '',
    motions: S.allMotions.filter((m) => m.case === id).sort((a, b) => b.date.localeCompare(a.date) || (+b.doc || 0) - (+a.doc || 0)),
    opinions: S.allOpinions.filter((o) => o.case === id),
    upcoming: cal.filter((e) => e.date >= today && e.src !== 'held'), held: cal.filter((e) => e.date < today || e.src === 'held').reverse(),
    latest: entries.length ? stampOf(entries[0]) : '',
  };
  caseMemo.set(id, out);
  return out;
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

function motionCard(m, C, today) {
  const S = state.stats; const name = S.names[C.judge] || '';
  const age = daysBetween(m.date, today);
  const head = el('div', { className: 'mc-head' },
    el('span', { className: 'mc-ev', textContent: cleanEvent(m.event) }),
    el('span', { className: 'mc-doc', textContent: m.doc ? 'doc ' + m.doc : '' }),
    el('span', { className: 'mc-when', textContent: 'filed ' + fmtShort(m.date) + (m.time ? ' ' + fmtTime(m.time) : '') }));
  const facts = [];
  const when = m.submit === today ? 'today' : m.submit > today ? 'in ' + dayWord(daysBetween(today, m.submit)) : dayWord(daysBetween(m.submit, today)) + ' ago';
  if (m.subEst) facts.push('Estimated submission date ' + fmtDate(m.submit) + ' (' + when + ')');
  else if (m.submit) facts.push((m.submit > today ? 'Submission date ' : 'Submitted ') + fmtDate(m.submit) + ' (' + when + ')');
  else facts.push('The docket does not state a submission date');
  const card = el('li', { className: 'mc' }, head, el('p', { className: 'mc-facts', textContent: facts.join(' · ') }));
  if (m.ruled) {
    const r = m.ruling; const op = r && C.opinions.find((o) => o.doc === r.doc);
    card.classList.add('done');
    card.append(el('p', { className: 'mc-ruled' }, 'Ruling found ' + fmtDate(m.ruled) + ', ' + dayWord(m.daysToRule) + ' after filing' + (r && r.raw ? ': ' + cleanEvent(r.raw) : ''),
      op ? ' ' : null, op ? outcomePill(op) : null, op && linkKind(op) === 'pdf' ? el('a', { className: 'tag', href: op.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF' }) : null));
    return card;
  }
  if (!C.judge) { card.append(el('p', { className: 'mc-wait dim', textContent: 'Pick the judge above to compare this motion with past rulings.' })); return card; }
  const w = waitFor(C.judge, m.kind);
  if (w.scope === 'none') {
    card.append(el('p', { className: 'mc-wait dim', textContent: `Filed ${age === 0 ? 'today' : dayWord(age) + ' ago'}. The site has ${plural(w.n, 'past ruling')} on this kind of motion, too few to compare (${FEW} needed).` }));
    return card;
  }
  card.append(waitBar(age, w, name), el('p', { className: 'mc-wait' },
    el('b', { textContent: age === 0 ? 'Filed today.' : 'Filed ' + dayWord(age) + ' ago.' }),
    w.scope === 'judge' && m.kind === 'discovery' ? ` In Judge ${name}'s cases, ${fmt.int(w.n)} ${KIND_LABEL[m.kind]} were decided in a median of ${dayWord(w.med)}. The middle half took ${fmt.int(Math.round(w.p25))} to ${dayWord(w.p75)}.`
      : ` ${w.scope === 'judge' ? 'Judge ' + name + ' has' : 'The court\'s judges have'} decided ${fmt.int(w.n)} ${KIND_LABEL[m.kind]} in a median of ${dayWord(w.med)}. The middle half took ${fmt.int(Math.round(w.p25))} to ${dayWord(w.p75)}.`));
  if (MO_NOUN[m.kind] && m.kind !== 'othermotion') card.append(el('p', { className: 'mc-wait' }, el('a', { href: hashFor('motions', { mo: { type: m.kind, who: m.kind === 'discovery' ? '' : C.judge } }),
    textContent: (m.kind === 'discovery' ? 'Rulings on ' : 'Judge ' + name + ' on ') + MO_NOUN[m.kind] + ': outcomes, time to ruling, and the rulings to read →' })));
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
    if (e.kind === 'motion') marks.push({ date: e.date, lane: 'motion', open: !!m && !m.ruled, color: 'var(--judge)', tip: [what, m ? (m.ruled ? 'Ruling found ' + fmtShort(m.ruled) : 'No ruling found yet') : 'Motion'] });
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
    ...ap.map((a) => ({ date: a.date, label: 'Fifth Circuit' + (a.disposition ? ': ' + a.disposition.toLowerCase() : '') })), (!closed || closed >= today) && { date: today, label: 'Today', now: true }].filter((f) => f && isDate(f.date));
  const dates = [...marks.map((x) => x.date), ...flags.map((f) => f.date), ...(band ? [band.from, band.to] : [])].filter(isDate).sort();
  panel.hidden = marks.length + (band ? 1 : 0) < 2 || dates.length < 2;
  if (panel.hidden) return;
  const nMot = C.motions.length; const nOpen = C.motions.filter((m) => !m.ruled).length;
  setHead('h-ctime', `This docket has ${fmt.int(C.entries.length)} entries on file${nMot ? `; ${fmt.int(nOpen)} of ${fmt.int(nMot)} recorded motions have no ruling` : ''}.`);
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
// ---- the case page
function renderCase() {
  const S = state.stats; const id = state.caseId; const C = caseData(id); const today = ctToday();
  const name = S.names[C.judge] || '';
  const w = watchList().find((x) => x.case === id);
  if (!state.caseSeen || state.caseSeen.id !== id) state.caseSeen = { id, prev: seenOf(w) };
  const prev = state.caseSeen.prev;
  if (w) markSeen(id, C.latest);
  document.title = (C.title || id) + ' · EDLA Analyzer';
  $('c-crumb').textContent = id;
  $('c-title').textContent = C.title || 'Case ' + id;
  $('c-num').textContent = id;
  $('c-judge').replaceChildren(...(C.judge ? [el('a', { href: judgeHref(C.judge), textContent: 'Judge ' + name }), sectionOf(C.judge) ? ' · Section ' + sectionOf(C.judge) : '',
    C.judgePicked ? el('span', { className: 'dim' }, ' · picked by you ', el('button', { type: 'button', className: 'linklike', textContent: 'change', onclick: () => { setJudgePick(id, ''); renderCase(); } })) : '']
    : [judgePicker(id)]));
  const wbtn = $('c-watch'); const on = !!w;
  wbtn.setAttribute('aria-pressed', String(on)); wbtn.textContent = on ? '★ Watching' : '☆ Watch this case';
  wbtn.title = on ? 'Stop watching' : 'Add to My cases';
  $('c-cl').href = clCase(id);
  const K = docketOf(id) || {};
  const facts = [K.referred ? 'Magistrate Judge ' + K.referred.replace(/^(?:magistrate\s+judge\s+)/i, '') : '', K.nos ? 'Nature of suit: ' + K.nos : '', K.cause ? 'Cause: ' + K.cause : '',
    K.jury ? 'Jury demand: ' + K.jury : '', K.jurisdiction ? 'Jurisdiction: ' + K.jurisdiction.replace(/\bquestion\b/, 'Question') : '', K.filed ? 'Filed ' + fmtDate(K.filed) : '', K.terminated ? 'Terminated ' + fmtDate(K.terminated) : ''].filter(Boolean);
  const mjc = K.referred ? (magData().names || {})[K.referred] : ''; const mj = mjc ? magOf(mjc) : null;
  $('c-facts').replaceChildren(...facts.flatMap((f, i) => [i ? ' · ' : '', i === 0 && K.referred && mj ? el('span', {}, 'Magistrate Judge ', el('a', { href: magHref(mj.code), textContent: mj.name })) : f]));
  const cconf = magIndex().confs.filter((c) => c.case === id);
  $('c-conf').hidden = !cconf.length;
  $('c-conf').replaceChildren(...cconf.flatMap((c, i) => [i ? ' · ' : '', el('a', { href: mj ? magHref(mj.code) : '#magistrates', textContent: 'Settlement conference' }), ' entry ' + fmtDate(c.date) + ' (doc ' + c.doc + ')'
    + (c.after.length ? '; afterward: ' + c.after.map((s) => (SIGN_LABEL[s.sign] || s.sign).toLowerCase() + ' ' + fmtShort(s.date) + ' (' + (s.days ? plural(s.days, 'day') + ' later' : 'same day') + ')').join(', ') : '')]),
    cconf.some((c) => c.after.length) ? el('span', { className: 'dim', textContent: ' · The docket does not say whether the case settled at the conference.' }) : '');
  $('c-facts').hidden = !facts.length;
  const tsr = tsCases().find((r) => r.case === id);
  $('c-ts').hidden = !tsr;
  $('c-ts').replaceChildren(...(tsr ? [(tsr.level === 'possible' ? 'Possible trade secret or noncompete case' : 'Trade secret or noncompete case'),
    ': ' + tsr.signals.map(tsSignal).join(' · ')] : []));
  const trial = trData().trials.find((r) => r.case === id); const decs = trData().decisions.filter((r) => r.case === id);
  const trialBits = [];
  if (trial) trialBits.push(el('a', { href: hashFor('trials', { tr: { q: id, judge: '', view: 'feed' } }), textContent: (TR_KIND[trial.kind] ? TR_KIND[trial.kind] + ' trial' : 'Trial') }),
    ': ' + trialWhen(trial) + ' · ' + TR_STATUS[trialStatus(trial, todayIso())]);
  decs.forEach((d) => trialBits.push((trialBits.length ? ' · ' : ''), el('a', { href: hashFor('trials', { tr: { q: id, judge: '', view: 'decisions' } }), textContent: 'Bench-trial decision' }),
    ' ' + fmtDate(d.date) + ' (doc ' + d.doc + ')' + ((d.witnesses || []).length ? '; witnesses named: ' + d.witnesses.map((w) => w.name).join(', ') : '')));
  idbData().rows.filter((r) => r.case === id).forEach((r) => trialBits.push((trialBits.length ? ' · ' : ''), el('a', { href: hashFor('trials', { tr: { q: id, judge: '' } }), textContent: 'Closing record' }),
    ': ' + (IDB_KIND[r.kind] || '').toLowerCase() + (idbDates(r) ? ', tried ' + idbDates(r) : '') + (IDB_FOR[r.judgment] && r.judgment !== 4 ? '; judgment for ' + IDB_FOR[r.judgment].toLowerCase() : '')
    + (r.amount ? '; clerk\'s entry ' + idbMoney(r.amount) : '') + (r.demanded ? '; ' + idbMoney(r.demanded) + ' demanded on the cover sheet' : '') + '; closed ' + fmtDate(r.term)));
  if (awardsOf(id).length) trialBits.push((trialBits.length ? ' · ' : ''), 'Amounts stated in opinions: ', ...awardNodes(id).flatMap((n, i) => [i ? '; ' : '', ...n.childNodes]));
  const cj = cjraData(); const cjm = cj.motions.filter((r) => r.case === id && !r.part); const cjc = cj.cases.filter((r) => r.case === id);
  $('c-cjra').hidden = !(cjm.length || cjc.length);
  $('c-cjra').replaceChildren(...(cjm.length || cjc.length ? [el('a', { href: 'methodology.html#cjra', textContent: 'Reported pending' }), ' as of ' + fmtDate(cj.period) + ': ',
    [...cjm.map((r) => cjraMotion(r.motion) + ', over six months' + (r.deadline ? ', report deadline ' + fmtDate(r.deadline) : '') + (r.note ? ' (' + r.note + ')' : '')),
      ...cjc.map((r) => 'case over three years' + (r.deadline ? ', report deadline ' + fmtDate(r.deadline) : '') + (r.note ? ' (' + r.note + ')' : ''))].join('; ')] : []));
  $('c-trial').hidden = !trialBits.length;
  $('c-trial').replaceChildren(...trialBits);
  const moved = (K.reassigned || []).filter((x) => S.names[x.from] || S.names[x.to]);
  $('c-reassigned').hidden = !moved.length;
  $('c-reassigned').textContent = moved.map((x) => 'Reassigned from Judge ' + (S.names[x.from] || x.from) + ' to Judge ' + (S.names[x.to] || x.to) + ' (seen ' + fmtDate(x.date) + ')').join(' · ');
  drawCaseCounsel(id);
  $('c-cl2').href = K.docket_id ? CL + 'docket/' + K.docket_id + '/' : clCase(id); $('c-cl2').textContent = 'CourtListener ↗';
  const ap = appealsOf(id);
  $('c-appeals-panel').hidden = !ap.length;
  $('c-appeals').replaceChildren(...ap.map((a) => el('li', {}, el('span', { className: 'd', textContent: fmtShort(a.date) }),
    el('span', { className: 'h' }, el('b', { textContent: a.disposition || 'Decided' }), el('a', { className: 'nt', href: a.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: (a.kind || 'Opinion') + ' ↗' })),
    el('span', { className: 'c', textContent: 'Fifth Circuit No. ' + a.ca5 + ' · ' + a.caption }), cnxArgued(id, a.ca5))));
  const pending = C.motions.filter((m) => !m.ruled); const decided = C.motions.filter((m) => m.ruled);
  const next = C.upcoming[0];
  const newCount = prev ? C.entries.filter((e) => stampOf(e) > prev).length : 0;
  $('c-kpis').replaceChildren(
    kpi({ label: 'Pending motions', value: fmt.int(pending.length), sub: pending.length ? 'oldest filed ' + fmtShort(pending[pending.length - 1].date) : C.motions.length ? 'all with a ruling found' : 'none on file', href: '#c-motions' }),
    next ? kpi({ label: 'Next setting', value: d3.utcFormat('%b %-d')(utc(next.date)), unit: next.time ? fmtTime(next.time) : '', sub: next.what, href: '#c-cal' })
      : kpi({ label: 'Next setting', value: 'None found', na: true, href: '#c-cal' }),
    kpi({ label: 'Latest entry', value: C.entries.length ? d3.utcFormat('%b %-d')(utc(C.entries[0].date)) : '—', sub: C.entries.length ? cleanEvent(C.entries[0].event) : 'nothing on file yet', href: '#c-docket' }),
    kpi({ label: 'Written opinions', value: fmt.int(C.opinions.length), sub: C.opinions.length ? 'latest ' + fmtShort(C.opinions[0].date) : 'none in this case yet', href: '#c-docket' }),
    kpi({ label: w ? 'New since your last look' : 'Entries on file', value: fmt.int(w ? newCount : C.entries.length), sub: w ? (prev ? 'entries after ' + ctStamp(prev) : 'your first look')  : 'orders, opinions, motions, filings', href: '#c-docket' }));
  caseTimeline(C, K, today);
  $('c-empty').hidden = C.entries.length > 0 || C.upcoming.length > 0;
  $('c-empty').textContent = `The site does not have any docket entries for ${id}. Check the number, or watch the case to see new entries.`;

  // Motions
  $('c-mcount').textContent = C.motions.length ? plural(pending.length, 'pending motion') + (decided.length ? ' · ' + fmt.int(decided.length) + ' with a ruling' : '') : '';
  const mlist = [...pending.map((m) => motionCard(m, C, today)), ...decided.slice(0, state.caseAllDecided ? 99 : 3).map((m) => motionCard(m, C, today))];
  $('c-motion-list').replaceChildren(...(mlist.length ? mlist : [el('li', { className: 'mc none' }, el('p', { className: 'dim', textContent: `No motions on file since ${fmtDate(S.motionsSince || todayIso())}.` }))]),
    ...(decided.length > 3 && !state.caseAllDecided ? [el('li', { className: 'mc none' }, el('button', { type: 'button', className: 'btn ghost', textContent: 'Show all ' + decided.length + ' with a ruling', onclick: () => { state.caseAllDecided = true; renderCase(); } }))] : []));
  $('c-motion-note').textContent = 'The triangle marks today. The shaded band covers the middle half of past rulings on this kind of motion, and the tick marks the median. The band uses the judge\'s own rulings when the judge has at least ' + FEW + ', and otherwise the rulings of all judges (gray).';

  // Docket entries
  const shown = C.entries.slice(0, state.caseAll ? 2000 : 40);
  const items = []; let day = '';
  shown.forEach((r) => {
    if (r.date !== day) { day = r.date; items.push(el('li', { className: 'day' }, d3.utcFormat('%A, %B %-d, %Y')(utc(day)))); }
    const li = actRowsEl([r], { noCase: true })[0];
    if (prev && stampOf(r) > prev) { li.classList.add('new'); li.querySelector('.ev').append(el('span', { className: 'badge', textContent: 'New' })); }
    items.push(li);
  });
  $('c-docket-list').replaceChildren(...(items.length ? items : actRowsEl([], { empty: 'None on file.' })));
  $('c-dcount').textContent = C.entries.length ? plural(C.entries.length, 'entry', 'entries') + ' on file' : '';
  $('c-more').hidden = shown.length >= C.entries.length; $('c-more').textContent = 'Show all ' + fmt.int(C.entries.length);
  $('c-docket-note').textContent = 'Partial docket. See PACER or CourtListener for the full record.';

  // Comparable rulings
  const kinds = [...new Set((pending.length ? pending : C.motions).map((m) => m.kind))].filter((k) => mcatLabel[k] && k !== 'othermotion');
  const opts = (kinds.length ? kinds : ['r12', 'r56']);
  if (!opts.includes(state.caseKind)) state.caseKind = opts[0];
  $('c-cmp-h').textContent = name ? `Judge ${name}'s written rulings on similar motions` : 'Written rulings on similar motions';
  $('c-cmp-kinds').replaceChildren(...opts.map((k) => { const b = el('button', { type: 'button', className: 'quick', textContent: mcatLabel[k] }); b.setAttribute('aria-pressed', String(k === state.caseKind)); b.addEventListener('click', () => { state.caseKind = k; renderCase(); }); return b; }));
  const comp = C.judge ? S.recent.filter((o) => o.judge === C.judge && !o.mj && o.mcat === state.caseKind && o.case !== id) : [];
  $('c-cmp').replaceChildren(...(comp.length ? comp.slice(0, 8).map((o) => el('li', {},
    el('span', { className: 'd', textContent: fmtShort(o.date) }),
    el('span', { className: 'h' }, el('span', {}, ...caseLink(o)), outcomePill(o)),
    el('span', { className: 'e', textContent: o.event }),
    el('span', { className: 'c', textContent: o.title, title: o.title })))
    : [el('li', {}, el('span', { className: 'empty', textContent: C.judge ? 'None in this period.' : 'Pick the judge.' }))]));
  $('c-cmp-all').hidden = !C.judge; $('c-cmp-all').href = findHref({ judge: C.judge, type: state.caseKind });
  $('c-cmp-all').textContent = comp.length > 8 ? 'All ' + fmt.int(comp.length) + ' in the opinion search →' : 'Open in the opinion search →';

  // Calendar
  $('c-cal-list').replaceChildren(...(C.upcoming.length ? C.upcoming.map((e) => settingRow(e, { ics: true }))
    : [el('li', {}, el('span', { className: 'none', textContent: 'The docket does not show any upcoming setting.' }))]),
    ...(C.held.length ? [el('li', { className: 'day' }, 'Earlier'), ...C.held.slice(0, 5).map((e) => settingRow(e))] : []));
  $('c-cal-list').append(...(C.judge ? subDatesItem(C.judge) : []));
  const ics = $('c-ics'); ics.hidden = !C.upcoming.length; ics.onclick = () => icsFile(C.upcoming, 'settings-' + id.replace(/:/g, '-'));
  $('c-cal-all').href = hashFor('calendar', { cal: { judge: C.judge } });

  // Requirements
  const P = C.judge ? state.pages[C.judge] : null;
  $('c-req-src').href = P ? P.url : JUDGE_LIST; $('c-req-src').hidden = !C.judge;
  const req = $('c-req');
  if (!C.judge) req.replaceChildren(el('p', { className: 'dim', textContent: 'Pick the judge.' }));
  else if (!P) req.replaceChildren(el('p', { className: 'dim', textContent: 'Not read yet.' }));
  else {
    const c = P.contact || {};
    const contact = el('div', { className: 'contact' }, ...[c.section && el('span', {}, el('b', { textContent: 'Section' }), c.section),
      c.phone && el('span', {}, el('b', { textContent: 'Phone' }), el('a', { href: 'tel:' + c.phone.replace(/[^\d]/g, ''), textContent: c.phone })),
      c.email && el('span', {}, el('b', { textContent: 'Email' }), el('a', { href: 'mailto:' + c.email, textContent: c.email }))].filter(Boolean));
    const { hits, re } = (P.sections || []).length ? reqPassages(C.judge, kinds.concat(pending.map((m) => m.kind))) : { hits: [] };
    const tabs = (P.sections || []).map((x) => el('a', { className: 'quick', href: hashFor('judge', { judge: C.judge, tab: slug(x.title) }), textContent: x.title }));
    req.replaceChildren(contact,
      ...(P.sections || []).length ? [
        hits.length ? el('p', { className: 'cap', textContent: 'Relevant to this case\'s motions:' }) : el('p', { className: 'cap', textContent: 'Requirements:' }),
        ...hits.slice(0, 5).map((h) => el('div', { className: 'rq-hit' }, el('small', {}, el('a', { href: hashFor('judge', { judge: C.judge, tab: slug(h.section) }), textContent: h.section })), blockEl(h.block, re))),
        el('div', { className: 'chips' }, ...tabs)]
        : [el('p', { className: 'cap' }, 'No posted requirements beyond the ', el('a', { href: LOCAL_RULES, target: '_blank', rel: 'noopener noreferrer', textContent: 'Local Rules' }), '.')]);
  }
}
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
  const S = state.stats; const W = watchList();
  document.title = 'My cases · EDLA Analyzer';
  if (state.importNote) { $('cl-note').textContent = state.importNote; $('cl-note').hidden = false; state.importNote = ''; } else $('cl-note').hidden = true;
  drawLookup();
  const rows = W.map((w) => ({ w, C: caseData(w.case) }));
  const fresh = rows.flatMap(({ w, C }) => C.entries.filter((e) => seenOf(w) && stampOf(e) > seenOf(w)).map((e) => ({ ...e, C })));
  $('cw-count').textContent = W.length ? plural(W.length, 'case') : '';
  $('cw-empty').hidden = W.length > 0;
  $('cw-table').hidden = !W.length; $('cw-tools').hidden = !W.length;
  if (!W.length) {
    const busy = state.cases.filter((c) => S.names[c.judge] && /-cv-/.test(c.case)).sort((a, b) => b.last.localeCompare(a.last) || (b.orders + b.opinions) - (a.orders + a.opinions)).slice(0, 4);
    $('cw-examples').replaceChildren(...busy.map((c) => el('a', { className: 'quick', href: caseHref(c.case), textContent: c.case + (c.title ? ' · ' + c.title.slice(0, 28) : '') })));
  }
  const head = el('thead', {}, el('tr', {}, ...['Case', 'Name', 'Judge', 'New', 'Pending motions', 'Next setting', 'Latest entry', ''].map((c, i) => el('th', { textContent: c, className: i === 3 || i === 4 ? 'r' : '' }))));
  const body = el('tbody', {}, ...rows.sort((a, b) => b.C.latest.localeCompare(a.C.latest)).map(({ w, C }) => {
    const n = seenOf(w) ? C.entries.filter((e) => stampOf(e) > seenOf(w)).length : 0;
    const pend = C.motions.filter((m) => !m.ruled).length; const nx = C.upcoming[0];
    const tr = el('tr', { className: 'go' + (n ? ' has-new' : '') }); tr.dataset.href = caseHref(C.id);
    tr.append(el('td', { className: 'txt' }, caseNumLink(C.id, '', 'case')),
      el('td', { className: 'wrap', textContent: C.title || '—' }),
      el('td', { className: 'txt' }, S.names[C.judge] ? el('a', { className: 'judge', href: judgeHref(C.judge), textContent: S.names[C.judge] }) : el('span', { className: 'dim', textContent: 'not yet known' })),
      el('td', { className: 'num' }, n ? el('span', { className: 'badge', textContent: fmt.int(n) + ' new' }) : el('span', { className: 'dim', textContent: '—' })),
      el('td', { className: 'num' + (pend ? '' : ' dim'), textContent: pend ? fmt.int(pend) : '—' }),
      el('td', { className: 'mono' + (nx ? '' : ' dim'), textContent: nx ? d3.utcFormat('%b %-d')(utc(nx.date)) + (nx.time ? ' ' + fmtTime(nx.time) : '') + ' · ' + nx.what : '—' }),
      el('td', { className: 'mono' + (C.entries.length ? '' : ' dim'), textContent: C.entries.length ? fmtShort(C.entries[0].date) + ' · ' + cleanEvent(C.entries[0].event) : 'nothing on file' }),
      el('td', { className: 'txt' }, el('button', { type: 'button', className: 'btn ghost', textContent: 'Remove', title: 'Stop watching ' + C.id, onclick: (e) => { e.stopPropagation(); toggleWatch(C.id); renderCases(); } })));
    return tr;
  }));
  $('cw-table').replaceChildren(head, body);
  $('cw-new-panel').hidden = !fresh.length;
  fresh.sort((a, b) => stampOf(b).localeCompare(stampOf(a)));
  $('cw-new-count').textContent = fresh.length ? plural(fresh.length, 'new entry', 'new entries') : '';
  $('cw-new').replaceChildren(...actRowsEl(fresh.slice(0, 40), { dates: true }));
  const upcoming = rows.flatMap(({ C }) => C.upcoming).sort((a, b) => (a.date + (a.time || '99')).localeCompare(b.date + (b.time || '99')));
  $('cw-ics').hidden = !upcoming.length; $('cw-ics').onclick = () => icsFile(upcoming, 'my-cases-settings');
  $('cw-ics').textContent = upcoming.length ? 'Add ' + plural(upcoming.length, 'setting') + ' to calendar' : '';
}
// On the home page, the watched cases with something new.
function drawHomeCases() {
  const W = watchList(); const box = $('home-cases');
  box.hidden = !W.length; if (!W.length) return;
  const rows = W.map((w) => { const C = caseData(w.case); return { C, n: seenOf(w) ? C.entries.filter((e) => stampOf(e) > seenOf(w)).length : 0 }; })
    .sort((a, b) => b.n - a.n || b.C.latest.localeCompare(a.C.latest)).slice(0, 6);
  $('home-cases-list').replaceChildren(...rows.map(({ C, n }) => el('li', {}, caseNumLink(C.id, '', 'case'), el('span', { className: 'nm', textContent: C.title || '' }),
    n ? el('span', { className: 'badge', textContent: n + ' new' }) : el('span', { className: 'dim', textContent: C.entries.length ? fmtShort(C.entries[0].date) : '' }))));
}

export { REQ_TERMS, caseData, caseHref, caseNumLink, dayWord, drawHomeCases, drawLookup, icsFile, markSeen, renderCase, renderCases, reqPassages, toggleWatch, waitSamples };
