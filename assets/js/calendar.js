import { cssIn, $, MON, addDays, el, fmt, fmtDate, fmtShort, hashFor, iso, judgeHref, judgesAlpha, plural, sectionOf, setHead, slug, splitEvents, state, todayIso, utc } from './shared.js';
import { holidays } from './judge.js';
import { actItems, activity, cleanEvent } from './activity.js';
import { caseHref, icsFile } from './cases.js';
import { drawSubTable, subDatesItem, to24 } from './notices.js';
import { recal } from './main.js';
import { chip, infoPop } from './components.js';
// ------------------------------------------------------------ calendar: civil proceedings by day
// Sources: data/hearings.json (the court's seven-day calendar read one matter at a time, proceedings set in docket
// text, and minute entries in the feed that name a proceeding held), the feed and orders on file for minute entries
// not yet written there, and each section's motion submission dates. A proceeding that two sources show appears once.
// Settlement conferences are left off (the owner's decision, Nov. 15, 2026).
const CAL_SRC = { court: 'Court calendar', docket: 'Set in a docket entry', held: 'Held (minute entry)', subs: 'Motions set for submission', subday: 'Civil submission day (section calendar)' };
const CAL_CATS = [['trial', 'Trials'], ['hearing', 'Hearings and arguments'], ['conf', 'Conferences'], ['sub', 'Motion submission dates'], ['other', 'Criminal and other matters']];
const CAL_DEFAULT = ['trial', 'hearing', 'conf', 'sub'];
const CAL_ORDER = { trial: 0, hearing: 1, conf: 2, sub: 3, other: 4 };
const HELD_RE = /^(?:(?:telephone|video|in-person|zoom)\s+)?(?:(?:status|scheduling|pretrial|final pretrial|preliminary|rule 16|discovery)\s+)?conference$|^motion hearing|^(?:jury|bench|non-jury) trial|^oral argument|^evidentiary hearing|^preliminary injunction hearing/i;
const SETTING_RE = /set hearings|set\/reset hearings|reset hearings|setting\/resetting hearing|order setting|scheduling order/i;
const CRIM_RE = /\bcriminal\b|\b(?:re)?arraignment\b|\bsentencings?\b|\brevocation\b|\bplea\b/i;
const mondayOf = (d) => { const x = utc(d); x.setUTCDate(x.getUTCDate() - ((x.getUTCDay() + 6) % 7)); return iso(x); };
const sundayOf = (d) => addDays(d, -utc(d).getUTCDay());
const shortOf = (c) => { const m = (c || '').match(/:(\d\d)-[a-z]+-0*(\d+)/i); return m ? m[1] + '-' + m[2] : ''; };
const fmtTime = (t) => { if (!t) return ''; const [h, m] = t.split(':').map(Number); return (h % 12 || 12) + ':' + String(m).padStart(2, '0') + (h < 12 ? ' a.m.' : ' p.m.'); };
// A case name as a lawyer says it: "Tran, et al v Gulf Coast Bank, et al" reads "Tran v. Gulf Coast Bank".
const capShort = (t) => String(t || '').replace(/,?\s*\bet\.?\s*al\b\.?,?/gi, ' ').replace(/\s+(?:v|vs)\.?\s+/i, ' v. ').replace(/\s+/g, ' ').replace(/[\s,;]+$/, '').trim();
// "Jury Trial - Held" reads "Jury trial"; "Rule 16 Conference" keeps its capital.
const whatLabel = (w) => { const t = String(w || 'Proceeding').replace(/\s*-\s*(held|begun|completed|continued)\s*$/i, '').toLowerCase().replace(/\b(rule \d+|daubert|markman|zoom|tro)\b/g, (x) => (x === 'tro' ? 'TRO' : x[0].toUpperCase() + x.slice(1))); return t[0].toUpperCase() + t.slice(1); };
const magShort = (code) => { const j = ((state.data.magistrates || {}).judges || []).find((x) => x.code === code); return j ? j.short || j.name : ''; };
const calCat = (e) => (e.src === 'subday' || e.src === 'subs' ? 'sub' : !e.civil ? 'other' : /trial/i.test(e.what) ? 'trial' : /conference/i.test(e.what) ? 'conf' : 'hearing');
let calCache = null; function resetCalCache() { calCache = null; }

