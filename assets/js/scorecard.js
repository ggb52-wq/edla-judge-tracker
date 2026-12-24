import { FEW, OUTCOMES, css, cssIn, el, fmt, fmtDate, fmtMonth, hashFor, inkOn, legendItem, linkKind, mcatLabel, opinionLink, plural, state, todayIso } from './shared.js';
import { cnFiltered, cnGen, cnGet, cnIndex } from './counsel.js';
import { caseHref } from './cases.js';
import { capShort } from './calendar.js';
import { drawer, infoPop, tabs } from './components.js';
import { downloadCsv } from './csv.js';
// The page's own styles: assets/scorecard.css, loaded here so the stamp on this module carries to the sheet.
cssIn(el('link', { rel: 'stylesheet', href: new URL('../scorecard.css' + new URL(import.meta.url).search, import.meta.url).href }));
// ------------------------------------------------------------ the counsel scorecard
// data/scorecard.json (scripts/scorecard.py, every update pass, added Dec. 23, 2026 at the owner's request): each motion
// a written opinion decides, with the party that moved and the court's outcome, and the counsel of record tied to the
// moving party and to the party opposing it on the ruling's date. Definition: methodology.html#scorecard.
// A result is the client's. Counsel for the moving party won a motion granted (with or without leave to amend) and lost
// a motion denied; counsel for the opposing party the reverse; a motion granted in part is split for both. Denied without
// prejudice, moot, mixed, and an outcome not read are not scored, and orders without a written opinion carry no outcome.
// Shown on Counsel home (a ranked board that follows the page's filters) and on each attorney's and firm's page.
const SC_RESULT = { granted: 'won', granted_leave: 'won', denied: 'lost', partial: 'split' };
const SC_FLIP = { won: 'lost', lost: 'won', split: 'split' };
const SC_RES = [['won', 'Won'], ['split', 'Split'], ['lost', 'Lost']];
const SC_ROLE = { m: 'Moving', o: 'Opposing' };
const SC_VAR = { won: '--o-granted', split: '--o-partial', lost: '--o-denied' };   // the outcome colors: a win blue, a split gray, a loss orange
const SC_HOW = { a: 'Counsel on a side whose every party the ruling names as a movant',
  p: 'Counsel for the party that moved, by the party the record names', s: 'Counsel for the only party on that side',
  f: 'The only firm on that side', e: 'Counsel who appear for every party on that side' };
const SC_MIN = 10;      // the fewest decided motions behind a place by share won
const SC_SHOW = 5; const SC_MAX = 25;
const scStr = (v) => (typeof v === 'string' ? v : v == null ? '' : String(v));

