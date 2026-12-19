// The app shell of the redesign (Dec. 19, 2026): the five-item menu plus Library, the command bar that merges site
// search and the Ask panel (/ or Ctrl+K), the Library page, and the hover cards behind entity chips. Page modules own
// their pages; this module owns what sits around them.
import { $, FEW, addDays, el, fmt, fmtDate, hashFor, judgeHref, judgesAlpha, plural, sectionOf, state, todayIso } from './shared.js';
import { chip, drawer, factTile, findingHead, infoPop, registerCard, stripStack, tabs } from './components.js';
import { followStar, follows } from './follow.js';
import { ASK_EXAMPLES, askSend, askUrl, caseQuery, omniResults } from './command.js';
import { CNS, cnGen, cnIndex, cnsFailed, cnsGen, counselLoad } from './counsel.js';
import { caseHref } from './cases.js';
import { magHref, magOf } from './magistrates.js';
import { lastCheck } from './home.js';
import { calEvents } from './calendar.js';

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
const GROUPS = [['Ask', 'Ask'], ['Go', 'Go to'], ['Judge', 'Judges'], ['Section', 'Judges'], ['Magistrate', 'Magistrate judges'], ['Case', 'Cases'], ['Attorney', 'Attorneys'],
  ['Firm', 'Firms'], ['Motions', 'Motions'], ['Full text', 'Opinions'], ['Search', 'Opinions'], ['Following', 'Following']];
const PLACES = [['Today', '#today', 'What changed in the court and in what you follow'], ['Judges', '#judges', 'Every district judge'], ['Counsel', '#counsel', 'Attorneys and firms of record'],
  ['My cases', '#cases', 'Your watchlist and case lookup'], ['Motions', '#motions/r12', 'Outcomes and time to ruling by kind of motion'], ['Library', '#library', 'Opinions, calendar, activity, trials, magistrate judges, notices'],
  ['Opinions', '#opinions', 'Search every written opinion'], ['Calendar', '#calendar', 'Trials, hearings, and conferences by day'], ['Activity', '#activity', 'Every civil docket entry from the feed'],
  ['Trials', '#trials', 'Civil trials since 2020'], ['Magistrate judges', '#magistrates', 'Referrals, opinions, and settlement conferences'], ['Court notices', '#notices', 'General Orders, court news, Fifth Circuit decisions'],
  ['Update log', '#log', 'Each data update'], ['Compare judges', '#compare', 'Up to four judges side by side']];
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
}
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
    if (r.kind === 'Attorney' || r.kind === 'Firm') it.chip = r.kind.toLowerCase();
    out.push(it);
  });
  PLACES.filter(([l, , s]) => lc.length >= 2 && (l.toLowerCase().startsWith(lc) || s.toLowerCase().split(/\W+/).some((w) => w.length > 3 && w.startsWith(lc))))
    .slice(0, 3).forEach(([l, h, s]) => out.push({ kind: 'Go', label: l, sub: s, href: h }));
  if (ask && !looksAsked(q)) out.push({ kind: 'Ask', label: q, sub: 'Ask this as a question', ask: q });
  // Results group by type, in a fixed order; a question goes first, any other text offers Ask last.
  const rank = (k) => { const i = GROUPS.findIndex(([g]) => g === k); return i < 0 ? 99 : i; };
  const asks = out.filter((r) => r.kind === 'Ask'); const rest = out.map((r, i) => [r, i]).filter(([r]) => r.kind !== 'Ask').sort((a, b) => rank(a[0].kind) - rank(b[0].kind) || a[1] - b[1]).map(([r]) => r);
  return looksAsked(q) ? [...asks, ...rest] : [...rest, ...asks];
}
const ICONS = { Ask: '?', Go: '→', Judge: 'J', Section: 'J', Magistrate: 'M', Case: '#', Attorney: 'A', Firm: 'F', Motions: '≡', 'Full text': '¶', Search: '¶', Following: '★' };
function cmdDraw() {
  const q = $('cmdk-q').value; cmdItems = cmdResults(q); cmdActive = 0;
  // The counsel index loads the first time three letters are typed that are not a case number.
  const v = q.trim();
  if ((!CNS || cnsGen !== cnGen) && !cnsFailed && state.stats && v.length >= 3 && !caseQuery(v)) counselLoad().then((C) => { if (C && !C.none && dlg().open && $('cmdk-q').value === q) cmdPaint(); });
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
  // As the Calendar shows them: trials, hearings, and conferences (settlement conferences left off), one row a proceeding.
  const hear = calEvents().events.filter((e) => e.date >= today && e.date < wk && ['trial', 'hearing', 'conf'].includes(e.cat)).length;
  const trials = ((D.trials || {}).trials || []).length; const idb = ((D.idb_trials || {}).rows || []).filter((r) => r.trial).length;
  const mags = ((D.magistrates || {}).judges || []).filter((m) => !m.former && !m.pending).length;
  const notices = ((D.notices || {}).orders || []).length;
  const c = lastCheck();
  const cards = [
    ['Written opinions', '#opinions', fmt.int(S.allOpinions.length) + ' written opinions on file, searchable by judge, ruling type, outcome, and full text.'],
    ['Calendar', '#calendar', hear ? plural(hear, 'trial, hearing, or conference', 'trials, hearings, and conferences') + ' set in the next seven days.' : 'Trials, hearings, and conferences by day.'],
    ['Docket activity', '#activity', plural((D.feed || []).length, 'civil docket entry', 'civil docket entries') + ' from the court\'s feed in the last 14 days.'],
    ['Trials', '#trials', plural(idb, 'civil trial') + ' in cases closed since 2020, and ' + plural(trials, 'trial') + ' under way or set from the docket.'],
    ['Magistrate judges', '#magistrates', plural(mags, 'magistrate judge') + ': referrals, written opinions, and settlement conferences.'],
    ['Court notices', '#notices', plural(notices, 'General Order') + ' by category, court news, and Fifth Circuit decisions.'],
    ['Compare judges', '#compare', 'Up to four district judges side by side on shared scales.'],
    ['Update log', '#log', c ? 'The feed is checked every 15 minutes; ' + c.stamp + ' CT was the latest check.' : 'Each data update and what it added.'],
  ];
  page.replaceChildren(
    findingHead({ eyebrow: 'Library', finding: 'Every record behind the figures, by kind.', sub: 'The reference pages: full lists you can search, filter, and export.', level: 1 }),
    el('div', { className: 'lib-grid' }, ...cards.map(([t, h, s]) => el('a', { className: 'lib-card', href: h }, el('span', { className: 'lib-t', textContent: t }), el('span', { className: 'lib-s', textContent: s }), el('span', { className: 'lib-go', textContent: 'Open →' })))),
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
