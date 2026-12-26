import { $, FEW, KNOWN, MO_SUBS, OUTCOMES, cap, el, emptyFinder, family, findHref, fmt, fmtDate, hashFor, joinAnd, judgeHref, judgesAlpha, linkKind, mcatLabel, normCase, ocBar, opinionLink, plural, sectionOf, sinceWhen, state, store, todayIso } from './shared.js';
import { ftWords } from './opinions.js';
import { AU_NOTE, CITES, MO_MAIN, MO_NOUN, MO_RANKS, authCite, authHref, authName, caseLabel, citeCounts, citesLoad, moBase, moCases, moClean, moFilter, moNoun, moOutcomeText, moRankCalc, moSel, moTimeText, moWhen, signerName } from './motions.js';
import { caseHref } from './cases.js';
import { nextSubDates } from './notices.js';
import { magHref, magJudges, magOf } from './magistrates.js';
import { CNS, cnGen, cnIndex, cnsFailed, cnsGen, counselLoad } from './counsel.js';
import { stdOmni } from './standard.js';
// ------------------------------------------------------------ search box: judges, case numbers, and opinion keywords
// "2:25-cv-01750", "25-cv-1750", "25cv1750", or "1750" all find the same case.
function caseQuery(q) {
  const s = q.replace(/\s+/g, '').toLowerCase();
  let m = s.match(/^(?:\d:)?(\d{2})[-:]?(?:cv|civ|c)?[-:]?0*(\d{1,5})(?:-[a-z]+)*$/);
  if (m && /\D/.test(s)) return { yy: m[1], num: m[2] };
  m = s.match(/^0*(\d{3,5})$/); if (m) return { yy: '', num: m[1] };
  return null;
}
function omniResults(raw) {
  const q = raw.trim(); if (!q || !state.stats) return [];
  const S = state.stats; const lc = q.toLowerCase(); const out = [];
  // A judge and a standard named together ("africk 12(b)(6)"): the draft of the judge's legal standard.
  out.push(...stdOmni(q));
  judgesAlpha().filter((j) => j.name.toLowerCase().startsWith(lc) || (lc.length >= 3 && j.name.toLowerCase().includes(lc)) || j.code.toLowerCase() === lc).slice(0, 4).forEach((j) => {
    const op = S.opinions.find((r) => r.code === j.code);
    out.push({ kind: 'Judge', label: 'Judge ' + j.name, sub: plural(op.total, 'written opinion') + ' · ' + j.code, href: judgeHref(j.code) });
  });
  magJudges().filter((j) => lc.length >= 3 && (j.name.toLowerCase().includes(lc) || j.code.toLowerCase() === lc)).slice(0, 3).forEach((j) => out.push({ kind: 'Magistrate', label: 'Magistrate Judge ' + j.name,
    sub: (j.former ? 'Former · ' : j.division ? 'Division ' + j.division + ' · ' : '') + j.code, href: magHref(j.code) }));
  const mk = lc.length >= 3 && [['r12', /dismiss|rule 12|12\(b|12\(c|pleadings/], ['r56', /summary j|rule 56|msj/], ['discovery', /compel|discovery|quash|protective|subpoena/], ['remand', /remand/], ['limine', /limine/],
    ['daubert', /daubert|expert/], ['arbitration', /arbitrat/], ['reconsideration', /reconsider/], ['injunction', /injunct|restraining|\btro\b/], ['stay', /^stay/], ['default', /default/], ['fees', /attorney.? fee|fees/]].filter(([, re]) => re.test(lc)).slice(0, 2);
  (mk || []).forEach(([k]) => out.push({ kind: 'Motions', label: cap(MO_NOUN[k]), sub: 'Outcomes, time to ruling, the judges compared, and the rulings to read', href: hashFor('motions', { mo: { type: k } }) }));
  const sq = q.match(/^sec(?:tion)?\.?\s*([a-z]{1,2})$/i);
  if (sq) judgesAlpha().filter((j) => sectionOf(j.code) === sq[1].toUpperCase()).forEach((j) => out.push({ kind: 'Section', label: 'Section ' + sq[1].toUpperCase() + ' · Judge ' + j.name, sub: 'Open the judge\'s page', href: judgeHref(j.code) }));
  const cq = caseQuery(q);
  let cases = cq ? state.cases.filter((c) => c.num === cq.num && (!cq.yy || c.yy === cq.yy)) : [];
  if (!cases.length && cq && cq.num.length >= 3) cases = state.cases.filter((c) => c.num.startsWith(cq.num) && (!cq.yy || c.yy === cq.yy));
  if (!cq && lc.length >= 3) cases = state.cases.filter((c) => c.lt.includes(lc));
  cases.slice().sort((a, b) => b.last.localeCompare(a.last)).slice(0, 6).forEach((c) => out.push({ kind: 'Case', label: el('code', { textContent: c.case }),
    sub: (c.judge ? 'Judge ' + S.names[c.judge] : 'Judge not yet known') + ' · ' + (c.title || 'case name not on file'), href: caseHref(c.case) }));
  const typed = normCase(q);
  if (typed && /\D/.test(q.replace(/\s/g, '')) && !cases.some((c) => c.case === typed)) out.push({ kind: 'Case', label: el('code', { textContent: typed }), sub: 'Not on file', href: caseHref(typed) });
  // Attorneys and firms, once the counsel index has loaded (the box starts the load when three letters are typed).
  const CX = !cq && lc.length >= 3 ? cnIndex() : null;
  if (CX) {
    const hits = (m) => [...m.values()].filter((a) => lc.split(/\s+/).every((w) => a.lname.includes(w))).sort((a, b) => b.n - a.n || a.name.localeCompare(b.name));
    hits(CX.persons).slice(0, 4).forEach((a) => out.push({ kind: 'Attorney', label: a.name, sub: plural(a.n, 'case') + (a.firm ? ' · ' + a.firm : ''), href: hashFor('counsel', { cn: { atty: a.key } }) }));
    hits(CX.firms).slice(0, 3).forEach((a) => out.push({ kind: 'Firm', label: a.name, sub: plural(a.n, 'case') + ' · ' + plural(a.people.size, 'attorney'), href: hashFor('counsel', { cn: { firm: a.key } }) }));
  }
  if (ftWords(q).some((w) => w.length >= 2) && !cq) out.push({ kind: 'Full text', label: 'Opinions that say “' + q + '”', sub: 'Search the text of every written opinion', href: findHref({ text: q }) });
  out.push({ kind: 'Search', label: 'Opinions matching “' + q + '”', sub: 'Case names, case numbers, and motion names', href: findHref({ q }) });
  return out;
}
const omnis = [];
function omnibox(root) {
  const input = root.querySelector('input');
  const list = el('div', { className: 'omni-list', id: root.id + '-list', hidden: true }); list.setAttribute('role', 'listbox'); root.append(list);
  input.setAttribute('role', 'combobox'); input.setAttribute('aria-expanded', 'false'); input.setAttribute('aria-controls', list.id); input.setAttribute('aria-autocomplete', 'list');
  let items = []; let active = 0;
  const close = (clear) => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); if (clear) { input.value = ''; input.blur(); } };
  const paint = () => {
    if (!input.value.trim()) { close(false); return; }
    list.replaceChildren(...(items.length ? items.map((it, i) => {
      const a = el('a', { className: 'opt', href: it.href, id: list.id + '-' + i }, el('span', { className: 'k', textContent: it.kind }), el('span', {}, el('span', { className: 'l' }, it.label), it.sub ? el('span', { className: 's', textContent: it.sub }) : null));
      a.setAttribute('role', 'option'); a.setAttribute('aria-selected', String(i === active));
      a.addEventListener('mousedown', (e) => e.preventDefault()); a.addEventListener('click', () => close(true));
      return a;
    }) : [el('div', { className: 'opt-empty', textContent: 'Still loading the data…' })]));
    list.hidden = false; input.setAttribute('aria-expanded', 'true'); if (items.length) input.setAttribute('aria-activedescendant', list.id + '-' + active);
  };
  const draw = () => { items = omniResults(input.value); active = 0; paint(); };
  input.addEventListener('input', draw);
  input.addEventListener('input', () => { const v = input.value.trim();
    if ((!CNS || cnsGen !== cnGen) && !cnsFailed && state.stats && v.length >= 3 && !caseQuery(v)) counselLoad().then((C) => { if (C && !C.none && document.activeElement === input && input.value.trim()) draw(); }); });
  input.addEventListener('focus', () => { if (input.value.trim()) draw(); });
  input.addEventListener('blur', () => setTimeout(() => close(false), 150));
  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (!items.length) return; active = (active + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length; paint(); list.children[active].scrollIntoView({ block: 'nearest' }); }
    else if (e.key === 'Enter') { e.preventDefault(); if (!items.length) draw(); const it = items[active]; if (it) { close(true); location.hash = it.href; } }
    else if (e.key === 'Escape') { close(true); }
  });
  omnis.push({ root, input });
}

