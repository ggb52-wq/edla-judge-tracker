// The app shell of the redesign (Dec. 19, 2026): the five-item menu plus Library, the command bar that merges site
// search and the Ask panel (/ or Ctrl+K), the Library page, and the hover cards behind entity chips. Page modules own
// their pages; this module owns what sits around them.
import { $, FEW, addDays, cap, el, fmt, fmtDate, hashFor, judgeHref, judgesAlpha, plural, sectionOf, state, todayIso } from './shared.js';
import { chip, drawer, sparkCols, factTile, findingHead, infoPop, registerCard, stripStack, tabs } from './components.js';
import { followStar, follows } from './follow.js';
import { ASK_EXAMPLES, askSend, askUrl, caseQuery, omniResults } from './command.js';
import { CNS, cnGen, cnIndex, cnsFailed, cnsGen, counselLoad } from './counsel.js';
// counselBrief (the Counsel builder's one-line summary of an attorney, firm, or party) is read when the counsel module has it.
import * as CN from './counsel.js';
import { caseHref } from './cases.js';
import { magHref, magOf } from './magistrates.js';
import { lastCheck } from './home.js';
import { calEvents } from './calendar.js';
import { stdIndex, stdIndexLoad } from './standard.js';
import { spLoad, splitsFor } from './splits.js';

// ------------------------------------------------------------ header
// Sticky headings below the header follow its height (--top-h). On a phone the menu is a bar along the bottom.
function fitShell() {
  const top = document.querySelector('.top');
  document.documentElement.style.setProperty('--top-h', (top && getComputedStyle(top).position === 'sticky' ? top.offsetHeight : 0) + 'px');
}

// ------------------------------------------------------------ hover cards for entity chips
const judgeName = (code) => (state.stats && state.stats.names[code]) || code;
function judgeCard(code) {
  const S = state.stats; if (!S || !S.names[code]) return null;
  const op = S.opinions.find((r) => r.code === code); const or = S.orders.find((r) => r.code === code);
  const sec = sectionOf(code);
  return { kicker: 'District judge' + (sec ? ' · Section ' + sec : ''), title: 'Judge ' + S.names[code], href: judgeHref(code), cta: 'Open the judge',
    facts: [['Median days to rule', op && op.motions.nDays >= FEW ? fmt.med(op.motions.medDays) + ' (' + plural(op.motions.nDays, 'ruling') + ')' : null],
      ['Civil orders per working day', or ? fmt.d1(or.per_day) : null], ['Written opinions', op ? fmt.int(op.total) : null]] };
}
function caseCard(id) {
  const c = (state.cases || []).find((x) => x.case === id); if (!c) return { kicker: 'Case', title: id, href: caseHref(id), facts: [['On file', 'No entries yet']] };
  return { kicker: 'Case · ' + c.case, title: c.title || 'Case name not on file', href: caseHref(id), cta: 'Open the case',
    facts: [['Judge', c.judge ? 'Judge ' + judgeName(c.judge) : 'Not yet known'], ['Latest entry on file', c.last ? fmtDate(String(c.last).slice(0, 10)) : null]] };
}
function counselCard(kind, key) {
  const X = cnIndex(); const a = X && (kind === 'firm' ? X.firms : X.persons).get(key);
  if (!a) return null;
  return { kicker: kind === 'firm' ? 'Law firm' : 'Attorney', title: a.name, href: hashFor('counsel', { cn: kind === 'firm' ? { firm: key } : { atty: key } }),
    facts: kind === 'firm' ? [['Cases on file', fmt.int(a.n)], ['Attorneys', a.people ? fmt.int(a.people.size) : null]] : [['Cases on file', fmt.int(a.n)], ['Firm', a.firm || null]] };
}
function magCard(code) {
  const m = magOf(code); if (!m) return null;
  return { kicker: 'Magistrate judge', title: 'Magistrate Judge ' + m.name, href: magHref(code), facts: [['Division', m.division || null]] };
}