// The year in a case number: 2:22-cv is 2022, 2:99-cv 1999 (cnYear() in counsel.js).
const scYear = (yy) => { if (!/^\d\d$/.test(yy)) return 0; const y = 2000 + +yy; return y > +todayIso().slice(0, 4) + 1 ? y - 100 : y; };
const SC_FUNNEL = 'kind,judge,year,decided,scored,counsel,side,tied';
// The file, checked: motions with a case number, a scored outcome, and a side; ties to a motion on file; the coverage
// (coverage.funnel): every motion decided by written opinion, by motion type, judge, and year filed, through each stage.
function scBuild(d) {
  const ok = !!d && typeof d === 'object' && Array.isArray(d.motions) && Array.isArray(d.ties);
  const B = { none: !ok, updated: ok ? scStr(d.updated) : '', cov: ok && d.coverage && typeof d.coverage === 'object' ? d.coverage : {}, motions: [], ties: [], funnel: [], from: '' };
  if (!ok) return B;
  const fu = B.cov.funnel;
  if (fu && typeof fu === 'object' && Array.isArray(fu.fields) && fu.fields.join() === SC_FUNNEL && Array.isArray(fu.rows)) {
    B.from = /^\d{4}-\d\d-\d\d$/.test(scStr(fu.from)) ? fu.from : '';
    B.funnel = fu.rows.filter((r) => Array.isArray(r) && r.length === 8 && r.slice(3).every((v) => Number.isInteger(v) && v >= 0))
      .map((r) => ({ kind: Object.hasOwn(mcatLabel, scStr(r[0])) ? r[0] : 'othermotion', judge: scStr(r[1]), year: scYear(scStr(r[2])), c: r.slice(3) }));
  }
  B.motions = d.motions.map((m) => (Array.isArray(m) && /^\d:\d\d-[a-z]{2}-\d{3,5}$/.test(scStr(m[0])) ? {
    case: scStr(m[0]), doc: scStr(m[1]), motion: scStr(m[2]), date: /^\d{4}-\d\d-\d\d$/.test(scStr(m[3])) ? m[3] : '', judge: scStr(m[4]),
    kind: Object.hasOwn(mcatLabel, scStr(m[5])) ? m[5] : 'othermotion', oc: scStr(m[6]), side: m[7] === 'p' || m[7] === 'd' ? m[7] : '', movant: scStr(m[8]).slice(0, 120) } : null));
  d.ties.forEach((t) => {
    if (!Array.isArray(t)) return;
    const m = Number.isInteger(t[0]) ? B.motions[t[0]] : null; const r = m && Object.hasOwn(SC_RESULT, m.oc) ? SC_RESULT[m.oc] : '';
    const pn = scStr(t[1]); if (!r || !m.side || !pn) return;
    const role = t[3] === 'o' ? 'o' : 'm';
    B.ties.push({ m, pn, fn: scStr(t[2]), role, how: Object.hasOwn(SC_HOW, t[4]) ? t[4] : '', dated: t[5] === 1,
      side: role === 'm' ? m.side : m.side === 'p' ? 'd' : 'p', res: role === 'm' ? r : SC_FLIP[r] });
  });
  return B;
}
const scZero = () => ({ n: 0, won: 0, split: 0, lost: 0 });
// Counts of results: all, for the moving party (m), for the opposing party (o).
function scTally(list) {
  const t = { ...scZero(), m: scZero(), o: scZero() };
  list.forEach((x) => { t.n += 1; t[x.res] += 1; t[x.role].n += 1; t[x.role][x.res] += 1; });
  return t;
}
// Each attorney's (by 'pn') or firm's (by 'fn') motions, once each, with the attorneys tied (people). A firm with
// attorneys on both sides of one motion is left out of that motion.
function scGroup(ties, by) {
  const m = new Map();
  ties.forEach((t) => {
    const k = t[by]; if (!k) return; let g = m.get(k); if (!g) m.set(k, (g = new Map()));
    const o = g.get(t.m);
    if (!o) g.set(t.m, { ...t, people: new Set([t.pn]), hows: new Set([t.how]) });
    else { if (o.role !== t.role) o.both = true; if (t.dated) o.dated = true; o.people.add(t.pn); o.hows.add(t.how); }
  });
  return new Map([...m].map(([k, g]) => [k, [...g.values()].filter((x) => !x.both)]));
}
// The board: attorneys or firms by motions decided (sort 'n'), or by share won among those with SC_MIN or more ('share').
// role keeps motions for the moving ('m') or the opposing party ('o'); kind one motion type.
function scLeaders(ties, by, { role = '', kind = '', sort = 'n' } = {}) {
  const G = scGroup(kind ? ties.filter((t) => t.m.kind === kind) : ties, by);
  const L = [...G].map(([key, all]) => { const list = role ? all.filter((x) => x.role === role) : all;
    return { key, list, ...scTally(list), people: new Set(list.flatMap((x) => [...x.people])), latest: list.reduce((d, x) => (x.m.date > d ? x.m.date : d), '') }; }).filter((x) => x.n);
  if (sort === 'share') return L.filter((x) => x.n >= SC_MIN).sort((a, b) => b.won / b.n - a.won / a.n || b.n - a.n || a.key.localeCompare(b.key));
  return L.sort((a, b) => b.n - a.n || b.won - a.won || b.latest.localeCompare(a.latest) || a.key.localeCompare(b.key));
}
// Places with ties: an equal figure shares the place.
const scPlaces = (L, val) => { let p = 0; return L.map((x, i) => (i && val(x) === val(L[i - 1]) ? p : (p = i + 1))); };

// ---- loading: the file is read the first time a Counsel page needs it, and again after a newer run of the updater.
let SC = null; let scGen = -1; let scWait = null; let scFailed = false;
function scoreLoad() {
  if (SC && scGen === cnGen) return Promise.resolve(SC);
  if (!scWait) {
    const gen = cnGen;
    scWait = cnGet('scorecard').then((d) => { SC = scBuild(d); scFailed = false; }).catch(() => { scFailed = !SC; })
      .finally(() => { scGen = gen; scWait = null; }).then(() => SC);
  }
  return scWait;
}
// true when the file is on hand (an earlier copy serves while a newer one loads); otherwise starts the read and calls
// again() when it ends. A read that failed is tried again once a newer run of the updater is on the page (the file is
// absent until the first pass that builds it).
function scOnHand(again) {
  if ((!SC || scGen !== cnGen) && !(scFailed && scGen === cnGen)) { const had = !!SC; scoreLoad().then(() => { if (SC) again(); }); return had; }
  return !!SC;
}