// ------------------------------------------------------------ Ask: questions in plain words
// The reader types a question. A Cloudflare Worker (cloudflare/ask-worker.js) asks an open-source model on Groq to
// turn the question into a query: the kind of motion, the judge, the type of case, the period, and the like. The
// site then computes every figure from its own data and writes every sentence with the same code the pages use. The
// model never states a number and never describes a judge. The panel shows how the question was read, so a misread
// question is visible at once. Setup: cloudflare/README.md. Until ASK_URL is set, the Ask button stays hidden.
const ASK_URL = 'https://edla-ask.grantbutler52.workers.dev/';
const askUrl = () => { const local = /^(localhost|127\.0\.0\.1)$/.test(location.hostname) ? store.get('edla-ask-url') : ''; return local || ASK_URL; };
const ASK_INTENTS = { authorities: 'Authorities cited', motions: 'Rulings on motions', rank_judges: 'Judges compared', search_text: 'Text of the opinions', case: 'One case', judge_profile: 'One judge',
  pending: 'Motions awaiting a ruling', calendar: 'Calendar', trials: 'Trials', unsupported: 'Outside the site\'s data' };
const ASK_SUBS = Object.fromEntries(Object.values(MO_SUBS).flat().map(([k, l]) => [k, l]));
const ASK_EXAMPLES = ['How often does Judge Long grant motions to dismiss for failure to state a claim?', 'Which judge rules fastest on summary judgment?',
  'How long do discovery motions take?', 'Opinions on spoliation and adverse inference'];