function calEvents() {
  const D = state.data; const hs = D.hearings || [];
  if (calCache && calCache.h === hs && calCache.feed === D.feed && calCache.stats === state.stats) return calCache;
  const cases = new Map(state.cases.map((c) => [c.case, c]));
  const feedTitle = new Map(); (D.feed || []).forEach((f) => { if (f.title && !feedTitle.has(f.case)) feedTitle.set(f.case, f.title); });
  const shortTo = new Map(); state.cases.forEach((c) => { if (/-cv-/.test(c.case) && c.yy && c.num) shortTo.set(c.yy + '-' + c.num, c.case); });
  const ev = []; const byKey = new Map(); const heldSeen = new Set();
  const finish = (e) => { e.cat = calCat(e); e.name = capShort(e.title) || (e.short ? 'No. ' + e.short : ''); e.known = cases.has(e.case) || feedTitle.has(e.case); return e; };
  // One proceeding from two sources shows once: the court's calendar first, then a docket setting, then a minute entry.
  const add = (e) => {
    finish(e);
    const k = e.case ? e.date + '|' + e.case + '|' + e.cat : '';
    // A minute entry is often made the day after the proceeding: it joins the row the calendar already has for that case.
    const prev = k && (byKey.get(k) || (e.src === 'held' && [1, 2, 3].map((n) => byKey.get(addDays(e.date, -n) + '|' + e.case + '|' + e.cat)).find((x) => x && x.src !== 'held')));
    if (!prev) { if (k) byKey.set(k, e); ev.push(e); return; }
    if (e.src === 'held') { prev.held = { doc: e.doc, entered: e.entered }; return; }
    if (prev.src === 'held') { const held = { doc: prev.doc, entered: prev.entered }; Object.assign(prev, e, { held }); return; }
    if (prev.src === 'docket' && e.src === 'court') { const doc = prev.doc; Object.assign(prev, e, { alsoDoc: doc, time: e.time || prev.time }); return; }
    if (prev.src === 'court' && e.src === 'docket') { prev.alsoDoc = e.doc; if (!prev.time) prev.time = e.time; return; }
    if (prev.what !== e.what || prev.time !== e.time) ev.push(e);   // two settings of one kind in one case on one day both stay
  };
  hs.forEach((h) => {
    if (/settlement/i.test(h.what || '')) return;
    if (h.src === 'minute_entry') {
      heldSeen.add(h.case + '|' + h.doc); const info = cases.get(h.case) || {};
      add({ date: h.date, time: '', entered: h.entered || '', judge: h.judge || info.judge || '', mj: '', case: h.case, short: shortOf(h.case), title: info.title || h.title || '', what: h.what, room: '', text: '', src: 'held', doc: h.doc || '', civil: true });
      return;
    }
    const split = h.v === 2;   // rows written since the calendar has been read one matter at a time
    const crim = split ? !!h.crim : CRIM_RE.test(h.text || '') && !/\bcivil\b/i.test(h.text || '');
    const cs = h.case || (!split && !crim ? shortTo.get(h.case_short) : '') || ''; const info = cases.get(cs) || {};
    add({ date: h.date, time: h.time || '', judge: h.judge || info.judge || '', mj: h.mj || '', case: cs, short: h.case_short || shortOf(cs), title: info.title || feedTitle.get(cs) || h.title || '',
      what: h.what || 'Proceeding', room: h.room || '', place: h.place || '', ref: h.ref || '', text: h.text || '', src: h.src === 'court_calendar' ? 'court' : 'docket', doc: h.doc || '',
      cancelled: !!h.cancelled, crim, civil: !crim && !!(cs || h.civil || h.src === 'docket_text') });
  });
  const A = activity(); const docketDocs = new Set(hs.filter((h) => h.src === 'docket_text').map((h) => h.case + '|' + h.doc));
  const pending = [];
  A.rows.forEach((r) => {
    const held = splitEvents(r.event).map((x) => x.replace(/\s*~Util.*$/i, '').trim()).find((x) => HELD_RE.test(x));
    if (held && !heldSeen.has(r.case + '|' + r.doc)) {
      heldSeen.add(r.case + '|' + r.doc);
      add({ date: r.date, time: '', entered: r.time, judge: r.judge, mj: '', case: r.case, short: shortOf(r.case), title: r.title, what: held, room: '', text: cleanEvent(r.event), src: 'held', doc: r.doc, civil: true });
    }
    if (SETTING_RE.test(r.event || '') && !docketDocs.has(r.case + '|' + r.doc)) pending.push(r);
  });
  // Motions on the docket by the date they come under submission, counted on the section's submission day.
  const moN = new Map(); (state.stats.allMotions || []).forEach((m) => { if (m.submit && m.judge) { const k = m.judge + '|' + m.submit; const c = moN.get(k) || { n: 0, est: 0 }; c.n += 1; if (m.subEst) c.est += 1; moN.set(k, c); } });
  const subdays = Object.entries((D.submission_dates || {}).judges || {}).flatMap(([judge, r]) => [...new Set((r.dates || []).concat(r.inferred || []))].map((date) => {
    const c = moN.get(judge + '|' + date); moN.delete(judge + '|' + date);
    return finish({ date, time: (r.time || '').match(/^(\d{1,2}):(\d\d)\s*([AP])M$/i) ? to24(r.time) : '', judge, case: '', short: '', title: '', what: 'Civil submission day', room: '', section: r.section || '',
      text: 'Section ' + r.section + ': motions noticed for this date are submitted to the judge' + (r.time ? ' at ' + r.time : '') + '.', src: 'subday', url: r.url, motions: c ? c.n : 0, est: c ? c.est : 0 }); }));
  const subs = [...moN].map(([k, c]) => { const [judge, date] = k.split('|');
    return finish({ date, time: '', judge, case: '', short: '', title: '', what: plural(c.n, 'motion') + (c.est ? ' likely set for submission (estimated)' : ' set for submission'), room: '', section: sectionOf(judge), text: '', src: 'subs', motions: c.n, est: c.est }); });
  const all = ev.concat(subs, subdays).sort((a, b) => a.date.localeCompare(b.date) || (a.time || '99').localeCompare(b.time || '99') || CAL_ORDER[a.cat] - CAL_ORDER[b.cat] || (a.name || a.what).localeCompare(b.name || b.what));
  const courtDates = hs.filter((h) => h.src === 'court_calendar').map((h) => h.date).sort();
  // `events` is what the other pages read: everything still on the calendar. `all` adds settings the court marked cancelled.
  calCache = { h: hs, feed: D.feed, stats: state.stats, events: all.filter((e) => !e.cancelled), all, pending, courtFrom: courtDates[0] || '', courtTo: courtDates[courtDates.length - 1] || '' };
  return calCache;
}
// The days on screen: a month (whole weeks, Sunday to Saturday), one week, or a month as a list.
function calRange() {
  const C = state.cal; const today = todayIso();
  const view = ['week', 'list'].includes(C.view) ? C.view : 'month';
  // No day picked: today, or the next day within two weeks that has a proceeding when today has none (a weekend, a holiday).
  const busy = (d) => calShown(d, d).some((e) => e.cat !== 'sub' && !e.cancelled);
  const sel = C.date || (busy(today) ? today : d3.range(1, 15).map((i) => addDays(today, i)).find(busy) || today);
  const mStart = sel.slice(0, 8) + '01'; const mEnd = addDays(iso(new Date(Date.UTC(+sel.slice(0, 4), +sel.slice(5, 7), 1))), -1);
  if (view === 'week') { const start = sundayOf(sel); const end = addDays(start, 6);
    return { view, sel, today, start, end, gridStart: start, gridEnd: end,
      title: fmtShort(start) + ' – ' + (start.slice(0, 7) === end.slice(0, 7) ? +end.slice(8) : fmtShort(end)) + ', ' + end.slice(0, 4), name: 'the week of ' + fmtDate(start),
      prev: addDays(sel, -7), next: addDays(sel, 7) }; }
  const step = (n) => { const first = iso(new Date(Date.UTC(+sel.slice(0, 4), +sel.slice(5, 7) - 1 + n, 1))); return first.slice(0, 7) === today.slice(0, 7) ? '' : first; };
  const title = d3.utcFormat('%B %Y')(utc(mStart));
  return { view, sel, today, start: mStart, end: mEnd, gridStart: sundayOf(mStart), gridEnd: addDays(sundayOf(mEnd), 6), title, name: title, prev: step(-1), next: step(1) };
}
const calCats = () => (state.cal.cats && state.cal.cats.length ? state.cal.cats : CAL_DEFAULT);
// Events on the calendar page: the judge picked, then (unless `everyCat`) the kinds switched on.
function calShown(from, to, everyCat) {
  const C = state.cal; const cats = calCats();
  return calEvents().all.filter((e) => e.date >= from && e.date <= to && (!C.judge || e.judge === C.judge) && (everyCat || cats.includes(e.cat)));
}
const calWho = (e) => { const S = state.stats; return [e.mj ? 'Magistrate Judge ' + magShort(e.mj) : '', S.names[e.judge] ? (e.mj ? 'case assigned to Judge ' : 'Judge ') + S.names[e.judge] : ''].filter(Boolean).join(' · '); };
const calWhen = (e) => (e.src === 'held' ? 'Held' : fmtTime(e.time));
const calSrcLine = (e) => (e.src === 'held' ? 'Minute entry' + (e.doc ? ', Rec. Doc. ' + e.doc : '') + (e.entered ? ', entered ' + fmtTime(e.entered) : '')
  : e.src === 'docket' ? 'Set by docket entry' + (e.doc ? ', Rec. Doc. ' + e.doc : '')
  : 'The court\'s calendar' + (e.alsoDoc ? '; set by Rec. Doc. ' + e.alsoDoc : '') + (e.held ? '; minute entry' + (e.held.doc ? ', Rec. Doc. ' + e.held.doc : '') : ''));