// ------------------------------------------------------------ command bar
// One box for every lookup: judges, magistrate judges, cases by number or party, attorneys and firms, motion types,
// opinion text, and questions in plain words, which go to the Ask service and are answered in the same box.
const GROUPS = [['Ask', 'Ask'], ['Go', 'Go to'], ['Standard', 'Legal standards'], ['Judge', 'Judges'], ['Section', 'Judges'], ['Magistrate', 'Magistrate judges'], ['Case', 'Cases'], ['Attorney', 'Attorneys'],
  ['Firm', 'Firms'], ['Party', 'Clients and parties'], ['Motions', 'Motions'], ['Full text', 'Opinions'], ['Search', 'Opinions'], ['Following', 'Following']];
const PLACES = [['Today', '#today', 'What changed in the court and in what you follow'], ['Judges', '#judges', 'Every district judge'], ['Counsel', '#counsel', 'Attorneys and firms of record'],
  ['My cases', '#cases', 'Your watchlist and case lookup'], ['Motions', '#motions/r12', 'Outcomes and time to ruling by kind of motion'], ['Library', '#library', 'Opinions, calendar, activity, trials, magistrate judges, notices'],
  ['Opinions', '#opinions', 'Search every written opinion'], ['Calendar', '#calendar', 'Trials, hearings, and conferences by day'], ['Activity', '#activity', 'Every civil docket entry from the feed'],
  ['Trials', '#trials', 'Civil trials since 2020'], ['Magistrate judges', '#magistrates', 'Referrals, opinions, and settlement conferences'], ['Court notices', '#notices', 'General Orders, court news, Fifth Circuit decisions'],
  ['Update log', '#log', 'Each data update'], ['Compare judges', '#compare', 'Up to four judges side by side'], ['Legal standards', '#standard', 'Draft the legal standard section from a judge\'s own rulings'],
  ['Citations and readability', '#citations', 'Most cited judges and rulings; Flesch, SMOG, and Fog scores by judge'],
  ['Splits', '#splits', 'Questions on which judges of this court have disagreed in written opinions']];
const QUESTION_RE = /\?\s*$|^(how|what|which|who|when|where|why|does|do|is|are|can|should|will|has|have)\b/i;
const looksAsked = (q) => QUESTION_RE.test(q) || q.trim().split(/\s+/).length >= 5;