const MAG_NAMES = () => magJudges().map((j) => [j.code, j.short]);
// Edit distance, for a misspelled surname ("Vitter" typed "Viter").
const editDist = (a, b) => { const d = d3.range(b.length + 1); for (let i = 1; i <= a.length; i += 1) { let prev = d[0]; d[0] = i;
  for (let j = 1; j <= b.length; j += 1) { const t = d[j]; d[j] = Math.min(d[j] + 1, d[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1)); prev = t; } } return d[b.length]; };
// A judge named in a question: a district judge's code, a magistrate judge's code, "dj", "mj", or '' with the name kept.
function askJudge(raw) {
  if (!raw) return { code: '', raw: '' };
  const s = String(raw).toLowerCase().replace(/\b(?:the\s+)?(?:honorable|hon\.?|chief|senior|u\.?s\.?|united states|district|magistrate|judge)\b/g, ' ').replace(/[^a-z .'-]/g, ' ').replace(/\s+/g, ' ').trim();
  if (s === 'dj' || /^all district/.test(String(raw).toLowerCase())) return { code: 'dj', raw };
  if (s === 'mj' || /^(?:all )?magistrate/.test(String(raw).toLowerCase())) return { code: 'mj', raw };
  const pool = state.data.judges.map((j) => [j.code, j.name]).concat(MAG_NAMES());
  const norm = (x) => x.toLowerCase().replace(/[^a-z]/g, '');
  const key = norm(s); const last = norm(s.split(' ').slice(-1)[0] || '');
  let hit = pool.find(([c, n]) => norm(n) === key || c.toLowerCase() === key || norm(n) === last)
    || pool.find(([, n]) => key.length >= 4 && (key.includes(norm(n)) || norm(n).includes(key)));
  if (!hit && key.length >= 4) { const best = pool.map(([c, n]) => [c, n, editDist(last || key, norm(n))]).sort((a, b) => a[2] - b[2])[0]; if (best && best[2] <= (best[1].length >= 6 ? 2 : 1)) hit = best; }
  return { code: hit ? hit[0] : '', raw };
}
const askPeriod = (p) => { const S = state.stats; if (state.period || !p || p === 'all') return ''; if (p === '12m') return '12m';
  return /^\d{4}$/.test(p) && p >= S.since.opinions.slice(0, 4) && p <= S.opThrough.slice(0, 4) ? p : ''; };
// The Motions page query for the reader's question, checked the way the page checks its own address.
function askMo(Q, J, type) {
  const M = { type: type || Q.motion || 'r12', who: J.code, sub: Q.motion_detail || '', grp: Q.case_type || '', span: askPeriod(Q.period), rank: Q.measure || '', by: '', oc: Q.outcome || '', sort: '', limit: 15 };
  moClean(M); return M;
}
// The chips under each question: how the site read the question.
function askChips(Q, J, M) {
  const S = state.stats; const chips = [ASK_INTENTS[Q.intent] || ASK_INTENTS.unsupported];
  if (J.raw) chips.push(J.code === 'dj' ? 'All district judges' : J.code === 'mj' ? 'All magistrate judges' : J.code ? (S.names[J.code] ? 'Judge ' + S.names[J.code] : 'Magistrate Judge ' + magOf(J.code).short) : 'Judge not found: ' + J.raw);
  if (M) { chips.push(mcatLabel[M.type]); if (M.sub) chips.push(ASK_SUBS[M.sub]); if (M.grp) chips.push(M.grp === '!dwh' ? 'All except Deepwater Horizon' : caseLabel[M.grp]); chips.push(M.span ? (M.span === '12m' ? 'Last 12 months' : M.span) : state.period ? 'Last ' + state.period + ' days' : 'Since ' + fmtDate(S.since.opinions)); }
  if (Q.intent === 'rank_judges' && M) chips.push('Measure: ' + (MO_RANKS.find(([k]) => k === (M.rank || 'granted')) || [])[1]);
  if (Q.outcome) chips.push(OUTCOMES[Q.outcome]);
  if (Q.text) chips.push('Words: ' + Q.text);
  if (Q.case_number) chips.push('Case: ' + Q.case_number);
  return el('div', { className: 'ask-chips' }, el('span', { className: 'ask-l', textContent: 'Read as' }), ...chips.map((c) => el('span', { className: 'fchip', textContent: c })));
}
const askLink = (text, href, ext) => el('a', { className: 'ask-go', href, textContent: text, ...(ext ? { target: '_blank', rel: 'noopener noreferrer' } : {}) });
const askRuling = (label, o) => (o ? el('li', {}, el('span', { className: 'ask-l', textContent: label }),
  el('a', { href: opinionLink(o, linkKind(o)), target: '_blank', rel: 'noopener noreferrer', textContent: o.title || o.case }),
  el('small', { textContent: [fmtDate(o.date), signerName(o.signer), o.pages ? plural(o.pages, 'page') : ''].filter(Boolean).join(' · ') })) : null);

// One kind of motion: the outcome sentence, the bar, the time sentence, and the rulings to read.
function askMotionAnswer(Q, M) {
  const sel = moSel(M); const all = moFilter(moBase(), M); const rows = all.filter(sel.test); const base = sel.base ? all.filter(sel.base[1]) : null;
  const { head, notes, t } = moOutcomeText(rows, base, sel, M);
  const days = (R) => R.filter((o) => o.days != null && o.days >= 0).map((o) => o.days).sort(d3.ascending);
  const time = sel.countsOnly ? '' : moTimeText(days(rows), base ? days(base) : null, sel, M).head;
  const parts = [el('p', { className: 'ask-a', textContent: head })];
  if (!sel.countsOnly && t.known >= FEW) parts.push(ocBar(t, { labels: true, min: 0.08 }));
  if (notes.length) parts.push(el('p', { className: 'ask-n', textContent: notes.join(' ') }));
  if (t.known && (sel.countsOnly || t.known < FEW)) parts.push(el('p', { className: 'ask-n', textContent: `By outcome: ${fmt.int(t.granted)} granted in full, ${fmt.int(t.partial)} granted in part, ${fmt.int(t.denied)} denied, and ${fmt.int(t.rest)} mixed, moot, or other.` }));
  if (time) parts.push(el('p', { className: Q.focus === 'time' ? 'ask-a' : 'ask-n', textContent: time }));
  if (Q.focus === 'time' && time) parts.unshift(parts.pop());
  const pick = (f) => rows.find(f);
  const list = Q.outcome ? rows.filter((o) => (Q.outcome === 'partial' ? o.oc === 'partial' : family(o.oc) === Q.outcome)).slice(0, 5).map((o) => askRuling(OUTCOMES[o.oc], o))
    : [askRuling('Latest grant', pick((o) => family(o.oc) === 'granted')), askRuling('Latest grant in part', pick((o) => o.oc === 'partial')), askRuling('Latest denial', pick((o) => family(o.oc) === 'denied'))];
  if (list.some(Boolean)) parts.push(el('ul', { className: 'ask-rulings' }, ...list.filter(Boolean)));
  parts.push(askLink('Charts, the judges compared, and every ruling on the Motions page →', hashFor('motions', { mo: M })));
  return parts;
}
function askRankAnswer(M) {
  const sel = moSel(M); const all = moFilter(moBase(), M); const R = moRankCalc(all, sel, M);
  if (!R.ranked.length) return [el('p', { className: 'ask-a', textContent: `Fewer than ${FEW} rulings stand behind this figure for every district judge.` }), askLink('Open the Motions page →', hashFor('motions', { mo: M }))];
  const head = R.head || `Among the district judges, ${R.what} runs from ${R.f(R.ranked[R.ranked.length - 1].val)} to ${R.f(R.ranked[0].val)}.`;
  return [el('p', { className: 'ask-a', textContent: head }),
    el('ol', { className: 'ask-rank' }, ...R.ranked.map((r) => el('li', { className: sel.code === r.code ? 'on' : '' }, el('i', { textContent: String(r.rank) }), el('span', { textContent: r.name }), el('b', { textContent: R.f(r.val) }), el('small', { textContent: R.nText(r) })))),
    R.rest.length ? el('p', { className: 'ask-n', textContent: 'Fewer than ' + FEW + ' rulings behind the figure: ' + R.rest.map((r) => r.name).join(', ') + '.' }) : null,
    askLink('The judges compared on the Motions page →', hashFor('motions', { mo: M }))].filter(Boolean);
}
// Checks on the model's reading against the question's own words. The live model (Nov. 12, 2026) left out the kind
// of motion when ranking judges ("fastest on summary judgment"), left out "this year", narrowed "motion to dismiss" to
// 12(b)(6), and read "Will Judge Long grant my motion to dismiss?" as a ranking. Each check fills or corrects a field
// only where the question's words settle it.
const ASK_MOTION_WORDS = [['arbitration', /arbitrat/], ['r56', /summary\s+judg|\bmsjs?\b|rule\s*56/], ['r12', /dismiss|12\s*\(?[bc]\)?|rule\s*12|judgment on the pleadings/],
  ['remand', /remand/], ['limine', /limine/], ['daubert', /daubert|exclude\s+(?:an?\s+|the\s+)?expert|expert\s+testimony/], ['discovery', /compel|quash|protective\s+order|discovery|subpoena/],
  ['injunction', /injunction|restraining\s+order|\btro\b/], ['reconsideration', /reconsider|59\s*\(e\)|60\s*\(b\)/], ['default', /default\s+judg/], ['fees', /attorney'?s?\s+fees|fee\s+award/], ['stay', /\bstay\b/]];
const ASK_DETAIL_WORDS = { '12b6': /12\s*\(?b\)?\s*\(?6|failure\s+to\s+state/, juris: /jurisdiction|12\s*\(?b\)?\s*\(?[12]\b/, '12c': /pleadings|12\s*\(?c/, partial: /partial/,
  expert: /expert|daubert|exclude|limine/, compel: /compel/, quash: /quash/, protect: /protective/ };
const ASK_CASE_WORDS = [['dwh', /deepwater|\bbp\b|oil spill/], ['asbestos', /asbestos|mesothelioma/], ['maritime', /jones act|seaman|seamen|maritime|admiralty|vessel|longshore/],
  ['insurance', /insur|hurricane|policyholder|bad faith/], ['employment', /title vii|\bada\b|flsa|employment|discriminat|retaliat|wrongful termination|wage/],
  ['civilrights', /1983|civil rights|police|excessive force|prisoner|inmate/], ['pi', /personal injury|car accident|auto accident|car wreck|slip and fall|products? liability/],
  ['contract', /breach of contract|contract dispute|commercial|fraud/]];
const askMotionOf = (t) => { const x = String(t || '').toLowerCase(); const hit = ASK_MOTION_WORDS.find(([, re]) => re.test(x)); return hit ? hit[0] : null; };
function askFill(Q0, question) {
  const Q = { ...Q0 }; const x = String(question || '').toLowerCase(); const year = +todayIso().slice(0, 4);
  const named = askMotionOf(x);
  // "What cases should I cite", "authority", "case law": the authorities the rulings cite.
  if (/\b(?:cite|cites|cited|citing|citations?|case\s*law|authorit(?:y|ies)|precedents?|leading\s+cases?)\b|what\s+cases\s+(?:should|do|to)\b|which\s+cases\s+(?:should|do|to)\b/.test(x)) { Q.intent = 'authorities'; if (!Q.motion) Q.motion = askMotionOf(x) || (askMotionOf(Q.text) || null); if (Q.text && askMotionOf(Q.text)) Q.text = null; }
  if (!Q.motion && named && ['motions', 'rank_judges', 'pending', 'search_text'].includes(Q.intent)) Q.motion = named;
  if (Q.motion_detail && !(ASK_DETAIL_WORDS[Q.motion_detail] || /$^/).test(x)) Q.motion_detail = null;
  // The motion within the kind, and the type of case, when the question's words name them.
  if (Q.motion && !Q.motion_detail) { const d = (MO_SUBS[Q.motion] || []).map(([k]) => k).find((k) => ASK_DETAIL_WORDS[k] && ASK_DETAIL_WORDS[k].test(x)); if (d) Q.motion_detail = d; }
  if (!Q.case_type) { const g = ASK_CASE_WORDS.find(([, re]) => re.test(x)); if (g) Q.case_type = g[0]; }
  if (!Q.period) Q.period = /this\s+year|so\s+far\s+this/.test(x) ? String(year) : /last\s+year|prior\s+year/.test(x) ? String(year - 1) : /(?:last|past)\s+12\s+months|past\s+year/.test(x) ? '12m' : (x.match(/\b(20(?:2[2-9]))\b/) || [])[1] || null;
  // A judge's name in the question; a name that is also an English word ("long", "brown") counts only after "Judge".
  if (!Q.judge) { const pat = (n) => n.replace(/[.]/g, '\\.?').replace(/\s+/g, '\\s+');
    const hit = state.data.judges.map((j) => j.name).concat(magJudges().map((j) => j.short)).find((n) => new RegExp('\\bjudge\\s+' + pat(n) + '\\b', 'i').test(question || '')
      || (!/^(?:long|brown|north)$/i.test(n) && new RegExp('\\b' + pat(n) + '\\b').test(question || ''))); if (hit) Q.judge = hit; }
  // One judge and no comparison words: the question asks about that judge's rulings.
  if (Q.intent === 'rank_judges' && Q.judge && !/\b(?:which|who|rank|ranking|compare|compared|most|least|fastest|slowest|quickest|best|worst|highest|lowest|judges)\b/.test(x)) { Q.intent = 'motions'; Q.focus = 'outcome'; Q.measure = null; }
  // A search for a kind of motion and nothing else is a request for the rulings on that motion.
  if (Q.intent === 'search_text' && Q.text && askMotionOf(Q.text) && String(Q.text).replace(/motions?|rulings?|opinions?|orders?|daubert|summary judgment|dismiss|to|in limine|limine|compel|remand|the|on|for/gi, '').trim().length < 3) { Q.intent = 'motions'; Q.focus = 'rulings'; Q.motion = Q.motion || askMotionOf(Q.text); Q.text = null; }
  return Q;
}
// Authorities for a kind of motion: those cited in the rulings in one judge's cases (including rulings a magistrate
// judge signed there), then those cited across the court, then the judge's rulings to read.
function askAuthorities(M, dj) {
  const S = state.stats; const noun = moNoun(M); const cases = moCases(M);
  const all = moFilter(moBase(), { ...M, who: '' }); const mine = dj ? all.filter((o) => o.judge === dj) : [];
  const list = (R, n, heading) => { const { list: L, read } = citeCounts(R); if (!L.length) return [];
    return [el('p', { className: 'ask-l', textContent: heading }), el('ol', { className: 'ask-au' }, ...L.slice(0, n).map((e) => { const a = CITES.auth[e.i];
      return el('li', {}, el('a', { href: authHref(a), target: '_blank', rel: 'noopener noreferrer', textContent: authName(a) }), el('small', { textContent: authCite(a) + ' · cited in ' + fmt.int(e.n) + ' of ' + fmt.int(read) })); }))]; };
  const out = [];
  if (dj) {
    const mj = mine.filter((o) => o.mj).length; const who = 'Judge ' + S.names[dj];
    out.push(el('p', { className: 'ask-a', textContent: mine.length
      ? `${cap(moWhen(M, { kind: 'dj', code: dj }))}, the court issued ${plural(mine.length, 'written ruling')} on ${noun}${cases} in ${who}'s cases${mj ? (mj === mine.length ? `; magistrate judges signed ${mine.length === 1 ? 'the ruling' : 'all ' + fmt.int(mj)}` : `; magistrate judges signed ${fmt.int(mj)} of the ${fmt.int(mine.length)}`) : ''}.`
      : `The record on file does not show a written ruling on ${noun}${cases} in ${who}'s cases. The authorities below come from all judges' rulings.` }));
    out.push(...list(mine, 8, 'Most cited in the rulings in ' + who + '\'s cases'));
  }
  out.push(...list(all, dj ? 5 : 10, 'Most cited in all judges\' rulings on ' + noun + cases + ' (' + fmt.int(all.length) + ')'));
  const read = (dj && mine.length ? mine : all).slice(0, 5);
  if (read.length) out.push(el('p', { className: 'ask-l', textContent: dj && mine.length ? 'Latest rulings in Judge ' + S.names[dj] + '\'s cases' : 'Latest rulings' }),
    el('ul', { className: 'ask-rulings' }, ...read.map((o) => askRuling(KNOWN.includes(o.oc) ? OUTCOMES[o.oc] : 'Ruling', o))));
  out.push(el('p', { className: 'ask-n', textContent: AU_NOTE }));
  out.push(askLink(dj && mine.length ? 'Every ruling on ' + noun + ' in Judge ' + S.names[dj] + '\'s cases →' : 'Every ruling and the full list of authorities on the Motions page →',
    dj && mine.length ? findHref({ judge: dj, type: M.type }) : hashFor('motions', { mo: M })));
  return out;
}
// The answer to one query, built from the site's data.
function askAnswer(Q, question = '') {
  const S = state.stats; const J = askJudge(Q.judge); const dj = S.names[J.code] ? J.code : '';
  const notFound = J.raw && !J.code ? [el('p', { className: 'ask-n', textContent: `The site does not have a judge named "${J.raw}". The answer covers all judges.` })] : [];
  if (Q.intent === 'motions') {
    if (!Q.motion) {
      const parts = MO_MAIN.map((k) => { const M = askMo(Q, J, k); return el('div', { className: 'ask-sub' }, el('p', { className: 'ask-a', textContent: moOutcomeText(moFilter(moBase(), M).filter(moSel(M).test), null, moSel(M), M).head }), askLink(mcatLabel[k] + ' on the Motions page →', hashFor('motions', { mo: M }))); });
      return { M: askMo(Q, J, 'r12'), J, parts: notFound.concat(parts) };
    }
    const M = askMo(Q, J); return { M, J, parts: notFound.concat(askMotionAnswer(Q, M)) };
  }
  if (Q.intent === 'authorities') {
    if (!Q.motion) return { J, parts: notFound.concat([el('p', { className: 'ask-a', textContent: 'Name the kind of motion, for example "What cases should I cite in a motion to compel before Judge Long?" The site counts the authorities cited in the rulings on each kind of motion.' }),
      Q.text ? askLink('Search the opinions for “' + Q.text + '” →', findHref({ ...emptyFinder(), text: Q.text, judge: dj })) : null].filter(Boolean)) };
    const M = askMo(Q, { code: '' }); const box = el('div', { className: 'ask-sub' }, el('p', { className: 'ask-n', textContent: 'Reading the citations…' }));
    citesLoad().then((C) => { if (C) box.replaceChildren(...askAuthorities(M, dj)); else box.replaceChildren(el('p', { className: 'ask-n err', textContent: 'The citation data did not load.' })); });
    return { M: { ...M, who: dj }, J, parts: notFound.concat([box]) };
  }
  if (Q.intent === 'rank_judges') { const M = askMo({ ...Q, judge: null }, { code: dj }, Q.motion || 'r12'); return { M, J, parts: notFound.concat(askRankAnswer(M)) }; }
  if (Q.intent === 'search_text') {
    const text = (Q.text || '').trim();
    if (!text) return { J, parts: [el('p', { className: 'ask-a', textContent: 'The question does not name words to search for. Type the words or a quoted phrase.' }), question ? askLink('Research the question in the opinions’ text →', findHref({ ...emptyFinder(), ask: question.slice(0, 600) })) : null].filter(Boolean) };
    const f = { ...emptyFinder(), text, judge: dj, type: Q.motion || '', oc: Q.outcome || '' };
    return { J, parts: notFound.concat([el('p', { className: 'ask-a', textContent: `The opinion search lists every written opinion containing ${text.includes('"') ? text : '“' + text + '”'}${dj ? ' among Judge ' + S.names[dj] + '\'s opinions' : ''}${Q.motion ? ' in rulings on ' + MO_NOUN[Q.motion] : ''}, with the passage around each match.` }),
      askLink('Open the matching opinions →', findHref(f)), question ? askLink('Research the question in the opinions’ text →', findHref({ ...emptyFinder(), ask: question.slice(0, 600) })) : null].filter(Boolean)) };
  }
  if (Q.intent === 'case') {
    const id = normCase(Q.case_number || ''); const c = id && state.cases.find((x) => x.case === id);
    if (!id) return { J, parts: [el('p', { className: 'ask-a', textContent: 'The question does not contain a case number the site can read. Type the number in the form 2:24-cv-01933.' })] };
    return { J, parts: [el('p', { className: 'ask-a', textContent: c ? `${id}, ${c.title || 'case name not on file'}, is before ${S.names[c.judge] ? 'Judge ' + S.names[c.judge] : 'a judge not yet on file'}. The case page lists every docket entry, motion, and setting on file.` : `The site does not have docket entries for ${id}.` }),
      askLink('Open the case page →', caseHref(id))] };
  }
  if (Q.intent === 'judge_profile' || Q.intent === 'pending' || Q.intent === 'calendar' || Q.intent === 'trials') {
    const mj = magOf(J.code) ? J.code : ''; const who = dj ? 'Judge ' + S.names[dj] : mj ? 'Magistrate Judge ' + magOf(mj).short : '';
    if (Q.intent === 'pending') {
      const F = S.motions.filter((m) => !m.ruled && (!dj || m.judge === dj) && (!Q.motion || m.kind === Q.motion)); const past = F.filter((m) => m.past);
      return { J, parts: notFound.concat([el('p', { className: 'ask-a', textContent: `Since ${fmtDate(S.motionsSince)}, the docket feed has shown ${plural(F.length, Q.motion ? MO_NOUN[Q.motion].replace(/s$/, '') : 'motion')} awaiting a ruling${dj ? ' before ' + who : ''}; ${fmt.int(past.length)} ${past.length === 1 ? 'is' : 'are'} under submission.` }),
        askLink('Open the list of motions awaiting a ruling →', hashFor('motions', { mo: { type: 'pending' }, mt: { judge: dj, view: 'pending' } }))]) };
    }
    if (Q.intent === 'calendar') {
      const next = dj ? nextSubDates(dj, 4) : [];
      return { J, parts: notFound.concat([next.length ? el('p', { className: 'ask-a', textContent: `${who}'s next civil submission dates: ${next.map(fmtDate).join('; ')}.` }) : el('p', { className: 'ask-a', textContent: 'The calendar lists hearings, trials, and settings by judge and day.' }),
        askLink('Open the calendar →', hashFor('calendar', { cal: { date: '', judge: dj, view: '' } }))]) };
    }
    if (Q.intent === 'trials') return { J, parts: notFound.concat([el('p', { className: 'ask-a', textContent: `The Trials page lists every civil trial in a case closed since 2020${dj ? ' and can show ' + who + '\'s trials alone' : ''}, with the judgment side and the awards on file.` }), askLink('Open the Trials page →', hashFor('trials', { tr: { q: '', judge: dj, view: 'closed' } }))]) };
    if (dj) {
      const op = S.opinions.find((r) => r.code === dj); const g = (c, l) => (c.known >= FEW ? `${fmt.pct0(c.granted / c.known)} of the ${fmt.int(c.known)} ${l} motions with a known outcome` : '');
      const bits = [g(op.cats.r12, 'Rule 12'), g(op.cats.r56, 'Rule 56')].filter(Boolean);
      return { J, parts: [el('p', { className: 'ask-a', textContent: `${who} has issued ${plural(op.total, 'written opinion')} ${sinceWhen(op.start)}.${bits.length ? ' Judge ' + S.names[dj] + ' granted in full ' + joinAnd(bits) + '.' : ''}` }),
        askLink(who + '\'s page: chambers, requirements, and every figure →', judgeHref(dj)), askLink(who + ' on each kind of motion →', hashFor('motions', { mo: { type: 'r12', who: dj } }))] };
    }
    if (mj) return { J, parts: [el('p', { className: 'ask-a', textContent: `${who}'s page lists chambers, requirements, settlement conferences, and every written opinion on file.` }), askLink('Open ' + who + '\'s page →', magHref(mj))] };
    return { J, parts: notFound.concat([el('p', { className: 'ask-a', textContent: 'Each judge has a page with chambers, posted requirements, and every figure on file.' }), askLink('Open the list of judges →', '#judges')]) };
  }
  return { J, parts: [el('p', { className: 'ask-a', textContent: 'The site\'s data does not answer that question. The site counts rulings, times, and docket entries. The site does not give legal advice or predict the outcome of a particular case.' }),
    el('p', { className: 'ask-n', textContent: 'Questions the site answers: how often a judge grants a kind of motion, how long rulings take, which judges grant or rule fastest, which rulings to read, and which opinions discuss a topic.' })] };
}

const ASK = { log: [], busy: false };
function askCard(item) {
  const card = el('li', { className: 'ask-item' }, el('p', { className: 'ask-q', textContent: item.question }));
  if (item.state === 'wait') card.append(el('p', { className: 'ask-n', textContent: 'Reading the question…' }));
  else if (item.state === 'error') card.append(el('p', { className: 'ask-n err', textContent: item.error }));
  else {
    let ans; try { ans = askAnswer(item.query, item.question); } catch (e) { ans = { J: { code: '', raw: '' }, parts: [el('p', { className: 'ask-n err', textContent: 'The site could not compute an answer for this question.' })] }; }
    card.append(askChips(item.query, ans.J, ans.M), ...ans.parts, el('p', { className: 'ask-src', textContent: 'Question read by ' + item.model + ', an open-source model, on Groq. The figures and sentences come from the site\'s own data.' }));
  }
  return card;
}
function drawAsk() {
  const list = $('ask-log');
  list.replaceChildren(...ASK.log.map(askCard));
  $('ask-examples').hidden = ASK.log.length > 0;
  $('ask-go').disabled = ASK.busy;
}
async function askSend(text) {
  const question = String(text || '').trim().slice(0, 400); if (!question || ASK.busy || !state.stats) return;
  const item = { question, state: 'wait' }; ASK.log.push(item); ASK.busy = true; $('ask-q').value = ''; drawAsk();
  $('ask-log').lastElementChild.scrollIntoView({ block: 'nearest' });
  const ctl = new AbortController(); const timer = setTimeout(() => ctl.abort(), 25000);
  try {
    const r = await fetch(askUrl(), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question, today: todayIso() }), signal: ctl.signal });
    const body = await r.json().catch(() => ({}));
    if (r.ok && body.query && typeof body.query === 'object') { item.query = askFill(body.query, question); item.model = String(body.model || 'an open-source model').slice(0, 60); item.state = 'done'; }
    else { item.state = 'error'; item.error = r.status === 429 ? 'The free question allowance is used up for the moment. Try again in a minute.' : 'The question service did not answer. Try again, or use the filters on the Motions page.'; }
  } catch (e) {
    item.state = 'error'; item.error = 'The question service did not answer. Try again, or use the filters on the Motions page.';
  } finally { clearTimeout(timer); ASK.busy = false; drawAsk(); const last = $('ask-log').lastElementChild; if (last) last.scrollIntoView({ block: 'nearest' }); }
}
function askOpen(open) {
  const p = $('ask'); p.hidden = !open; $('ask-btn').setAttribute('aria-expanded', String(open));
  if (open) { drawAsk(); $('ask-q').focus(); }
}
function askWire() {
  $('ask-btn').hidden = !askUrl();
  $('ask-examples').replaceChildren(...ASK_EXAMPLES.map((q) => el('button', { type: 'button', className: 'quick', textContent: q, onclick: () => askSend(q) })));
  $('ask-btn').addEventListener('click', () => askOpen($('ask').hidden));
  $('ask-close').addEventListener('click', () => askOpen(false));
  $('ask-form').addEventListener('submit', (e) => { e.preventDefault(); askSend($('ask-q').value); });
  $('ask-q').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); askSend($('ask-q').value); } if (e.key === 'Escape') askOpen(false); });
  $('ask').addEventListener('click', (e) => { if (e.target.closest('a[href^="#"]')) askOpen(false); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('ask').hidden) askOpen(false); });
}

export { ASK_EXAMPLES, askJudge, askSend, askUrl, askWire, caseQuery, omniResults, omnibox, omnis };