const calTip = (e) => [e.name || whatLabel(e.what), (e.name ? whatLabel(e.what) : '') + (e.time ? (e.name ? ' · ' : '') + fmtTime(e.time) : ''), calWho(e), e.room ? 'Courtroom ' + e.room : e.place || '',
  e.cancelled ? 'Marked cancelled or continued on the court\'s calendar' : '', calSrcLine(e)].filter(Boolean).join('\n');
// One proceeding in full: time, case name, kind, judge, courtroom, source. Used by the day panel, the list view, and the judge page.
function calCard(e, opts = {}) {
  const upcoming = e.date >= todayIso() && (e.src === 'court' || e.src === 'docket') && !e.cancelled && e.civil;
  const name = e.name ? (e.case && e.known ? el('a', { className: 'ce-n', href: caseHref(e.case), textContent: e.name, title: 'Open the case page' }) : el('span', { className: 'ce-n', textContent: e.name }))
    : el('span', { className: 'ce-n', textContent: whatLabel(e.what) });
  const who = state.stats.names[e.judge] && !opts.noJudge ? [' · ', e.mj ? 'Magistrate Judge ' + magShort(e.mj) + ' · case assigned to ' : '', el('a', { href: judgeHref(e.judge), textContent: 'Judge ' + state.stats.names[e.judge] })] : e.mj ? [' · Magistrate Judge ' + magShort(e.mj)] : [];
  const li = el('li', { className: 'cat-' + e.cat + (e.cancelled ? ' off' : '') + (e.date < todayIso() ? ' past' : '') },
    el('span', { className: 'ce-t', textContent: opts.date ? (e.date.slice(0, 4) === todayIso().slice(0, 4) ? fmtShort(e.date) : fmtDate(e.date)) + (e.time ? ' ' + fmtTime(e.time) : '') : calWhen(e) || 'Time not listed' }),
    el('div', { className: 'ce-b' }, name,
      el('p', { className: 'ce-w' }, el('span', { className: 'ce-k', textContent: e.cancelled ? 'Cancelled or continued' : e.name ? whatLabel(e.what) : e.crim ? 'Criminal docket' : 'Court\'s calendar' }),
        e.name && e.cancelled ? ' ' + whatLabel(e.what) : '', ...who, e.room ? ' · Courtroom ' + e.room : e.place ? ' · ' + e.place : '', e.ref ? ' · ' + e.ref : ''),
      el('p', { className: 'ce-s' }, calSrcLine(e), e.case && e.short ? ' · No. ' + e.short : ''),
      upcoming ? el('p', { className: 'ce-s' }, el('button', { type: 'button', className: 'linklike', textContent: '+ Add to my calendar', title: 'Download a calendar file (.ics) for Outlook, Google, or Apple Calendar', onclick: () => icsFile([e], 'setting-' + e.date + '-' + slug(e.what)) })) : null));
  return li;
}
const calSubLine = (subs) => (state.cal.judge ? 'Submission date' : 'Submission · ' + plural(subs.length, 'section'));
function calCell(d, list, R) {
  const C = state.cal; const hol = holidays().has(d); const dow = utc(d).getUTCDay(); const week = R.view === 'week';
  // In a month cell the trials come first, since the cell shows only the first few; a week column runs in time order.
  const items = list.filter((e) => e.cat !== 'sub'); const subs = list.filter((e) => e.cat === 'sub');
  if (!week) items.sort((a, b) => CAL_ORDER[a.cat] - CAL_ORDER[b.cat] || (a.time || '99').localeCompare(b.time || '99'));
  const cap = week ? 99 : items.length > 4 ? 3 : 4;
  const cell = el('div', { className: 'cday' + (d === R.today ? ' today' : d < R.today ? ' past' : '') + (d === R.sel ? ' sel' : '') + (R.view === 'month' && d.slice(0, 7) !== R.start.slice(0, 7) ? ' out' : '') + (dow === 0 || dow === 6 ? ' wkend' : '') + (hol ? ' hol' : ''),
    tabIndex: d === R.sel ? 0 : -1, role: 'gridcell' });
  cell.dataset.date = d; cell.setAttribute('aria-selected', String(d === R.sel));
  cell.setAttribute('aria-label', d3.utcFormat('%A, %B %-d')(utc(d)) + (hol ? ', court holiday' : '') + ', ' + (items.length ? plural(items.length, 'proceeding') : 'no proceeding listed') + (subs.length ? ', motion submission date' : ''));
  cell.append(el('div', { className: 'cd-h' }, el('span', { className: 'cd-n', textContent: String(+d.slice(8)) }),
    +d.slice(8) === 1 || d === R.gridStart ? el('span', { className: 'cd-m', textContent: MON[+d.slice(5, 7) - 1] }) : null, hol ? el('span', { className: 'cd-hol', textContent: 'Court holiday' }) : null));
  items.slice(0, cap).forEach((e) => {
    const chip = week ? el('span', { className: 'cwk cat-' + e.cat + (e.cancelled ? ' off' : '') }, el('span', { className: 'tm', textContent: calWhen(e) || 'Time not listed' }), el('span', { className: 'nm', textContent: e.name || whatLabel(e.what) }),
      el('span', { className: 'wt', textContent: [e.name ? whatLabel(e.what) : '', e.mj ? 'Mag. Judge ' + magShort(e.mj) : C.judge ? '' : state.stats.names[e.judge] || ''].filter(Boolean).join(' · ') }))
      : el('span', { className: 'cchip cat-' + e.cat + (e.cancelled ? ' off' : ''), textContent: e.name || whatLabel(e.what) });
    chip.dataset.tip = calTip(e); cell.append(chip);
  });
  if (items.length > cap) cell.append(el('span', { className: 'cmore', textContent: '+' + fmt.int(items.length - cap) + ' more' }));
  if (subs.length) { const s = el('span', { className: 'csub' }, el('i', {}), el('span', { textContent: calSubLine(subs) })); s.dataset.tip = ['Motion submission date', ...subs.map((e) => 'Judge ' + (state.stats.names[e.judge] || e.judge) + (e.time ? ' · ' + fmtTime(e.time) : ''))].join('\n'); cell.append(s); }
  // Phone width: the cell shows one mark per proceeding, and the day's list sits under the grid.
  const dots = el('span', { className: 'cdots' }, ...items.slice(0, 4).map((e) => el('i', { className: 'cat-' + e.cat })), subs.length ? el('i', { className: 'cat-sub' }) : null);
  if (items.length + subs.length) cell.append(dots);
  return cell;
}
function calSummary(R) {
  const C = state.cal; const S = state.stats; const list = calShown(R.start, R.end, true).filter((e) => !e.cancelled);
  const trials = new Set(list.filter((e) => e.cat === 'trial').map((e) => e.case || e.name)).size;
  const hear = list.filter((e) => e.cat === 'hearing').length; const conf = list.filter((e) => e.cat === 'conf').length;
  const who = C.judge ? 'Judge ' + S.names[C.judge] + '\'s calendar' : 'The calendar'; const ahead = R.start > R.today ? 'so far ' : '';
  if (!(trials + hear + conf)) return (C.judge ? 'The court\'s calendar and the docket do not show a civil proceeding before Judge ' + S.names[C.judge] : 'The court\'s calendar and the docket do not show a civil proceeding') + ' for ' + R.name + '.';
  const parts = [trials ? plural(trials, 'civil trial') : '', hear ? plural(hear, 'hearing or oral argument', 'hearings and oral arguments') : '', conf ? plural(conf, 'conference') : ''].filter(Boolean);
  return `${who} for ${R.name} ${ahead}shows ${parts.length > 2 ? parts.slice(0, -1).join(', ') + ', and ' + parts[2] : parts.join(' and ')}.`;
}
// ------------------------------------------------------------ the redesigned page: a finding, the grid, the day as rows
// calendar.css is the page's own; it loads with the module and carries the module's stamp.
const CAL_CSS = (() => {
  const l = el('link', { rel: 'stylesheet', href: new URL('../calendar.css' + new URL(import.meta.url).search, import.meta.url).href });
  cssIn(l); return l;
})();
const CAL_KIND = { trial: 'Trial', hearing: 'Hearing', conf: 'Conference', sub: 'Submission', other: 'Other' };
// Caveats behind the info marks: nodes kept so each render can rewrite them in place.
const calInfo = { note: el('p'), src: el('p', { textContent: 'Sources: the court\'s calendar, read one matter at a time; trial and hearing settings read from docket text; minute entries in the court\'s feed that name a proceeding held; and each section\'s civil motion submission dates. A proceeding two sources show appears once. Settlement conferences are left off.' }) };
function calShell() {
  const page = $('page-calendar'); if (page.querySelector('.cx-hero')) return;
  const jh = page.querySelector('.jhead'); const csv = jh.querySelector('[data-csv]');
  jh.hidden = true; $('cal-finding').hidden = true; $('cal-note').hidden = true;
  const hero = el('div', { className: 'cx-hero' },
    el('div', { className: 'fd' }, el('div', { className: 'fd-eyebrow' }, el('span', { textContent: 'Calendar' }), infoPop([calInfo.note, calInfo.src], { label: 'About the calendar' })),
      el('h1', { className: 'fd-finding', id: 'cal-x-h' }), el('p', { className: 'fd-sub', id: 'cal-x-sub' })),
    el('ol', { className: 'cx-next', id: 'cal-x-next' }));
  jh.after(hero); page.setAttribute('aria-labelledby', 'cal-x-h');
  if (csv) { csv.classList.add('ghost'); page.querySelector('.cal-bar .filters').append(csv); }
  // The pending panel's caption moves behind an info mark beside its heading.
  const pp = $('cal-pending-panel'); const cap = pp.querySelector('.pb.tight');
  if (cap) { const text = cap.textContent.trim(); cap.hidden = true; pp.querySelector('.ph').append(infoPop(text, { label: 'About these entries' })); }
}
// The next two weeks from today, for the heading: trials count once a case, hearings and conferences once each.
function calAhead() {
  const C = state.cal; const S = state.stats; const today = todayIso(); const end = addDays(today, 13);
  const list = calEvents().all.filter((e) => e.date >= today && e.date <= end && !e.cancelled && e.civil && e.src !== 'held' && (!C.judge || e.judge === C.judge));
  const trials = new Set(list.filter((e) => e.cat === 'trial').map((e) => e.case || e.name)).size;
  const hear = list.filter((e) => e.cat === 'hearing').length; const conf = list.filter((e) => e.cat === 'conf').length;
  const who = C.judge ? ' before Judge ' + S.names[C.judge] : '';
  const b = (n, one, many) => [el('b', { textContent: fmt.int(n) }), ' ' + (n === 1 ? one : many)];
  let finding;
  if (!(trials + hear)) finding = [`The court's calendar and the docket do not show a civil trial or hearing${who} in the next two weeks.`];
  else {
    const parts = [trials ? b(trials, 'civil trial', 'civil trials') : null, hear ? b(hear, 'hearing', 'hearings') : null].filter(Boolean);
    const lead = parts.length === 2 ? [...parts[0], ' and ', ...parts[1]] : parts[0];
    finding = [...lead, ` ${trials + hear === 1 ? 'is' : 'are'} set${who} in the next two weeks, through ${fmtDate(end)}.`];
  }
  return { finding, list, today, end, conf };
}
// Fourteen day tiles under the heading, each a link to its day: a bar per trial, a ring per hearing.
function calNextTiles(A) {
  const C = state.cal;
  return d3.range(14).map((i) => {
    const d = addDays(A.today, i); const R = A.list.filter((e) => e.date === d);
    const t = new Set(R.filter((e) => e.cat === 'trial').map((e) => e.case || e.name)).size; const h = R.filter((e) => e.cat === 'hearing').length;
    const w = utc(d).getUTCDay(); const hol = holidays().has(d);
    return el('li', { className: (w === 0 || w === 6 || hol ? 'off' : '') + (d === A.today ? ' now' : '') + (C.date === d ? ' sel' : '') },
      el('a', { href: hashFor('calendar', { cal: { ...C, date: d } }), title: d3.utcFormat('%A, %B %-d')(utc(d)) + (hol ? ', court holiday' : '') + ': ' + plural(t, 'trial') + ', ' + plural(h, 'hearing') },
        el('span', { className: 'cx-wd', textContent: d3.utcFormat('%a')(utc(d)) }), el('span', { className: 'cx-wn', textContent: d3.utcFormat('%-d')(utc(d)) }),
        el('span', { className: 'cx-marks' }, ...Array.from({ length: Math.min(t, 4) }, () => el('i', { className: 't' })), ...Array.from({ length: Math.min(h, 10) }, () => el('i', { className: 'h' })))));
  });
}
// One proceeding as a row, in the Today page's style: time, then kind, the case as a chip, and a line of detail.
function calRow(e, opts = {}) {
  const S = state.stats; const today = todayIso();
  const upcoming = e.date >= today && (e.src === 'court' || e.src === 'docket') && !e.cancelled && e.civil;
  const name = e.name || whatLabel(e.what);
  const who = e.case && e.known ? chip('case', { id: e.case, label: name, href: caseHref(e.case) }) : el('span', { className: 'cx-n', textContent: name });
  const judge = S.names[e.judge] && !opts.noJudge ? chip('judge', { id: e.judge, label: 'Judge ' + S.names[e.judge], href: judgeHref(e.judge) }) : null;
  const meta = [e.name ? whatLabel(e.what) : e.crim ? 'Criminal docket' : '', e.mj ? 'Magistrate Judge ' + magShort(e.mj) : '', e.room ? 'Courtroom ' + e.room : e.place || '', e.ref || '', e.short ? 'No. ' + e.short : ''].filter(Boolean).join(' · ');
  const when = opts.date ? d3.utcFormat('%a %-d')(utc(e.date)) : e.src === 'held' ? 'Held' : fmtTime(e.time) || '—';
  return el('li', { className: 'cx-ev cat-' + e.cat + (e.cancelled ? ' off' : '') + (e.date < today ? ' past' : '') },
    el('span', { className: 'cx-t' }, el('b', { textContent: when }), opts.date && e.time ? el('small', { textContent: fmtTime(e.time) }) : null),
    el('span', { className: 'cx-m' },
      el('span', { className: 'cx-kind', textContent: e.cancelled ? 'Cancelled or continued' : CAL_KIND[e.cat] }), who,
      el('span', { className: 'cx-sub' }, judge, meta, infoPop(calSrcLine(e) + '.' + (e.cancelled ? ' The court\'s calendar marks this setting cancelled or continued.' : ''), { label: 'Source of this entry' }),
        upcoming ? el('button', { type: 'button', className: 'linklike cx-ics', textContent: 'Add to my calendar', title: 'Download a calendar file (.ics) for Outlook, Google, or Apple Calendar', onclick: () => icsFile([e], 'setting-' + e.date + '-' + slug(e.what)) }) : null)));
}
// The motions set for one section's submission date, each with its case, the relief the feed names, and whether a
// ruling is on file (since Dec. 22, 2026; until then the row gave a count and a link to the Motions page).
function subMotions(d, e) {
  const list = (state.stats.allMotions || []).filter((m) => m.judge === e.judge && m.submit === d).sort((a, b) => a.date.localeCompare(b.date) || a.case.localeCompare(b.case));
  const ruled = list.filter((m) => m.ruled).length; const est = list.filter((m) => m.subEst).length;
  const sum = plural(list.length, 'motion') + ' set for this date' + (est ? ' (' + (est === list.length ? 'estimated' : fmt.int(est) + ' estimated') + ')' : '') + (ruled ? ' · ' + fmt.int(ruled) + ' ruled on' : '');
  return el('details', { className: 'cx-mlist' }, el('summary', { textContent: sum }),
    el('ul', {}, ...list.map((m) => el('li', {},
      el('a', { href: caseHref(m.case), textContent: capShort(m.title) || m.case }), ' · ' + cleanEvent(m.event) + ' · filed ' + fmtShort(m.date) + (m.subEst && est < list.length ? ' · date estimated' : ''),
      m.ruled ? el('span', { className: 'dim', textContent: ' · ruling ' + fmtShort(m.ruled) + (m.ruling && m.ruling.doc ? ', doc ' + m.ruling.doc : '') }) : (m.submit < todayIso() ? el('span', { className: 'dim', textContent: ' · no ruling on file' }) : null)))),
    el('a', { href: hashFor('motions', { mt: { judge: e.judge, view: 'all' } }), textContent: 'All of Judge ' + (state.stats.names[e.judge] || e.judge) + '\'s motions on the docket' }));
}
// A day's submission dates as one row: each section's judge as a chip, with the motions on the docket.
function calSubRow(d, subs, opts = {}) {
  const S = state.stats;
  const rows = subs.slice().sort((a, b) => (S.names[a.judge] || '').localeCompare(S.names[b.judge] || '')).map((e) => el('li', {},
    chip('judge', { id: e.judge, label: 'Judge ' + (S.names[e.judge] || e.judge), href: judgeHref(e.judge) }), el('span', { textContent: [e.section ? 'Section ' + e.section : '', e.time ? fmtTime(e.time) : ''].filter(Boolean).join(' · ') }),
    e.motions ? subMotions(d, e) : null));
  return el('li', { className: 'cx-ev cat-sub' + (d < todayIso() ? ' past' : '') },
    el('span', { className: 'cx-t' }, el('b', { textContent: opts.date ? d3.utcFormat('%a %-d')(utc(d)) : 'All day' })),
    el('span', { className: 'cx-m' }, el('span', { className: 'cx-kind', textContent: 'Submission' }), el('span', { className: 'cx-n', textContent: 'Civil motions come under submission' + (subs.length > 1 ? ' in ' + plural(subs.length, 'section') : '') }),
      el('ul', { className: 'cx-subs' }, ...rows),
      el('span', { className: 'cx-sub', textContent: 'Opposition memoranda ' + (addDays(d, -8) < todayIso() ? 'were' : 'are') + ' due ' + fmtDate(addDays(d, -8)) + ' (Local Rule 7.5).' })));
}
const calDayRows = (d, list, opts) => { const subs = list.filter((e) => e.cat === 'sub'); return list.filter((e) => e.cat !== 'sub').map((e) => calRow(e, opts)).concat(subs.length ? [calSubRow(d, subs, opts)] : []); };
function renderCalendar() {
  const S = state.stats; const C = state.cal; const E = calEvents(); const R = calRange(); const cats = calCats();
  document.title = 'Calendar · EDLA Analyzer';
  calShell();
  const A = calAhead(); $('cal-x-h').replaceChildren(...A.finding); $('cal-x-sub').textContent = calSummary(R);
  $('cal-x-next').replaceChildren(...calNextTiles(A));
  const js = $('cal-judge'); if (js.options.length < 2) js.append(new Option('All judges', ''), ...judgesAlpha().map((j) => new Option(j.name, j.code)));
  js.value = C.judge;
  document.querySelectorAll('#cal-view button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === R.view)));
  const unit = R.view === 'week' ? 'week' : 'month';
  $('cal-prev').href = hashFor('calendar', { cal: { ...C, date: R.prev } }); $('cal-prev').title = 'Previous ' + unit; $('cal-prev').setAttribute('aria-label', 'Previous ' + unit);
  $('cal-next').href = hashFor('calendar', { cal: { ...C, date: R.next } }); $('cal-next').title = 'Next ' + unit; $('cal-next').setAttribute('aria-label', 'Next ' + unit);
  $('cal-today').href = hashFor('calendar', { cal: { ...C, date: '' } });
  $('cal-title').textContent = R.title;
  $('cal-finding').textContent = calSummary(R);
  // The key doubles as the filter: each kind of entry with its mark, its count on screen, and a switch.
  const every = calShown(R.start, R.end, true).filter((e) => !e.cancelled);
  $('cal-cats').replaceChildren(...CAL_CATS.map(([k, label]) => {
    const of = every.filter((e) => e.cat === k);   // trials count once however many days they run; submission dates count days
    const n = k === 'trial' ? new Set(of.map((e) => e.case || e.name)).size : k === 'sub' ? new Set(of.map((e) => e.date)).size : of.length;
    const b = el('button', { type: 'button', className: 'ccat', onclick: () => { const on = new Set(calCats()); if (on.has(k)) on.delete(k); else on.add(k); recal({ cats: CAL_CATS.map(([c]) => c).filter((c) => on.has(c)) }); } },
      el('i', { className: 'csw cat-' + k }), label, el('b', { textContent: fmt.int(n) }));
    b.setAttribute('aria-pressed', String(cats.includes(k))); b.title = (cats.includes(k) ? 'Hide ' : 'Show ') + label.toLowerCase(); return b; }));
  const shown = calShown(R.gridStart, R.gridEnd); const byDay = d3.group(shown, (e) => e.date);
  const grid = R.view !== 'list';
  $('cal-layout').classList.toggle('solo', !grid); $('cal-grid-wrap').hidden = !grid; $('cal-agenda').hidden = grid; $('cal-day').hidden = !grid;
  if (grid) {
    const hadFocus = $('cal-grid').contains(document.activeElement);
    const days = d3.range(Math.round((utc(R.gridEnd) - utc(R.gridStart)) / 864e5) + 1).map((i) => addDays(R.gridStart, i));
    $('cal-grid').className = 'cal-grid ' + R.view;
    $('cal-grid').replaceChildren(...days.map((d) => calCell(d, byDay.get(d) || [], R)));
    if (hadFocus) { const c = $('cal-grid').querySelector('.cday.sel'); if (c) c.focus(); }
    const list = byDay.get(R.sel) || []; const hol = holidays().has(R.sel);
    $('cal-day-title').textContent = d3.utcFormat('%A, ')(utc(R.sel)) + fmtDate(R.sel);
    const nDay = list.filter((e) => e.cat !== 'sub').length;
    $('cal-day-count').textContent = [R.sel === R.today ? 'Today' : !C.date ? 'Next on the calendar' : '', hol ? 'Court holiday' : '', nDay ? plural(nDay, 'proceeding') : ''].filter(Boolean).join(' · ');
    $('cal-day-list').replaceChildren(...(list.length ? calDayRows(R.sel, list, { noJudge: !!C.judge })
      : [el('li', { className: 'none' }, el('span', { className: 'empty', textContent: hol ? 'The court is closed.' : R.sel > E.courtTo ? 'The docket does not show a proceeding set for this date. The court posts its calendar seven days ahead.' : 'The court\'s calendar and the docket do not show a civil proceeding on this date.' }))]));
  } else {
    const items = [];
    [...byDay.keys()].filter((d) => d >= R.start && d <= R.end).sort().forEach((d) => {
      const list = byDay.get(d);
      items.push(el('li', { className: 'day' + (d === R.today ? ' today' : '') }, d3.utcFormat('%A, ')(utc(d)) + fmtDate(d) + (d === R.today ? ' · today' : ''), el('span', { textContent: holidays().has(d) ? 'Court holiday' : '' })));
      items.push(...calDayRows(d, list, { noJudge: !!C.judge }));
    });
    $('cal-agenda').replaceChildren(...(items.length ? items : [el('li', { className: 'none' }, el('span', { className: 'empty', textContent: 'The court\'s calendar and the docket do not show a proceeding in ' + R.title + ' for this selection.' }))]));
  }
  const P = E.pending.filter((r) => !C.judge || r.judge === C.judge);
  const since = P.length ? P.map((r) => r.date).sort()[0] : '';
  setHead('h-cal-pending', P.length ? `Since ${fmtDate(since)}, ${plural(P.length, 'docket entry sets', 'docket entries set')} or ${P.length === 1 ? 'resets' : 'reset'} a hearing, conference, or trial${C.judge ? ' before Judge ' + S.names[C.judge] : ''}.` : '');
  $('cal-pending-panel').hidden = !P.length;
  const shownP = state.calAllPending ? P : P.slice(0, 8);
  $('cal-pending').replaceChildren(...actItems(shownP, { judge: true, empty: 'None.' }),
    ...(P.length > shownP.length ? [el('li', { className: 'none' }, el('button', { type: 'button', className: 'btn ghost', textContent: 'Show all ' + fmt.int(P.length), onclick: () => { state.calAllPending = true; renderCalendar(); } }))] : []));
  drawSubTable();
  calInfo.note.textContent = $('cal-note').textContent = (E.courtFrom ? `The court posts its calendar seven days ahead; the site has read it through ${fmtDate(E.courtTo)} and re-reads it every 15 minutes. ` : '')
    + 'Later dates show trial and hearing settings read from docket text and each section\'s submission dates. The court\'s calendar omits some proceedings.';
}
function drawJudgeCal(code, name) {
  const today = todayIso();
  const up = calEvents().events.filter((e) => e.judge === code && e.date >= today && ['trial', 'hearing', 'conf'].includes(e.cat)).slice(0, 8);
  $('j-cal-all').href = hashFor('calendar', { cal: { judge: code } });
  $('j-cal').replaceChildren(...(up.length ? up.map((e) => calCard(e, { date: true, noJudge: true })) : [el('li', {}, el('span', { className: 'none', textContent: 'The court\'s calendar and the docket do not show any setting.' }))]),
    ...subDatesItem(code));
}

export { CAL_SRC, calEvents, calRange, calShown, capShort, drawJudgeCal, fmtTime, magShort, mondayOf, renderCalendar, resetCalCache, whatLabel };