let cmdItems = []; let cmdActive = 0; let cmdRestore = null;
const dlg = () => $('cmdk');
function cmdOpen(prefill) {
  const d = dlg(); if (!d || d.open) return;
  cmdRestore = document.activeElement;
  if (typeof d.showModal === 'function') d.showModal(); else d.setAttribute('open', '');
  document.documentElement.classList.add('cmdk-open');
  const q = $('cmdk-q'); if (typeof prefill === 'string') q.value = prefill;
  q.focus(); q.select(); cmdDraw();
  // The counsel index (about 5 MB) starts loading when the box opens, so attorneys and firms are ready by the first word.
  if ((!CNS || cnsGen !== cnGen) && !cnsFailed && state.stats) counselLoad().then((C) => { if (C && !C.none && d.open) cmdRefresh(); });
}
function cmdRefresh() { const q = $('cmdk-q').value; cmdItems = cmdResults(q); if (cmdActive >= cmdItems.length) cmdActive = 0; cmdPaint(); }
function cmdClose() {
  const d = dlg(); if (!d || !d.open) return;
  if (typeof d.close === 'function') d.close(); else d.removeAttribute('open');
}
function cmdResults(raw) {
  const q = raw.trim(); const lc = q.toLowerCase(); const out = [];
  const ask = !!askUrl() && q.length >= 3;
  if (!q) {
    const F = [...follows('judge').map((f) => ({ kind: 'Following', label: 'Judge ' + judgeName(f.id), sub: 'District judge you follow', href: judgeHref(f.id), chip: 'judge', id: f.id })),
      ...follows('case').slice(0, 5).map((f) => { const c = (state.cases || []).find((x) => x.case === f.id); return { kind: 'Following', label: f.id, mono: true, sub: c && c.title ? c.title : 'A case you follow', href: caseHref(f.id), chip: 'case', id: f.id }; })];
    out.push(...F.slice(0, 6));
    PLACES.slice(0, 6).forEach(([l, h, s]) => out.push({ kind: 'Go', label: l, sub: s, href: h }));
    if (askUrl()) ASK_EXAMPLES.forEach((x) => out.push({ kind: 'Ask', label: x, sub: 'Ask this question', ask: x }));
    return out;
  }
  if (ask && looksAsked(q)) out.push({ kind: 'Ask', label: q, sub: 'Ask in plain words. The answer uses the site\'s own figures.', ask: q });
  (state.stats ? omniResults(q) : []).forEach((r) => {
    const it = { ...r };
    if (r.kind === 'Judge') {
      const code = (r.href.match(/^#judge\/([A-Z]+)/) || [])[1];
      if (code) { const c = judgeCard(code); const f = c && c.facts.find((x) => x[1]); it.sub = (c && c.kicker) + (f ? ' · ' + f[0].toLowerCase() + ' ' + f[1] : ''); it.chip = 'judge'; it.id = code; }
    }
    if (r.kind === 'Case') { const id = (r.href.match(/^#case\/(.+)$/) || [])[1]; if (id) { it.chip = 'case'; it.id = id; it.mono = true; } }
    if (r.kind === 'Attorney' || r.kind === 'Firm') {
      it.chip = r.kind.toLowerCase(); const key = new URLSearchParams(r.href.split('?')[1] || '').get(r.kind === 'Firm' ? 'firm' : 'atty'); it.id = key;
      const b = key && CN.counselBrief ? CN.counselBrief(it.chip, key) : null;
      if (b) it.sub = plural(b.cases, 'case') + (b.judges && b.judges.length ? ' · most before Judge ' + judgeName(b.judges[0][0]) : '') + (r.kind === 'Attorney' && r.sub.includes(' · ') ? ' · ' + r.sub.split(' · ').slice(1).join(' · ') : '');
    }
    out.push(it);
  });
  // Clients and other parties, where the counsel index lists them.
  const X = state.stats && lc.length >= 3 && !caseQuery(q) ? cnIndex() : null;
  if (X && X.parties && CN.counselBrief) {
    const words = lc.split(/\s+/).filter(Boolean);
    [...X.parties.values()].filter((a) => words.every((w) => a.lname.includes(w))).sort((a, b) => b.n - a.n || a.name.localeCompare(b.name)).slice(0, 3).forEach((a) => {
      const b = CN.counselBrief('party', a.name); if (b) out.push({ kind: 'Party', label: a.name, sub: plural(b.cases, 'case') + ' · ' + plural(a.people.size, 'attorney') + ' of record', href: b.href, chip: 'party' });
    });
  }
  PLACES.filter(([l, , s]) => lc.length >= 2 && (l.toLowerCase().startsWith(lc) || s.toLowerCase().split(/\W+/).some((w) => w.length > 3 && w.startsWith(lc))))
    .slice(0, 3).forEach(([l, h, s]) => out.push({ kind: 'Go', label: l, sub: s, href: h }));
  if (ask && !looksAsked(q)) out.push({ kind: 'Ask', label: q, sub: 'Ask this as a question', ask: q });
  // Results group by type, in a fixed order; a question goes first, any other text offers Ask last.
  const rank = (k) => { const i = GROUPS.findIndex(([g]) => g === k); return i < 0 ? 99 : i; };
  const asks = out.filter((r) => r.kind === 'Ask'); const rest = out.map((r, i) => [r, i]).filter(([r]) => r.kind !== 'Ask').sort((a, b) => rank(a[0].kind) - rank(b[0].kind) || a[1] - b[1]).map(([r]) => r);
  return looksAsked(q) ? [...asks, ...rest] : [...rest, ...asks];
}
const ICONS = { Ask: '?', Go: '→', Standard: '§', Judge: 'J', Section: 'J', Magistrate: 'M', Case: '#', Attorney: 'A', Firm: 'F', Party: 'P', Motions: '≡', 'Full text': '¶', Search: '¶', Following: '★' };
function cmdDraw() {
  const q = $('cmdk-q').value; cmdItems = cmdResults(q); cmdActive = 0;
  // The counsel index loads the first time three letters are typed that are not a case number.
  const v = q.trim();
  if ((!CNS || cnsGen !== cnGen) && !cnsFailed && state.stats && v.length >= 3 && !caseQuery(v)) counselLoad().then((C) => { if (C && !C.none && dlg().open && $('cmdk-q').value === q) cmdRefresh(); });
  cmdPaint();
}
function cmdPaint() {
  if ($('cmdk-q').value.trim() && !cmdItems.length) cmdItems = cmdResults($('cmdk-q').value);
  const list = $('cmdk-list'); let last = '';
  const nodes = [];
  cmdItems.forEach((it, i) => {
    const g = (GROUPS.find(([k]) => k === it.kind) || [it.kind, it.kind])[1];
    if (g !== last) { nodes.push(el('div', { className: 'cmdk-g', textContent: g })); last = g; }
    const a = el(it.href ? 'a' : 'button', { className: 'cmdk-o' + (it.kind === 'Ask' ? ' ask' : ''), id: 'cmdk-o-' + i });
    if (it.href) a.href = it.href; else a.type = 'button';
    a.setAttribute('role', 'option'); a.setAttribute('aria-selected', String(i === cmdActive));
    a.append(el('i', { className: 'cmdk-i k-' + (it.chip || it.kind.toLowerCase().replace(/\s+/g, '-')), textContent: ICONS[it.kind] || '·' }),
      el('span', { className: 'cmdk-t' }, el('span', { className: 'cmdk-l' + (it.mono ? ' mono' : '') }, it.label), it.sub ? el('span', { className: 'cmdk-s', textContent: it.sub }) : null),
      el('span', { className: 'cmdk-enter', textContent: '↵' }));
    a.addEventListener('pointermove', () => { if (cmdActive !== i) { cmdActive = i; cmdMark(); } });
    a.addEventListener('click', (e) => { e.preventDefault(); cmdChoose(i); });
    nodes.push(a);
  });
  if (!cmdItems.length) nodes.push(el('div', { className: 'cmdk-empty', textContent: state.stats ? 'Nothing on file matches. Try a surname, a case number such as 24-1933, or a question.' : 'Still loading the data…' }));
  list.replaceChildren(...nodes);
  cmdMark();
}
function cmdMark() {
  $('cmdk-list').querySelectorAll('.cmdk-o').forEach((o) => o.setAttribute('aria-selected', String(o.id === 'cmdk-o-' + cmdActive)));
  const on = $('cmdk-o-' + cmdActive); const q = $('cmdk-q');
  if (on) { q.setAttribute('aria-activedescendant', on.id); on.scrollIntoView({ block: 'nearest' }); } else q.removeAttribute('aria-activedescendant');
}
function cmdChoose(i) {
  const it = cmdItems[i]; if (!it) return;
  if (it.ask) { $('cmdk-ask').hidden = false; askSend(it.ask); $('cmdk-q').value = ''; cmdItems = []; $('cmdk-list').replaceChildren(); return; }
  cmdClose(); location.hash = it.href;
}

// ------------------------------------------------------------ Library: the reference pages, each with one fact
function renderLibrary() {
  const D = state.data; const S = state.stats; const page = $('page-library');
  const today = todayIso(); const wk = addDays(today, 7);
  // Counting helpers: the last n months or days, oldest first, with their labels for the hover.
  const months = (n) => { const out = []; const d = new Date(today + 'T00:00:00Z'); d.setUTCDate(1); for (let i = 0; i < n; i += 1) { out.unshift(d.toISOString().slice(0, 7)); d.setUTCMonth(d.getUTCMonth() - 1); } return out; };
  const days = (from, n) => Array.from({ length: n }, (_, i) => addDays(from, i));
  const count = (keys, list, keyOf) => { const m = new Map(keys.map((k) => [k, 0])); list.forEach((r) => { const k = keyOf(r); if (m.has(k)) m.set(k, m.get(k) + 1); }); return keys.map((k) => m.get(k)); };
  const mLabel = (m) => fmtDate(m + '-01').replace(/ 1,/, '');
  const M12 = months(12);
  // As the Calendar shows them: trials, hearings, and conferences (settlement conferences left off), one row a proceeding.
  const E = calEvents().events.filter((e) => ['trial', 'hearing', 'conf'].includes(e.cat));
  const D14 = days(today, 14); const hearN = E.filter((e) => e.date >= today && e.date < wk).length;
  const feed = D.feed || []; const F14 = days(addDays(today, -13), 14);
  const idb = ((D.idb_trials || {}).rows || []).filter((r) => r.trial && r.term); const Y = d3.range(2020, +today.slice(0, 4) + 1).map(String);
  const trials = ((D.trials || {}).trials || []).length;
  const magOps = ((D.magistrates || {}).opinions || []); const mags = ((D.magistrates || {}).judges || []).filter((m) => !m.former && !m.pending).length;
  const orders = ((D.notices || {}).orders || []); const OY = d3.range(+today.slice(0, 4) - 9, +today.slice(0, 4) + 1).map(String);
  const runs = D.runs || []; const R14 = days(addDays(today, -13), 14);
  // The legal standards' index loads the first time a page needs it; the catalog row fills in when it arrives.
  const SPL = splitsFor(); if (!SPL.length) spLoad().then((d) => { if (d.length && state.page === 'library') renderLibrary(); });
  const SI = stdIndex(); if (!SI) stdIndexLoad().then(() => { if (state.page === 'library') renderLibrary(); });
  const c = lastCheck();
  const cards = [
    ['Written opinions', '#opinions', fmt.int(S.allOpinions.length), 'written opinions on file, searchable by judge, ruling type, outcome, and full text.', 'by month, 12 months',
      sparkCols(count(M12, S.allOpinions, (o) => String(o.date).slice(0, 7)), { label: 'Written opinions by month', names: M12.map(mLabel), fmt: fmt.int })],
    ['Calendar', '#calendar', fmt.int(hearN), 'trials, hearings, and conferences set in the next seven days.', 'by day, next 14 days',
      sparkCols(count(D14, E, (e) => e.date), { label: 'Proceedings by day, next 14 days', names: D14.map(fmtDate), fmt: fmt.int })],
    ['Docket activity', '#activity', fmt.int(feed.length), 'civil docket entries from the court\'s feed in the last 14 days.', 'by day, 14 days',
      sparkCols(count(F14, feed, (f) => String(f.at).slice(0, 10)), { label: 'Docket entries by day', names: F14.map(fmtDate), fmt: fmt.int })],
    ['Trials', '#trials', fmt.int(idb.length), 'civil trials in cases closed since 2020' + (trials ? ', and ' + plural(trials, 'trial') + ' under way or set.' : '.'), 'by year closed',
      sparkCols(count(Y, idb, (r) => String(r.term).slice(0, 4)), { label: 'Trials by year the case closed', names: Y, fmt: fmt.int })],
    ['Magistrate judges', '#magistrates', fmt.int(mags), 'magistrate judges: referrals, written opinions, and settlement conferences.', 'opinions by month',
      sparkCols(count(M12, magOps, (o) => String(o.date).slice(0, 7)), { label: 'Magistrate judges\' written opinions by month', names: M12.map(mLabel), fmt: fmt.int })],
    ['Court notices', '#notices', fmt.int(orders.length), 'General Orders by category, court news, and Fifth Circuit decisions.', 'General Orders by year',
      sparkCols(count(OY, orders, (o) => String(o.date || '').slice(0, 4)), { label: 'General Orders by year', names: OY, fmt: fmt.int })],
    ['Update log', '#log', c ? c.stamp : '–', c ? 'Central time, the latest check of the court\'s feed, run every 15 minutes.' : 'Each data update and what it added.', 'updates by day, 14 days',
      sparkCols(count(R14, runs, (r) => String(r.at).slice(0, 10)), { label: 'Data updates by day', names: R14.map(fmtDate), fmt: fmt.int })],
    ['Citations and readability', '#citations', '4', 'readability formulas scored on every written opinion, beside the judges the court\'s own opinions cite most.', '', null],
    ['Splits', '#splits', SPL.length ? fmt.int(SPL.length) : '–', 'questions on which judges of this court have taken different positions, each read in the opinions and quoted.', '', null],
    ['Compare judges', '#compare', '4', 'district judges at most, side by side on shared scales.', '', null],
    ['Legal standards', '#standard', SI ? fmt.int(SI.topics.filter(([k]) => Object.values(SI.judges).some((j) => j[k])).length) : '–', 'legal standards the district judges recite, each drafted as a brief section from the judge\'s own rulings.', '', null],
  ];
  // A catalog (Dec. 21, 2026): one row per collection with its count, what it holds, and its recent activity, labeled.
  page.replaceChildren(
    el('header', { className: 'mast' }, el('div', {}, el('h1', { textContent: 'Library' }), el('p', { className: 'mast-sub', textContent: 'Every record behind the figures, by collection. Each list can be searched, filtered, and exported.' }))),
    el('table', { className: 'lib-t2' }, el('thead', {}, el('tr', {}, ...['Collection', 'On file', 'Holds', 'Recent activity', ''].map((t, i) => el('th', { className: i === 1 ? 'r' : '', textContent: t })))),
      el('tbody', {}, ...cards.map(([t, h, n, d, sl, sp]) => { const tr = el('tr', {},
        el('td', { className: 'lt' }, el('a', { href: h, textContent: t })), el('td', { className: 'ln', textContent: n }), el('td', { className: 'ld', textContent: cap(d) }),
        el('td', { className: 'ls' }, sp ? el('div', { className: 'ls-in' }, sp, el('small', { textContent: sl })) : null), el('td', { className: 'lg' }, el('a', { href: h, textContent: 'Open →', ariaLabel: 'Open ' + t })));
        tr.addEventListener('click', (e) => { if (!e.target.closest('a')) location.hash = h; }); return tr; }))),
    el('section', { className: 'lib-judges' }, el('h2', { className: 'lib-h', textContent: 'District judges' }),
      el('div', { className: 'chips-row' }, ...judgesAlpha().map((j) => chip('judge', { id: j.code, label: 'Judge ' + j.name, href: judgeHref(j.code) })))));
}

// ------------------------------------------------------------ #kit: every shared component with live data, for the page builders
function renderKit() {
  const S = state.stats; const page = $('page-kit'); const code = state.data.judges.some((j) => j.code === 'BSL') ? 'BSL' : state.data.judges[0].code;
  const op = new Map(S.opinions.map((r) => [r.code, r])); const or = new Map(S.orders.map((r) => [r.code, r]));
  const rows = (get, few) => judgesAlpha().map((j) => ({ code: j.code, name: 'Judge ' + j.name, v: get(j.code), few: few ? few(j.code) : false }));
  const measures = [
    { label: 'Civil orders per working day', rows: rows((c) => (or.get(c) || {}).per_day), fmt: fmt.d1 },
    { label: 'Median days from a motion\'s filing to the ruling', rows: rows((c) => { const o = op.get(c); return o && o.motions.nDays ? o.motions.medDays : null; }, (c) => (op.get(c) || { motions: {} }).motions.nDays < FEW), fmt: fmt.med, lowFirst: true,
      info: 'Written opinions deciding a motion with a filing date on file. Fewer than five such rulings: drawn in outline. Faster rulings sit to the right.' },
    { label: 'Written opinions per week', rows: rows((c) => (op.get(c) || {}).per_week), fmt: fmt.d1 },
    { label: 'Median opinion length, pages', rows: rows((c) => { const o = op.get(c); return o && o.n_pages ? o.med_pages : null; }, (c) => (op.get(c) || {}).n_pages < FEW), fmt: fmt.med },
  ];
  const sample = (state.cases || []).slice().sort((a, b) => String(b.last).localeCompare(String(a.last))).slice(0, 12);
  const panel = el('div', { className: 'kit-panel' });
  const t = tabs({ items: [['rulings', 'Rulings'], ['pace', 'Pace'], ['docket', 'Docket now'], ['counsel', 'Counsel who appear']], active: 'rulings', label: 'Example tabs',
    onChange: (k) => { panel.textContent = 'The ' + k + ' panel draws here.'; } });
  panel.textContent = 'The rulings panel draws here.';
  const sec = (title, ...kids) => el('section', { className: 'kit-sec' }, el('h2', { className: 'kit-h', textContent: title }), ...kids);
  page.replaceChildren(
    findingHead({ eyebrow: 'Components', level: 1, finding: ['Judge ' + S.names[code] + ' takes a median of ', el('b', { textContent: fmt.med(op.get(code).motions.medDays) + ' days' }), ' to rule on a motion.'],
      sub: 'Finding header: a sentence-case label, the finding as one plain sentence, a line beneath. This page shows each shared component with live data.',
      info: ['Info popover: the caveats and definitions behind a figure live here, not above the chart.', 'Each figure still has its definition on the methodology page.'] }),
    sec('Strip chart: one judge among the 16', stripStack(measures, code)),
    sec('Fact tiles', el('div', { className: 'tiles' },
      factTile({ label: 'Written opinions', value: fmt.int(op.get(code).total), count: 'Since ' + fmtDate(S.since.opinions), place: 'Place among the judges goes here', info: 'Every order or opinion the court marked as a written opinion.' }),
      factTile({ label: 'Civil orders per working day', value: fmt.d1(or.get(code).per_day), count: plural(or.get(code).orders, 'civil order') }),
      factTile({ label: 'A figure on fewer than five rulings', value: '3', count: 'Drawn in gray', few: true }))),
    sec('Entity chips with hover cards', el('div', { className: 'chips-row' },
      chip('judge', { id: code, label: 'Judge ' + S.names[code], href: judgeHref(code) }), ...sample.slice(0, 3).map((c) => chip('case', { id: c.case, label: c.case, href: caseHref(c.case) })),
      chip('party', { label: 'A party' }), followStar('judge', code, { label: 'Judge ' + S.names[code] }))),
    sec('Tabs', t.el, panel),
    sec('Drawer: five rows, then "Show all"', drawer(sample.map((c) => el('div', { className: 'kit-row' }, chip('case', { id: c.case, label: c.case, href: caseHref(c.case) }), el('span', { textContent: c.title || '' }))))),
    sec('Info popover', el('p', {}, 'A figure ', infoPop('Definitions and caveats open here and close on Esc or a click elsewhere.'), ' carries its caveats behind the mark.')));
}

// ------------------------------------------------------------ wiring
function initShell() {
  registerCard('judge', judgeCard);
  registerCard('case', caseCard);
  registerCard('attorney', (k) => counselCard('attorney', k));
  registerCard('firm', (k) => counselCard('firm', k));
  registerCard('magistrate', magCard);
  // The Ask panel's answers are drawn into the command bar.
  const log = $('ask-log'); if (log) $('cmdk-ask').append(log);
  $('cmd-open').addEventListener('click', () => cmdOpen());
  if (/Mac|iPhone|iPad/.test(navigator.platform || '')) document.querySelectorAll('.cmd-k').forEach((k) => { k.textContent = '⌘K'; });
  const d = dlg(); const q = $('cmdk-q');
  q.addEventListener('input', cmdDraw);
  q.addEventListener('keydown', (e) => {
    const n = cmdItems.length;
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && n) { e.preventDefault(); cmdActive = (cmdActive + (e.key === 'ArrowDown' ? 1 : -1) + n) % n; cmdMark(); }
    else if (e.key === 'Enter') { e.preventDefault(); if (!n && q.value.trim() && askUrl()) { $('cmdk-ask').hidden = false; askSend(q.value); q.value = ''; return; } cmdChoose(cmdActive); }
  });
  $('cmdk-close').addEventListener('click', cmdClose);
  d.addEventListener('click', (e) => { if (e.target === d) cmdClose(); if (e.target.closest('#cmdk-ask a[href^="#"]')) cmdClose(); });
  d.addEventListener('close', () => { document.documentElement.classList.remove('cmdk-open'); if (cmdRestore && cmdRestore.focus && document.contains(cmdRestore)) cmdRestore.focus({ preventScroll: true }); });
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); if (d.open) cmdClose(); else cmdOpen(); }
  });
  addEventListener('hashchange', cmdClose);
}

export { cmdClose, cmdOpen, fitShell, initShell, renderKit, renderLibrary };
