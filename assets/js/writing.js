// Citations and readability (Dec. 29, 2026): #citations, which judges' rulings the court's own written opinions cite
// most, each judge's most cited rulings, who cites whom; and #citations?tab=read, the readability of each judge's
// opinions by four formulas. Data: data/court_cites.json (scripts/court_cites.py) and data/readability.json
// (scripts/readability.py), both loaded the first time the page opens. Definitions: methodology.html#court-cites and
// #readability. Blue is the judge picked, gray the court; amber marks interface state only.
import { $, cssIn, el, fmt, fmtDate, hashFor, judgeHref, magData, median, plural, state, writeHash } from './shared.js';
import { findingHead, infoPop } from './components.js';
import { magOf } from './magistrates.js';
import { caseHref } from './cases.js';

cssIn(el('link', { rel: 'stylesheet', href: new URL('../writing.css' + new URL(import.meta.url).search, import.meta.url).href }));

// ------------------------------------------------------------ data
// Deepwater Horizon is left out of every figure on the page (Grant, Dec. 29, 2026: the B3 bundle's rulings cite one
// another by the hundred): citing opinions in oil-spill cases (court_cites.json `dwh`), rulings marked dwh, and those
// opinions' readability.
let CC = null; let RD = null; let PTS = null; let DWH = new Set(); let wait = null; let ptsWait = null;
const getJson = (n) => fetch('data/' + n + '.json', { cache: 'no-cache' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
function wrLoad() {
  if (!wait) {
    wait = Promise.all([getJson('court_cites'), getJson('readability')]).then(([c, r]) => {
      CC = c && Array.isArray(c.rulings) && c.cites ? c : { rulings: [], cites: {}, dwh: [], missing: true };
      RD = r && r.ops ? r : { ops: {}, missing: true };
      DWH = new Set(CC.dwh || []);
    });
  }
  return wait;
}
// The sentence each citing opinion cites a ruling for (data/court_cites_pts.json, scripts/cite_points.py): loaded
// after the counts, about 1 MB compressed; the rulings list redraws when it arrives.
function ptsLoad() {
  if (!ptsWait) ptsWait = getJson('court_cites_pts').then((d) => { PTS = d && d.pts ? d.pts : {}; });
  return ptsWait;
}
const ptOf = (p) => (PTS && PTS[p.o.case + '|' + p.o.doc] || {})[p.i] || null;
// The point a ruling is cited for: among the citing opinions' sentences, the one that shares the most words with the
// others (a sentence about the case before the court gives way to one stating a rule), the newest on a tie.
const STOP = new Set('the and for that this with from are was were has have not any may must under which such their its his her into than then also been being who whom whose when where what there these those other only upon can could would should shall will does did court courts'.split(' '));
const bag = (t) => new Set((t.toLowerCase().match(/[a-z]{3,}/g) || []).filter((w) => !STOP.has(w)));
function pointFor(L) {
  const c = L.map((p) => { const v = ptOf(p); return v && (v[0] || v[1]) ? { p, s: v[0], x: v[1], spec: v[2], b: bag(v[0] + ' ' + v[1]) } : null; }).filter(Boolean);
  if (!c.length) return null;
  const rule = c.filter((z) => z.s && !z.spec); const pool = rule.length ? rule : c;
  const sim = (a, b) => { let n = 0; a.forEach((w) => { if (b.has(w)) n += 1; }); return n / Math.max(1, a.size + b.size - n); };
  let best = null; let top = -1;
  // a sentence that carries citations of its own (it describes another case) gives way to one that states the point
  const CITED = /\d{4} WL \d|\d F\. ?(?:Supp|\d)|\d U\.S\. \d|So\. ?\d?d? \d/;
  pool.forEach((z) => { let v = 0; c.forEach((y) => { if (y !== z) v += sim(z.b, y.b); }); if (CITED.test(z.s)) v *= 0.5; if (v > top + 1e-9 || (Math.abs(v - top) < 1e-9 && z.p.o.date > best.p.o.date)) { top = v; best = z; } });
  return { ...best, of: c.length };
}
function pointLine(z, cls) {
  if (!z) return null;
  const kids = [];
  if (z.s) kids.push(/^[“"‘]/.test(z.s) ? el('span', { textContent: z.s }) : el('q', { textContent: z.s }));
  if (z.x) kids.push(el('span', { className: 'wr-px', textContent: (z.s ? ' ' : '') + '(' + z.x + ')' }));
  return el('p', { className: cls || 'wr-pt' }, ...kids);
}

// The four formulas, from [chars, sentences, words, syllables, polysyllables, complex words] (scores() in
// scripts/readability.py, the reference). hi: a higher figure reads harder.
const MEASURES = [
  ['fre', 'Flesch reading ease', (s, w, sy) => 206.835 - 1.015 * w / s - 84.6 * sy / w, false],
  ['fk', 'Flesch-Kincaid grade', (s, w, sy) => 0.39 * w / s + 11.8 * sy / w - 15.59, true],
  ['smog', 'SMOG grade', (s, w, sy, p) => 1.0430 * Math.sqrt(p * 30 / s) + 3.1291, true],
  ['fog', 'Gunning Fog index', (s, w, sy, p, cx) => 0.4 * (w / s + 100 * cx / w), true],
];
const MEASURE = Object.fromEntries(MEASURES.map((m) => [m[0], m]));
// SMOG is defined on 30 sentences; an opinion with fewer, or fewer than MIN_WORDS words of its own prose, is not scored.
const MIN_SENT = 30; const MIN_WORDS = 500;
const scoreOf = (k, c) => MEASURE[k][2](c[1], c[2], c[3], c[4], c[5]);

// Every opinion on file by case|doc, with its signer: a magistrate judge's ruling, a report and recommendation
// included, is the magistrate judge's (data/magistrates.json `opinions`; compute()'s `mj` marks orders only).
let IDX = null; let IDX_OF = null;
function opIndex() {
  if (IDX && IDX_OF === state.stats.allOpinions) return IDX;
  const signed = new Map((magData().opinions || []).map((r) => [r.case + '|' + r.doc, r.mj]));
  IDX = new Map(); IDX_OF = state.stats.allOpinions;
  state.stats.allOpinions.forEach((o) => { const k = o.case + '|' + o.doc; IDX.set(k, { ...o, signer: signed.get(k) || o.mj || o.judge }); });
  return IDX;
}
const signerOf = (o) => o.signer;
// Who a code names, and which group it is in: d district judge on the site, m magistrate judge, f a judge of this
// court the site's rosters do not hold (the court_cites.json signer is then a surname).
function who(code) {
  const S = state.stats;
  if (S.names[code]) return { g: 'd', name: S.names[code], href: judgeHref(code) };
  const m = magOf(code);
  if (m) return { g: m.former ? 'f' : 'm', name: m.short, href: m.former ? '' : '#magistrate/' + code };
  return { g: 'f', name: code, href: '' };
}
const whoName = (code) => 'Judge ' + who(code).name;
const GROUPS = [['d', 'District judges'], ['m', 'Magistrate judges'], ['f', 'Former judges']];

// ------------------------------------------------------------ citations
// The citation pairs the filters keep: one per citing opinion and ruling cited. A pair is [citing opinion, ruling].
function pairs() {
  const c = state.cit; const ops = opIndex(); const R = CC.rulings; const dwh = new Set(CC.dwh || []);
  const out = [];
  Object.entries(CC.cites).forEach(([k, ids]) => {
    const o = ops.get(k); if (!o) return;
    if (dwh.has(k)) return;
    const from = signerOf(o);
    ids.forEach((i) => {
      const r = R[i]; if (!r) return;
      if (r[8]) return;
      if (c.by !== 'all' && r[6] && r[6] === from) return;   // a judge citing the judge's own ruling
      out.push({ o, from, r, i });
    });
  });
  return out;
}
const rulingName = (r) => r[2] || r[1];
function rulingLink(r, ops) {
  const o = r[5] ? ops.get(r[0]) : null;
  if (o && o.pdf) return { href: o.pdf, ext: true };
  if (r[4]) return { href: caseHref(r[4]), ext: false };
  return null;
}
function citeOf(r) { return r[1] + (r[3] ? ' (' + (r[3].length === 10 ? fmtDate(r[3]) : r[3]) + ')' : ''); }

function drawCited(box) {
  const c = state.cit; const P = pairs(); const ops = opIndex();
  const all = P.length; const credited = P.filter((p) => p.r[6]);
  const byJ = new Map();
  credited.forEach((p) => { const j = p.r[6]; if (!byJ.has(j)) byJ.set(j, []); byJ.get(j).push(p); });
  const items = [...byJ.entries()].map(([j, L]) => ({ j, w: who(j), L, n: L.length, rulings: new Set(L.map((p) => p.i)).size }))
    .filter((x) => x.w.g === c.group).sort((a, b) => b.n - a.n || a.w.name.localeCompare(b.w.name));
  const pick = items.find((x) => x.j === c.judge) || null;
  const lead = items[0];
  const since = fmtDate(state.stats.since.opinions);
  const finding = lead ? [`Since ${since}, the court's written opinions cite Judge ${lead.w.name}'s rulings `, el('b', { textContent: fmt.int(lead.n) }),
    ` times${c.by === 'all' ? '' : ' outside the judge\'s own opinions'}, more than any other ${c.group === 'd' ? 'district judge' : c.group === 'm' ? 'magistrate judge' : 'former judge'}'s.`]
    : 'The citations are not on file yet.';
  const notCredited = all - credited.length;
  box.append(findingHead({ eyebrow: 'Most cited judges', finding, level: 2, info: [
    'A citation is one written opinion of this court citing one ruling of this court (a Westlaw or F. Supp. citation to the E.D. La.). An opinion counts a ruling once, however often it cites it. A ruling cited in its own case is not counted. Deepwater Horizon opinions and rulings are left out: the B3 rulings cite one another by the hundred.',
    `A ruling is credited to the judge who signed it: by its docket number and date when the ruling is on file (${fmt.int(P.filter((p) => p.r[7] === 'o').length)} citations here), else by the judge the citing opinion names, "(Vance, J.)" (${fmt.int(P.filter((p) => p.r[7] === 'p').length)}). ${fmt.int(notCredited)} citations, mostly to rulings issued before 2022, name no judge and are not credited.`,
    el('a', { href: 'methodology.html#court-cites', textContent: 'How we count' })] }));

  box.append(controls([
    ['group', GROUPS],
    ['by', [['others', 'Cited by other judges'], ['all', 'Own citations too']]],
  ]));

  const grid = el('div', { className: 'wr-grid' });
  // Rank bars: citations by judge, the rulings cited beside the count.
  const top = Math.max(1, ...items.map((x) => x.n)); const med = items.length ? median(items.map((x) => x.n)) : 0;
  const bars = el('div', { className: 'wr-rbs' }, ...items.map((x, i) => {
    const b = el('button', { type: 'button', className: 'wr-rb' + (x.j === c.judge ? ' me' : ''), title: 'List Judge ' + x.w.name + '\'s most cited rulings' });
    const track = el('span', { className: 'wr-track' }, el('span', { className: 'wr-fill', style: `width:${Math.max(1, 100 * x.n / top)}%` }), el('span', { className: 'wr-med', style: `left:${100 * med / top}%` }));
    b.append(el('span', { className: 'wr-r', textContent: String(i + 1) }), el('span', { className: 'wr-n', textContent: x.w.name }), track,
      el('span', { className: 'wr-v' }, el('b', { textContent: fmt.int(x.n) }), ' · ' + plural(x.rulings, 'ruling')));
    b.onclick = () => recit({ judge: x.j === c.judge ? '' : x.j });
    return b;
  }));
  grid.append(panel('Citations by judge', [bars, el('div', { className: 'wr-key' }, el('span', { className: 'k-med' }, el('i'), 'Median judge ' + fmt.int(med)),
    el('span', {}, 'Citations, then distinct rulings cited'))], { wide: false }));

  // Who cites whom: district judges only, citing judge down the side, cited judge across.
  if (c.group === 'd') grid.append(panel('Who cites whom', matrix(credited), { info: 'Each cell counts the citations by the row judge\'s written opinions to the column judge\'s rulings. A cell lists them.' }));

  box.append(grid);
  // Most cited rulings: the judge picked, else the whole court.
  const scope = pick ? pick.L : credited.filter((p) => who(p.r[6]).g === c.group);
  box.append(rulingsPanel(pick, scope, ops));
}

function matrix(credited) {
  const S = state.stats; const codes = state.data.judges.map((j) => j.code).sort((a, b) => S.names[a].localeCompare(S.names[b]));
  const cell = new Map(); let max = 1;
  credited.forEach((p) => { if (!S.names[p.from] || !S.names[p.r[6]]) return; const k = p.from + '>' + p.r[6]; if (!cell.has(k)) cell.set(k, []); cell.get(k).push(p); max = Math.max(max, cell.get(k).length); });
  const shade = d3.interpolateRgb(getComputedStyle(document.documentElement).getPropertyValue('--panel').trim() || '#fff', getComputedStyle(document.documentElement).getPropertyValue('--judge').trim() || '#2463b5');
  const g = el('div', { className: 'wr-mx', style: `grid-template-columns: 74px repeat(${codes.length}, minmax(0, 1fr))` });
  g.append(el('span', { className: 'wr-mx-c', textContent: 'Cites →' }), ...codes.map((c) => el('span', { className: 'wr-mx-h', textContent: S.names[c], title: 'Judge ' + S.names[c] + '\'s rulings' })));
  codes.forEach((from) => {
    g.append(el('span', { className: 'wr-mx-r', textContent: S.names[from], title: 'Opinions by Judge ' + S.names[from] }));
    codes.forEach((to) => {
      const L = cell.get(from + '>' + to) || [];
      const b = el('button', { type: 'button', className: 'wr-mx-x' + (from === to ? ' self' : ''), title: `Judge ${S.names[from]} cites Judge ${S.names[to]}: ${fmt.int(L.length)}` });
      if (L.length) { const t = Math.sqrt(L.length / max); b.style.background = shade(0.08 + 0.85 * t); b.style.color = t > 0.55 ? '#fff' : ''; b.textContent = L.length >= 10 || codes.length < 12 ? fmt.int(L.length) : ''; }
      b.onclick = () => { if (!L.length) return; showList(`Judge ${S.names[from]}'s opinions citing Judge ${S.names[to]}'s rulings`, L); };
      g.append(b);
    });
  });
  return g;
}

// The rulings in `scope`, most cited first, each with a bar of its citations and the citing judges.
let rulLimit = 25;
function rulingsPanel(pick, scope, ops) {
  const by = new Map();
  scope.forEach((p) => { if (!by.has(p.i)) by.set(p.i, []); by.get(p.i).push(p); });
  const rows = [...by.entries()].map(([i, L]) => ({ r: CC.rulings[i], L, judges: new Set(L.map((p) => p.from)).size })).sort((a, b) => b.L.length - a.L.length || (b.r[3] || '').localeCompare(a.r[3] || ''));
  const top = Math.max(1, ...rows.map((x) => x.L.length));
  const head = pick ? `Judge ${pick.w.name}'s most cited rulings` : 'Most cited rulings of the court';
  const sub = rows.length ? `${fmt.int(rows.length)} rulings cited ${fmt.int(scope.length)} times. ${pick ? 'The most cited, ' + rulingName(rows[0].r) + ', is cited in ' + plural(rows[0].L.length, 'opinion') + ' by ' + plural(rows[0].judges, 'judge') + '.' : ''}` : '';
  const list = el('ol', { className: 'wr-rul' }, ...rows.slice(0, rulLimit).map((x, k) => {
    const lk = rulingLink(x.r, ops);
    const name = lk ? el('a', { href: lk.href, textContent: rulingName(x.r), ...(lk.ext ? { target: '_blank', rel: 'noopener' } : {}) }) : el('span', { textContent: rulingName(x.r) });
    const meta = el('span', { className: 'wr-meta', textContent: citeOf(x.r) + (pick ? '' : ' · ' + who(x.r[6]).name) + (x.r[7] === 'p' ? ' · judge named by the citing opinion' : '') });
    const z = PTS ? pointFor(x.L) : null;
    const pt = z ? el('div', { className: 'wr-ptb' }, el('span', { className: 'wr-pl', textContent: 'Cited for' }), pointLine(z),
      el('span', { className: 'wr-meta', textContent: '— ' + whoName(z.p.from) + ', ' + (z.p.o.title || z.p.o.case) + ', ' + fmtDate(z.p.o.date) })) : null;
    const cnt = el('button', { type: 'button', className: 'wr-cnt', title: 'List the citing opinions' },
      el('span', { className: 'wr-track' }, el('span', { className: 'wr-fill' + (pick ? ' me' : ''), style: `width:${Math.max(2, 100 * x.L.length / top)}%` })),
      el('span', { className: 'wr-v' }, el('b', { textContent: fmt.int(x.L.length) }), ' · ' + plural(x.judges, 'judge')));
    cnt.onclick = () => showList('Opinions citing ' + rulingName(x.r) + ', with the sentence each cites it for', x.L);
    return el('li', {}, el('span', { className: 'wr-r', textContent: String(k + 1) }), el('div', { className: 'wr-t' }, name, meta, pt), cnt);
  }));
  const more = rows.length > rulLimit ? el('button', { type: 'button', className: 'drawer-more', textContent: 'Show ' + fmt.int(Math.min(100, rows.length - rulLimit)) + ' more' }) : null;
  if (more) more.onclick = () => { rulLimit += 100; renderCitations(); };
  return panel(head, [sub ? el('p', { className: 'wr-sub', textContent: sub }) : null, list, more, el('div', { id: 'wr-list' })], { wide: true, id: 'wr-rulings' });
}

// The citing opinions behind a count, newest first.
function showList(title, L) {
  const box = $('wr-list'); if (!box) return;
  const S = state.stats;
  const rows = L.slice().sort((a, b) => b.o.date.localeCompare(a.o.date));
  box.replaceChildren(el('div', { className: 'wr-lh' }, el('h4', { textContent: title + ' (' + fmt.int(rows.length) + ')' }),
    el('button', { type: 'button', className: 'wr-x', textContent: 'Close', onclick: () => box.replaceChildren() })),
  el('ul', { className: 'wr-ops' }, ...rows.slice(0, 400).map((p) => el('li', {},
    el('span', { className: 'wr-d', textContent: fmtDate(p.o.date) }),
    el('span', { className: 'wr-j', textContent: whoName(p.from).replace(/^Judge /, '') }),
    p.o.pdf ? el('a', { href: p.o.pdf, target: '_blank', rel: 'noopener', textContent: p.o.title || p.o.case }) : el('a', { href: caseHref(p.o.case), textContent: p.o.title || p.o.case }),
    el('span', { className: 'wr-meta', textContent: 'cites ' + rulingName(p.r) + ', ' + p.r[1] }),
    pointLine(ptOf(p) && (ptOf(p)[0] || ptOf(p)[1]) ? { s: ptOf(p)[0], x: ptOf(p)[1] } : null, 'wr-pt sm')))));
  box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

// ------------------------------------------------------------ readability
function readRows() {
  const c = state.cit; const out = [];
  opIndex().forEach((o, k) => {
    const v = RD.ops[k]; if (!v || v[1] < MIN_SENT || v[2] < MIN_WORDS || DWH.has(k)) return;
    if (c.year && o.date.slice(0, 4) !== c.year) return;
    const j = signerOf(o); const w = who(j); if (w.g !== c.group || (w.g === 'd' && (!state.stats.names[j] || o.rr))) return;   // a report and recommendation is a magistrate judge's writing
    out.push({ o, j, c: v, s: scoreOf(c.measure, v), wps: v[2] / v[1] });
  });
  return out;
}
function drawRead(box) {
  const c = state.cit; const M = MEASURE[c.measure]; const hi = M[3];
  const rows = readRows();
  const byJ = new Map(); rows.forEach((x) => { if (!byJ.has(x.j)) byJ.set(x.j, []); byJ.get(x.j).push(x); });
  const items = [...byJ.entries()].map(([j, L]) => ({ j, w: who(j), L, med: median(L.map((x) => x.s)) })).filter((x) => x.L.length >= 5)
    .sort((a, b) => (hi ? a.med - b.med : b.med - a.med) || a.w.name.localeCompare(b.w.name));
  const court = rows.length ? median(rows.map((x) => x.s)) : 0;
  const easiest = items[0]; const hardest = items[items.length - 1];
  const fmtS = (v) => fmt.d1(v);
  const finding = easiest && hardest && easiest !== hardest ? [`Judge ${easiest.w.name}'s opinions read easiest by the ${M[1]} (median `, el('b', { textContent: fmtS(easiest.med) }),
    `), Judge ${hardest.w.name}'s hardest (`, el('b', { textContent: fmtS(hardest.med) }), `), against `, el('b', { textContent: fmtS(court) }), ' for the court.'] : 'The readability counts are not on file yet.';
  box.append(findingHead({ eyebrow: 'Readability', finding, level: 2, info: [
    `Each written opinion's own prose is scored: body paragraphs, without headings, footnotes, block quotations, citation sentences, or citations inside sentences. An opinion with fewer than ${MIN_SENT} sentences or ${MIN_WORDS} words of such prose is not scored. Deepwater Horizon opinions are left out.`,
    'Flesch reading ease runs from 0 (hardest) to 100; 30 and below reads as college graduate text. The three grades estimate the years of schooling a reader needs.',
    el('a', { href: 'methodology.html#readability', textContent: 'How we count' })] }));
  const years = [...new Set(state.stats.allOpinions.map((o) => o.date.slice(0, 4)))].sort().reverse();
  box.append(controls([
    ['measure', MEASURES.map((m) => [m[0], m[1]])],
    ['group', GROUPS.slice(0, 2)],
    ['year', [['', 'All years'], ...years.map((y) => [y, y])]],
  ]));
  // The four court medians, each a tile that picks its measure.
  const tiles = el('div', { className: 'wr-tiles' }, ...MEASURES.map(([k, label, , h]) => {
    const v = rows.length ? median(rows.map((x) => scoreOf(k, x.c))) : 0;
    const b = el('button', { type: 'button', className: 'wr-tile' + (k === c.measure ? ' on' : '') }, el('span', { className: 'wr-tl', textContent: label }),
      el('b', { textContent: fmtS(v) }), el('span', { className: 'wr-ts', textContent: h ? 'Higher reads harder' : 'Higher reads easier' }));
    b.onclick = () => recit({ measure: k });
    return b;
  }), el('div', { className: 'wr-tile static' }, el('span', { className: 'wr-tl', textContent: 'Opinions scored' }), el('b', { textContent: fmt.int(rows.length) }),
    el('span', { className: 'wr-ts', textContent: 'Median ' + fmt.d1(median(rows.map((x) => x.wps))) + ' words a sentence' })));
  box.append(tiles);
  box.append(panel(`${M[1]} by judge, easiest reading first`, strip(items, court, hi), { wide: true,
    info: 'Each dot is one opinion; the box spans the middle half of the judge\'s opinions and the bar marks the median. The gray line is the court\'s median. A row lists the judge\'s opinions.' }));
  const pick = items.find((x) => x.j === c.judge);
  if (pick) box.append(readList(pick, hi));
}

function strip(items, court, hi) {
  if (!items.length) return el('p', { className: 'wr-sub', textContent: 'No opinion is scored for these filters.' });
  const vals = items.flatMap((x) => x.L.map((y) => y.s)).sort((a, b) => a - b);
  const lo = d3.quantile(vals, 0.01); const up = d3.quantile(vals, 0.99);
  const W = 1000; const rowH = 26; const left = 120; const right = 70; const H = items.length * rowH + 26;
  const x = d3.scaleLinear().domain(hi ? [lo, up] : [up, lo]).range([left, W - right]).clamp(true);
  const inside = (v) => v >= lo && v <= up;   // the 1 percent at either end is left off the dots (the box and median use every opinion)
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('class', 'wr-strip').attr('role', 'img')
    .attr('aria-label', 'Scores of each judge\'s opinions');
  svg.append('g').attr('class', 'ax').attr('transform', `translate(0,${H - 18})`).call(d3.axisBottom(x).ticks(8).tickSize(-(H - 26)).tickFormat(d3.format('.0f')));
  svg.append('line').attr('class', 'court').attr('x1', x(court)).attr('x2', x(court)).attr('y1', 0).attr('y2', H - 18);
  items.forEach((it, i) => {
    const y = i * rowH + rowH / 2; const g = svg.append('g').attr('class', 'row' + (it.j === state.cit.judge ? ' me' : '')).attr('tabindex', 0).attr('role', 'button')
      .attr('aria-label', `Judge ${it.w.name}: median ${fmt.d1(it.med)}, ${it.L.length} opinions`);
    g.append('rect').attr('class', 'hit').attr('x', 0).attr('y', y - rowH / 2).attr('width', W).attr('height', rowH);
    g.append('text').attr('class', 'nm').attr('x', left - 10).attr('y', y + 4).attr('text-anchor', 'end').text(it.w.name);
    const q1 = d3.quantile(it.L.map((z) => z.s).sort((a, b) => a - b), 0.25); const q3 = d3.quantile(it.L.map((z) => z.s).sort((a, b) => a - b), 0.75);
    let seed = i * 7919;
    const jit = () => { seed = (seed * 16807) % 2147483647; return (seed / 2147483647 - 0.5) * (rowH - 10); };
    it.L.filter((z) => inside(z.s)).forEach((z) => g.append('circle').attr('class', 'dot').attr('cx', x(z.s)).attr('cy', y + jit()).attr('r', 1.7));
    g.append('rect').attr('class', 'box').attr('x', Math.min(x(q1), x(q3))).attr('y', y - 7).attr('width', Math.abs(x(q3) - x(q1))).attr('height', 14);
    g.append('line').attr('class', 'med').attr('x1', x(it.med)).attr('x2', x(it.med)).attr('y1', y - 9).attr('y2', y + 9);
    g.append('text').attr('class', 'val').attr('x', W - right + 8).attr('y', y + 4).text(fmt.d1(it.med) + ' · ' + fmt.int(it.L.length));
    const go = () => recit({ judge: it.j === state.cit.judge ? '' : it.j });
    g.on('click', go).on('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } });
  });
  return el('div', { className: 'wr-stripbox' }, svg.node());
}

let readLimit = 15;
function readList(it, hi) {
  const M = MEASURE[state.cit.measure];
  const sorted = it.L.slice().sort((a, b) => (hi ? a.s - b.s : b.s - a.s));
  const row = (z) => el('li', {}, el('b', { className: 'wr-sc', textContent: fmt.d1(z.s) }),
    el('span', { className: 'wr-d', textContent: fmtDate(z.o.date) }),
    z.o.pdf ? el('a', { href: z.o.pdf, target: '_blank', rel: 'noopener', textContent: z.o.title || z.o.case }) : el('a', { href: caseHref(z.o.case), textContent: z.o.title || z.o.case }),
    el('span', { className: 'wr-meta', textContent: `${fmt.int(z.c[2])} words · ${fmt.d1(z.wps)} words a sentence · ${z.o.event || ''}` }));
  const n = Math.min(readLimit, Math.ceil(sorted.length / 2));
  const cols = el('div', { className: 'wr-cols' },
    el('div', {}, el('h4', { textContent: 'Easiest to read' }), el('ol', { className: 'wr-ops' }, ...sorted.slice(0, n).map(row))),
    el('div', {}, el('h4', { textContent: 'Hardest to read' }), el('ol', { className: 'wr-ops' }, ...sorted.slice(-n).reverse().map(row))));
  const more = sorted.length > 2 * n ? el('button', { type: 'button', className: 'drawer-more', textContent: 'Show more' }) : null;
  if (more) more.onclick = () => { readLimit += 25; renderCitations(); };
  return panel(`Judge ${it.w.name}'s opinions by ${M[1]}`, [el('p', { className: 'wr-sub', textContent: `${fmt.int(it.L.length)} opinions scored; median ${fmt.d1(it.med)}, ${fmt.d1(median(it.L.map((z) => z.wps)))} words a sentence.` }), cols, more,
    it.w.href ? el('a', { className: 'more-link', href: it.w.href, textContent: 'Judge ' + it.w.name + '\'s page' }) : null], { wide: true });
}

// ------------------------------------------------------------ page
function panel(title, kids, { wide = false, info, id } = {}) {
  return el('section', { className: 'wr-p' + (wide ? ' wide' : ''), id: id || '' }, el('div', { className: 'wr-ph' }, el('h3', { textContent: title }), info ? infoPop(info) : null), ...[].concat(kids));
}
function controls(sets) {
  const c = state.cit;
  return el('div', { className: 'wr-ctl' }, ...sets.map(([key, opts]) => el('div', { className: 'seg', role: 'group' }, ...opts.map(([v, label]) => {
    const b = el('button', { type: 'button', textContent: label }); b.setAttribute('aria-pressed', String((c[key] || '') === v));
    b.onclick = () => recit({ [key]: v, ...(key === 'group' ? { judge: '' } : {}) });
    return b;
  }))));
}
function recit(patch) {
  Object.assign(state.cit, patch);
  if ('judge' in patch || 'group' in patch || 'by' in patch) rulLimit = 25;
  if ('judge' in patch || 'measure' in patch) readLimit = 15;
  renderCitations(); writeHash();
}

function renderCitations() {
  const page = $('page-citations'); if (!page) return;
  if (!CC || !RD) {
    page.replaceChildren(findingHead({ eyebrow: 'Citations and readability', level: 1, finding: 'Reading the citations…', id: 'wr-title' }));
    wrLoad().then(() => { if (state.page === 'citations') renderCitations(); });
    return;
  }
  const c = state.cit;
  if (c.tab !== 'read' && !PTS) ptsLoad().then(() => { if (state.page === 'citations' && state.cit.tab !== 'read') renderCitations(); });
  const tabs = el('div', { className: 'tabs wr-tabs', role: 'tablist' }, ...[['cited', 'Most cited'], ['read', 'Readability']].map(([k, label]) => {
    const a = el('a', { className: 'tab', href: hashFor('citations', { cit: { ...c, tab: k, judge: '' } }), textContent: label, role: 'tab' });
    a.setAttribute('aria-selected', String(c.tab === k));
    return a;
  }));
  const body = el('div', { className: 'wr' });
  page.replaceChildren(el('h1', { className: 'wr-h1', id: 'wr-title', textContent: 'Citations and readability' }), tabs, body);
  if (c.tab === 'read') drawRead(body); else drawCited(body);
}

export { renderCitations, wrLoad, MEASURES, scoreOf, MIN_SENT, MIN_WORDS };
