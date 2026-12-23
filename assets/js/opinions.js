import { cssIn, $, catLabel, el, emptyFinder, fmt, fmtDate, fmtMonth, fmtShort, frame, hashFor, isMotion, judgeHref, judgesAlpha, linkKind, MCATS, median, ocBar, ocMatch, opinionLink, outcomePill, pctOf, plural, recordLink, state, textMatch, typeMatch, writeHash } from './shared.js';
import { CITES, MO_NOUN, authName, authRow, citeCounts, citeStandard, citesLoad, signedTag, stdLine } from './motions.js';
import { chip, drawer, infoPop } from './components.js';
import { downloadCsv } from './csv.js';
import { caseHref } from './cases.js';
// ------------------------------------------------------------ full-text search of the written opinions
// The updater turns opinions_text/ into an index (data/search/, scripts/search_index.py): for every word, the
// opinions containing it, in a few sealed segments and one open one. The browser fetches only the files for the
// words typed. Phrases, and the sentence shown under a result, are checked against the opinion's own text file,
// fetched for the opinions on screen. Opinion text is court text: it is shown as text nodes, never as markup.
const FT_DIR = 'data/search/'; const TEXT_DIR = 'opinions_text/';

const FT_PHRASE_ROUND = 400;   // opinions whose text is fetched to check a phrase, per round
const ftNorm = (t) => String(t || '').normalize('NFKC').toLowerCase().replace(/[’']/g, '');
const ftWords = (t) => ftNorm(t).match(/[a-z0-9]+/g) || [];          // every word, for phrases
let ftStop = new Set();
const ftIndexed = (w) => w.length >= 2 && w.length <= 24 && !ftStop.has(w) && !(/^\d+$/.test(w) && w.length > 6);   // as tokenize() in scripts/search_index.py
const FT = { q: '', state: 'idle', cand: null, phrases: [], terms: [], ignored: [], checked: new Map(), busy: false, err: '', token: 0 };
let ftManifest = null; let ftManifestAt = 0; const ftDocs = new Map(); const ftShards = new Map(); const ftTexts = new Map();




const ftJson = (path, fresh) => fetch(path, fresh ? { cache: 'no-cache' } : {}).then((r) => { if (r.status === 404) return null; if (!r.ok) throw new Error(path + ' ' + r.status); return r.json(); });
async function ftLoadManifest() {
  if (ftManifest && Date.now() - ftManifestAt < 10 * 60e3) return ftManifest;
  const m = await ftJson(FT_DIR + 'manifest.json', true);
  if (!m || !Array.isArray(m.segments)) throw new Error('The opinion text index has not been built yet.');
  if (ftManifest) m.segments.forEach((s) => { const old = ftManifest.segments.find((x) => x.id === s.id); if (!old || old.sig !== s.sig) { ftDocs.delete(s.id); [...ftShards.keys()].filter((k) => k.startsWith(s.id + '/')).forEach((k) => ftShards.delete(k)); } });
  ftManifest = m; ftManifestAt = Date.now(); ftStop = new Set(m.stop || []);
  return m;
}
const ftSegDocs = (seg) => { if (!ftDocs.has(seg.id)) ftDocs.set(seg.id, ftJson(FT_DIR + seg.id + '/docs.json', !seg.sealed).then((d) => d || [])); return ftDocs.get(seg.id); };
const ftShard = (seg, prefix) => { const k = seg.id + '/' + prefix; if (!ftShards.has(k)) ftShards.set(k, ftJson(FT_DIR + seg.id + '/t/' + prefix + '.json', !seg.sealed).then((d) => d || {})); return ftShards.get(k); };
function ftDecode(blob) {
  const bin = atob(blob); const ids = []; let prev = -1; let gap = 0; let shift = 0;
  for (let i = 0; i < bin.length; i += 1) { const b = bin.charCodeAt(i); gap |= (b & 0x7f) << shift; if (b & 0x80) shift += 7; else { prev += gap; ids.push(prev); gap = 0; shift = 0; } }
  return ids;
}
// The opinions containing one word (or, with prefix, any word that starts with it), across every segment.
async function ftLookup(m, term, prefix) {
  const out = new Set();
  await Promise.all(m.segments.filter((s) => s.docs).map(async (seg) => {
    const [docs, shard] = await Promise.all([ftSegDocs(seg), ftShard(seg, term.slice(0, seg.width))]);
    const blobs = prefix ? Object.keys(shard).filter((t) => t.startsWith(term)).map((t) => shard[t]) : Object.hasOwn(shard, term) ? [shard[term]] : [];
    blobs.forEach((b) => ftDecode(b).forEach((i) => { if (docs[i]) out.add(docs[i]); }));
  }));
  return out;
}
// 'spoliation "adverse inference" sanction*' gives words, phrases (every word in order), and prefixes.
function ftParse(q) {
  const phrases = []; const terms = []; const ignored = [];
  const word = (w, star) => { if (star && w.length >= 3) terms.push({ t: w, prefix: true }); else if (ftIndexed(w)) terms.push({ t: w }); else ignored.push(w); };
  const rest = String(q).replace(/["“”]([^"“”]+)["“”]/g, (_, p) => { const w = ftWords(p); if (w.length > 1) phrases.push(w); else if (w.length) word(w[0]); return ' '; });
  rest.split(/\s+/).filter(Boolean).forEach((raw) => { const w = ftWords(raw); if (w.length > 1) phrases.push(w); else if (w.length) word(w[0], /\*$/.test(raw)); });   // "12(b)(6)" and "non-compete" are phrases
  phrases.forEach((p) => p.filter(ftIndexed).forEach((w) => terms.push({ t: w, fromPhrase: true })));
  return { phrases, terms, ignored };
}
async function ftSearch(q) {
  const token = FT.token += 1;
  Object.assign(FT, { q, state: 'loading', cand: null, phrases: [], terms: [], ignored: [], checked: new Map(), err: '' });
  try {
    const m = await ftLoadManifest();
    const P = ftParse(q);
    if (!P.terms.length) throw new Error(P.ignored.length ? 'Those words are too common to search for. Add another word.' : 'Type a word of two or more letters.');
    const sets = await Promise.all(P.terms.map((x) => ftLookup(m, x.t, x.prefix)));
    if (token !== FT.token) return;
    sets.sort((a, b) => a.size - b.size);
    const cand = new Set([...sets[0]].filter((k) => sets.every((s) => s.has(k))));
    Object.assign(FT, { state: 'ready', cand, phrases: P.phrases, terms: P.terms, ignored: P.ignored });
  } catch (e) { if (token !== FT.token) return; Object.assign(FT, { state: 'error', err: e.message || 'The opinion text index could not be read.' }); }
  if (state.page === 'opinions' && state.f.text === q) renderOpinions();
}
const ftKey = (o) => o.case + '|' + o.doc;
// Whether an opinion passes the full-text box: in the index's answer, and, for a phrase, checked against its text.
const ftPass = (o, F) => !F.text || (FT.q === F.text && !!FT.cand && FT.cand.has(ftKey(o)) && (!FT.phrases.length || FT.checked.get(ftKey(o)) === true));
function ftText(key) {
  if (!ftTexts.has(key)) {
    if (ftTexts.size > 1500) ftTexts.delete(ftTexts.keys().next().value);
    const [c, d] = key.split('|');
    ftTexts.set(key, fetch(TEXT_DIR + c.replace(':', '_') + '_' + d + '.txt').then((r) => (r.ok ? r.text() : '')).catch(() => ''));
  }
  return ftTexts.get(key);
}
const ftHasPhrases = (text) => { const n = ' ' + ftWords(text).join(' ') + ' '; return FT.phrases.every((p) => n.includes(' ' + p.join(' ') + ' ')); };
// Run fn over items a few at a time.
async function ftPool(items, fn, n = 8) { let i = 0; await Promise.all(Array.from({ length: Math.min(n, items.length) }, async () => { while (i < items.length) { const x = items[i]; i += 1; await fn(x); } })); }
// Check the phrase in the newest unchecked opinions that pass every other filter; redraw as the answers come in.
async function ftCheckPhrases(pending) {
  if (FT.busy || !pending.length) return;
  FT.busy = true; const token = FT.token; const batch = pending.slice(0, FT_PHRASE_ROUND);
  await ftPool(batch, async (o) => { const text = await ftText(ftKey(o)); if (token === FT.token) FT.checked.set(ftKey(o), ftHasPhrases(text)); });
  FT.busy = false;
  if (state.page === 'opinions') renderOpinions();   // also when the query changed meanwhile: its own check starts now
}
// A pattern that finds the query in the opinion's own text, for the sentence shown under a result.
const ftEsc = (w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const ftWordRe = (w) => ftEsc(w).replace(/s$/, "['’]?s");
// No lookbehind (older Safari): the character before a match is captured and stepped over.
function ftPattern() {
  const parts = [...FT.phrases.map((p) => p.map(ftWordRe).join('[^A-Za-z0-9]+')), ...FT.terms.filter((x) => !x.fromPhrase).map((x) => ftWordRe(x.t) + (x.prefix ? '[A-Za-z0-9]*' : ''))];
  return parts.length ? new RegExp('(^|[^A-Za-z0-9])(' + parts.join('|') + ')(?![A-Za-z0-9])', 'gi') : null;
}
function ftMatches(str, re) {
  const out = []; re.lastIndex = 0; let m;
  while ((m = re.exec(str))) { if (!m[2]) { re.lastIndex += 1; continue; } out.push({ i: m.index + m[1].length, len: m[2].length }); re.lastIndex = m.index + m[1].length + m[2].length; }
  return out;
}
// The passage around the first match, as text nodes with the matches marked, and the number of matches in the opinion.
function ftSnippet(text, re) {
  if (!text || !re) return null;
  const flat = text.replace(/\s+/g, ' ');
  const all = ftMatches(flat, re); if (!all.length) return null;
  const first = all[0];
  let a = Math.max(0, first.i - 150); let b = Math.min(flat.length, first.i + first.len + 190);
  if (a > 0) { const sp = flat.indexOf(' ', a); if (sp > 0 && sp < first.i) a = sp + 1; }
  if (b < flat.length) { const sp = flat.lastIndexOf(' ', b); if (sp > first.i + first.len) b = sp; }
  const nodes = [a > 0 ? '… ' : '']; let at = a;
  all.filter((m) => m.i >= a && m.i + m.len <= b).forEach((m) => { if (m.i > at) nodes.push(flat.slice(at, m.i)); nodes.push(el('mark', { textContent: flat.slice(m.i, m.i + m.len) })); at = m.i + m.len; });
  nodes.push(flat.slice(at, b) + (b < flat.length ? ' …' : ''));
  return { nodes, n: all.length };
}
// The line under the filters: what was searched, how many opinions have the words, and how far the phrase check has run.
function ftStatus(F, pending) {
  const box = $('op-ft-status'); box.hidden = !F.text; if (!F.text) return;
  if (FT.q !== F.text || FT.state === 'loading') { box.replaceChildren('Searching the text of the opinions…'); return; }
  if (FT.state === 'error') { box.replaceChildren(FT.err); return; }
  const S = state.stats; const onSite = S.recent.filter((o) => FT.cand.has(ftKey(o))).length;
  const bits = [FT.phrases.length ? plural(onSite, 'opinion') + ' contain every word' : plural(onSite, 'opinion') + (onSite === 1 ? ' contains' : ' contain') + ' ' + (FT.terms.length > 1 ? 'every word' : 'the word')];
  if (FT.phrases.length) {
    const site = S.recent.filter((o) => FT.cand.has(ftKey(o))); const done = site.filter((o) => FT.checked.has(ftKey(o))); const ok = done.filter((o) => FT.checked.get(ftKey(o))).length;
    if (done.length) bits.push((FT.phrases.length > 1 ? 'the phrases are in ' : 'the phrase is in ') + fmt.int(ok) + (done.length < site.length ? ' of the ' + fmt.int(done.length) + ' checked so far' : ''));
    if (pending.length) bits.push((FT.busy ? 'checking ' : 'not yet checked: ') + plural(pending.length, 'opinion') + ' under these filters' + (pending.length > FT_PHRASE_ROUND ? ', the newest ' + FT_PHRASE_ROUND + ' first' : ''));
  }
  if (FT.ignored.length) bits.push('not searched (too common or too short): ' + FT.ignored.join(', '));
  box.replaceChildren(bits.join(' · ') + '. ', ...(FT.phrases.length && pending.length && !FT.busy ? [el('button', { type: 'button', className: 'linklike', textContent: 'Check the next ' + Math.min(FT_PHRASE_ROUND, pending.length), onclick: () => { ftCheckPhrases(pending); renderOpinions(); } })] : []),
    el('a', { href: 'methodology.html#fulltext', textContent: 'How this search works' }));
}

// ------------------------------------------------------------ page: opinion search
function finderRows(F = state.f, anyPhrase = false) {
  const S = state.stats; const q = F.q.trim().toLowerCase();
  const inText = anyPhrase ? (o) => FT.q === F.text && !!FT.cand && FT.cand.has(ftKey(o)) : (o) => ftPass(o, F);
  return S.recent.filter((o) => (!F.judge || o.judge === F.judge) && typeMatch(o, F.type) && (!F.oc || ocMatch(o, F.oc))
    && (!F.pdf || linkKind(o) === 'pdf') && (!F.month || o.date.slice(0, 7) === F.month) && textMatch(o, q) && (!F.text || inText(o))
    && (!F.by || (F.by === 'dj' ? !o.mj : !!o.mj)) && (!F.year || o.date.slice(0, 4) === F.year));
}
// ------------------------------------------------------------ the opinion search as a research tool (redesign, Dec. 19, 2026)
// A large box for the words in the opinions, a sentence of filters under it (kind of ruling, who signed, outcome,
// period), one finding about the result set with a chart of matches by year (the judge with the most matches in
// blue, the others in gray) and the count by judge, then the results as reading cards, ten to a page, each with
// the passage where the words occur. The index, the phrase check, the CSV, and the address filters are unchanged;
// the period (year=) is kept for the visit only until the address carries it. Styles: assets/opinions.css.
const OP_CSS = (() => { const l = el('link', { rel: 'stylesheet', href: new URL('../opinions.css' + new URL(import.meta.url).search, import.meta.url).href }); cssIn(l); return l; })();
const OP_PER = 25;
const TYPE_PHRASE = { '': 'Written opinions of every kind', merits: 'Dispositive rulings', r12: 'Rulings on Rule 12 motions', r56: 'Rulings on Rule 56 motions', trial: 'Trial and post-trial rulings',
  rr: 'Magistrate judges\' reports and recommendations', other: 'Other written opinions', motion: 'Rulings on any motion' };
const OC_PHRASE = [['', 'with any outcome'], ['granted', 'granting the motion'], ['granted_leave', 'granting the motion with leave to amend'], ['partial', 'granting the motion in part'], ['denied', 'denying the motion'],
  ['denied_wop', 'denying the motion without prejudice'], ['mixed', 'with a mixed outcome'], ['moot', 'finding the motion moot'], ['other', 'with another outcome'], ['known', 'with a known outcome'], ['none', 'whose outcome is not yet read']];
const opMeasure = document.createElement('canvas').getContext('2d');
function opSelect(id, options, value, onPick, label) {
  const s = el('select', { className: 'op-pick', id }); s.setAttribute('aria-label', label);
  options.forEach((o) => s.append(o.tagName ? o : new Option(o[1], o[0]))); s.value = value; if (s.value !== value) s.selectedIndex = 0;
  s.addEventListener('change', () => onPick(s.value));
  if (!(window.CSS && CSS.supports('field-sizing', 'content'))) requestAnimationFrame(() => { if (!s.isConnected) return; const cs = getComputedStyle(s);
    opMeasure.font = cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily; s.style.width = Math.ceil(opMeasure.measureText(s.options[s.selectedIndex].text).width + parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight) + 4) + 'px'; });
  return s;
}
const opSet = (patch) => { Object.assign(state.f, patch); state.limit = 100; state.opPage = 0; renderOpinions(); writeHash(); };
let opShell = null;
function opBuild() {
  if (opShell && opShell.hero.isConnected) return opShell;
  const page = $('page-opinions');
  const input = el('input', { type: 'search', className: 'op-box', id: 'op-x-text', autocomplete: 'off', spellcheck: false });
  // Two kinds of search share the box (Dec. 23, 2026): a research question in plain English (ask=, research.js) and
  // the words or phrases of the full-text index (text=).
  const go = () => { const v = input.value.trim(); opSet(opMode() === 'ask' ? { ask: v.slice(0, 600), text: '' } : { text: v.slice(0, 200), ask: '' }); };
  const modes = el('div', { className: 'op-modes', role: 'tablist' }, ...[['ask', 'Research question'], ['words', 'Exact words']].map(([k, l]) => {
    const b = el('button', { type: 'button', className: 'op-mode', textContent: l, onclick: () => { if (opMode() === k) return; state.opMode = k; const v = input.value.trim() || state.f.ask || state.f.text; input.value = v;
      if (v) opSet(k === 'ask' ? { ask: v.slice(0, 600), text: '' } : { text: v.slice(0, 200), ask: '' }); else { opModeShow(); input.focus(); } } });
    b.dataset.mode = k; b.setAttribute('role', 'tab'); return b; }));
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') go(); });
  input.addEventListener('search', () => { if (!input.value) go(); });
  const btn = el('button', { type: 'button', className: 'op-go', textContent: 'Search', onclick: go });
  const status = $('op-ft-status'); status.classList.add('op-status');
  const hero = el('section', { className: 'op-hero' }); hero.setAttribute('aria-labelledby', 'op-h1');
  const sent = el('p', { className: 'op-sent' }); const foot = el('div', { className: 'op-foot' });
  hero.append(el('div', { className: 'fd-eyebrow op-eyebrow' }, el('h1', { id: 'op-h1', textContent: 'Opinions' }), el('span', { id: 'op-x-sub' }),
    infoPop([el('p', { textContent: 'The box searches the full text of every written opinion on file. Words are matched anywhere in an opinion; a quoted phrase must appear with its words in order; word* matches the beginning of a word.' }), el('p', {}, el('a', { href: 'methodology.html#fulltext', textContent: 'How this search works' }))], { label: 'How the search works' })),
    modes, el('div', { className: 'op-boxrow' }, input, btn), status, sent, foot);
  const find = el('section', { className: 'op-sec', id: 'op-find' });
  const res = el('section', { className: 'op-sec', id: 'op-res' }); res.setAttribute('aria-label', 'Results');
  page.prepend(hero, find, res);
  page.classList.add('op-x');
  opShell = { hero, input, sent, foot, find, res, modes, btn };
  opModeShow();
  return opShell;
}
const opMode = () => (state.f.ask ? 'ask' : state.f.text ? 'words' : state.opMode || 'ask');
const OP_ASK_HINT = 'Describe what to find: cases where Judge Africk rejected a reading of a contract that rendered another provision meaningless';
function opModeShow() {
  const sh = opShell; if (!sh) return; const m = opMode();
  sh.modes.querySelectorAll('.op-mode').forEach((b) => { const on = b.dataset.mode === m; b.classList.toggle('on', on); b.setAttribute('aria-selected', String(on)); });
  sh.input.placeholder = m === 'ask' ? OP_ASK_HINT : 'Search the text of every written opinion: words, or "a phrase"';
  sh.input.setAttribute('aria-label', m === 'ask' ? 'Research question' : 'Words in the opinions');
  sh.btn.textContent = m === 'ask' ? 'Research' : 'Search';
}
function opSentence() {
  const S = state.stats; const F = state.f; const sh = opShell;
  const types = [...Object.entries(TYPE_PHRASE)].map(([k, l]) => [k, l]).concat(MCATS.slice(2).map(([k]) => [k, 'Rulings on ' + MO_NOUN[k]]));
  if (F.type && !types.some(([k]) => k === F.type)) types.push([F.type, catLabel[F.type] || F.type]);
  const who = [new Option('any judge', ''), new Option('a district judge', 'by:dj'), new Option('a magistrate judge', 'by:mj'), el('optgroup', { label: 'District judges' }, ...judgesAlpha().map((j) => new Option('Judge ' + j.name, j.code)))];
  const whoVal = F.judge || (F.by ? 'by:' + F.by : '');
  const y0 = +S.since.opinions.slice(0, 4); const y1 = +S.opThrough.slice(0, 4);
  const seg = (...k) => el('span', { className: 'op-seg' }, ...k);
  sh.sent.replaceChildren(opSelect('op-s-type', types, F.type, (v) => opSet({ type: v }), 'Kind of ruling'), ' signed by ',
    seg(opSelect('op-s-who', who, whoVal, (v) => opSet(v.startsWith('by:') ? { by: v.slice(3), judge: '' } : { judge: v, by: '' }), 'Signed by')), ' ',
    seg(opSelect('op-s-oc', OC_PHRASE, F.oc, (v) => opSet({ oc: v }), 'Outcome')), ', ',
    seg(opSelect('op-s-year', [['', 'since ' + fmtDate(S.since.opinions)], ...d3.range(y1, y0 - 1, -1).map((y) => [String(y), 'in ' + y])], F.year || '', (v) => opSet({ year: v }), 'Period'), '.'));
  const q = el('input', { type: 'search', className: 'op-q', value: F.q, placeholder: 'Party, case number, or motion', autocomplete: 'off' }); q.setAttribute('aria-label', 'Party, case number, or motion');
  let t; q.addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => opSet({ q: q.value }), 250); });
  const pdf = el('label', { className: 'op-check' }, el('input', { type: 'checkbox', checked: !!F.pdf, onchange: (e) => opSet({ pdf: e.target.checked }) }), ' PDF on file');
  const chips = [];
  if (F.month) chips.push(['Month: ' + fmtMonth(F.month), { month: '' }]);
  if (F.q || F.judge || F.type || F.oc || F.pdf || F.month || F.text || F.by || F.year || F.ask) chips.push(['Clear all', emptyFinder()]);
  sh.foot.replaceChildren(q, pdf, ...chips.map(([label, patch]) => el('button', { type: 'button', className: 'op-chip', textContent: label + (label === 'Clear all' ? '' : ' ×'), onclick: () => { if (patch.text === '' && patch.ask === '') sh.input.value = ''; opSet(patch); } })),
    el('button', { type: 'button', className: 'op-csv', textContent: 'Export CSV', onclick: () => downloadCsv('op') }));
  $('op-x-sub').textContent = `${fmt.int(S.recent.length)} written opinions since ${fmtDate(S.since.opinions)}, through ${fmtDate(S.opThrough)}`;
}
// The finding, the figures, the chart by year, and the count by judge.
function opFinding(rows, F, settled) {
  const S = state.stats; const box = opShell.find;
  if (!rows.length) { box.replaceChildren(el('header', { className: 'fd' }, el('h2', { className: 'fd-finding', textContent: !settled ? 'Searching the opinions…' : F.text ? `The written opinions on file do not contain “${F.text}” under these filters.` : 'The written opinions on file do not match these filters.' }))); return; }
  const byJ = d3.rollups(rows, (v) => v.length, (o) => o.judge).filter(([c]) => S.names[c]).sort((a, b) => b[1] - a[1] || S.names[a[0]].localeCompare(S.names[b[0]]));
  const top = byJ[0]; const when = F.year ? 'in ' + F.year : 'since ' + fmtDate(S.since.opinions); const tail = settled ? '' : ' so far';
  const n = rows.length; const ops = plural(n, 'written opinion');
  let head;
  const said = /^["“][^"“”]+["”]$/.test(F.text) ? F.text.slice(1, -1) : F.text;
  if (F.text) head = `Judges used “${said}” in ${ops} ${when}${tail}` + (top && !F.judge && byJ.length > 1 ? `; Judge ${S.names[top[0]]} wrote ${fmt.int(top[1])}.` : '.');
  else head = `${F.judge ? 'Judge ' + S.names[F.judge] + ' signed' : 'The court issued'} ${ops}${F.type || F.oc || F.q || F.by || F.pdf || F.month ? ' matching these filters' : ''} ${when}` + (top && !F.judge && byJ.length > 1 ? `; Judge ${S.names[top[0]]} wrote the most, ${fmt.int(top[1])}.` : '.');
  const t = S.tally(rows.filter(isMotion)); const pages = rows.map((o) => o.pages).filter((p) => p != null); const cases = new Set(rows.map((o) => o.case)).size;
  const stat = (label, v, sub, extra) => el('div', { className: 'op-stat' }, el('span', { textContent: label }), el('b', { textContent: v }), extra || null, el('small', { textContent: sub }));
  const stats = el('div', { className: 'op-stats' },
    stat('Opinions', fmt.int(n), plural(cases, 'case') + (n < S.recent.length ? ' · ' + (n / S.recent.length < 0.005 ? 'under 1%' : pctOf(n, S.recent.length)) + ' of all opinions' : '')),
    stat('Motion rulings', fmt.int(t.n), t.known ? pctOf(t.granted, t.known) + ' granted in full · ' + plural(t.known, 'ruling') + ' with a known outcome' : t.n ? 'outcomes not yet read' : 'none in these results', t.known ? ocBar(t, { labels: true, href: (k) => hashFor('opinions', { f: { ...F, oc: k } }) }) : null),
    stat('Median days to ruling', t.nDays ? fmt.med(t.medDays) : '—', t.nDays ? plural(t.nDays, 'ruling') + ' with a filing date' + (t.p25 != null ? ' · middle half ' + fmt.int(Math.round(t.p25)) + '–' + fmt.int(Math.round(t.p75)) : '') : 'no motion filing dates on file'),
    stat('Median length', pages.length ? fmt.med(median(pages)) + (median(pages) === 1 ? ' page' : ' pages') : '—', pages.length ? plural(pages.length, 'opinion') + ' with a page count · longest ' + fmt.int(d3.max(pages)) : 'no page counts on file'));
  const focus = F.judge || (top ? top[0] : '');
  const judges = F.judge ? null : drawer(byJ.map(([c, k]) => { const max = byJ[0][1]; const tr = el('span', { className: 'sb-track' }); const i = el('i'); i.style.width = (k / max) * 100 + '%'; tr.append(i);
    const r = el('button', { type: 'button', className: 'op-jrow' + (c === focus ? ' on' : '') }, el('span', { className: 'sb-l', textContent: S.names[c] }), tr, el('span', { className: 'sb-v', textContent: fmt.int(k) }));
    r.title = 'Show only Judge ' + S.names[c] + '\'s opinions'; r.addEventListener('click', () => opSet({ judge: c, by: '' })); return r; }), { more: (k) => 'Show all ' + k + ' judges' });
  const au = el('div', { className: 'op-card op-au' });
  box.replaceChildren(el('header', { className: 'fd' }, el('div', { className: 'fd-eyebrow' }, el('span', { textContent: 'Finding' })), el('h2', { className: 'fd-finding', textContent: head })), stats,
    el('div', { className: 'op-viz' + (judges ? '' : ' one') }, au, judges ? el('div', { className: 'op-card' }, el('h3', { textContent: 'Opinions by judge' }), judges) : null));
  opCites(au, rows, settled);
}
// The authorities these opinions cite most (Dec. 22, 2026, in place of a chart of opinions by year): the legal
// standard set apart in one line (an authority cited in at least a fifth of the court's rulings on some kind of
// motion), then the rest ranked by the number of these opinions citing each, every row opening the opinions behind it.
function opCites(box, rows, settled) {
  if (!CITES) { box.replaceChildren(el('h3', { textContent: 'Authorities most often cited in these opinions' }), el('p', { className: 'cap', textContent: 'Reading the citations…' }));
    citesLoad().then((C) => { if (C && state.page === 'opinions' && box.isConnected) opCites(box, rows, settled); }); return; }
  const { list: every, read } = citeCounts(rows); const STD = citeStandard().all;
  const std = every.filter((e) => STD.has(e.i)); const list = every.filter((e) => !STD.has(e.i)); const top = list[0];
  const h = top ? `Beyond the legal standard, ${authName(CITES.auth[top.i])} is cited most often in these opinions: ${fmt.int(top.n)} of the ${fmt.int(read)} read.` : 'Authorities most often cited in these opinions';
  const rowsEl = top ? list.slice(0, 40).map((e, k) => authRow(e, read, k + 1, top.n)) : [];
  box.replaceChildren(...[el('h3', { textContent: settled ? h : 'Authorities most often cited in these opinions' }),
    stdLine(std.slice(0, 6), read, 'The legal standard:'),
    rowsEl.length ? drawer(rowsEl, { limit: 8, className: 'au', more: (n) => 'Show the ' + fmt.int(n) + ' most cited' }) : el('p', { className: 'cap', textContent: read ? 'These opinions do not cite an authority beyond the legal standard that the site can read.' : 'The text of these opinions has not been read.' }),
    el('p', { className: 'op-note' }, 'Each count is the number of these opinions citing the authority at least once. The legal standard is each authority cited in at least a fifth of the court\'s written rulings on one kind of motion. ', el('a', { href: 'methodology.html#authorities', textContent: 'How we count' }))].filter(Boolean));
}
// One reading card: the case, the judge, the outcome, the length, the ruling, and the passage.
function opCard(o, ftOn) {
  const S = state.stats; const href = opinionLink(o, linkKind(o));
  const title = el('a', { className: 'op-c-t', href, target: '_blank', rel: 'noopener noreferrer', textContent: o.title || o.case }); title.dataset.chip = 'case'; title.dataset.id = o.case;
  const passage = ftOn ? el('div', { className: 'op-c-p' }, el('span', { className: 'dim', textContent: 'Reading the opinion…' })) : null;
  if (passage) passage.dataset.ft = ftKey(o);
  // A result row (Dec. 21, 2026): date; title, case, and the ruling; judge; outcome and time from filing; length and links.
  return el('article', { className: 'op-r' },
    el('div', { className: 'op-r-d' }, el('b', { textContent: fmtShort(o.date) }), el('span', { textContent: o.date.slice(0, 4) })),
    el('div', { className: 'op-r-m' }, title,
      el('p', { className: 'op-r-e' }, el('a', { className: 'op-r-c', href: caseHref(o.case), textContent: o.case, title: 'Case page' }), el('span', { className: 'op-r-doc', textContent: ' · doc ' + o.doc + ' · ' }), o.event || 'Order'), passage),
    el('div', { className: 'op-r-j' }, S.names[o.judge] ? el('a', { href: judgeHref(o.judge), textContent: S.names[o.judge] }) : el('span', { className: 'dim', textContent: o.judge || '—' }), o.mj ? signedTag(o) : null),
    el('div', { className: 'op-r-o' }, outcomePill(o), o.days != null && o.days >= 0 ? el('span', { className: 'op-r-x', textContent: plural(o.days, 'day') + ' from filing' }) : null),
    el('div', { className: 'op-r-p' }, o.pages != null ? el('span', { className: 'op-r-x', textContent: o.pages ? plural(o.pages, 'page') : '' }) : null,
      el('a', { href, target: '_blank', rel: 'noopener noreferrer', textContent: linkKind(o) === 'pdf' ? 'PDF ↗' : 'Open ↗' }),
      state.editor ? el('a', { href: recordLink(o), target: '_blank', rel: 'noopener noreferrer', textContent: o.oc ? 'Correct' : 'Record' }) : null));
}
async function opFillPassages(box) {
  const token = FT.token; const re = ftPattern();
  await ftPool([...box.querySelectorAll('[data-ft]')], async (d) => {
    const text = await ftText(d.dataset.ft); if (token !== FT.token || !d.isConnected) return;
    const s = ftSnippet(text, re);
    d.replaceChildren(...(s ? [el('span', { className: 'ft-n', textContent: plural(s.n, 'match', 'matches') }), el('span', { className: 'ft-s' }, ...s.nodes)] : [el('span', { className: 'dim', textContent: text ? 'The words are in this opinion but not close together. Open the PDF to read the opinion.' : 'The text of this opinion is not on file.' })]));
  }, 5);
}
function opResults(rows, F, settled) {
  const box = opShell.res; const pages = Math.max(1, Math.ceil(rows.length / OP_PER));
  const pg = Math.min(state.opPage || 0, pages - 1); state.opPage = pg;
  const shown = rows.slice(pg * OP_PER, pg * OP_PER + OP_PER); const ftOn = !!F.text && FT.q === F.text && FT.state === 'ready';
  const to = (k) => () => { state.opPage = k; renderOpinions(); opShell.res.scrollIntoView({ block: 'start', behavior: 'smooth' }); };
  const pager = () => (pages > 1 ? el('nav', { className: 'op-pager', 'aria-label': 'Pages of results' },
    el('button', { type: 'button', textContent: '← Newer', disabled: pg === 0, onclick: to(pg - 1) }), el('span', { textContent: `${fmt.int(pg * OP_PER + 1)}–${fmt.int(pg * OP_PER + shown.length)} of ${fmt.int(rows.length)}` }),
    el('button', { type: 'button', textContent: 'Older →', disabled: pg >= pages - 1, onclick: to(pg + 1) })) : null);
  // The native call prints "null" for a missing pager, so the list drops it first.
  box.replaceChildren(...[el('div', { className: 'op-res-h' }, el('h2', { textContent: rows.length ? plural(rows.length, 'result') + ', newest first' : settled ? 'No results' : 'Searching…' }), pager()),
    el('div', { className: 'op-cards op-rows' }, el('div', { className: 'op-r op-r-h', ariaHidden: 'true' }, ...['Date', 'Opinion', 'Judge', 'Outcome', 'Length'].map((t) => el('span', { textContent: t }))), ...shown.map((o) => opCard(o, ftOn))), pager()].filter(Boolean));
  if (ftOn) opFillPassages(box);
}
function renderOpinions() {
  const S = state.stats; const F = state.f;
  document.title = 'Written opinions · EDLA Analyzer';
  const sh = opBuild();
  const boxVal = F.ask || F.text;
  if (document.activeElement !== sh.input && sh.input.value !== boxVal && (boxVal || !sh.input.value)) sh.input.value = boxVal;
  if (F.ask || F.text) state.opMode = F.ask ? 'ask' : 'words';
  opModeShow();
  if (F.ask) {
    opSentence();
    import('./research.js').then((m) => { if (state.page === 'opinions' && state.f.ask === F.ask) m.renderResearch(state.f); })
      .catch(() => { opShell.find.replaceChildren(el('p', { textContent: 'The research search could not be loaded. Reload the page.' })); });
    return;
  }
  // Full text: ask the index once per query; for a phrase, check the opinions the other filters keep, newest first.
  if (F.text && FT.q !== F.text) ftSearch(F.text);
  const ftPending = F.text && FT.q === F.text && FT.state === 'ready' && FT.phrases.length ? finderRows(F, true).filter((o) => !FT.checked.has(ftKey(o))) : [];
  if (ftPending.length && (!FT.checked.size || ftPending.length <= FT_PHRASE_ROUND)) ftCheckPhrases(ftPending);
  ftStatus(F, ftPending);
  opSentence();
  const settled = !F.text || (FT.q === F.text && FT.state !== 'loading' && !ftPending.length);
  const key = JSON.stringify(F); if (key !== state.opKey) { state.opKey = key; state.opPage = 0; }
  const rows = finderRows();
  opFinding(rows, F, settled);
  opResults(rows, F, settled);
}

export { finderRows, ftIndexed, ftLoadManifest, ftLookup, ftWords, opSet, renderOpinions };