// ---- shared pieces
const scOpsMemo = { S: null, m: null };
function scOp(m) {
  const S = state.stats; if (scOpsMemo.S !== S) { scOpsMemo.S = S; scOpsMemo.m = new Map((S.allOpinions || []).map((o) => [o.case + '|' + o.doc, o])); }
  return scOpsMemo.m.get(m.case + '|' + m.doc) || null;
}
const scTitle = (m, X, full) => { const o = scOp(m); const x = X && X.infoOf ? X.infoOf(m.case) : null; const t = (o && o.title) || (x && x.title) || m.case; return full ? t : capShort(t); };
const scLink = (m) => { const o = scOp(m); return o ? opinionLink(o, linkKind(o)) : caseHref(m.case); };
function scJudge(m) {
  const S = state.stats; const o = scOp(m); const D = state.data;
  if (o && o.mj) { const g = ((D.magistrates || {}).judges || []).find((j) => j.code === o.mj); return ['mj', 'Magistrate Judge ' + (g ? g.short || g.name : o.mj)]; }
  return S.names[m.judge] ? [m.judge, 'Judge ' + S.names[m.judge]] : ['', 'Judge not on file'];
}
const scKind = (k) => mcatLabel[k] || 'Other motions';
// The moving party as the opinion names it, tidied for a list: a word split at a hyphen joined ("Asante -Chioke"), a
// possessive and what follows it dropped ("EMSCO Sales, LLC's", "STI's request to stay"), a bare role in lower case.
function scMovant(name) {
  let t = scStr(name).replace(/\s+-(?=\S)|(?<=\S)-\s+/g, '-').replace(/\s+(?=[,;])/g, '').replace(/[\u2019']s\b.*$/, '').replace(/[\s,;:]+$/, '').trim();
  if (/^(?:the\s+)?(?:plaintiffs?|defendants?|movants?|petitioners?|respondents?)$/i.test(t)) t = 'the ' + t.replace(/^the\s+/i, '').toLowerCase();
  return t;
}
const scNoun = (k) => (k ? (k === 'othermotion' ? 'other motions' : scKind(k) + ' motions') : 'motions');
const scPeople = (X, pn) => { const a = X && X.persons ? X.persons.get(pn) : null; return a ? a.name : pn; };
const scFirm = (X, fn) => { const a = X && X.firms ? X.firms.get(fn) : null; return a ? a.name : fn; };

// A bar of results. scale: the bar's share of the full width (counts over the longest bar); 0 draws shares of 100%.
function scBar(t, { scale = 0, labels = false, cls = '' } = {}) {
  const bar = el('span', { className: 'sc-bar' + (cls ? ' ' + cls : '') + (!scale && t.n && t.n < FEW ? ' few' : '') });
  if (!t.n) { bar.classList.add('empty'); return bar; }
  SC_RES.forEach(([k, label]) => {
    const v = t[k]; if (!v) return;
    const s = el('i', { className: 'sc-' + k }); const share = v / t.n;
    s.style.width = (scale ? (v / scale) * 100 : share * 100) + '%';
    if (labels && !scale && t.n >= FEW && share >= 0.14) { s.textContent = fmt.pct0(share); s.style.color = inkOn(css(SC_VAR[k])); }
    s.dataset.tip = `${label}: ${fmt.int(v)} of ${plural(t.n, 'motion')} (${fmt.pct0(share)})` + (t.n < FEW ? `\nFewer than ${FEW} motions` : '');
    bar.append(s);
  });
  return bar;
}
// "17 11 14": won, split, lost, in the bar's colors.
const scRec = (t) => el('span', { className: 'sc-rec', title: `${fmt.int(t.won)} won, ${fmt.int(t.split)} split, ${fmt.int(t.lost)} lost` },
  el('b', { className: 'sc-won', textContent: fmt.int(t.won) }), el('b', { className: 'sc-split', textContent: fmt.int(t.split) }), el('b', { className: 'sc-lost', textContent: fmt.int(t.lost) }));
const scLegend = () => el('div', { className: 'jlegend sc-legend' }, ...SC_RES.map(([k, l]) => legendItem(`var(${SC_VAR[k]})`, l)));
function scInfo() {
  return infoPop([
    'Every motion a written opinion decides, scored for the client: counsel for the moving party won a motion granted, with or without leave to amend, and lost a motion denied; counsel for the opposing party the reverse. A motion granted in part is split for both. A denial without prejudice, a motion denied as moot, and a mixed ruling are not scored.',
    'The moving party is read from the ruling\u2019s docket text and the opinion\u2019s opening paragraphs. Counsel are tied to the moving or the opposing party from the counsel of record on file on the ruling\u2019s date.',
    'Orders without a written opinion do not carry an outcome on file and are not counted.',
    el('p', {}, el('a', { href: 'methodology.html#scorecard', textContent: 'How we count' }))], { label: 'About this record' });
}
const scHead = (eyebrow, finding, id, extra = []) => el('header', { className: 'fd cn-fd' },
  el('div', { className: 'fd-eyebrow' }, el('span', { textContent: eyebrow }), ...extra.filter(Boolean), scInfo()),
  el('h2', { className: 'fd-finding' + (/\.$/.test(finding) ? ' finding' : ''), id, textContent: finding }));
const scCsvBtn = () => el('button', { type: 'button', className: 'btn sm sc-csv', textContent: 'CSV', title: 'Every figure on this panel, as a spreadsheet', onclick: () => downloadCsv('sc') });
function scDatedSwitch(again) {
  const b = el('button', { type: 'button', className: 'sc-dated' + (scView.dated ? ' on' : ''), textContent: 'Dated appearances only',
    title: 'Only counsel whose appearance in the case is dated on or before the ruling: a docket entry, a signed filing, a party list, or a news report. Without it, counsel on a case list read later count as well.' });
  b.setAttribute('aria-pressed', String(scView.dated));
  b.addEventListener('click', () => { scView.dated = !scView.dated; again(); });
  return b;
}

// What the CSV button exports: the board's list or one attorney's or firm's motions.
const scView = { by: 'pn', role: '', kind: '', sort: 'n', dated: false, pick: '' };

// ---- coverage: every motion decided by written opinion under the board's motion type, judge, and year filed, through
// the stages on the way to the board, one bar per stage on one scale. The first four counts come from the updater's pass
// (coverage.funnel); the last, counsel tied, from the ties themselves, so it follows the Moving, Opposing, and dated
// switches. Definition: methodology.html#scorecard-coverage.
const SC_STAGES = [
  ['Decided by written opinion', ''],
  ['Granted, denied, or granted in part', 'denied without prejudice, denied as moot, mixed, or an outcome not read'],
  ['In a case with counsel on file', 'in cases whose counsel records on file do not name an attorney'],
  ['Moving party placed on a side', 'joint motions, the court\u2019s own motions, movants on neither side (an intervenor, a third party, a claimant in limitation), and rulings that do not name the movant'],
  ['Counsel tied', '']];
const SC_TIED = { '': ['Counsel tied', 'counsel of record', 'the moving or the opposing party'], m: ['Moving party\u2019s counsel tied', 'the moving party\u2019s counsel', 'the moving party'],
  o: ['Opposing counsel tied', 'opposing counsel', 'the opposing party'] };
function scFunnel() {
  const F = state.cn; const kind = scView.kind; const now = +todayIso().slice(0, 4);
  const yearOk = (y) => !F.year || (F.year === 'tracked' ? y >= 2022 && y <= now : String(y) === F.year);
  const inScope = (k, j, y) => (!kind || k === kind) && (!F.judge || j === F.judge) && yearOk(y);
  const c = [0, 0, 0, 0, 0];
  SC.funnel.forEach((r) => { if (inScope(r.kind, r.judge, r.year)) r.c.forEach((v, i) => { c[i] += v; }); });
  if (!c[0]) return null;
  c[4] = new Set(SC.ties.filter((t) => inScope(t.m.kind, t.m.judge, scYear(t.m.case.slice(2, 4))) && (!scView.role || t.role === scView.role)
    && (!scView.dated || t.dated)).map((t) => t.m)).size;
  const [lastLabel, who, party] = SC_TIED[scView.role] || SC_TIED[''];
  const yearTxt = F.year === 'tracked' ? 'since 2022' : F.year ? 'in ' + F.year : '';
  const jn = F.judge ? (state.stats.names || {})[F.judge] || F.judge : '';
  const scope = jn ? ` in Judge ${jn}\u2019s cases` + (yearTxt ? ' filed ' + yearTxt : '') : yearTxt ? ' in cases filed ' + yearTxt : '';
  // "since January 2022" goes without saying for cases filed since then
  const since = SC.from && (!F.year || (F.year !== 'tracked' && +F.year < +SC.from.slice(0, 4))) ? ' since ' + fmtMonth(SC.from.slice(0, 7)) : '';
  const finding = `Of the ${fmt.int(c[0])} ${scNoun(kind)} decided by written opinion${since}${scope}, the site ties ${who}${scView.dated ? ' by a dated appearance' : ''} to ${fmt.int(c[4])}.`;
  const rows = SC_STAGES.map(([label, out], i) => {
    const lbl = i === 4 ? lastLabel + (scView.dated ? ', dated' : '') : label;
    const why = i === 4 ? `counsel on file, without a record that ties a lawyer to ${party}` + (scView.dated ? ', or tied only through a case list read after the ruling' : '') : out;
    const n = c[i]; const lost = i ? c[i - 1] - n : 0;
    const bar = el('i'); bar.style.width = (n / c[0]) * 100 + '%';
    const r = el('div', { className: 'sc-fr' + (i === 4 ? ' last' : '') }, el('span', { className: 'sc-fl', textContent: lbl }), el('span', { className: 'sc-ft' }, bar),
      el('b', { className: 'sc-fn', textContent: fmt.int(n) }), el('span', { className: 'sc-fp', textContent: i ? fmt.pct0(n / c[0]) : '' }));
    r.setAttribute('role', 'listitem'); r.setAttribute('aria-label', `${lbl}: ${fmt.int(n)}`);
    r.dataset.tip = [`${lbl}: ${fmt.int(n)} of ${plural(c[0], 'motion')} decided (${fmt.pct0(n / c[0])})`, lost && why ? `${fmt.int(lost)} out: ${why}` : ''].filter(Boolean).join('\n');
    return r;
  });
  const list = el('div', { className: 'sc-fun-l' }, ...rows); list.setAttribute('role', 'list');
  return el('div', { className: 'sc-fun' }, el('p', { className: 'sc-fun-h finding', textContent: finding }), list);
}
let scNow = { what: '', by: 'pn', rows: [] };

// ---- Counsel home: attorneys or firms ranked on motions decided by written opinion. Follows the page's filters (side,
// judge, year filed, type of case, client, the search box): a motion counts when its attorney's record in the case passes.
function drawScoreBoard(box) {
  if (!box) return;
  const again = () => { if (state.page === 'counsel' && !state.cn.atty && !state.cn.firm && !state.cn.view) drawScoreBoard(box); };
  if (!scOnHand(again)) { box.hidden = false; box.replaceChildren(scHead('Motion record', 'Counsel on motions decided by written opinion', 'h-sc-board'), el('div', { className: 'pb' }, el('p', { className: 'status', textContent: scFailed ? 'The motion record did not load.' : 'Reading the motion record\u2026' }))); return; }
  const X = cnIndex(); if (!X || SC.none || !SC.ties.length) { box.hidden = true; return; }
  box.hidden = false;
  const F = state.cn; const isA = scView.by === 'pn'; const noun = isA ? 'attorney' : 'firm';
  const ok = new Set(cnFiltered(X).map((r) => r.case + '|' + r.pn));
  const base = SC.ties.filter((t) => ok.has(t.m.case + '|' + t.pn) && (!F.side || t.side === F.side) && (!scView.dated || t.dated));
  const kinds = [...new Set(base.map((t) => t.m))].reduce((m, x) => m.set(x.kind, (m.get(x.kind) || 0) + 1), new Map());
  if (scView.kind && !kinds.has(scView.kind)) scView.kind = '';
  const L = scLeaders(base, scView.by, scView).slice(0, SC_MAX);
  const share = scView.sort === 'share'; const val = share ? (x) => x.won / x.n : (x) => x.n;
  const roleW = { m: ' for the moving party', o: ' for the opposing party' }[scView.role] || '';
  const what = scNoun(scView.kind) + ' decided by written opinion';
  let head = 'Counsel on motions decided by written opinion';
  if (L.length && !share) {
    const top = L.filter((x) => x.n === L[0].n);
    if (L[0].n > 1 && top.length === 1) head = isA ? `${scPeople(X, L[0].key)} appears${roleW} on more ${what} than any other attorney: ${fmt.int(L[0].n)}.`
      : `Attorneys at ${scFirm(X, L[0].key)} appear${roleW} on more ${what} than any other firm: ${fmt.int(L[0].n)}.`;
  } else if (L.length) {
    const top = L.filter((x) => val(x) === val(L[0]));
    if (top.length === 1) head = `Among ${noun}s on ${fmt.int(SC_MIN)} or more ${what}${roleW}, ${isA ? 'the clients of ' + scPeople(X, L[0].key) : 'clients of ' + scFirm(X, L[0].key)} won the largest share: ${fmt.int(L[0].won)} of ${fmt.int(L[0].n)}.`;
  }
  const byTabs = tabs({ items: [['pn', 'Attorneys'], ['fn', 'Firms']], active: scView.by, label: 'List by', onChange: (k) => { scView.by = k; again(); } });
  const roleTabs = tabs({ items: [['', 'All'], ['m', 'Moving'], ['o', 'Opposing']], active: scView.role, label: 'Counsel for', onChange: (k) => { scView.role = k; again(); } });
  const sortTabs = tabs({ items: [['n', 'Most motions'], ['share', 'Share won']], active: scView.sort, label: 'Order by', onChange: (k) => { scView.sort = k; again(); } });
  const sel = el('select', { className: 'sc-kind', title: 'Motion type' }); sel.setAttribute('aria-label', 'Motion type');
  sel.append(new Option('All motion types', ''), ...[...kinds].sort((a, b) => b[1] - a[1]).map(([k, v]) => new Option(scKind(k) + ' (' + fmt.int(v) + ')', k)));
  sel.value = scView.kind; sel.addEventListener('change', () => { scView.kind = sel.value; again(); });
  const max = L.length ? d3.max(L, (x) => x.n) : 1; const pl = scPlaces(L, val);
  const row = (x, i) => {
    const name = isA ? scPeople(X, x.key) : scFirm(X, x.key);
    const firm = isA ? (X.persons.get(x.key) || {}).firm || '' : plural(x.people.size, 'attorney');
    const kc = [...x.list.reduce((m, y) => m.set(y.m.kind, (m.get(y.m.kind) || 0) + 1), new Map())].sort((a, b) => b[1] - a[1]).slice(0, 3);
    const a = el('a', { className: 'cn-lr sc-lr', href: hashFor('counsel', { cn: isA ? { atty: x.key } : { firm: x.key } }) },
      el('span', { className: 'cn-rk', textContent: String(pl[i]) }),
      el('span', { className: 'cn-nm' }, el('b', { textContent: name }), el('small', {}, scRec(x), firm ? ' \u00b7 ' + firm : '')),
      scBar(x, { scale: share ? 0 : max }), el('span', { className: 'cn-v', textContent: share ? fmt.pct0(x.won / x.n) : fmt.int(x.n) }));
    a.dataset.tip = [name, `${plural(x.n, 'motion')} decided by written opinion: ${fmt.int(x.won)} won, ${fmt.int(x.split)} split, ${fmt.int(x.lost)} lost`,
      x.m.n ? `For the moving party: ${fmt.int(x.m.n)} (${fmt.int(x.m.won)} won, ${fmt.int(x.m.split)} split, ${fmt.int(x.m.lost)} lost)` : '',
      x.o.n ? `For the opposing party: ${fmt.int(x.o.n)} (${fmt.int(x.o.won)} won, ${fmt.int(x.o.split)} split, ${fmt.int(x.o.lost)} lost)` : '',
      kc.map(([k, v]) => scKind(k) + ' ' + fmt.int(v)).join(' \u00b7 ')].filter(Boolean).join('\n');
    return a;
  };
  const list = L.length ? drawer(L.map(row), { limit: SC_SHOW, className: 'cn-lb sc-lb', more: (n) => 'Show the top ' + n })
    : el('p', { className: 'empty', textContent: share ? `Under these filters, every ${noun} has fewer than ${fmt.int(SC_MIN)} ${what}.` : `Under these filters, the counsel records do not tie any ${noun} to ${what}.` });
  scNow = { what: 'board', by: scView.by, rows: L, places: pl, X };
  box.replaceChildren(scHead('Motion record', head, 'h-sc-board', [scCsvBtn()]),
    el('div', { className: 'tc-sw sc-sw' }, byTabs.el, roleTabs.el, sel, sortTabs.el, scDatedSwitch(again), scLegend()),
    el('div', { className: 'pb' }, scFunnel(), list));
}

// ---- one attorney's or firm's page: the record as movant's and opponent's counsel, by motion type or judge, one
// square per motion, and the list. rows: the page's index rows for the attorney or firm after the page's filters.
// Returns the motions shown (for the written-opinions list beside it), [] when none.
function drawScoreDetail(box, { X, rows, key, by, name, isA, redraw }) {
  if (!box) return [];
  if (!scOnHand(redraw)) { box.hidden = false; box.replaceChildren(scHead('Motion record', 'Motion record', 'cn-h-sc'), el('div', { className: 'pb' }, el('p', { className: 'status', textContent: scFailed ? 'The motion record did not load.' : 'Reading the motion record\u2026' }))); return []; }
  if (SC.none) { box.hidden = true; return []; }
  const F = state.cn; const again = () => drawScoreDetail(box, { X, rows, key, by, name, isA, redraw });
  const ok = new Set(rows.map((r) => r.case + '|' + r.pn));
  const mine = SC.ties.filter((t) => t[by] === key && ok.has(t.m.case + '|' + t.pn) && (!F.side || t.side === F.side));
  const every = scGroup(mine, by).get(key) || [];
  if (!every.length) { box.hidden = true; return []; }
  box.hidden = false;
  const all = (scView.dated ? scGroup(mine.filter((t) => t.dated), by).get(key) || [] : every)
    .sort((a, b) => b.m.date.localeCompare(a.m.date) || b.m.case.localeCompare(a.m.case) || +b.m.doc - +a.m.doc || +b.m.motion - +a.m.motion);
  const t = scTally(all);
  const who = isA ? `${name}\u2019s clients` : `Clients of ${name}`;
  const head = t.n ? `${who} won ${fmt.int(t.won)} and lost ${fmt.int(t.lost)} of ${plural(t.n, 'motion')} decided by written opinion` + (t.split ? `; ${fmt.int(t.split)} ${t.split === 1 ? 'was' : 'were'} granted in part.` : '.') : 'Motion record';
  // The record: all motions, for the moving party, for the opposing party.
  const recRow = (label, x) => el('div', { className: 'sc-rr' + (x.n ? '' : ' none') }, el('span', { className: 'sc-rl' }, el('b', { textContent: label }), el('small', { textContent: plural(x.n, 'motion') })),
    scBar(x, { labels: true, cls: 'tall' }), x.n ? scRec(x) : el('span', { className: 'sc-rec dim', textContent: '\u2014' }));
  const rec = el('div', { className: 'sc-recs' }, recRow('All motions', t), recRow('Moving', t.m), recRow('Opposing', t.o));
  // One square per motion, oldest first, in two lanes.
  const unit = (x) => { const m = x.m; const [, jn] = scJudge(m);
    const a = el('a', { className: 'sc-sq sc-' + x.res + (x.dated ? '' : ' und'), href: scLink(m), target: '_blank', rel: 'noopener noreferrer' });
    a.setAttribute('aria-label', `${fmtDate(m.date)}, ${scTitle(m, X)}: ${SC_RES.find(([k]) => k === x.res)[1]}`);
    a.dataset.tip = [scTitle(m, X), `${fmtDate(m.date)} \u00b7 ${jn}`, `${scKind(m.kind)}: ${OUTCOMES[m.oc] || m.oc}`, `${SC_ROLE[x.role]}: ${SC_RES.find(([k]) => k === x.res)[1].toLowerCase()}`,
      x.dated ? '' : 'Counsel from a case list read after the ruling'].filter(Boolean).join('\n');
    return a; };
  const asc = all.slice().reverse();
  const lanes = el('div', { className: 'sc-lanes' }, ...['m', 'o'].map((r) => { const L = asc.filter((x) => x.role === r);
    return el('div', { className: 'sc-lane' }, el('span', { className: 'sc-lh', textContent: SC_ROLE[r] }), L.length ? el('div', { className: 'sc-u' }, ...L.map(unit)) : el('span', { className: 'dim sc-u0', textContent: '\u2014' })); }),
  asc.length ? el('div', { className: 'sc-span dim', textContent: asc[0].m.date.slice(0, 4) === asc[asc.length - 1].m.date.slice(0, 4) ? asc[0].m.date.slice(0, 4) : asc[0].m.date.slice(0, 4) + '\u2013' + asc[asc.length - 1].m.date.slice(0, 4) }) : null);
  // By motion type or by judge: one row per group, the moving and the opposing record on one scale; a row picks the list.
  const dim = scView.dim || 'kind';
  // A magistrate judge's rulings group under "Magistrate judges" together: the owner's Nov. 2026 rule gives one magistrate
  // judge counts and case lists only, and the list below names the magistrate judge beside each ruling.
  const keyOf = dim === 'judge' ? (x) => { const [k, jn] = scJudge(x.m); return k === 'mj' ? 'Magistrate judges' : jn; } : (x) => x.m.kind;
  const labelOf = dim === 'judge' ? (k) => k : scKind;
  const groups = [...all.reduce((m, x) => { const k = keyOf(x); const g = m.get(k) || []; g.push(x); return m.set(k, g); }, new Map())]
    .map(([k, L]) => ({ k, L, t: scTally(L) })).sort((a, b) => b.t.n - a.t.n || labelOf(a.k).localeCompare(labelOf(b.k)));
  const gmax = d3.max(groups, (g) => Math.max(g.t.m.n, g.t.o.n)) || 1;
  const pick = scView.pick && groups.some((g) => dim + ':' + g.k === scView.pick) ? scView.pick : '';
  const grow = (g) => { const on = pick === dim + ':' + g.k;
    const b = el('button', { type: 'button', className: 'sc-g' + (on ? ' on' : ''), title: on ? 'Show every motion' : 'List these motions' },
      el('span', { className: 'sc-gl', textContent: labelOf(g.k) }),
      ...['m', 'o'].map((r) => el('span', { className: 'sc-gc' }, g.t[r].n ? scBar(g.t[r], { scale: gmax }) : el('span'), el('small', { textContent: g.t[r].n ? fmt.int(g.t[r].n) : '' }))));
    b.addEventListener('click', () => { scView.pick = on ? '' : dim + ':' + g.k; again(); });
    return b; };
  const scColHead = () => { const h = el('div', { className: 'sc-g sc-gh' }, el('span'), el('span', { textContent: 'Moving' }), el('span', { textContent: 'Opposing' })); h.setAttribute('aria-hidden', 'true'); return h; };
  const dimTabs = tabs({ items: [['kind', 'By motion type'], ['judge', 'By judge']], active: dim, label: 'Group by', onChange: (k) => { scView.dim = k; scView.pick = ''; again(); } });
  const mult = el('div', { className: 'sc-mult' }, el('div', { className: 'sc-mh' }, dimTabs.el),
    scColHead(), ...groups.map(grow));
  // The list, newest first.
  const shown = pick ? all.filter((x) => dim + ':' + keyOf(x) === pick) : all;
  const item = (x) => { const m = x.m; const [, jn] = scJudge(m); const lbl = SC_RES.find(([k]) => k === x.res)[1];
    const ppl = isA ? '' : [...x.people].map((p) => scPeople(X, p)).slice(0, 3).join(', ') + (x.people.size > 3 ? ' and ' + fmt.int(x.people.size - 3) + ' more' : '');
    const res = el('span', { className: 'sc-res sc-' + x.res, textContent: lbl });
    res.dataset.tip = [[...x.hows].map((h) => SC_HOW[h]).filter(Boolean)[0] || '', x.dated ? 'Appearance dated on or before the ruling' : 'Counsel from a case list read after the ruling; the list does not date the appearance'].filter(Boolean).join('\n');
    return el('li', { className: 'sc-it' + (x.dated ? '' : ' und') },
      el('span', { className: 'sc-d', textContent: fmtDate(m.date) }),
      el('span', { className: 'sc-b' }, el('a', { href: caseHref(m.case), textContent: scTitle(m, X) }),
        el('small', { textContent: [scKind(m.kind), jn, (x.role === 'm' ? 'for the movant' : 'against the movant') + (scMovant(m.movant) ? ', ' + scMovant(m.movant) : ''), ppl].filter(Boolean).join(' \u00b7 ') })),
      el('span', { className: 'sc-oc', textContent: OUTCOMES[m.oc] || '' }), res,
      el('a', { className: 'cn-op-pdf', href: scLink(m), target: '_blank', rel: 'noopener noreferrer', textContent: 'Ruling \u2197' }));
  };
  const list = shown.length ? drawer(shown.map(item), { limit: 8, className: 'sc-its', more: (k) => 'Show all ' + fmt.int(k) + ' motions' })
    : el('p', { className: 'empty', textContent: 'Under these filters, none of these motions has counsel with a dated appearance.' });
  scNow = { what: 'detail', by, key, rows: all, X, name };
  box.replaceChildren(scHead('Motion record', head, 'cn-h-sc', [el('span', { className: 'count', textContent: plural(t.n, 'motion') }), scCsvBtn()]),
    el('div', { className: 'pb' },
      el('div', { className: 'sc-top' }, el('div', {}, rec, lanes), mult),
      el('div', { className: 'sc-sw sc-sw2' }, scLegend(), scDatedSwitch(again), pick ? el('button', { type: 'button', className: 'linklike', textContent: 'Show every motion', onclick: () => { scView.pick = ''; again(); } }) : null),
      list));
  return every;
}
// {case|doc: [results]} for the written-opinions list on the same page.
const scByRuling = (list) => list.reduce((m, x) => { const k = x.m.case + '|' + x.m.doc; const a = m.get(k) || []; a.push(x); return m.set(k, a); }, new Map());

// ---- CSV: the board's list, or every motion on the attorney's or firm's page.
function scCsv() {
  const N = scNow; const X = N.X;
  if (N.what === 'detail') {
    return [['Date', 'Case', 'Case name', 'Ruling doc', 'Motion doc', 'Motion type', 'Judge', 'Outcome', 'Moving side', 'Moving party', 'Counsel for', 'Result for the client', 'Tied by', 'Appearance dated on or before the ruling', 'Attorneys', 'Ruling link'],
      ...N.rows.map((x) => { const m = x.m; return [m.date, m.case, scTitle(m, X, true), m.doc, m.motion, scKind(m.kind), scJudge(m)[1], OUTCOMES[m.oc] || m.oc, m.side === 'p' ? 'Plaintiff' : 'Defendant', scMovant(m.movant),
        x.role === 'm' ? 'Moving party' : 'Opposing party', SC_RES.find(([k]) => k === x.res)[1], [...x.hows].map((h) => SC_HOW[h]).filter(Boolean).join('; '), x.dated ? 'yes' : 'no',
        [...x.people].map((p) => scPeople(X, p)).join('; '), scLink(m)]; })];
  }
  const isA = N.by === 'pn';
  return [['Place', isA ? 'Attorney' : 'Firm', isA ? 'Firm' : 'Attorneys', 'Motions', 'Won', 'Split', 'Lost', 'Moving: motions', 'Moving: won', 'Moving: split', 'Moving: lost', 'Opposing: motions', 'Opposing: won', 'Opposing: split', 'Opposing: lost', 'Latest ruling'],
    ...(N.rows || []).map((x, i) => [(N.places || [])[i] || i + 1, isA ? scPeople(X, x.key) : scFirm(X, x.key), isA ? (X.persons.get(x.key) || {}).firm || '' : x.people.size,
      x.n, x.won, x.split, x.lost, x.m.n, x.m.won, x.m.split, x.m.lost, x.o.n, x.o.won, x.o.split, x.o.lost, x.latest])];
}

export { SC_RES, drawScoreBoard, drawScoreDetail, scByRuling, scCsv, scoreLoad };
