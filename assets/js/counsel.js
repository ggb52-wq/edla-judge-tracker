import { cssIn, $, CASE_GROUPS, OUTCOMES, CN_SIDE_CODE, RAW, TABLES, cap, drawTable, el, fmt, fmtDate, fmtMDY, fmtShort, hashFor, isDate, isMotion, joinAnd, judgeHref, judgesAlpha, kpi, mcatLabel, normCase, ocBar, plural, setHead, state, todayIso, writeHash } from './shared.js';
import { caseIndex } from './judge.js';
import { caseGroup, caseNoun, setPlain } from './motions.js';
import { capShort } from './calendar.js';
import { caseHref } from './cases.js';
import { docketOf } from './notices.js';
import { countBars } from './magistrates.js';
import { render } from './main.js';
import { chip, drawer, infoPop, tabs } from './components.js';
import { drawTrialCounsel } from './trialcounsel.js';
import { PTS, pendingRows } from './pending.js';
import { SC_RES, drawScoreBoard, drawScoreDetail, scByRuling } from './scorecard.js';
// The page's own styles: assets/counsel.css, loaded here so the stamp on this module carries to the sheet.
cssIn(el('link', { rel: 'stylesheet', href: new URL('../counsel.css' + new URL(import.meta.url).search, import.meta.url).href }));
// ------------------------------------------------------------ counsel of record
// scripts/counsel.py writes three kinds of file, and the site reads each the first time a page needs it.
// data/counsel_index.json: every relationship of high or medium confidence (attorney, case, party, side, status, the
// first and latest dates a source shows, the sources used as bits, and the best source link), with people and firms
// listed once, and judges and case names from the Westlaw case lists (`info`). data/counsel_coverage.json (coverage
// counts) is written for the record and not read by the page.
// data/counsel/<YY>-<N>.json: the full records with every source, one file per thousand case numbers (26-2 holds
// 2:26-cv-02000 to 2:26-cv-02999). A file the updater has not written (HTTP 404) means counsel has not been collected
// yet; no other page depends on these files. A relationship of low confidence stays in the records and is never shown.
// Every figure counts distinct cases, never relationship rows.
// Sides: "o" is a party whose role the sources state and that is neither side (an intervenor, an interested party, a
// third party); "u" is a party whose side the sources do not state (side "" in the records). "u" is never counted as "o".
const CN_SIDES = [['p', 'plaintiff', 'Plaintiff side'], ['d', 'defendant', 'Defense side'], ['o', 'other', 'Other parties'], ['u', '', 'Side not stated']];
const CN_SIDE_KEYS = CN_SIDES.map(([k]) => k);
const cnSideOf = (side) => CN_SIDE_CODE[cnStr(side).trim().toLowerCase()] || 'u';  // a record's side, as a code
const cnSideLabel = Object.fromEntries(CN_SIDES.map(([k, , l]) => [k, l]));
const cnSideSets = () => Object.fromEntries(CN_SIDE_KEYS.map((k) => [k, new Set()]));
const CN_STATUS_CODE = { A: 'active_as_of_source_date', H: 'historically_observed', P: 'appearance_pending', W: 'withdrawn', S: 'substituted', T: 'terminated', U: 'unknown_current_status' };
const CN_STATUS_LABEL = { active_as_of_source_date: 'Counsel of record', appearance_pending: 'Appearance pending', unknown_current_status: 'Status not shown',
  historically_observed: 'Seen earlier', withdrawn: 'Withdrawn', substituted: 'Substituted', terminated: 'Terminated' };
const CN_STATUS_RANK = Object.fromEntries(Object.keys(CN_STATUS_LABEL).map((k, i) => [k, i]));
const CN_ENDED = new Set(['withdrawn', 'substituted', 'terminated']);
// Sources, as bits on the index rows: [bit, name, label, the label as the subject of a sentence].
const CN_METHODS = [[1, 'docket_text', 'Docket text', 'Docket text names'], [2, 'courtlistener_parties', 'CourtListener party lists', 'CourtListener\u2019s party lists name'],
  [4, 'ia_docket_json', 'Archived docket files', 'Archived docket files name'], [8, 'document_signature', 'Signature blocks in filings', 'Signature blocks in filings name'],
  [16, 'civil_cover_sheet', 'Civil cover sheets', 'Civil cover sheets name'], [32, 'opinion_text', 'Appearances listed in opinions', 'Appearances listed in opinions name'],
  [64, 'contribution', 'Contributions checked by the site\u2019s owner', 'Contributions checked by the site\u2019s owner name'], [128, 'mdl_page', 'Multidistrict litigation pages', 'Multidistrict litigation pages name'],
  [256, 'case_report', 'Courthouse News Service new-filing reports', 'Courthouse News Service new-filing reports name'],
  [512, 'westlaw_docket', 'Westlaw docket party lists', 'Westlaw docket party lists name']];
const cnMethods = (bits) => CN_METHODS.filter(([b]) => bits & b).map(([, , l]) => l);
const CN_SRC = { docket_text: 'Docket entry', courtlistener_parties: 'CourtListener party list', ia_docket_json: 'Archived docket', document_signature: 'Filing',
  civil_cover_sheet: 'Civil cover sheet', opinion_text: 'Opinion', contribution: 'Contribution', mdl_page: 'MDL page', case_report: 'Courthouse News report', westlaw_docket: 'Westlaw docket' };
// Links go only to the public copies the updater records: CourtListener and its file storage, the Internet Archive,
// GovInfo, the court's website, the Fifth Circuit's website (argument recordings), and the repository.
const CN_HOST = /^https:\/\/(?:www\.courtlistener\.com|storage\.courtlistener\.com|archive\.org|www\.govinfo\.gov|www\.laed\.uscourts\.gov|www\.ca5\.uscourts\.gov|github\.com)\//;
const cnUrl = (u) => (typeof u === 'string' && CN_HOST.test(u) ? u : '');
// The updater strips contact details from quotes; the site checks again before showing one.
const cnQuote = (q) => String(q || '').replace(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, '[email]').replace(/\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]\d{4}\b/g, '[number]').slice(0, 240);
const cnStr = (v) => (typeof v === 'string' ? v : v == null ? '' : String(v));
const cnDay = (v) => (/^\d{4}-\d\d-\d\d/.test(cnStr(v)) ? cnStr(v).slice(0, 10) : '');
const cnNum = (v) => (Number.isFinite(+v) && v !== null && v !== '' ? +v : 0);
const CN_TRACKED_FROM = 2022;  // "tracked" cases: filed since 2022, by the year in the case number
const cnYear = (id) => { const m = String(id).match(/:(\d\d)-/); if (!m) return 0; const y = 2000 + +m[1]; return y > +todayIso().slice(0, 4) + 1 ? y - 100 : y; };
// A tracked case: the year in the case number runs from 2022 through this year (2:86-cv and 2:99-cv are 1986 and 1999).
const cnTracked = (id) => { const y = cnYear(id); return y >= CN_TRACKED_FROM && y <= +todayIso().slice(0, 4); };
const cnIsProSe = (r) => !cnStr(r.attorney_name).trim() || r.pro_se === true || (Array.isArray(r.roles) && r.roles.some((x) => /pro[\s_]?se/i.test(cnStr(x))));
const cnShown = (r) => r && typeof r === 'object' && r.published !== false && (r.confidence === 'high' || r.confidence === 'medium');
// The person a record names, as counsel_index.json keys people: person_key on the record, else (records written before
// person_key) the record's own normalized name. The case page groups and links attorneys by it.
const cnPersonKey = (r) => cnStr(r.person_key).trim() || cnStr(r.attorney_normalized).trim() || cnStr(r.attorney_name).trim().toLowerCase();
// The note a relationship of medium confidence carries on the Counsel page, from the sources recorded on its index row.
const CN_MED_FROM = { 1: 'the docket text', 2: 'CourtListener\u2019s party list', 4: 'an archived docket file', 8: 'a signature block in a filing',
  16: 'the civil cover sheet', 32: 'the appearances listed in an opinion', 64: 'a contribution', 128: 'a multidistrict litigation page',
  256: 'a Courthouse News Service new-filing report', 512: 'a Westlaw docket party list' };
const cnMedNote = (bits) => { const f = CN_METHODS.filter(([b]) => bits & b).map(([b]) => CN_MED_FROM[b]); return 'From ' + (f.length ? joinAnd(f) : 'a source that names the attorney and the side') + '.'; };
// "signature block" beside a name in a list of counsel, for a relationship of medium confidence.
const CN_MED_SHORT = { 1: 'docket text', 2: 'party list', 4: 'archived docket', 8: 'signature block', 16: 'cover sheet', 32: 'opinion', 64: 'contribution', 128: 'MDL page', 256: 'news report', 512: 'Westlaw docket' };
const cnMedShort = (bits) => CN_METHODS.filter(([b]) => bits & b).map(([b]) => CN_MED_SHORT[b]).join(', ') || 'medium confidence';
// A status with its date, for the Counsel page's tables (the index carries the latest date a source shows).
function cnStatusShort(status, d) {
  const on = d ? ' ' + fmtDate(d) : '';
  if (status === 'active_as_of_source_date') return 'Counsel of record' + (d ? ' as of ' + fmtDate(d) : '');
  if (status === 'appearance_pending') return 'Appearance pending' + (d ? ' as of ' + fmtDate(d) : '');
  if (status === 'historically_observed') return d ? 'Seen' + on + '; current status not shown' : 'Seen earlier; current status not shown';
  if (status === 'withdrawn') return 'Withdrawn' + on;
  if (status === 'substituted') return 'Withdrawn by substitution' + on;
  if (status === 'terminated') return 'Terminated' + on;
  return 'Status not shown';
}

let CNS = null; let cnsWait = null; let cnsFailed = false; let cnGen = 0; let cnsGen = -1; let cnMemo = null;





const cnShards = new Map(); const cnShardWait = new Map();

// One file: on the published site from the repository first (as the live refresh reads), then the site's own copy.
// null when the file is not there yet; an error when neither copy answers.
async function cnGet(path) {
  const v = (state.data && state.data.status && state.data.status.checked) || '';
  let err = null;
  for (const base of RAW ? [RAW, 'data/'] : ['data/']) {
    try {
      const r = await fetch(base + path + '.json' + (v ? '?v=' + encodeURIComponent(v) : ''), { cache: 'no-cache' });
      if (r.ok) return await r.json();
      if (r.status === 404) return null;
      err = new Error(path + ' ' + r.status);
    } catch (e) { err = e; }
  }
  throw err || new Error(path);
}
// The index and the coverage counts. A load that fails keeps any earlier copy; the page offers to try again.
function counselLoad() {
  if (CNS && cnsGen === cnGen) return Promise.resolve(CNS);
  if (!cnsWait) {
    const gen = cnGen;
    cnsWait = cnGet('counsel_index')
      .then((ix) => { CNS = cnBuild(ix, null); cnMemo = null; cnsFailed = false; return CNS; })
      .catch(() => { cnsFailed = !CNS; return CNS; })
      .finally(() => { cnsGen = gen; cnsWait = null; });
  }
  return cnsWait;
}
// A newer run of the updater: read the files again the next time a page needs them, showing the earlier copy meanwhile.
function counselStale() { cnGen += 1; cnsFailed = false; }
const cnShardKey = (id) => { const m = String(id).match(/^\d:(\d{2})-cv-(\d{5})$/); return m ? m[1] + '-' + Math.floor(+m[2] / 1000) : ''; };
// The full records for one case, from its file of a thousand case numbers. [] when the file is not there or did not load.
function counselShard(id) {
  const key = cnShardKey(id); if (!key) return Promise.resolve([]);
  const e = cnShards.get(key);
  if (e && e.gen === cnGen) return Promise.resolve(e.rows.filter((r) => r.case_number === id));
  if (!cnShardWait.has(key)) {
    const gen = cnGen;
    cnShardWait.set(key, cnGet('counsel/' + key)
      .then((rows) => { cnShards.set(key, { gen, rows: Array.isArray(rows) ? rows.filter((r) => r && typeof r === 'object') : [] }); })
      .catch(() => { cnShards.set(key, { gen, rows: e ? e.rows : [], failed: true }); })
      .finally(() => cnShardWait.delete(key)));
  }
  return cnShardWait.get(key).then(() => (cnShards.get(key) || { rows: [] }).rows.filter((r) => r.case_number === id));
}
// What is on hand now: the records, or undefined while the file has not been read.
const cnShardNow = (id) => { const key = cnShardKey(id); if (!key) return []; const e = cnShards.get(key); return e ? e.rows.filter((r) => r.case_number === id) : undefined; };
const cnShardFresh = (id) => { const e = cnShards.get(cnShardKey(id)); return !!e && e.gen === cnGen; };

// The index, checked: rows that name a person and a well-formed case, high or medium confidence only.
function cnBuild(ix, cov) {
  const ok = !!ix && typeof ix === 'object' && Array.isArray(ix.rows);
  const C = { none: !ok, cov: cov && typeof cov === 'object' ? cov : null, updated: ok ? cnStr(ix.updated) : '', people: [], firms: [], rows: [], proSe: new Set() };
  if (!ok) return C;
  const stat = { ...CN_STATUS_CODE, ...((ix.codes && typeof ix.codes.status === 'object' && ix.codes.status) || {}) };
  C.people = (Array.isArray(ix.people) ? ix.people : []).map((p) => { const a = Array.isArray(p) ? p : []; const name = cnStr(a[0]).trim();
    return { name, norm: cnStr(a[1]).trim() || name.toLowerCase(), bar: cnStr(a[2]).trim() }; });
  C.firms = (Array.isArray(ix.firms) ? ix.firms : []).map((f) => { const a = Array.isArray(f) ? f : []; const name = cnStr(a[0]).trim();
    return { name, norm: cnStr(a[1]).trim() || name.toLowerCase() }; });
  ix.rows.forEach((r) => {
    if (!Array.isArray(r) || (r[7] !== 'H' && r[7] !== 'M')) return;
    const id = cnStr(r[0]); const P = Number.isInteger(r[1]) ? C.people[r[1]] : null;
    if (!P || !P.name || normCase(id) !== id) return;
    const f = Number.isInteger(r[2]) && C.firms[r[2]] && C.firms[r[2]].name ? r[2] : -1;
    C.rows.push({ case: id, p: r[1], f, party: cnStr(r[3]).trim(), ptype: cnStr(r[4]).trim(), side: CN_SIDE_KEYS.includes(r[5]) ? r[5] : 'u',
      status: CN_STATUS_LABEL[stat[r[6]]] ? stat[r[6]] : 'unknown_current_status', conf: r[7] === 'H' ? 'high' : 'medium',
      first: cnDay(r[8]), last: cnDay(r[9]) || cnDay(r[8]), methods: cnNum(r[10]), url: cnUrl(r[11]) });
  });
  (Array.isArray(ix.pro_se) ? ix.pro_se : []).forEach((id) => { if (normCase(id) === id) C.proSe.add(id); });
  // Judge and case name a Westlaw case list gives, for cases the site's other data does not place.
  C.info = new Map();
  if (ix.info && typeof ix.info === 'object') Object.entries(ix.info).forEach(([id, v]) => { if (normCase(id) === id && Array.isArray(v)) C.info.set(id, [cnStr(v[0]), cnStr(v[1]), cnDay(v[2]), cnStr(v[3])]); });
  return C;
}
// ---- the Counsel page's rankings. Each helper takes rows of cnIndex() (case, side, pn, fn, judge) and counts distinct cases.
// A person the rankings list: a name with letters that is not "Pro se" (the index names a party without counsel that way)
// or a case number read as a name.
const cnIsAtty = (name) => { const t = cnStr(name).trim(); return /[a-z]{2}/i.test(t) && !/^\d/.test(t) && !/^pro\.?\s*se\b/i.test(t); };
// A client as the rankings group it: lower case, punctuation and a closing "Inc.", "LLC", "Corp." and the like dropped.
// "" for a row that does not name one party.
const CN_ENTITY = /(?:\s+(?:inc|incorporated|llc|l\s?l\s?c|lp|l\s?p|llp|corp|corporation|co|company|ltd|limited|plc|na|n\s?a|et\s+al))+$/;
const cnPartyKey = (party) => { const t = cnStr(party).toLowerCase().replace(/&/g, ' and ').replace(/[^a-z0-9 ]+/g, ' ').replace(/\s+/g, ' ').trim().replace(CN_ENTITY, '').trim(); return t.length >= 2 ? t : ''; };
// A person's name as first and last word, for matching a name another file spells its own way ("Jane R. Doe, Jr." and
// "Jane Doe" both give "jane doe").
const cnNameKey = (name) => { const w = cnStr(name).toLowerCase().replace(/[^a-z\s\x27-]+/g, ' ').split(/\s+/).filter((x) => x && !/^(?:jr|sr|ii|iii|iv|esq)$/.test(x) && x.length > 1); return w.length >= 2 ? w[0] + ' ' + w[w.length - 1] : ''; };
// The keys (by = 'pn' attorneys, 'fn' firms) on one side, most cases first, ties by key: [{ key, n, cases }].
// unit(case) counts a group of mass filings once (cnClusters); n is the units, cases the distinct cases. Ties go to the
// latest appearance, then the key.
function cnLeaders(rows, by, side, unit = (c) => c) {
  const m = new Map();
  rows.forEach((r) => { if ((side ? r.side !== side : r.side !== 'p' && r.side !== 'd') || !r[by] || (by === 'pn' && r.atty === false)) return; let a = m.get(r[by]);
    if (!a) m.set(r[by], (a = { u: new Set(), cases: new Set(), last: '' })); a.u.add(unit(r.case)); a.cases.add(r.case); if ((r.last || '') > a.last) a.last = r.last; });
  return [...m].map(([key, a]) => ({ key, n: a.u.size, cases: a.cases, nc: a.cases.size, last: a.last }))
    .sort((x, y) => y.n - x.n || (x.last < y.last ? 1 : x.last > y.last ? -1 : 0) || (x.key < y.key ? -1 : x.key > y.key ? 1 : 0));
}
// Mass filings: civil cases with the same plaintiff-side attorneys against the same defendant (the defense party by
// name, else the defense firms), five or more of them, form one group. Map(case -> { id, name, n }). A case whose
// defense the records do not name stays alone.
const CN_CLUSTER_MIN = 5;
function cnClusters(rows, min = CN_CLUSTER_MIN) {
  const byCase = new Map();
  rows.forEach((r) => { let c = byCase.get(r.case); if (!c) byCase.set(r.case, (c = { p: new Set(), dp: new Map(), df: new Set() }));
    if (r.side === 'p' && r.atty !== false && r.pn) c.p.add(r.pn);
    if (r.side === 'd') { if (r.pk) c.dp.set(r.pk, r.party); if (r.fn) c.df.add(r.fn); } });
  const groups = new Map();
  byCase.forEach((c, id) => { if (!c.p.size) return;
    const pk = [...c.dp.keys()].sort()[0]; const dk = pk ? 'p:' + pk : c.df.size ? 'f:' + [...c.df].sort().join('+') : ''; if (!dk) return;
    const k = [...c.p].sort().join('+') + '|' + dk; let g = groups.get(k); if (!g) groups.set(k, (g = { id: k, name: pk ? c.dp.get(pk) : [...c.df].sort()[0], cases: [] })); g.cases.push(id); });
  const out = new Map();
  groups.forEach((g) => { if (g.cases.length >= min) g.cases.forEach((id) => out.set(id, { id: g.id, name: g.name, n: g.cases.length })); });
  return out;
}
// Counsel moves within `days` before `today`, newest first: an appearance (a source other than a Westlaw list or an
// archived docket file first shows the attorney for a party, which dates the appearance itself), a withdrawal, a
// substitution, or a termination (the status date), and a firm change (the attorney's newest named firm differs from
// the one before, the first eight letters of each compared, so "Kean Miller" and "Kean Miller LLP" are one firm). Rows of
// neither side are left out. [{ kind, date, p, pn, case, side, party, firm, from }]
const CN_DATED_FIRST = 1 | 2 | 8 | 16 | 32 | 64 | 256;
function cnMoves(rows, today, days, firmName = (r) => (CNS && CNS.firms[r.f] ? CNS.firms[r.f].name : r.fn)) {
  const from = new Date(Date.parse(today + 'T00:00:00Z') - days * 864e5).toISOString().slice(0, 10);
  const out = []; const seen = new Set();
  const add = (m) => { const k = m.kind + '|' + m.pn + '|' + m.case; if (seen.has(k)) return; seen.add(k); out.push(m); };
  rows.forEach((r) => {
    if (r.side !== 'p' && r.side !== 'd') return;
    if ((r.status === 'withdrawn' || r.status === 'substituted' || r.status === 'terminated') && r.last >= from && r.last <= today)
      add({ kind: r.status === 'withdrawn' ? 'withdrew' : r.status, date: r.last, p: r.p, pn: r.pn, case: r.case, side: r.side, party: r.party });
    else if ((r.methods & CN_DATED_FIRST) && r.first >= from && r.first <= today && !CN_ENDED.has(r.status))
      add({ kind: 'appeared', date: r.first, p: r.p, pn: r.pn, case: r.case, side: r.side, party: r.party });
  });
  const word = (n) => String(n || '').replace(/[^a-z]/g, '').slice(0, 8);  // "g alloway johnson" and "galloway johnson" are one firm
  d3.group(rows.filter((r) => r.f >= 0 && !r.fInf && r.first), (r) => r.pn).forEach((g, pn) => {
    const L = g.slice().sort((a, b) => (a.first < b.first ? -1 : a.first > b.first ? 1 : 0)); const last = L[L.length - 1];
    const prev = L.slice().reverse().find((r) => word(r.fn) !== word(last.fn));
    if (prev && last.first >= from && last.first <= today && L.filter((r) => word(r.fn) === word(prev.fn)).every((r) => r.first < last.first))
      add({ kind: 'moved', date: last.first, p: last.p, pn, case: '', side: last.side, party: '', firm: firmName(last), from: firmName(prev) });
  });
  return out.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : a.pn < b.pn ? -1 : 1));
}
// Places with ties: 1, 2, 2, 4.
const cnPlaces = (list) => list.map((x, i) => i + 1);  // ties are broken by the latest appearance (cnLeaders)
// Pairs of keys on opposite sides of the same case, plaintiff side first: [{ p, d, n }]. A case with more than `cap`
// pairs (a mass action with dozens of firms on each side) is left out, so one case does not fill the list.
function cnMatchups(rows, by, cap = 60, unit = (c) => c) {
  const byCase = new Map();
  rows.forEach((r) => { if (!r[by] || (r.side !== 'p' && r.side !== 'd')) return; let c = byCase.get(r.case); if (!c) byCase.set(r.case, (c = { p: new Set(), d: new Set() })); c[r.side].add(r[by]); });
  const m = new Map();
  byCase.forEach((c, id) => { if (c.p.size * c.d.size > cap) return;
    c.p.forEach((a) => c.d.forEach((b) => { if (a === b) return; const k = a + '\u0001' + b; let x = m.get(k); if (!x) m.set(k, (x = { p: a, d: b, cases: new Set() })); x.cases.add(unit(id)); })); });
  return [...m.values()].map((x) => ({ p: x.p, d: x.d, n: x.cases.size })).sort((x, y) => y.n - x.n || (x.p + x.d < y.p + y.d ? -1 : 1));
}
// For one attorney or firm (key under `by`), the attorneys or firms (`out`) on the other side (same false) or the same
// side (same true) of its cases, most cases first: [{ key, n }]. Only the plaintiff and defense sides are paired.
function cnAcross(rows, by, key, out, same, unit = (c) => c) {
  const mine = new Map();
  rows.forEach((r) => { if (r[by] !== key || (r.side !== 'p' && r.side !== 'd')) return; let s = mine.get(r.case); if (!s) mine.set(r.case, (s = new Set())); s.add(r.side); });
  const m = new Map();
  rows.forEach((r) => {
    const s = mine.get(r.case); if (!s || !r[out] || r[by] === key || (r.side !== 'p' && r.side !== 'd') || (out === 'pn' && r.atty === false)) return;
    if (same ? !s.has(r.side) : !s.has(r.side === 'p' ? 'd' : 'p')) return;
    let x = m.get(r[out]); if (!x) m.set(r[out], (x = new Set())); x.add(unit(r.case)); });
  return [...m].map(([k, c]) => ({ key: k, n: c.size })).sort((x, y) => y.n - x.n || (x.key < y.key ? -1 : 1));
}
// A case number's place in filing order: the year, then the number (2:26-cv-02563 after 2:26-cv-00785 and 2:25-cv-09000).
const cnCaseOrder = (id) => { const m = String(id).match(/^\d:(\d\d)-cv-(\d+)/); return m ? cnYear(id) * 100000 + +m[2] : 0; };

// A case's practice group from Westlaw's practice-area line ("Contracts, Insurance"), for a case whose nature of suit the
// site's own records do not hold. The first group that matches, in the order of CASE_GROUPS' precedence in caseGroup().
const CN_TOPIC_GROUPS = [['asbestos', /asbestos/i], ['insurance', /insurance/i], ['maritime', /marine|admiralty|maritime/i],
  ['employment', /employment|labor|flsa|fmla/i], ['civilrights', /civil rights|prisoner|prison|vacate sentence|habeas/i],
  ['pi', /personal injury|torts?\/negligence|product liability|motor vehicle|mass tort|malpractice|federal employers/i],
  ['contract', /contract|consumer credit|negotiable instrument|fraud/i], ['property', /real property|personal property|foreclosure|ejectment|eviction/i]];
const cnTopicGroup = (t) => { const s = cnStr(t); if (!s) return ''; const g = CN_TOPIC_GROUPS.find(([, re]) => re.test(s)); return g ? g[0] : 'other'; };
const cnGroupOf = (own, topics) => (own && own !== 'other' ? own : cnTopicGroup(topics) || own);
// The index joined with what the site knows of each case: judge, year in the case number, type of case, and name.
function cnIndex() {
  if (!CNS || CNS.none || !state.stats) return null;
  const D = state.data; const S = state.stats; const CI = caseIndex();
  if (cnMemo && cnMemo.C === CNS && cnMemo.CI === CI && cnMemo.act === D.case_activity && cnMemo.feed === D.feed) return cnMemo;
  const judge = new Map(); const title = new Map();
  (D.feed || []).forEach((f) => { if (S.names[f.judge] && !judge.has(f.case)) judge.set(f.case, f.judge); if (f.title && !title.has(f.case)) title.set(f.case, f.title); });
  ((D.case_activity || {}).cases || []).forEach((r) => { if (S.names[r[1]]) judge.set(r[0], r[1]); });
  CI.owner.forEach((j, c) => { if (S.names[j]) judge.set(c, j); });
  state.cases.forEach((c) => { if (c.title) title.set(c.case, c.title); });
  const filed = new Map(); const topics = new Map();
  (CNS.info || new Map()).forEach(([j, t, f, tp], c) => { if (tp) topics.set(c, tp); if (!judge.has(c) && S.names[j]) judge.set(c, j); if (t && !title.has(c)) title.set(c, t); if (f) filed.set(c, f); });
  const info = new Map();
  const infoOf = (id) => { let x = info.get(id); if (!x) { const dk = CI.docket.get(id); x = { judge: judge.get(id) || '', year: cnYear(id), grp: cnGroupOf(dk ? caseGroup(dk) : '', topics.get(id)), title: title.get(id) || '', filed: (dk && cnDay(dk.filed)) || filed.get(id) || '' }; info.set(id, x); } return x; };
  // A relationship whose source names no firm (a Westlaw result list, a news report) takes the firm the attorney's
  // latest other source names, marked fInf; the Counsel page counts the firm's cases with it.
  const pf = new Map(); CNS.rows.forEach((r) => { if (r.f < 0) return; const o = pf.get(r.p); if (!o || r.last > o.last) pf.set(r.p, { f: r.f, last: r.last }); });
  const rows = CNS.rows.map((r0) => { const inf = r0.f < 0 && pf.has(r0.p); const r = inf ? { ...r0, f: pf.get(r0.p).f, fInf: true } : r0;
    const x = infoOf(r.case); const P = CNS.people[r.p]; const F = r.f >= 0 ? CNS.firms[r.f] : null;
    return { ...r, ...x, pn: P.norm, fn: F ? F.norm : '', pk: cnPartyKey(r.party), atty: cnIsAtty(P.name), hay: [P.name, F ? F.name : '', r.party, r.case, x.title].join(' | ').toLowerCase() }; });
  // Totals per attorney and per firm across every row, for the search box.
  const tally = (key, nameOf) => { const m = new Map();
    rows.forEach((r) => { const k = r[key]; if (!k) return; let a = m.get(k);
      if (!a) m.set(k, (a = { key: k, name: '', at: '', cases: new Set(), people: new Set(), firm: '', firmAt: '' }));
      a.cases.add(r.case); a.people.add(r.pn);
      if (!a.name || r.last > a.at) { a.name = nameOf(r); a.at = r.last; }
      if (r.f >= 0 && (!a.firm || r.last > a.firmAt)) { a.firm = CNS.firms[r.f].name; a.firmAt = r.last; } });
    m.forEach((a) => { a.n = a.cases.size; a.lname = a.name.toLowerCase(); }); return m; };
  const clusters = cnClusters(rows);
  cnMemo = { C: CNS, CI, act: D.case_activity, feed: D.feed, rows, info, infoOf, clusters, unit: (c) => (clusters.has(c) ? clusters.get(c).id : c),
    persons: tally('pn', (r) => CNS.people[r.p].name), firms: tally('fn', (r) => CNS.firms[r.f].name), parties: tally('pk', (r) => r.party) };
  return cnMemo;
}
// ---- pending cases (data/pending.json through pendingRows() in pending.js, added Dec. 22, 2026): which of an attorney's or
// a firm's cases are still open, what is set in them, and what awaits a ruling. A case counts for counsel only while at
// least one of the attorney's (or the firm's) relationships in it has not ended by withdrawal, substitution, or termination.
let cnPendMemo = null;
function cnPending() {
  const P = state.data && state.data.pending; if (!P || !P.as_of) return null;
  const L = pendingRows();
  if (!cnPendMemo || cnPendMemo.L !== L) cnPendMemo = { L, by: new Map(L.map((r) => [r.case, r])) };
  return cnPendMemo.by;
}
// The pending cases among rows, where a relationship has not ended: Set(case).
const cnPendIn = (rows, by) => new Set(by ? rows.filter((r) => !CN_ENDED.has(r.status) && by.has(r.case)).map((r) => r.case) : []);
// "Dec. 18" this year, "Dec. 18, 2025" another year.
const cnWhen = (d) => (d ? fmtShort(d) + (d.slice(0, 4) !== todayIso().slice(0, 4) ? ', ' + d.slice(0, 4) : '') : '');
const cnHref = (patch) => hashFor('counsel', { cn: { ...state.cn, q: '', view: '', atty: '', firm: '', vs: '', ...patch } });
const cnAttyHref = (norm) => hashFor('counsel', { cn: { atty: norm } });
// The rows the filters keep. noQ leaves out the search box (an attorney's or a firm's own page).
function cnFiltered(X, noQ) {
  const F = state.cn; const words = noQ ? [] : F.q.toLowerCase().split(/\s+/).filter(Boolean);
  return X.rows.filter((r) => (!F.side || r.side === F.side) && (!F.judge || r.judge === F.judge) && (!F.year || (F.year === 'tracked' ? cnTracked(r.case) : String(r.year) === F.year))
    && (!F.nos || r.grp === F.nos) && (!F.party || r.party.toLowerCase().includes(F.party.toLowerCase())) && words.every((w) => r.hay.includes(w)));
}
// Distinct cases per attorney (by = 'pn') or per firm (by = 'fn'), on each side and before how many judges.
function cnAgg(rows, by) {
  const m = new Map();
  rows.forEach((r) => {
    const k = r[by]; if (!k) return;
    let a = m.get(k);
    if (!a) m.set(k, (a = { key: k, name: '', at: '', cases: new Set(), side: cnSideSets(), judges: new Set(), people: new Set(), firm: '', firmAt: '', last: '', first: '' }));
    a.cases.add(r.case); a.side[r.side].add(r.case); if (r.judge) a.judges.add(r.judge); a.people.add(r.pn);
    if (!a.name || r.last > a.at) { a.name = by === 'pn' ? CNS.people[r.p].name : CNS.firms[r.f].name; a.at = r.last; }
    if (r.f >= 0 && (!a.firm || r.last > a.firmAt)) { a.firm = CNS.firms[r.f].name; a.firmAt = r.last; }
    if (r.last > a.last) a.last = r.last;
    if (r.first && (!a.first || r.first < a.first)) a.first = r.first;
  });
  return [...m.values()];
}
// The attorneys in a list of index rows, once each: { key, name, med, bits, for }. med: at least one of the attorney's
// relationships in the rows is of medium confidence (a party also held at high confidence on the same side does not
// count), and bits are the sources behind those. for: when the attorney also has relationships of high confidence in
// the rows, the parties the medium ones cover, so the note says which entry rests on the named source.
const CN_SIDE_PARTY = { p: 'the plaintiff side', d: 'the defense side', o: 'another party', u: 'a party the source does not name' };
const cnPeopleOf = (list) => [...d3.group(list, (r) => r.pn).entries()].map(([key, g]) => {
  const hi = new Set(g.filter((r) => r.conf !== 'medium').map((r) => r.side + '|' + r.party));
  const m = g.filter((r) => r.conf === 'medium' && !hi.has(r.side + '|' + r.party));
  const mixed = m.length > 0 && m.length < g.length;
  return { key, name: CNS.people[g[0].p].name, med: m.length > 0, bits: m.reduce((b, r) => b | r.methods, 0),
    for: mixed ? [...new Set(m.map((r) => r.party || CN_SIDE_PARTY[r.side] || 'another party'))] : [] }; });
// The source in parentheses beside a name, and its longer note on hover: "signature block", or, when the attorney's
// other entries in the case rest on sources of high confidence, "signature block, for Acme, Inc.".
const cnMedTag = (x) => cnMedShort(x.bits) + (!x.for || !x.for.length ? '' : ', for ' + (x.for.length > 2 ? fmt.int(x.for.length) + ' parties' : joinAnd(x.for)));
const cnMedTip = (x) => (x.for && x.for.length ? 'For ' + joinAnd(x.for) + ': ' + cnMedNote(x.bits).replace(/^F/, 'f') : cnMedNote(x.bits));
// One row per case: the attorneys on each side.
function cnCaseRows(rows) {
  const S = state.stats; const by = d3.group(rows, (r) => r.case); const PB = cnPending();
  return [...by.entries()].map(([id, list]) => {
    const x = list[0]; const side = (k) => cnPeopleOf(list.filter((r) => r.side === k));
    return { code: id, name: id, href: caseHref(id), title: x.title, judge: x.judge, jn: S.names[x.judge] || '', year: x.year,
      pla: side('p'), def: side('d'), oth: side('o'), uns: side('u'), last: list.reduce((a, r) => (r.last > a ? r.last : a), ''),
      st: PB ? (PB.has(id) ? 'Pending' : 'Closed') : '', next: PB && PB.has(id) ? PB.get(id).next : '', nextWhat: PB && PB.has(id) ? PB.get(id).nextWhat : '' };
  });
}
// A name in a CSV, with the source of a relationship of medium confidence.
const cnCsvName = (x) => x.name + (x.med ? ' (from ' + cnMedTag(x) + ')' : '');
// ---- the case page: counsel matched to the parties
function cnStatusText(r) {
  const s = r.status; const d = cnDay(r.status_date) || cnDay(r.last_observed_date);
  const on = (w) => (d ? w + ' ' + fmtDate(d) : w);
  if (s === 'active_as_of_source_date') return d ? 'Counsel of record as of ' + fmtDate(d) : 'Counsel of record';
  if (s === 'historically_observed') return (d ? 'Seen ' + fmtDate(d) : 'Seen in an earlier record') + '; current status not shown';
  if (s === 'withdrawn') return on('Withdrawn');
  if (s === 'substituted') return on('Withdrawn by substitution');
  if (s === 'terminated') return on('Terminated as counsel');
  if (s === 'appearance_pending') {
    const src = (Array.isArray(r.sources) ? r.sources : []).filter((x) => /_motion$|^deficient$/.test(cnStr(x.event))).sort((a, b) => cnStr(b.date).localeCompare(cnStr(a.date)))[0] || {};
    const when = cnDay(src.date) ? ' ' + fmtDate(cnDay(src.date)) : '';
    if (src.event === 'phv_motion') return 'Motion to appear pro hac vice filed' + when + '; no order found';
    if (src.event === 'withdraw_motion') return 'Motion to withdraw filed' + when + '; no order found';
    if (src.event === 'deficient') return 'Filing marked deficient' + when + '; no corrected filing found';
    return 'Motion to enroll filed' + when + '; no order found';
  }
  return 'Named in an undated record; current status not shown';
}
// Why a relationship of medium confidence is shown with a caution, from the kind of source behind it.
function cnConfNote(recs) {
  if (recs.some((r) => r.confidence === 'high')) return '';
  const src = recs.flatMap((r) => (Array.isArray(r.sources) ? r.sources : []));
  const type = new Set(src.map((s) => s.source_type)); const ev = new Set(src.map((s) => s.event));
  if (type.has('document_signature')) return recs.some((r) => !r.represented_party) ? 'From a signature block that names the side only.' : 'From a signature block in a filing.';
  if (type.has('case_report') && !src.some((s) => s.source_type !== 'case_report' && s.event === 'filed')) return 'From a Courthouse News Service new-filing report.';
  if (ev.has('filed')) return 'From the filer named on a docket entry.';
  if (type.has('civil_cover_sheet')) return 'From the civil cover sheet.';
  if (type.has('opinion_text')) return 'From the appearances listed in an opinion.';
  if ([...ev].some((e) => /_motion$|^deficient$/.test(cnStr(e)))) return 'From a motion the docket does not show as decided.';
  return 'From a source that names the attorney and the side.';
}
// Source links, newest first, each with its date and the passage it rests on in the tooltip.
function cnSourceNodes(list, max = 4) {
  const seen = new Set(); const out = [];
  list.slice().sort((a, b) => cnStr(b.date).localeCompare(cnStr(a.date))).forEach((s) => {
    if (!s || typeof s !== 'object') return;
    const k = [s.source_type, s.document_number, s.url, s.archive_url].join('|'); if (seen.has(k)) return; seen.add(k);
    const doc = cnStr(s.document_number).trim();
    const label = (CN_SRC[s.source_type] || 'Source') + (doc && !['courtlistener_parties', 'ia_docket_json'].includes(s.source_type) ? ' ' + doc : '');
    const u = cnUrl(s.url); const ar = cnUrl(s.archive_url);
    const node = el('span', { className: 'cn-s' }, u ? el('a', { href: u, target: '_blank', rel: 'noopener noreferrer', textContent: label + ' ↗' }) : el('span', { textContent: label }),
      ar ? [' (', el('a', { href: ar, target: '_blank', rel: 'noopener noreferrer', textContent: 'archived PDF ↗' }), ')'] : null);
    const tip = [cnDay(s.date) ? fmtDate(cnDay(s.date)) : '', s.quote ? '\u201c' + cnQuote(s.quote) + '\u201d' : ''].filter(Boolean).join('\n');
    if (tip) node.dataset.tip = tip;
    out.push(node);
  });
  const shown = out.slice(0, max);
  return shown.flatMap((n, i) => [i ? ' · ' : '', n]).concat(out.length > max ? [' · ' + plural(out.length - max, 'more source')] : []);
}
// The spelling a list of one person's records is shown under, by the rule counsel_index.json names people by: the most
// words in the normalized name ("Pamela Roman Mascari" over "Pamela Mascari"; "T.A." and "Jr." are not words of the
// name), then the spelling the records use most often, then the longest, then the first in code-point order.
function cnNameOf(recs) {
  const m = new Map();
  recs.forEach((r) => { const nm = cnStr(r.attorney_name).trim(); if (!nm) return;
    const a = m.get(nm) || { nm, n: 0, t: (cnStr(r.attorney_normalized).trim() || nm.toLowerCase()).split(/\s+/).filter(Boolean).length };
    a.n += 1; m.set(nm, a); });
  const by = [...m.values()].sort((a, b) => b.t - a.t || b.n - a.n || b.nm.length - a.nm.length || (a.nm < b.nm ? -1 : a.nm > b.nm ? 1 : 0));
  return by.length ? by[0].nm : '';
}
const cnPartyType = (t) => { const s = cnStr(t).trim().toLowerCase(); return s && !['plaintiff', 'defendant'].includes(s) && !/^other\b/.test(s) ? ' (' + s + ')' : ''; };
// One attorney on one side: name, firm, and a line per party, status, and confidence. Every line of medium confidence
// carries the note naming its source.
function cnAttorneyItem(recs, sideKey, shownName) {
  const byRank = recs.slice().sort((a, b) => (CN_STATUS_RANK[a.status] ?? 9) - (CN_STATUS_RANK[b.status] ?? 9) || cnStr(b.last_observed_date).localeCompare(cnStr(a.last_observed_date)));
  const name = shownName || cnNameOf(recs);
  const key = cnPersonKey(byRank[0]);
  const firm = recs.map((r) => ({ f: cnStr(r.firm_name).trim(), d: cnStr(r.last_observed_date) })).filter((x) => x.f).sort((a, b) => b.d.localeCompare(a.d))[0];
  const ended = recs.every((r) => CN_ENDED.has(r.status));
  const nameEl = key ? el('a', { href: cnAttyHref(key), textContent: name, title: 'Every case on file with this attorney' }) : el('b', { textContent: name });
  const bar = byRank.map((r) => cnStr(r.bar_number).trim()).find(Boolean); if (bar) nameEl.title = (nameEl.title ? nameEl.title + ' · ' : '') + 'Bar number ' + bar;
  const sideOnly = { p: 'for the plaintiff side', d: 'for the defense side', o: 'for another party the source does not name', u: 'for a party the source does not name' }[sideKey];
  const lines = d3.groups(byRank, (r) => r.status + '|' + cnDay(r.status_date) + '|' + (r.confidence === 'high' ? 'h' : 'm')).flatMap(([k, g]) => {
    const parties = [...new Set(g.map((r) => cnStr(r.represented_party).trim() + cnPartyType(r.party_type)).filter((p) => p && !p.startsWith(' (')))];
    const note = k.endsWith('|m') ? cnConfNote(g) : '';
    return [el('div', { className: 'cn-line' }, el('span', { className: 'cn-for', textContent: parties.length ? 'for ' + joinAnd(parties) : sideOnly }), ' · ',
      el('span', { className: 'cn-st', textContent: cnStatusText(g[0]) })), note ? el('div', { className: 'cn-conf', textContent: note }) : null];
  });
  const last = recs.reduce((a, r) => (cnDay(r.last_observed_date) > a ? cnDay(r.last_observed_date) : a), '');
  const src = cnSourceNodes(recs.flatMap((r) => (Array.isArray(r.sources) ? r.sources : [])));
  return el('li', { className: 'cn-at' + (ended ? ' ended' : '') },
    el('div', { className: 'cn-who' }, nameEl, firm ? el('span', { className: 'cn-firm', textContent: firm.f }) : null),
    ...lines,
    el('div', { className: 'cn-src' }, ...src, last ? (src.length ? ' · ' : '') + 'last seen ' + fmtDate(last) : null));
}
function cnProSeItem(r) {
  const party = cnStr(r.represented_party).trim() || 'A party';
  return el('li', { className: 'cn-at' }, el('div', { className: 'cn-who' }, el('b', { textContent: party }), el('span', { className: 'cn-firm', textContent: 'pro se' })),
    el('div', { className: 'cn-line', textContent: 'Appears without counsel' + (cnDay(r.last_observed_date) ? '; seen ' + fmtDate(cnDay(r.last_observed_date)) : '') }),
    el('div', { className: 'cn-src' }, ...cnSourceNodes(Array.isArray(r.sources) ? r.sources : [])));
}
// The panel on a case page. Counsel matched to parties when the records have any; the names CourtListener lists
// below them, or alone (as before) when there are no matched records.
// ---- Counsel kept apart from counsel of record. data/counsel_appellate.json: the attorneys who argued a Louisiana appeal
// in the Fifth Circuit (its oral-argument feed), tied to a case only through the Fifth Circuit number in data/appeals.json.
// data/counsel_mdl.json: the leadership the court posts for an MDL, shown on a member case as the MDL's leadership and
// never as counsel of record in that case.
let CNX = null; let cnxWait = null; let cnxGen = -1;


const MDL_OF_FLAG = [['OIL_SPILL', 'oilspill'], ['TAXOTERE', 'taxotere'], ['TAXOTERE_EYE', 'taxotere-eye']];
function counselExtraLoad() {
  if (CNX && cnxGen === cnGen) return Promise.resolve(CNX);
  if (!cnxWait) {
    const gen = cnGen;
    cnxWait = Promise.all([cnGet('counsel_appellate').catch(() => null), cnGet('counsel_mdl').catch(() => null)])
      .then(([a, m]) => { CNX = { args: a && Array.isArray(a.arguments) ? a.arguments : [], mdls: m && m.mdls && typeof m.mdls === 'object' ? m.mdls : {} }; return CNX; })
      .finally(() => { cnxGen = gen; cnxWait = null; });
  }
  return cnxWait;
}
// The case page again once the files are in, if the reader is still on it.
function cnxNeed(id) {
  if (CNX && cnxGen === cnGen) return true;
  counselExtraLoad().then(() => { if (state.page === 'case' && state.caseId === id) render(); });
  return !!CNX;
}
// "Argued Dec. 1, 2026: David Mark Bienvenu jr (Appellee-Cross-Appellant), Wilson Lewis Maloz III (Appellant-Cross-Appellee)"
function cnxArgued(id, ca5) {
  if (!cnxNeed(id)) return null;
  const rows = CNX.args.filter((x) => x && x.ca5 === ca5 && isDate(cnStr(x.argued)) && Array.isArray(x.attorneys) && x.attorneys.length);
  if (!rows.length) return null;
  return el('span', { className: 'c cn-arg' }, ...rows.map((x, i) => el('span', {},
    (i ? ' · ' : '') + 'Argued ' + fmtDate(x.argued) + ': ' + x.attorneys.map((a) => cnStr(a.name) + (a.role ? ' (' + cnStr(a.role) + ')' : '')).join(', '),
    cnUrl(x.audio) ? el('a', { className: 'nt', href: x.audio, target: '_blank', rel: 'noopener noreferrer', textContent: ' Recording ↗' }) : null)));
}
// The leadership roster of the MDL a member case belongs to, by the case's CM/ECF flag.
function cnMdlBlock(id, K) {
  const flags = Array.isArray(K.flags) ? K.flags : [];
  const pair = MDL_OF_FLAG.find(([f]) => flags.includes(f));
  if (!pair || !cnxNeed(id)) return null;
  const m = CNX.mdls[pair[1]];
  const tabs = m && Array.isArray(m.tabs) ? m.tabs.filter((t) => t && Array.isArray(t.attorneys) && t.attorneys.length) : [];
  if (!tabs.length) return null;
  const num = cnStr(m.mdl).split('-').pop().replace(/^0+/, '');
  const who = (a) => cnStr(a.name) + (a.tag ? ' ' + cnStr(a.tag) : '') + (a.firm ? ', ' + cnStr(a.firm) : '') + (a.client ? ' (for ' + cnStr(a.client) + ')' : '');
  return el('details', { className: 'cn-cl cn-mdl' },
    el('summary', { textContent: 'Court-appointed leadership of MDL No. ' + num + (m.title ? ', ' + cnStr(m.title) : '') }),
    ...tabs.map((t) => el('div', { className: 'cn-group' }, el('b', { textContent: cnStr(t.role) }), el('span', { textContent: t.attorneys.map(who).join(' · ') }))),
    el('p', { className: 'foot-note' }, 'As posted on the court\u2019s contacts page for the MDL' + (isDate(cnStr(m.read)) ? ', read ' + fmtDate(m.read) : '') +
      '. The page carries no date. These attorneys lead the MDL; the site does not list them as counsel of record in this case. ',
      cnUrl(m.url) ? el('a', { href: m.url, target: '_blank', rel: 'noopener noreferrer', textContent: 'Court page ↗' }) : null));
}

function drawCaseCounsel(id) {
  const K = docketOf(id) || {}; const box = $('c-counsel');
  if (!cnShardFresh(id)) counselShard(id).then(() => { if (state.page === 'case' && state.caseId === id && cnShardFresh(id)) drawCaseCounsel(id); });
  const recs = (cnShardNow(id) || []).filter(cnShown);
  const att = K.attorneys || []; const firms = K.firms || []; const parties = K.parties || [];
  const clGroups = [parties.length ? el('div', { className: 'cn-group' }, el('b', { textContent: 'Parties' }), el('span', { textContent: parties.join(' · ') })) : null,
    att.length ? el('div', { className: 'cn-group' }, el('b', { textContent: 'Attorneys' }), el('span', { textContent: att.join(' · ') })) : null,
    firms.length ? el('div', { className: 'cn-group' }, el('b', { textContent: 'Firms' }), el('span', { textContent: firms.join(' · ') })) : null].filter(Boolean);
  const clWhen = 'From CourtListener' + (K.seen ? ', ' + fmtDate(K.seen) : '') + '.';
  const mdl = cnMdlBlock(id, K);
  if (!recs.length) {
    box.replaceChildren(...(att.length || parties.length ? [...clGroups, el('p', { className: 'foot-note', textContent: clWhen + ' Attorneys are not matched to parties.' })]
      : [el('p', { className: 'dim', textContent: K.case ? 'CourtListener lists no counsel for this case.' : 'Not read from CourtListener yet.' })]), ...(mdl ? [mdl] : []));
    return;
  }
  // One spelling per person across the whole case, so an attorney listed on two sides reads the same on both.
  const nameOf = new Map(d3.groups(recs.filter((r) => !cnIsProSe(r)), cnPersonKey).map(([k, g]) => [k, cnNameOf(g)]));
  // Sides as the records state them; a record whose side the sources do not state goes under "Side not stated".
  const groups = CN_SIDES.map(([k, , label]) => {
    const mine = recs.filter((r) => cnSideOf(r.side) === k);
    const lawyers = d3.groups(mine.filter((r) => !cnIsProSe(r)), cnPersonKey)
      .map(([pk, g]) => ({ g, ended: g.every((r) => CN_ENDED.has(r.status)), name: nameOf.get(pk) || cnNameOf(g) }))
      .sort((a, b) => a.ended - b.ended || a.name.localeCompare(b.name));
    const self = mine.filter(cnIsProSe);
    if (!lawyers.length && !self.length) return null;
    return el('div', { className: 'cn-side' }, el('h3', {}, label, el('span', { className: 'n', textContent: plural(lawyers.length, 'attorney') + (self.length ? ' · ' + fmt.int(self.length) + ' pro se' : '') })),
      el('ul', { className: 'cn-list' }, ...lawyers.map((x) => cnAttorneyItem(x.g, k, x.name)), ...self.map(cnProSeItem)));
  }).filter(Boolean);
  box.replaceChildren(...groups,
    el('p', { className: 'foot-note', textContent: 'An entry shows that the attorney appeared for the party on the date given. It does not show who represents the party today; the docket controls. ' },
      el('a', { href: 'methodology.html#counsel', textContent: 'How we find counsel' })),
    ...(clGroups.length ? [el('details', { className: 'cn-cl' }, el('summary', { textContent: 'Names CourtListener lists for the case (not matched to parties)' }), ...clGroups,
      el('p', { className: 'foot-note', textContent: clWhen }))] : []), ...(mdl ? [mdl] : []));
}

// ---- the Counsel page: #counsel?q=&side=&judge=&year=&nos=&view=attorneys|firms|cases&atty=<norm>&firm=<norm>
const CN_VIEWS = [['attorneys', 'Attorneys'], ['firms', 'Firms'], ['cases', 'Cases']];
const cnNow = { atty: [], firm: [], case: [], dcase: [] };
// Up to three attorneys, each linked; a relationship of medium confidence names its source beside the name.
const cnNames = (list) => { const span = el('span', { className: 'cn-names' }); const shown = list.slice(0, 3);
  shown.forEach((x, i) => span.append(i ? ' ' : '', chip('attorney', { id: x.key, label: x.name, href: cnAttyHref(x.key) }),
    x.med ? el('span', { className: 'cn-med', textContent: ' (' + cnMedTag(x) + ')', title: cnMedTip(x) }) : ''));
  if (list.length > 3) span.append(' and ' + fmt.int(list.length - 3) + ' more'); if (!list.length) span.append(el('span', { className: 'dim', textContent: '—' })); return span; };
const cnDateCell = (r) => el('span', { textContent: r.last ? fmtMDY(r.last) : '—' });
const cnJudgeCell = (r) => (r.judge ? el('a', { className: 'judge', href: judgeHref(r.judge), textContent: r.jn }) : el('span', { className: 'dim', textContent: '—' }));
const cnText = (k) => (r) => el('span', { textContent: r[k] || '—', className: r[k] ? '' : 'dim' });
TABLES['cn-t-atty'] = { rows: () => cnNow.atty, sort: { k: 'matters', dir: -1 }, limit: () => state.cn.limit, cols: [
  { k: 'name', label: 'Attorney' },
  { k: 'firm', label: 'Firm in the latest source', cls: 'txt', render: cnText('firm') },
  { k: 'matters', label: 'Matters', f: fmt.int, num: true, bar: true, title: 'Distinct cases, a group of mass filings counted once' },
  { k: 'cases', label: 'Cases', f: fmt.int, num: true, title: 'Distinct cases' },
  { k: 'pla', label: 'Plaintiff side', f: fmt.int, num: true, title: 'Cases in which the attorney appears for a plaintiff, petitioner, or claimant' },
  { k: 'def', label: 'Defense side', f: fmt.int, num: true, title: 'Cases in which the attorney appears for a defendant or respondent' },
  { k: 'pend', label: 'Pending', f: fmt.int, num: true, title: 'Pending civil cases in which the attorney has not withdrawn, been substituted, or been terminated', hide: () => !cnPending() },
  { k: 'last', label: 'Latest seen', cls: 'mono', render: cnDateCell }] };
TABLES['cn-t-firm'] = { rows: () => cnNow.firm, sort: { k: 'matters', dir: -1 }, limit: () => state.cn.limit, cols: [
  { k: 'name', label: 'Firm' },
  { k: 'atts', label: 'Attorneys', f: fmt.int, num: true },
  { k: 'matters', label: 'Matters', f: fmt.int, num: true, bar: true, title: 'Distinct cases, a group of mass filings counted once' },
  { k: 'cases', label: 'Cases', f: fmt.int, num: true, title: 'Distinct cases' },
  { k: 'pla', label: 'Plaintiff side', f: fmt.int, num: true },
  { k: 'def', label: 'Defense side', f: fmt.int, num: true },
  { k: 'pend', label: 'Pending', f: fmt.int, num: true, title: 'Pending civil cases in which an attorney of the firm has not withdrawn, been substituted, or been terminated', hide: () => !cnPending() },
  { k: 'last', label: 'Latest seen', cls: 'mono', render: cnDateCell }] };
TABLES['cn-t-case'] = { rows: () => cnNow.case, sort: { k: 'last', dir: -1 }, limit: () => state.cn.limit, cols: [
  { k: 'name', label: 'Case' },
  { k: 'title', label: 'Name', cls: 'ev', render: cnText('title') },
  { k: 'jn', label: 'Judge', cls: 'txt', render: cnJudgeCell },
  { k: 'year', label: 'Filed', num: true, f: (v) => (v ? String(v) : '—') },
  { k: 'st', label: 'Status', cls: 'txt', sortVal: (r) => (r.st === 'Pending' ? 0 : 1), render: (r) => el('span', { className: r.st === 'Pending' ? 'cn-open' : 'dim', textContent: r.st || '\u2014' }), hide: () => !cnPending() },
  { k: 'next', label: 'Next setting', cls: 'mono', sortVal: (r) => r.next || '9999', render: (r) => el('span', { textContent: r.next ? cnWhen(r.next) : '', title: r.nextWhat || '' }), hide: (all) => !all.some((r) => r.next) },
  { k: 'pla', label: 'Plaintiff-side counsel', cls: 'wrap', render: (r) => cnNames(r.pla), sortVal: (r) => r.pla.length },
  { k: 'def', label: 'Defense-side counsel', cls: 'wrap', render: (r) => cnNames(r.def), sortVal: (r) => r.def.length },
  { k: 'oth', label: 'Counsel for other parties', cls: 'wrap', render: (r) => cnNames(r.oth), sortVal: (r) => r.oth.length, hide: (all) => !all.some((r) => r.oth.length) },
  { k: 'uns', label: 'Counsel, side not stated', cls: 'wrap', render: (r) => cnNames(r.uns), sortVal: (r) => r.uns.length, hide: (all) => !all.some((r) => r.uns.length) },
  { k: 'last', label: 'Latest seen', cls: 'mono', render: cnDateCell }] };
TABLES['cn-t-dcase'] = { rows: () => cnNow.dcase, sort: { k: 'last', dir: -1 }, limit: () => state.cn.dlimit, cols: [
  { k: 'name', label: 'Case', sortVal: (r) => cnCaseOrder(r.code), render: (r) => { const a = el('a', { href: r.href, className: 'cn-cno' + (r.ended ? ' ended' : ''), textContent: r.code });
    a.dataset.tip = [r.statusL, r.last ? 'Latest seen ' + fmtDate(r.last) : '', r.methods, r.note].filter(Boolean).join('\n');
    const src = r.url ? el('a', { className: 'cn-src', href: r.url, target: '_blank', rel: 'noopener noreferrer', textContent: '\u2197', title: 'Source: ' + r.methods }) : null;
    if (src) src.setAttribute('aria-label', 'Source for ' + r.code);
    return el('span', {}, a, src); } },
  { k: 'title', label: 'Name', cls: 'ev', render: cnText('title') },
  { k: 'jn', label: 'Judge', cls: 'txt', render: cnJudgeCell },
  { k: 'year', label: 'Filed', num: true, f: (v) => (v ? String(v) : '\u2014') },
  { k: 'atts', label: 'Attorneys', cls: 'wrap', render: (r) => cnNames(r.atts), sortVal: (r) => r.atts.length, hide: () => !state.cn.firm },
  { k: 'party', label: 'Party represented', cls: 'wrap cn-pcol', render: (r) => el('span', { textContent: r.party || '' }) },
  { k: 'sideL', label: 'Side', cls: 'txt', render: (r) => el('span', { className: 'cn-side ' + r.sideK, textContent: r.sideL }) },
  { k: 'statusL', label: 'Status', cls: 'txt', sortVal: (r) => r.rank, render: (r) => el('span', { className: 'cn-stat' + (r.ended ? ' ended' : ''), textContent: r.ended ? r.statusL : '' }), hide: (all) => !all.some((r) => r.ended) }] };
// The filters in words, for the line under each heading.
function cnScope() {
  const F = state.cn; const S = state.stats;
  return [F.judge ? 'cases before Judge ' + S.names[F.judge] : '', F.nos ? caseNoun[F.nos] : '', F.year === 'tracked' ? 'filed since ' + CN_TRACKED_FROM : F.year ? 'filed in ' + F.year : '', F.side ? cnSideLabel[F.side].toLowerCase() : '',
    F.party ? 'counsel for \u201c' + F.party + '\u201d' : '', F.q && !F.atty && !F.firm ? 'matching \u201c' + F.q + '\u201d' : ''].filter(Boolean);
}
function renderCounsel() {
  document.title = 'Counsel · EDLA Analyzer';
  const F = state.cn; const msg = $('cn-msg');
  const panes = ['cn-bar', 'cn-home', 'cn-list-panel', 'cn-detail'];
  if ((!CNS || cnsGen !== cnGen) && !cnsFailed) counselLoad().then(() => { if (state.page === 'counsel') renderCounsel(); });
  if (!CNS || CNS.none) {
    panes.forEach((id) => { $(id).hidden = true; }); $('cn-sent').hidden = true; $('cn-sent-foot').hidden = true; $('cn-sugg').hidden = true;
    msg.hidden = false; msg.className = 'status' + (cnsFailed && !CNS ? ' err' : '');
    if (cnsFailed && !CNS) msg.replaceChildren('The counsel data did not load. ', el('button', { type: 'button', className: 'linklike', textContent: 'Try again', onclick: () => { cnsFailed = false; renderCounsel(); } }));
    else msg.textContent = !CNS ? 'Reading the counsel records…' : 'Counsel of record has not been collected yet. The updater adds attorneys and firms from public records as it reads them, and this page lists them once the first records are written.';
    return;
  }
  msg.hidden = true; msg.textContent = '';
  const detail = !!(F.atty || F.firm);
  $('cn-bar').hidden = true;
  drawCnSentence(); drawCnSugg();
  const dir = !detail && !!F.view;
  $('cn-detail').hidden = !detail; $('cn-list-panel').hidden = !dir; $('cn-home').hidden = detail || dir;
  if (detail) drawCnDetail(); else if (dir) drawCnList(); else drawCnHome();
}
// Attorneys and firms whose names hold every word typed, most cases first.
function drawCnSugg() {
  const box = $('cn-sugg'); const q = state.cn.q.trim().toLowerCase(); const X = cnIndex();
  const words = q.split(/\s+/).filter(Boolean);
  if (!X || q.length < 2 || document.activeElement !== $('cn-q')) { box.hidden = true; box.replaceChildren(); return; }
  const hits = (m, ok) => [...m.values()].filter((a) => ok(a) && words.every((w) => a.lname.includes(w))).sort((a, b) => b.n - a.n || a.name.localeCompare(b.name));
  const items = [...hits(X.persons, (a) => cnIsAtty(a.name)).slice(0, 6).map((a) => ({ kind: 'Attorney', label: a.name, sub: plural(a.n, 'case') + (a.firm ? ' · ' + a.firm : ''), href: cnAttyHref(a.key) })),
    ...hits(X.firms, () => true).slice(0, 3).map((a) => ({ kind: 'Firm', label: a.name, sub: plural(a.n, 'case') + ' · ' + plural(a.people.size, 'attorney'), href: hashFor('counsel', { cn: { firm: a.key } }) })),
    ...hits(X.parties, () => true).slice(0, 3).map((a) => ({ kind: 'Client', label: a.name, sub: 'Who represents it: ' + plural(a.n, 'case'), href: hashFor('counsel', { cn: { party: a.name } }) }))];
  box.hidden = !items.length;
  box.replaceChildren(...items.map((x) => el('a', { className: 'cn-sg', href: x.href }, el('span', { className: 'k', textContent: x.kind }), el('b', { textContent: x.label }), el('small', { textContent: x.sub }))));
}
// One ranked list: place, name with a line beneath, a bar, and the count.
function cnBoard(box, list, empty) {
  if (!list.length) { box.replaceChildren(el('p', { className: 'empty', textContent: empty })); return; }
  const max = list[0].n || 1; const place = cnPlaces(list);
  box.replaceChildren(el('ol', { className: 'cn-lb' }, ...list.map((x, i) => { const bar = el('i'); bar.style.width = (x.n / max) * 100 + '%';
    const a = el('a', { className: 'cn-lr', href: x.href }, el('span', { className: 'cn-rk', textContent: String(place[i]) }),
      el('span', { className: 'cn-nm' }, el('b', { textContent: x.name }), x.sub ? el('small', { textContent: x.sub }) : null),
      el('span', { className: 'cn-br' }, bar), el('span', { className: 'cn-v', textContent: fmt.int(x.n) }));
    a.dataset.tip = x.name + '\n' + plural(x.n, 'case') + (x.tip ? '\n' + x.tip : ''); return el('li', {}, a); })));
}
// The leader board: one list, a side and attorneys or firms picked by two switches, five rows, then the rest on request.
// Counts are matters: a case, or a group of mass filings (cnClusters) counted once.
const CN_LB_SHOW = 5; const CN_LB_MAX = 25;
// The board follows the sentence at the top of the page: attorneys or firms (cnLB.by), and the side (state.cn.side;
// either side when none is picked).
const cnLB = { by: 'pn', open: false, pend: false };
function drawCnBoard() {
  const X = cnIndex(); const F = state.cn; const PB = cnPending(); if (!PB) cnLB.pend = false;
  const rows = cnLB.pend ? cnFiltered(X).filter((r) => PB.has(r.case) && !CN_ENDED.has(r.status)) : cnFiltered(X);
  const pendW = cnLB.pend ? 'pending ' : '';
  const side = F.side; const { by } = cnLB; const isA = by === 'pn';
  const ag = new Map(cnAgg(rows, by).map((x) => [x.key, x]));
  const L = cnLeaders(rows, by, side, X.unit).slice(0, CN_LB_MAX).map((x) => { const a = ag.get(x.key);
    const ppl = isA ? 0 : new Set(rows.filter((r) => r.fn === x.key && (side ? r.side === side : r.side === 'p' || r.side === 'd') && r.atty).map((r) => r.pn)).size;
    const grouped = x.nc > x.n ? plural(x.nc, 'case') + ', mass filings counted once' : '';
    return { ...x, name: a.name, sub: [isA ? a.firm || '' : plural(ppl, 'attorney'), grouped].filter(Boolean).join(' \u00b7 '), href: cnHref(isA ? { atty: x.key, side: '' } : { firm: x.key, side: '' }),
      tip: [x.nc > x.n ? plural(x.nc, 'case') + ' in all' : '', isA && a.judges.size ? 'Before ' + plural(a.judges.size, 'judge') : ''].filter(Boolean).join('\n') }; });
  const forWhom = { p: 'for plaintiffs', d: 'for defendants', o: 'for other parties', u: 'for a party whose side the sources do not state' }[side] || '';
  const top = L.length ? L.filter((x) => x.n === L[0].n) : [];
  if (L.length && L[0].n > 1 && top.length <= 3) {
    const who = joinAnd(top.map((x) => x.name)); const lead = isA ? '' : 'Attorneys at ';
    setHead('h-cn-lb', top.length === 1 ? `${lead}${who} ${isA ? 'appears' : 'appear'}${forWhom ? ' ' + forWhom : ''} in more ${pendW}matters than any other ${isA ? 'attorney' : 'firm'}: ${fmt.int(L[0].n)}.`
      : `${lead}${who} each appear${forWhom ? ' ' + forWhom : ''} in ${fmt.int(L[0].n)} ${pendW}matters, more than any other ${isA ? 'attorney' : 'firm'}.`);
  } else setPlain('h-cn-lb', 'Counsel with the most cases');
  const box = $('cn-lb'); const shown = cnLB.open ? L : L.slice(0, CN_LB_SHOW);
  cnBoard(box, shown, `No ${isA ? 'attorney' : 'firm'} on this side matches these filters.`);
  if (PB) box.prepend(tabs({ items: [['all', 'All cases on file'], ['pend', 'Pending cases']], active: cnLB.pend ? 'pend' : 'all', label: 'Cases counted', onChange: (k) => { cnLB.pend = k === 'pend'; cnLB.open = false; drawCnBoard(); } }).el);
  box.closest('.cn-board').classList.toggle('df', side === 'd');
  if (L.length > CN_LB_SHOW) { const b = el('button', { type: 'button', className: 'linklike cn-all', textContent: cnLB.open ? 'Show the top ' + CN_LB_SHOW : 'Show the top ' + L.length });
    b.addEventListener('click', () => { cnLB.open = !cnLB.open; drawCnBoard(); }); box.append(el('div', { className: 'cn-lb-foot' }, b, el('a', { className: 'more-link', href: cnHref({ q: F.q, side, view: isA ? 'attorneys' : 'firms' }), textContent: 'Full directory' }))); }
  const onSide = (r) => (side ? r.side === side : r.side === 'p' || r.side === 'd');
  const sideCases = new Set(rows.filter(onSide).map((r) => r.case));
  const firmCases = new Set(rows.filter((r) => onSide(r) && r.fn).map((r) => r.case));
  cnInfo('cn-lb-i', 'A matter is one case, or one group of mass filings: five or more cases with the same plaintiff-side attorneys against the same defendant, counted once.'
    + (cnLB.pend ? '\nPending cases: open civil cases on the site\u2019s list of pending cases in which the attorney has not withdrawn, been substituted, or been terminated.' : '')
    + (isA ? '' : `\nA firm is on file for ${fmt.int(firmCases.size)} of the ${plural(sideCases.size, 'case')} with ${{ p: 'plaintiff-side counsel', d: 'defense-side counsel', o: 'counsel for other parties', u: 'counsel for a party of unstated side' }[side] || 'counsel on either side'}. Where a case\u2019s source does not name the firm, the attorney\u2019s firm in other filings is used.`));
}
function drawCnHome() {
  const X = cnIndex(); const F = state.cn; const rows = cnFiltered(X);
  const Fm = new Map(cnAgg(rows, 'fn').map((a) => [a.key, a]));
  // A client picked: who represents it, and on which side.
  const pb = $('cn-party'); pb.hidden = !F.party;
  if (F.party) { const pc = new Set(rows.map((r) => r.case)); const ps = (sd) => new Set(rows.filter((r) => r.side === sd).map((r) => r.case)).size;
    pb.replaceChildren(el('span', { className: 'k', textContent: 'Client' }), el('b', { textContent: F.party }),
      el('span', { textContent: `${plural(pc.size, 'case')} on file: ${fmt.int(ps('p'))} as a plaintiff, ${fmt.int(ps('d'))} as a defendant` }),
      el('a', { className: 'more-link', href: cnHref({ party: '' }), textContent: 'Clear' })); }
  drawCnBoard();
  // Counsel moves: appearances, withdrawals, substitutions, and firm changes, newest first.
  const moves = cnMoves(rows, todayIso(), 30);
  $('cn-new-count').textContent = moves.length ? plural(moves.length, 'move') + ' in 30 days' : '';
  if (moves.length) { const ap = moves.filter((m) => m.kind === 'appeared').length; const out = moves.filter((m) => m.kind === 'withdrew' || m.kind === 'substituted' || m.kind === 'terminated').length;
    const mv = moves.filter((m) => m.kind === 'moved').length;
    setHead('h-cn-new', `In the last 30 days, ${plural(ap, 'attorney appearance')}, ${plural(out, 'withdrawal or substitution', 'withdrawals or substitutions')}, and ${plural(mv, 'change of firm', 'changes of firm')} are on file.`); }
  else setPlain('h-cn-new', 'Counsel moves');
  const VERB = { appeared: 'Appeared', withdrew: 'Withdrew', substituted: 'Substituted out', terminated: 'Terminated', moved: 'Now at' };
  $('cn-new').replaceChildren(...(moves.length ? [drawer(moves.map((m) => { const P = CNS.people[m.p];
    const t = (X.infoOf(m.case) || {}).title;
    return el('li', { className: 'cn-mv ' + m.kind },
      el('span', { className: 'cn-mv-d', textContent: fmtShort(m.date) }),
      el('span', { className: 'cn-mv-k', textContent: VERB[m.kind] }),
      el('span', { className: 'cn-mv-b' }, chip('attorney', { id: m.pn, label: P.name, href: cnAttyHref(m.pn) }),
        m.kind === 'moved' ? ' ' + m.firm + (m.from ? ' (earlier ' + m.from + ')' : '') : ' ' + (m.side === 'p' ? 'for the plaintiff side' : 'for the defense side') + (m.party ? ', ' + m.party : ''),
        m.case ? el('span', { className: 'cn-mv-c' }, ' in ', el('a', { href: caseHref(m.case), textContent: t ? capShort(t) : m.case })) : null)); }), { limit: 8, className: 'cn-moves', more: (k) => 'Show all ' + fmt.int(k) + ' moves' })]
    : [el('p', { className: 'empty', textContent: 'No appearance or withdrawal in the last 30 days matches these filters.' })]));
  $('cn-dir-go').href = cnHref({ q: F.q, view: 'attorneys' });
  const keepSide = F.side; F.side = ''; const all = cnFiltered(X); F.side = keepSide;
  drawCnRivals(X, all, new Map(cnAgg(all, 'fn').map((a) => [a.key, a])));
  drawScoreBoard($('cn-sc'));
  const tcRedraw = () => { if (state.page === 'counsel') drawTrialCounsel($('cn-tc'), { judge: state.cn.judge, side: state.cn.side, lock: !!state.cn.side, redraw: tcRedraw }); };
  tcRedraw();
}
// The rivalry chart: the plaintiff-side firms (left) and defense-side firms (right) that face each other in the most
// matters, the top CN_RIV_N on each side, joined by ribbons as wide as the matters the two share. A ribbon opens the
// matchup.
const CN_RIV_N = 8;
function cnRivals(pairs, k = CN_RIV_N) {
  const tot = (side) => { const m = new Map(); pairs.forEach((x) => m.set(x[side], (m.get(x[side]) || 0) + x.n)); return [...m].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1)).slice(0, k).map(([key, n]) => ({ key, n })); };
  // The plaintiff-side firms with the most matters against any defense firm, then the defense firms with the most
  // matters against those, so no firm on the right is drawn for matters against firms the chart leaves out.
  const L = tot('p'); const lk = new Set(L.map((x) => x.key));
  const R = (() => { const m = new Map(); pairs.forEach((x) => { if (lk.has(x.p)) m.set(x.d, (m.get(x.d) || 0) + x.n); }); return [...m].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1)).slice(0, k).map(([key, n]) => ({ key, n })); })();
  const rk = new Set(R.map((x) => x.key));
  const links = pairs.filter((x) => lk.has(x.p) && rk.has(x.d));
  // Each bar's height is its matters against the firms drawn on the other side, so the ribbons fill it exactly.
  const drawn = (list, side) => list.map((f) => ({ ...f, all: f.n, n: links.filter((x) => x[side] === f.key).reduce((t, x) => t + x.n, 0) }));
  return { L: drawn(L, 'p'), R: drawn(R, 'd'), links };
}
function drawCnRivals(X, rows, Fm) {
  const box = $('cn-vs'); const fname = (k) => (Fm.get(k) || { name: k }).name;
  const pairs = cnMatchups(rows, 'fn', 60, X.unit);
  const { L, R, links } = cnRivals(pairs);
  const best = links[0];
  if (best && best.n > 1 && (links.length < 2 || links[1].n < best.n)) setHead('h-cn-vs', `${fname(best.p)} and ${fname(best.d)} face each other in ${fmt.int(best.n)} matters, more than any other pair of firms.`);
  else setPlain('h-cn-vs', 'Firms that most often face each other');
  cnInfo('cn-vs-i', 'Each cell counts the matters in which the plaintiff-side firm (row) and the defense-side firm (column) both appear (a group of mass filings counts once). The eight plaintiff-side firms with the most such matters are the rows, and the eight defense-side firms they meet most are the columns. A case with more than 60 pairs of firms is left out. A cell opens the matchup.');
  if (!links.length) { box.replaceChildren(el('p', { className: 'empty', textContent: 'No firms face each other under these filters.' })); return; }
  // A matrix (Dec. 21, 2026, in place of the ribbon chart): rows the plaintiff-side firms, columns the defense-side
  // firms, each cell the matters the two share, shaded on one scale; the row and column totals count only the firms shown.
  const n = new Map(links.map((x) => [x.p + '\u0000' + x.d, x.n])); const max = d3.max(links, (x) => x.n) || 1;
  const short = (k) => { const t = fname(k); return t.length > 34 ? t.slice(0, 32) + '\u2026' : t; };
  const head = el('tr', {}, el('th', { className: 'rv-corner' }, el('span', { className: 'rv-pl', textContent: 'Plaintiff side' }), ' \u2193 v. ', el('span', { className: 'rv-df', textContent: 'Defense side \u2192' })),
    ...R.map((f) => el('th', { className: 'rv-col', title: fname(f.key) }, el('a', { href: cnHref({ firm: f.key }), textContent: short(f.key) }))), el('th', { className: 'rv-tot', textContent: 'Shown' }));
  const body = L.map((f) => el('tr', {}, el('th', { className: 'rv-row', title: fname(f.key) }, el('a', { href: cnHref({ firm: f.key }), textContent: short(f.key) })),
    ...R.map((g) => { const v = n.get(f.key + '\u0000' + g.key) || 0; const td = el('td', { className: 'rv-c' + (v ? '' : ' z') });
      if (v) { const a = el('a', { href: cnHref({ firm: f.key, vs: g.key }), textContent: fmt.int(v), title: fname(f.key) + ' v. ' + fname(g.key) + ': ' + plural(v, 'matter') });
        const t = Math.sqrt(v / max); td.style.background = `color-mix(in srgb, var(--judge) ${Math.round(8 + t * 50)}%, var(--panel))`; td.append(a); }
      return td; }), el('td', { className: 'rv-tot', textContent: fmt.int(f.n) })));
  const foot = el('tr', { className: 'rv-f' }, el('th', { className: 'rv-row', textContent: 'Shown' }), ...R.map((g) => el('td', { className: 'rv-tot', textContent: fmt.int(g.n) })), el('td'));
  box.replaceChildren(el('div', { className: 'rv-wrap' }, el('table', { className: 'rv' }, el('thead', {}, head), el('tbody', {}, ...body, foot))));
}
// The question at the top of the page, as a sentence whose brackets are the filters: "Attorneys for plaintiffs in
// insurance cases before Judge Long, filed in 2026." The board, the moves, and the directory follow it; the rivalry chart
// follows everything but the side.
let cnMeasure = null;
function cnPick(id, options, value, onPick, label) {
  const s = el('select', { className: 'mo-pick', id }); s.setAttribute('aria-label', label);
  options.forEach((o) => s.append(o.tagName ? o : new Option(o[1], o[0])));
  s.value = value; if (s.value !== value && s.options.length) s.selectedIndex = 0;
  s.addEventListener('change', () => onPick(s.value));
  if (!(window.CSS && CSS.supports('field-sizing', 'content'))) requestAnimationFrame(() => {
    if (!s.isConnected) return; const cs = getComputedStyle(s); cnMeasure = cnMeasure || document.createElement('canvas').getContext('2d'); cnMeasure.font = cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
    const t = s.options[s.selectedIndex] ? s.options[s.selectedIndex].text : '';
    s.style.width = Math.ceil(cnMeasure.measureText(t).width + parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight) + 4) + 'px'; });
  return s;
}
function drawCnSentence() {
  const F = state.cn; const X = cnIndex(); const detail = !!(F.atty || F.firm);
  if (document.activeElement !== $('cn-q')) $('cn-q').value = F.q;
  const sent = $('cn-sent'); const foot = $('cn-sent-foot'); sent.hidden = detail; foot.hidden = detail;
  if (detail) return;
  const go = (patch) => { Object.assign(state.cn, patch, { limit: 100 }); cnLB.open = false; renderCounsel(); writeHash(); };
  const seg = (...k) => el('span', { className: 'mo-seg' }, ...k);
  const dir = !!F.view;
  const who = dir ? cnPick('cn-s-by', CN_VIEWS.map(([k, l]) => [k, l]), F.view, (v) => go({ view: v }), 'List')
    : cnPick('cn-s-by', [['pn', 'Attorneys'], ['fn', 'Firms']], cnLB.by, (v) => { cnLB.by = v; cnLB.open = false; drawCnBoard(); }, 'Attorneys or firms');
  const side = cnPick('cn-s-side', [['', 'either side'], ['p', 'plaintiffs'], ['d', 'defendants'], ['o', 'other parties'], ['u', 'a party of unstated side']], F.side, (v) => go({ side: v }), 'Side');
  const save = F.nos; F.nos = ''; const have = new Set(cnFiltered(X).map((r) => r.grp)); F.nos = save;
  const grp = cnPick('cn-s-grp', [['', 'any type of case'], ...CASE_GROUPS.filter(([k]) => k !== 'other' && (have.has(k) || k === F.nos)).map(([k, , n]) => [k, n])], F.nos, (v) => go({ nos: v }), 'Type of case');
  const judge = cnPick('cn-s-judge', [['', 'any judge'], ...judgesAlpha().map((j) => [j.code, 'Judge ' + j.name])], F.judge, (v) => go({ judge: v }), 'Judge');
  const years = [...new Set(X.rows.map((r) => r.year).filter(Boolean))].sort((a, b) => b - a).map(String);
  if (F.year && F.year !== 'tracked' && !years.includes(F.year)) years.unshift(F.year);
  const year = cnPick('cn-s-year', [['', 'in any year'], ['tracked', 'since ' + CN_TRACKED_FROM], ...years.map((y) => [y, 'in ' + y])], F.year, (v) => go({ year: v }), 'Year filed');
  sent.replaceChildren(who, ' for ', side, ' in ', grp, ' before ', seg(judge, ','), ' filed ', seg(year, '.'));
  const any = F.q || F.side || F.judge || F.year || F.nos || F.party;
  foot.replaceChildren(...[any ? el('a', { className: 'mo-clear', href: hashFor('counsel', { cn: { view: F.view } }), textContent: 'Clear the choices' }) : null,
    F.party ? el('span', { className: 'cn-party-on' }, 'Client: ', el('b', { textContent: F.party }), ' ', el('a', { href: cnHref({ party: '', view: F.view }), textContent: '\u00d7', title: 'Remove the client' })) : null,
    dir ? el('a', { className: 'mo-pend', href: cnHref({ view: '' }), textContent: '\u2190 Counsel home' }) : el('a', { className: 'mo-pend', href: cnHref({ q: F.q, view: cnLB.by === 'fn' ? 'firms' : 'attorneys' }), textContent: 'Full directory \u2192' }),
    el('button', { type: 'button', className: 'mo-csv', textContent: 'Export CSV', onclick: () => document.querySelector('[data-csv="cn"]').click() })].filter(Boolean));
}
function cnTopText(list, noun) {
  if (!list.length) return '';
  const n = list[0].matters; const top = list.filter((r) => r.matters === n);
  if (n < 2 || top.length > 3) return '';
  return top.length === 1 ? `${top[0].name} appears in more of these matters than any other ${noun}: ${fmt.int(n)}` + (top[0].cases > n ? ` (${plural(top[0].cases, 'case')}).` : '.')
    : `${joinAnd(top.map((r) => r.name))} each appear in ${fmt.int(n)} of these matters, more than any other ${noun}.`;
}
function drawCnList() {
  $('cn-dir-back').href = cnHref({ q: state.cn.q });
  const X = cnIndex(); const F = state.cn; const rows = cnFiltered(X); const view = F.view || 'attorneys';
  const scopeTail = () => (F.year === 'tracked' ? ' filed since ' + CN_TRACKED_FROM : F.year ? ' filed in ' + F.year : '');
  const cases = new Set(rows.map((r) => r.case)); const people = new Set(rows.filter((r) => r.atty).map((r) => r.pn)); const firms = new Set(rows.filter((r) => r.fn).map((r) => r.fn));
  const firmCases = new Set(rows.filter((r) => r.fn).map((r) => r.case));  // the firms view counts the cases that name a firm
  const count = { attorneys: people.size, firms: firms.size, cases: cases.size };
  $('cn-tabs').replaceChildren(...CN_VIEWS.map(([k, l]) => { const b = el('button', { type: 'button', role: 'tab' }, l, el('span', { className: 'tabn', textContent: fmt.int(count[k]) }));
    b.setAttribute('aria-selected', String(k === view)); b.addEventListener('click', () => { state.cn.view = k; state.cn.limit = 100; renderCounsel(); writeHash(); }); return b; }));
  const byCases = (a, b) => b.matters - a.matters || b.cases - a.cases || a.name.localeCompare(b.name);
  const mat = (a) => new Set([...a.cases].map(X.unit)).size;
  const PB = cnPending(); const pendBy = (by) => { const m = new Map(); if (PB) rows.forEach((r) => { if (!r[by] || CN_ENDED.has(r.status) || !PB.has(r.case)) return; let x = m.get(r[by]); if (!x) m.set(r[by], (x = new Set())); x.add(r.case); }); return m; };
  const pA = view === 'attorneys' ? pendBy('pn') : new Map(); const pF = view === 'firms' ? pendBy('fn') : new Map();
  cnNow.atty = view === 'attorneys' ? cnAgg(rows.filter((r) => r.atty), 'pn').map((a) => ({ code: a.key, name: a.name, href: cnHref({ atty: a.key }), firm: a.firm, matters: mat(a), cases: a.cases.size, pla: a.side.p.size, def: a.side.d.size, oth: a.side.o.size, uns: a.side.u.size, judges: a.judges.size, pend: (pA.get(a.key) || new Set()).size, last: a.last })).sort(byCases) : [];
  cnNow.firm = view === 'firms' ? cnAgg(rows.filter((r) => r.fn), 'fn').map((a) => ({ code: a.key, name: a.name, href: cnHref({ firm: a.key }), atts: a.people.size, matters: mat(a), cases: a.cases.size, pla: a.side.p.size, def: a.side.d.size, oth: a.side.o.size, uns: a.side.u.size, judges: a.judges.size, pend: (pF.get(a.key) || new Set()).size, last: a.last })).sort(byCases) : [];
  cnNow.case = view === 'cases' ? cnCaseRows(rows) : [];
  const list = view === 'attorneys' ? cnNow.atty : view === 'firms' ? cnNow.firm : cnNow.case;
  const head = view === 'attorneys' ? cnTopText(cnNow.atty, 'attorney') : view === 'firms' ? cnTopText(cnNow.firm, 'firm') : '';
  // With a side picked, the list holds that side's counsel alone, so the heading counts those cases.
  const sideHead = { p: 'Plaintiff-side counsel is identified in', d: 'Defense-side counsel is identified in', o: 'Counsel for other parties is identified in', u: 'Counsel for a party whose side the sources do not state appears in' }[F.side];
  if (view === 'cases' && cases.size && sideHead) setHead('h-cn-list', `${sideHead} ${plural(cases.size, 'case')}${scopeTail()}.`);
  else if (view === 'cases' && cases.size) { const both = cnNow.case.filter((r) => r.pla.length && r.def.length).length; setHead('h-cn-list', `Counsel is identified on both sides in ${fmt.int(both)} of these ${plural(cases.size, 'case')}.`); }
  else if (head) setHead('h-cn-list', head);
  else setPlain('h-cn-list', view === 'firms' ? 'Firms' : view === 'cases' ? 'Cases' : 'Attorneys');
  $('cn-count').textContent = plural(list.length, view === 'attorneys' ? 'attorney' : view === 'firms' ? 'firm' : 'case') + (view !== 'cases' ? ' · ' + plural((view === 'firms' ? firmCases : cases).size, 'case') : '');
  const scope = cnScope();
  $('cn-list-cap').textContent = scope.length ? cap(scope.join(' \u00b7 ')) + '.' : '';
  $('cn-list-cap').hidden = !scope.length;
  [['attorneys', 'cn-w-atty', 'cn-t-atty'], ['firms', 'cn-w-firm', 'cn-t-firm'], ['cases', 'cn-w-case', 'cn-t-case']].forEach(([k, w, t]) => { $(w).hidden = k !== view; if (k === view) drawTable(t); });
  if (!list.length) $(view === 'attorneys' ? 'cn-t-atty' : view === 'firms' ? 'cn-t-firm' : 'cn-t-case').replaceChildren(el('tbody', {}, el('tr', {}, el('td', { className: 'txt dim', textContent: 'No counsel on file matches these filters.' }))));
  $('cn-more').hidden = list.length <= F.limit; $('cn-more').textContent = 'Show more (' + fmt.int(Math.min(F.limit, list.length)) + ' of ' + fmt.int(list.length) + ')';
}
// ---- an attorney's or a firm's page: a scouting report. Who the attorney is, where the cases are, who sits across the
// aisle, the clients, the judges, the rulings in these cases, the trials and appeals, then every case.
const cnNone = (t) => el('p', { className: 'empty', textContent: t });
// The info mark beside a heading: the foundation's infoPop, keeping the element's id so later draws find it.
function cnInfo(id, text) { const old = $(id); if (!old) return; const b = infoPop([...text.split('\n'), el('p', {}, el('a', { href: 'methodology.html#counsel', textContent: 'How we count' }))], { label: old.getAttribute('aria-label') || 'About these counts' }); b.id = id; b.classList.add('cn-ip'); old.replaceWith(b); }
// A list that shows `shown` items and the foundation's drawer for the rest.
function cnCapList(items, shown = 5) { return drawer(items, { limit: shown, className: 'cn-list2' }); }
// Bars on one scale, five shown, the rest in the drawer.
function cnBars(rows, shown = 5) { return drawer([...countBars(rows).children], { limit: shown, className: 'sbars cn-dbars' }); }
// Two attorneys (or two firms) head to head: the cases they share, on opposite sides first, the judges, and the rulings.
function drawCnVs(X, fr, by, key, name, isA) {
  const F = state.cn; const S = state.stats; const box = $('cn-d-vs');
  if (!F.vs || F.vs === key) { box.hidden = true; return; }
  const other = fr.find((r) => r[by] === F.vs); box.hidden = false;
  $('cn-d-vs-x').href = cnHref({ [isA ? 'atty' : 'firm']: key });
  const oname = other ? (isA ? CNS.people[other.p].name : CNS.firms[other.f].name) : F.vs;
  const sideMap = (k) => { const m = new Map(); fr.forEach((r) => { if (r[by] !== k) return; let x = m.get(r.case); if (!x) m.set(r.case, (x = new Set())); x.add(r.side); }); return m; };
  const A = sideMap(key); const B = sideMap(F.vs);
  const shared = [...A.keys()].filter((c) => B.has(c));
  const opposite = shared.filter((c) => (A.get(c).has('p') && B.get(c).has('d')) || (A.get(c).has('d') && B.get(c).has('p')));
  if (opposite.length) setHead('h-cn-dvs', `${name} and ${oname} have been on opposite sides of ${plural(opposite.length, 'case')}` + (shared.length > opposite.length ? ` and on the same side of ${fmt.int(shared.length - opposite.length)}.` : '.'));
  else setPlain('h-cn-dvs', `${name} and ${oname}`);
  const body = $('cn-d-vs-body');
  if (!shared.length) { body.replaceChildren(cnNone('These two do not share a case on file under these filters.')); return; }
  const sideW = (set) => (set.has('p') ? 'plaintiff side' : set.has('d') ? 'defense side' : 'other party');
  const ops = S.recent.filter((o) => isMotion(o) && shared.includes(o.case)); const t = S.tally(ops);
  const jt = d3.rollup(shared, (v) => v.length, (c) => (X.infoOf(c) || {}).judge || '');
  const jl = [...jt].filter(([k]) => k).sort((x, y) => y[1] - x[1]).map(([k, v]) => 'Judge ' + S.names[k] + ' ' + fmt.int(v));
  body.replaceChildren(
    el('div', { className: 'cn-vs-sum' },
      el('div', {}, el('h3', { textContent: 'Judges' }), el('p', { textContent: jl.length ? jl.join(' \u00b7 ') : 'Not on file' })),
      el('div', {}, el('h3', { textContent: 'Rulings on motions in these cases' }), t.known ? ocBar(t, { labels: true }) : el('p', { className: 'dim', textContent: plural(ops.length, 'ruling') + ' on file; outcome not read' }))),
    cnCapList(shared.sort((x, y) => cnCaseOrder(y) - cnCaseOrder(x)).map((c) => { const x = X.infoOf(c) || {};
      return el('li', {}, el('a', { href: caseHref(c), textContent: x.title ? capShort(x.title) : c }),
        el('span', { className: 'dim', textContent: ' \u00b7 ' + [c, x.judge ? 'Judge ' + S.names[x.judge] : '', name + ': ' + sideW(A.get(c)), oname + ': ' + sideW(B.get(c))].filter(Boolean).join(' \u00b7 ') })); }), 8));
}
// The attorney's or firm's pending cases: what is set, what awaits a ruling, and how much of the judge's own work is on
// file (pending.js's involvement points), the next setting first. Sortable; every row opens the case.
const CN_PEND_COLS = [
  ['case', 'Case', '', (r) => cnCaseOrder(r.case)],
  ['judge', 'Judge', '', (r) => r.jn || '~'],
  ['side', 'For', 'The side and party the attorney or firm appears for', (r) => r.forL],
  ['next', 'Next setting', 'The next hearing, conference, or trial day set', (r) => r.next || '9999'],
  ['awaiting', 'Motions awaiting', 'Motions the feed has shown with no ruling matched to them; the figure in parentheses is past its submission date', (r) => r.awaiting * 1000 + r.under],
  ['last', 'Judge\u2019s last action', 'The judge\u2019s latest opinion, order, or proceeding on file', (r) => r.last || ''],
  ['score', 'Points', 'Involvement points: written opinion 5, trial day 5, hearing or conference 3, ruling 2, other order 1 (at most 10 points from other orders)', (r) => r.score],
  ['age', 'Age', 'Time since the case was filed or reopened', (r) => (r.age == null ? 1e9 : -r.age)]];
const cnPendSort = { k: 'next', dir: 1 }; let cnPendShown = 15;
const cnAge = (d) => (d == null ? '\u2014' : d < 60 ? plural(d, 'day') : d < 730 ? fmt.int(Math.round(d / 30.44)) + ' mo.' : fmt.d1(d / 365.25) + ' yr.');
function drawCnPend(X, rows, PB, pend, name, isA, sideOf) {
  const box = $('cn-d-pend'); const body = $('cn-d-pend-body'); const S = state.stats;
  if (!PB) { box.hidden = true; return; }
  box.hidden = false;
  const who = isA ? name : 'The firm\u2019s attorneys';
  const list = [...pend].map((c) => { const r = PB.get(c); const mine = rows.filter((x) => x.case === c && !CN_ENDED.has(x.status));
    const sides = sideOf.get(c) || new Set(); const parties = [...new Set(mine.map((x) => x.party).filter(Boolean))];
    const sideW = sides.has('p') && sides.has('d') ? 'Both sides' : sides.has('p') ? 'Plaintiff' : sides.has('d') ? 'Defense' : 'Other';
    return { ...r, title: r.title || (X.infoOf(c) || {}).title || '', jn: S.names[r.judge] || '', forL: sideW + (parties.length ? ': ' + parties.slice(0, 2).join('; ') + (parties.length > 2 ? '; and ' + fmt.int(parties.length - 2) + ' more' : '') : ''), sideK: sides.has('p') ? 'p' : sides.has('d') ? 'd' : 'o' }; });
  const set = list.filter((r) => r.next).length; const aw = list.filter((r) => r.awaiting).length; const und = list.filter((r) => r.under).length;
  $('cn-d-pend-n').textContent = list.length ? plural(list.length, 'case') : '';
  const has = (k, what) => (k ? `${fmt.int(k)} ${k === 1 ? 'has' : 'have'} ${what}` : `none has ${what}`);
  if (list.length) setHead('cn-h-dpend', `${who} ${isA ? 'is' : 'are'} counsel in ${plural(list.length, 'pending civil case')}; ` + (set ? has(set, 'a hearing, conference, or trial set') + ', and ' : '') + has(aw, 'a motion awaiting a ruling') + (und ? `, ${fmt.int(und)} under submission.` : '.'));
  else setPlain('cn-h-dpend', 'Pending cases');
  cnInfo('cn-d-pend-i', 'A pending case is an open civil case on the site\u2019s list of pending cases (the Federal Judicial Center\u2019s list, carried forward with the cases filed, closed, and reopened since) in which at least one of the '
    + (isA ? 'attorney\u2019s' : 'firm\u2019s') + ' relationships has not ended by withdrawal, substitution, or termination.\nPoints measure the judge\u2019s own work on file in the case: a written opinion the judge signed 5, a trial day 5, a hearing or conference ' + PTS.hearing + ', a ruling on a motion or a judgment 2, any other order 1 (at most ' + PTS.orderCap + ' points from other orders).\nA motion awaiting a ruling is a motion the feed has shown with no later order or opinion matched to it; under submission means its submission date has passed.');
  if (!list.length) { body.replaceChildren(cnNone('None of these cases is on the list of pending cases.')); return; }
  const tbl = el('div', { className: 'scroll' }); const more = el('div');
  const draw = () => {
    const c = CN_PEND_COLS.find((x) => x[0] === cnPendSort.k) || CN_PEND_COLS[3];
    const L = list.slice().sort((a, b) => { const x = c[3](a); const y = c[3](b); return ((typeof x === 'number' ? x - y : String(x).localeCompare(String(y))) * cnPendSort.dir) || (a.next || '9999').localeCompare(b.next || '9999') || b.awaiting - a.awaiting || b.score - a.score || cnCaseOrder(b.case) - cnCaseOrder(a.case); });
    const cols = CN_PEND_COLS.filter(([k]) => k !== 'next' || set);
    const th = el('tr', {}, ...cols.map(([k, label, tip]) => { const t = el('th', { className: ['case', 'judge', 'side'].includes(k) ? '' : 'r', title: tip }); t.dataset.k = k;
      t.setAttribute('aria-sort', k === cnPendSort.k ? (cnPendSort.dir > 0 ? 'ascending' : 'descending') : 'none'); t.append(el('button', { type: 'button', textContent: label })); return t; }));
    const tb = el('tbody', {}, ...L.slice(0, cnPendShown).map((r) => el('tr', { className: r.score ? '' : 'idle' },
      el('td', { className: 'cn-pc' }, el('a', { href: caseHref(r.case), textContent: r.title ? capShort(r.title) : r.case }), el('small', { textContent: r.case + (r.mdl ? ' \u00b7 MDL ' + r.mdl : '') })),
      el('td', { className: 'txt' }, r.judge && r.jn ? el('a', { className: 'judge', href: judgeHref(r.judge), textContent: r.jn }) : el('span', { className: 'dim', textContent: '\u2014' })),
      el('td', { className: 'wrap cn-pf' }, el('span', { className: 'cn-side ' + r.sideK, textContent: r.forL })),
      set ? el('td', { className: 'num' + (r.next ? ' cn-set' : ''), textContent: r.next ? cnWhen(r.next) : '', title: r.nextWhat || '' }, r.next ? el('small', { textContent: r.nextWhat || '' }) : null) : null,
      el('td', { className: 'num', textContent: r.awaiting ? fmt.int(r.awaiting) + (r.under ? ' (' + fmt.int(r.under) + ')' : '') : '' }),
      el('td', { className: 'num', textContent: r.last ? cnWhen(r.last) : '\u2014', title: r.lastWhat || '' }),
      el('td', { className: 'num' }, el('b', { textContent: fmt.int(r.score) })),
      el('td', { className: 'num', textContent: cnAge(r.age) }))));
    tbl.replaceChildren(el('table', { className: 't cn-pend' }, el('thead', {}, th), tb));
    more.replaceChildren(...(L.length > cnPendShown ? [el('button', { type: 'button', className: 'drawer-more', textContent: 'Show all ' + fmt.int(L.length) + ' pending cases', onclick: () => { cnPendShown = 1e9; draw(); } })]
      : cnPendShown > 15 && L.length > 15 ? [el('button', { type: 'button', className: 'drawer-more', textContent: 'Show fewer', onclick: () => { cnPendShown = 15; draw(); } })] : []));
  };
  tbl.addEventListener('click', (e) => { const b = e.target.closest('th button'); if (!b) return; const k = b.parentElement.dataset.k;
    cnPendSort.dir = cnPendSort.k === k ? -cnPendSort.dir : (['case', 'judge', 'side', 'next'].includes(k) ? 1 : -1); cnPendSort.k = k; draw(); });
  body.replaceChildren(tbl, more, el('p', { className: 'foot-note', textContent: 'The judge\u2019s last action and the points count the judge\u2019s written opinions since Jan. 1, 2022, orders since Sept. 17, 2026, and hearings for the last 60 days. A gray row has none of them on file.' }));
  draw();
}
function drawCnDetail() {
  const X = cnIndex(); const F = state.cn; const S = state.stats; const D = state.data; const isA = !!F.atty; const key = isA ? F.atty : F.firm; const by = isA ? 'pn' : 'fn';
  const all = X.rows.filter((r) => r[by] === key); const fr = cnFiltered(X, true); const rows = fr.filter((r) => r[by] === key);
  $('cn-back').href = cnHref({ view: isA ? '' : 'firms' }); $('cn-back').textContent = isA ? '\u2190 All attorneys' : '\u2190 All firms';
  const panels = ['cn-d-rel', 'cn-d-bars', 'cn-d-rec', 'cn-d-vs', 'cn-d-co-w', 'cn-d-atts-w', 'cn-d-mass-w', 'cn-d-pend', 'cn-d-ops', 'cn-d-sc'];
  if (!all.length) {
    $('cn-d-name').textContent = isA ? 'Attorney not found' : 'Firm not found'; $('cn-d-firm').textContent = ''; $('cn-d-badges').replaceChildren(); $('h-cn-detail').textContent = '';
    $('cn-d-sub').textContent = `The counsel records do not name ${isA ? 'an attorney' : 'a firm'} by that name. Search for another spelling.`;
    $('cn-d-kpis').replaceChildren(); panels.forEach((id) => { $(id).hidden = true; });
    cnNow.dcase = []; drawTable('cn-t-dcase'); $('cn-d-more').hidden = true; $('cn-d-note').textContent = '';
    return;
  }
  ['cn-d-rel', 'cn-d-bars', 'cn-d-ops'].forEach((id) => { $(id).hidden = false; });
  const whole = cnAgg(all, by)[0]; const a = cnAgg(rows, by)[0] || { cases: new Set(), side: cnSideSets(), judges: new Set(), people: new Set(), last: '', first: '' };
  const name = whole.name; const n = a.cases.size; const cases = a.cases;
  document.title = name + ' · Counsel · EDLA Analyzer';
  // Who: the name, the firm, bar numbers, badges.
  const firmList = isA ? [...d3.rollup(all.filter((r) => r.f >= 0 && !r.fInf), (v) => ({ name: CNS.firms[v[0].f].name, last: d3.max(v, (r) => r.last) || '' }), (r) => r.fn)].sort((x, y) => y[1].last.localeCompare(x[1].last)) : [];
  $('cn-d-name').textContent = name;
  $('cn-d-firm').replaceChildren(...(isA ? (firmList.length ? [el('a', { href: cnHref({ firm: firmList[0][0] }), textContent: firmList[0][1].name }),
    firmList.length > 1 ? el('span', { className: 'dim', textContent: ' · earlier ' + firmList.slice(1, 3).map(([, f]) => f.name).join('; ') }) : '']
    : [el('span', { className: 'dim', textContent: 'Firm not named in the sources' })]) : [plural(whole.people.size, 'attorney') + ' in the records']));
  const bars = isA ? [...new Set(all.map((r) => CNS.people[r.p].bar))].filter(Boolean) : [];
  // Side of each case for this attorney or firm.
  const sideOf = new Map(); rows.forEach((r) => { let x = sideOf.get(r.case); if (!x) sideOf.set(r.case, (x = new Set())); x.add(r.side); });
  const trials = new Map();
  ((D.trials || {}).trials || []).forEach((t) => { if (cases.has(t.case) && (t.held || (t.days || []).some((d) => d <= todayIso()))) trials.set(t.case, { case: t.case, title: t.title, kind: t.kind, date: (t.days || [])[0] || '', src: 'cal' }); });
  ((D.idb_trials || {}).rows || []).forEach((t) => { if (cases.has(t.case) && t.trial && !trials.has(t.case)) trials.set(t.case, { case: t.case, kind: t.kind === 'bench' ? 'bench' : 'jury', date: t.began || t.term || '', judgment: t.judgment, src: 'idb' }); });
  ((D.trials || {}).decisions || []).forEach((t) => { if (cases.has(t.case) && !trials.has(t.case)) trials.set(t.case, { case: t.case, title: t.title, kind: 'bench', date: t.date, src: 'dec' }); });
  const ca5 = ((D.appeals || {}).appeals || []).filter((x) => cases.has(x.case));
  const PBh = cnPending(); const pendH = cnPendIn(rows, PBh).size;
  const ck = isA ? cnNameKey(name) : '';
  const argued = CNX && ck ? CNX.args.filter((x) => (x.attorneys || []).some((t) => cnNameKey(t.name) === ck)) : [];
  const lead = CNX && ck ? Object.values(CNX.mdls).flatMap((m) => (m.tabs || []).filter((t) => (t.attorneys || []).some((x) => cnNameKey(x.name) === ck)).map((t) => (m.mdl || '') + ' ' + (t.role || t.tab || ''))) : [];
  if (isA && !CNX) counselExtraLoad().then(() => { if (state.page === 'counsel' && state.cn.atty === key) drawCnDetail(); });
  const badge = (t, tip, cls) => el('span', { className: 'cn-badge' + (cls ? ' ' + cls : ''), textContent: t, title: tip || '' });
  $('cn-d-badges').replaceChildren(...[
    a.side.p.size && !a.side.d.size ? badge('Plaintiff side', 'Every case on file is for the plaintiff side', 'pl') : a.side.d.size && !a.side.p.size ? badge('Defense side', 'Every case on file is for the defense side', 'df') : a.side.p.size && a.side.d.size ? badge('Both sides', plural(a.side.p.size, 'case') + ' for plaintiffs, ' + plural(a.side.d.size, 'case') + ' for defendants') : null,
    trials.size ? badge('Tried ' + plural(trials.size, 'case'), 'Trials held in cases on file since 2020', 'hi') : null,
    argued.length ? badge('Argued at the Fifth Circuit' + (argued.length > 1 ? ' \u00d7' + argued.length : ''), argued.map((x) => x.caption + ', ' + fmtDate(x.argued)).join('\n'), 'hi') : null,
    ...lead.slice(0, 2).map((l) => badge('MDL leadership', l.trim(), 'hi')),
    ca5.length ? badge(plural(ca5.length, 'Fifth Circuit decision'), 'Decisions on appeal in cases on file') : null,
    bars.length === 1 ? badge('Bar No. ' + bars[0], 'Louisiana bar number in the filings', 'mono') : bars.length > 1 ? badge(plural(bars.length, 'bar number'), 'More than one attorney may share this name: ' + bars.join(', '), 'mono') : null].filter(Boolean));
  // The finding.
  const sides = [[a.side.p.size, 'for plaintiffs'], [a.side.d.size, 'for defendants'], [a.side.o.size, 'for other parties']].filter(([v]) => v).map(([v, w]) => fmt.int(v) + ' ' + w);
  $('h-cn-detail').textContent = n ? (isA ? `${name} appears in ` : `Attorneys at ${name} appear in `) + plural(n, 'civil case') + ' on file' + (sides.length ? ': ' + joinAnd(sides) : '') + (PBh && pendH ? `, ${fmt.int(pendH)} of them pending.` : '.') : 'No case on file matches these filters.';
  const scope = cnScope();
  $('cn-d-sub').textContent = scope.length ? cap(scope.join(' \u00b7 ')) + ` (${plural(whole.cases.size, 'case')} in all).` : '';
  const matters = new Set([...cases].map(X.unit)).size;
  const PB = cnPending(); const pend = cnPendIn(rows, PB);
  const PL = [...pend].map((c) => PB.get(c));
  const awaiting = d3.sum(PL, (r) => r.awaiting); const under = d3.sum(PL, (r) => r.under);
  const opsN = S.allOpinions.filter((o) => cases.has(o.case) && !Number(o.rr) && o.date <= S.opThrough);
  const nextR = PL.filter((r) => r.next).sort((x, y) => x.next.localeCompare(y.next) || y.score - x.score)[0];
  $('cn-d-kpis').replaceChildren(
    kpi({ label: 'Cases', value: fmt.int(n), sub: matters < n ? fmt.int(matters) + ' matters, mass filings counted once' : 'distinct civil cases' }),
    kpi({ label: 'Pending now', value: PB ? fmt.int(pend.size) : '\u2014', sub: PB ? 'open civil cases, counsel not withdrawn' : 'list of pending cases not built' }),
    kpi({ label: 'Motions awaiting a ruling', value: PB ? fmt.int(awaiting) : '\u2014', sub: PB ? (under ? fmt.int(under) + ' under submission' : 'none under submission') : '' }),
    nextR ? kpi({ label: 'Next setting', value: cnWhen(nextR.next), sub: (nextR.nextWhat || 'Setting') + ', ' + capShort(nextR.title || (X.infoOf(nextR.case) || {}).title || nextR.case), href: caseHref(nextR.case) })
      : kpi({ label: 'Written opinions', value: fmt.int(opsN.length), sub: opsN.length ? 'in these cases, latest ' + cnWhen(opsN[0].date) : 'none on file in these cases' }));
  drawCnPend(X, rows, PB, pend, name, isA, sideOf);
  const dHref = (patch) => cnHref({ [isA ? 'atty' : 'firm']: key, ...patch });
  // Across the aisle.
  const nameOf = (out) => (k) => { const r = X.rows.find((x) => x[out] === k); return r ? (out === 'pn' ? CNS.people[r.p].name : CNS.firms[r.f].name) : k; };
  const opp = cnAcross(fr, by, key, 'pn', false, X.unit); const of = cnAcross(fr, by, key, 'fn', false, X.unit).filter((x) => isA || x.key !== key);
  const nmO = nameOf('pn'); const nmF = nameOf('fn');
  const vsHref = (k) => cnHref({ [isA ? 'atty' : 'firm']: key, vs: k });
  $('cn-d-opp').replaceChildren(opp.length ? cnBars(opp.slice(0, 25).map((x) => ({ label: nmO(x.key), n: x.n, href: isA ? vsHref(x.key) : cnAttyHref(x.key) }))) : cnNone('No opposing counsel on file.'),
    opp.length && isA ? el('p', { className: 'foot-note', textContent: 'Select a name for the matchup.' }) : '');
  $('cn-d-of').replaceChildren(of.length ? cnBars(of.slice(0, 25).map((x) => ({ label: nmF(x.key), n: x.n, href: isA ? cnHref({ firm: x.key }) : vsHref(x.key) }))) : cnNone('No opposing firm on file.'),
    of.length && !isA ? el('p', { className: 'foot-note', textContent: 'Select a firm for the matchup.' }) : '');
  const top1 = (list, nm, text, id, plain) => { if (list.length && list[0].n > 1 && (list.length < 2 || list[1].n < list[0].n)) setHead(id, text(nm(list[0].key), list[0].n)); else setPlain(id, plain); };
  top1(opp, nmO, (o, k) => `${o} has been on the other side in ${fmt.int(k)} of these matters, more than any other attorney.`, 'cn-h-dopp', 'Opposing counsel');
  top1(of, nmF, (o, k) => `${o} has been on the other side in ${fmt.int(k)} matters, more than any other firm.`, 'cn-h-dof', 'Opposing firms');
  // Clients.
  const cl = [...d3.rollup(rows.filter((r) => r.pk), (v) => ({ n: new Set(v.map((r) => X.unit(r.case))).size, name: v[v.length - 1].party }), (r) => r.pk)].map(([k, v]) => ({ key: k, ...v })).sort((x, y) => y.n - x.n || x.name.localeCompare(y.name));
  const rep = cl.filter((x) => x.n > 1);
  if (rep.length && (rep.length < 2 || rep[1].n < rep[0].n)) setHead('cn-h-dcl', `${isA ? name + ' represents' : 'The firm represents'} ${rep[0].name} in ${fmt.int(rep[0].n)} matters, more than any other client.`); else setPlain('cn-h-dcl', 'Repeat clients');
  $('cn-d-cl').closest('.panel').hidden = !rep.length;
  $('cn-d-cl').replaceChildren(rep.length ? cnBars(rep.slice(0, 25).map((x) => ({ label: x.name, n: x.n, href: cnHref({ party: x.name }) })))
    : cl.length ? el('div', {}, cnNone('No client appears in more than one matter.'), el('p', { className: 'foot-note', textContent: 'Clients on file: ' + cl.slice(0, 6).map((x) => x.name).join('; ') + (cl.length > 6 ? '; and ' + fmt.int(cl.length - 6) + ' more.' : '.') }))
      : cnNone('The sources name the side and not the party in these cases.'));
  // Mass filings: groups of cases with the same plaintiff-side attorneys against the same defendant.
  const mass = [...d3.group([...cases].filter((c) => X.clusters.has(c)), (c) => X.clusters.get(c).id)].map(([, L]) => { const g = X.clusters.get(L[0]);
    const fd = L.map((c) => (X.infoOf(c) || {}).filed).filter(Boolean).sort(); const sd = sideOf.get(L[0]);
    return { name: g.name, n: L.length, all: g.n, from: fd[0] || '', to: fd[fd.length - 1] || '', side: sd && sd.has('p') ? 'p' : 'd' }; }).sort((x, y) => y.n - x.n);
  $('cn-d-mass-w').hidden = !mass.length;
  if (mass.length) {
    const inM = d3.sum(mass, (g) => g.n);
    setHead('cn-h-dmass', mass.length === 1 ? `${fmt.int(inM)} of these cases are mass filings against ${mass[0].name}, counted as one matter in the rankings.`
      : `${fmt.int(inM)} of these cases fall in ${fmt.int(mass.length)} groups of mass filings, each counted as one matter in the rankings.`);
    cnInfo('cn-d-mass-i', 'A group of mass filings is five or more cases with the same plaintiff-side attorneys against the same defendant.');
    $('cn-d-mass').replaceChildren(el('ol', { className: 'cn-list2 cn-mass' }, ...mass.map((g) => el('li', {},
      el('a', { href: cnHref({ party: g.name }), textContent: (g.side === 'p' ? 'Against ' : 'For ') + g.name }),
      el('span', { className: 'dim', textContent: ' \u00b7 ' + [plural(g.n, 'case'), g.from ? 'filed ' + (g.from === g.to ? fmtDate(g.from) : fmtDate(g.from) + ' to ' + fmtDate(g.to)) : ''].filter(Boolean).join(' \u00b7 ') })))));
  }
  // Judges.
  const caseOf = new Map(rows.map((r) => [r.case, r]));
  const tallyBy = (f) => d3.rollup([...caseOf.values()], (v) => v.length, f);
  const jt = tallyBy((r) => r.judge || '');
  const jrows = [...jt].filter(([k]) => k).map(([k, v]) => ({ label: 'Judge ' + S.names[k], n: v, href: dHref({ judge: k }) })).sort((x, y) => y.n - x.n || x.label.localeCompare(y.label));
  const tied = jrows.length ? jrows.filter((r) => r.n === jrows[0].n).length : 0;
  if (jrows.length && jrows[0].n > 1) setHead('cn-h-dj', tied > 1 ? `${tied} judges each have ${fmt.int(jrows[0].n)} of these cases, more than any other judge.` : `${jrows[0].label} has more of these cases than any other judge: ${fmt.int(jrows[0].n)}.`);
  else setPlain('cn-h-dj', 'Judges');
  $('cn-d-judges').replaceChildren(jrows.length ? cnBars(jrows) : cnNone('The judge is not on file for these cases.'),
    jt.get('') ? el('p', { className: 'foot-note', textContent: `The judge is not on file for ${plural(jt.get(''), 'case')}${jrows.length ? ' more' : ''}.` }) : '');
  // The motion record (scorecard.js): each motion a written opinion decides, scored for the attorney's or firm's client.
  const scored = scByRuling(drawScoreDetail($('cn-d-sc'), { X, rows, key, by, name, isA,
    redraw: () => { if (state.page === 'counsel' && (isA ? state.cn.atty : state.cn.firm) === key) drawCnDetail(); } }));
  // Written opinions in these cases, newest first: what the judges have written in the attorney's or firm's cases, with
  // the outcome where it is known, the side the attorney or firm is on, and the client's result on each motion scored.
  const opsIn = opsN;
  const box = $('cn-d-rulings');
  if (!opsIn.length) { setPlain('cn-h-dr', 'Written opinions in these cases'); box.replaceChildren(cnNone('No written opinion in these cases is on file.')); }
  else {
    const mot = opsIn.filter(isMotion); const t = S.tally(mot);
    const lt = opsIn[0]; const ltT = capShort(lt.title || (X.infoOf(lt.case) || {}).title || lt.case);
    setHead('cn-h-dr', `${plural(opsIn.length, 'written opinion')} ${opsIn.length === 1 ? 'is' : 'are'} on file in these cases; the latest, in ${ltT}, is dated ${fmtDate(lt.date)}.`);
    const mags = new Map((((D.magistrates || {}).judges) || []).map((m) => [m.code, m.short || m.name]));
    const signer = (o) => (o.mj ? 'Magistrate Judge ' + (mags.get(o.mj) || o.mj) : S.names[o.judge] ? 'Judge ' + S.names[o.judge] : '');
    const cats = [...d3.rollup(mot, (v) => v.length, (o) => o.mcat)].sort((x, y) => y[1] - x[1]).map(([k, v]) => (mcatLabel[k] || 'Other motions') + ' ' + fmt.int(v));
    const summary = mot.length ? `${plural(mot.length, 'ruling')} on motions: ${cats.join(', ')}. Outcome known in ${fmt.int(t.known)}: ${fmt.int(t.granted)} granted in full, ${fmt.int(t.partial)} in part, ${fmt.int(t.denied)} denied.` : '';
    const item = (o) => { const sd = sideOf.get(o.case) || new Set(); const oc = OUTCOMES[o.oc];
      return el('li', { className: 'cn-op' },
        el('span', { className: 'cn-op-d', textContent: cnWhen(o.date) }),
        el('span', { className: 'cn-op-b' }, el('a', { href: caseHref(o.case), textContent: capShort(o.title || (X.infoOf(o.case) || {}).title || o.case) }),
          el('small', { textContent: [o.event, signer(o), o.pages ? plural(o.pages, 'page') : '', sd.has('p') && !sd.has('d') ? (isA ? 'for the plaintiff side' : 'firm for the plaintiff side') : sd.has('d') && !sd.has('p') ? (isA ? 'for the defense side' : 'firm for the defense side') : ''].filter(Boolean).join(' \u00b7 ') })),
        el('span', { className: 'cn-op-oc oc-' + (o.oc === 'granted_leave' ? 'granted' : o.oc === 'denied_wop' ? 'denied' : o.oc) }, oc || '',
          ...[...new Set((scored.get(o.case + '|' + o.doc) || []).map((x) => x.res))].map((r) => el('span', { className: 'sc-res sm sc-' + r, textContent: SC_RES.find(([k]) => k === r)[1] }))),
        o.pdf ? el('a', { className: 'cn-op-pdf', href: o.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF \u2197' }) : el('span')); };
    box.replaceChildren(...(summary ? [el('p', { className: 'cap', textContent: summary })] : []),
      drawer(opsIn.map(item), { limit: 6, className: 'cn-ops', more: (k) => 'Show all ' + fmt.int(k) + ' opinions' }));
  }
  // Practice.
  const gt = tallyBy((r) => r.grp || '');
  const grows = CASE_GROUPS.filter(([k]) => gt.get(k) && k !== 'other').map(([k, l]) => ({ k, label: l, n: gt.get(k), href: dHref({ nos: k }) })).sort((x, y) => y.n - x.n);
  if (grows.length && (grows.length < 2 || grows[1].n < grows[0].n)) setHead('cn-h-dg', `The largest practice area is ${caseNoun[grows[0].k]}: ${fmt.int(grows[0].n)} of ${fmt.int(n)}.`); else setPlain('cn-h-dg', 'Practice');
  const notOn = (gt.get('') || 0) + (gt.get('other') || 0);
  $('cn-d-groups').replaceChildren(grows.length ? cnBars(grows) : cnNone('The type of case is not on file for these cases.'),
    notOn ? el('p', { className: 'foot-note', textContent: `The type of case is not on file, or falls outside these groups, for ${plural(notOn, 'case')}.` }) : '');
  // Trials and the Fifth Circuit.
  const TL = [...trials.values()].sort((x, y) => (y.date || '').localeCompare(x.date || ''));
  $('cn-d-trials-w').hidden = !TL.length; $('cn-d-ca5-w').hidden = !ca5.length && !argued.length; $('cn-d-rec').hidden = !TL.length && !ca5.length && !argued.length;
  $('cn-d-rec').classList.toggle('two', !!TL.length && !!(ca5.length || argued.length));
  if (TL.length) setHead('cn-h-dt', `${isA ? name + ' was' : 'The firm was'} counsel in ${plural(TL.length, 'case')} tried since 2020.`); else setPlain('cn-h-dt', 'Trials');
  const titleOf = (id, t) => { const x = X.infoOf(id); return capShort(t || (x && x.title) || id); };
  const JW = { 1: 'judgment for plaintiff', 2: 'judgment for defendant', 3: 'judgment for both' };
  $('cn-d-trials').replaceChildren(TL.length ? cnCapList(TL.map((t) => el('li', {}, el('a', { href: caseHref(t.case), textContent: titleOf(t.case, t.title) }),
    el('span', { className: 'dim', textContent: ' \u00b7 ' + [t.kind === 'bench' ? 'bench' : 'jury', t.date ? fmtDate(t.date.slice(0, 10)) : '', JW[t.judgment] || '', sideOf.get(t.case) && sideOf.get(t.case).has('p') ? 'for the plaintiff side' : sideOf.get(t.case) && sideOf.get(t.case).has('d') ? 'for the defense side' : ''].filter(Boolean).join(' \u00b7 ') }))))
    : cnNone('No trial on file in these cases since 2020.'));
  if (ca5.length) setHead('cn-h-d5', `The Fifth Circuit has decided ${plural(ca5.length, 'appeal')} in these cases.`); else setPlain('cn-h-d5', 'Fifth Circuit');
  $('cn-d-ca5').replaceChildren(...[ca5.length ? el('ol', { className: 'cn-list2' }, ...ca5.slice().sort((x, y) => y.date.localeCompare(x.date)).map((x) => el('li', {}, el('a', { href: caseHref(x.case), textContent: capShort(x.caption) }),
    el('span', { className: 'dim', textContent: ' \u00b7 ' + [x.disposition, fmtDate(x.date)].filter(Boolean).join(' \u00b7 ') })))) : null,
  argued.length ? el('div', { className: 'cn-argued' }, el('h3', { textContent: 'Arguments' }), el('ol', { className: 'cn-list2' }, ...argued.map((x) => el('li', {}, x.caption, el('span', { className: 'dim', textContent: ' \u00b7 ' + fmtDate(x.argued) + ' \u00b7 ' + ((x.attorneys || []).find((t) => cnNameKey(t.name) === ck) || {}).role }))))) : null,
  !ca5.length && !argued.length ? cnNone('No Fifth Circuit decision or argument on file for these cases.') : null].filter(Boolean));
  // Co-counsel (attorneys) or the firm's attorneys; shown when someone appears in more than one case.
  const co = isA ? cnAcross(fr, by, key, 'pn', true, X.unit) : [];
  $('cn-d-co-w').hidden = !(isA && co.some((x) => x.n > 1));
  if (isA) { const c2 = co.filter((x) => x.n > 1);
    if (c2.length && (c2.length < 2 || c2[1].n < c2[0].n)) setHead('cn-h-dco', `${nmO(c2[0].key)} appears beside ${name} in ${fmt.int(c2[0].n)} matters, more than anyone else.`); else setPlain('cn-h-dco', 'Co-counsel');
    $('cn-d-co').replaceChildren(cnBars(c2.slice(0, 25).map((x) => ({ label: nmO(x.key), n: x.n, href: cnAttyHref(x.key) })))); }
  $('cn-d-atts-w').hidden = isA;
  if (!isA) {
    const ag = cnAgg(rows.filter((r) => r.atty), 'pn').map((x) => ({ label: x.name, n: x.cases.size, href: cnAttyHref(x.key) })).sort((x, y) => y.n - x.n || x.label.localeCompare(y.label));
    if (ag.length > 1 && ag[1].n < ag[0].n) setHead('cn-h-da', `${ag[0].label} appears in more of these cases than anyone else at the firm: ${fmt.int(ag[0].n)} of ${fmt.int(n)}.`); else setPlain('cn-h-da', 'Attorneys at the firm');
    $('cn-d-atts').replaceChildren(ag.length ? cnBars(ag.slice(0, 40)) : cnNone('None.'), ag.length > 40 ? el('p', { className: 'foot-note', textContent: plural(ag.length - 40, 'more attorney') + ' in the case list below.' }) : '');
  }
  // Matchup.
  drawCnVs(X, fr, by, key, name, isA);
  // One row per case, with the parties represented and the status of the latest relationship.
  cnNow.dcase = [...d3.group(rows, (r) => r.case).entries()].map(([id, list]) => {
    const best = list.slice().sort((x, y) => (CN_STATUS_RANK[x.status] ?? 9) - (CN_STATUS_RANK[y.status] ?? 9) || y.last.localeCompare(x.last))[0];
    const parties = [...new Set(list.map((r) => r.party).filter(Boolean))];
    const x = list[0];
    // Relationships of medium confidence carry a note naming their source: for every party in the row when all are
    // medium, else for the parties that rest on medium sources alone.
    const med = list.filter((r) => r.conf === 'medium'); const bits = med.reduce((b, r) => b | r.methods, 0);
    const medFor = [...new Set(med.map((r) => r.party).filter(Boolean))];
    const note = !med.length ? '' : med.length === list.length ? cnMedNote(bits) : (medFor.length ? 'For ' + joinAnd(medFor) + ': ' + cnMedNote(bits).replace(/^F/, 'f') : cnMedNote(bits));
    return { code: id, name: id, href: caseHref(id), title: x.title, judge: x.judge, jn: S.names[x.judge] || '', year: x.year,
      atts: cnPeopleOf(list), note,
      party: parties.join('; '), sideK: list.some((r) => r.side === 'p') ? 'p' : list.some((r) => r.side === 'd') ? 'd' : 'o', sideL: CN_SIDE_KEYS.filter((k) => list.some((r) => r.side === k)).map((k) => ({ p: 'Plaintiff', d: 'Defense', o: 'Other', u: 'Side not stated' }[k])).join(', '),
      statusL: cnStatusShort(best.status, best.last), rank: CN_STATUS_RANK[best.status] ?? 9,
      ended: list.every((r) => CN_ENDED.has(r.status)), last: list.reduce((m, r) => (r.last > m ? r.last : m), ''), url: best.url || (list.find((r) => r.url) || {}).url || '',
      methods: 'From ' + joinAnd([...new Set(list.flatMap((r) => cnMethods(r.methods)))].map((s) => s.toLowerCase())) };
  });
  drawTable('cn-t-dcase');
  const newest = cnNow.dcase.map((r) => (X.infoOf(r.code) || {}).filed).filter(Boolean).sort().pop();
  if (cnNow.dcase.length) setHead('cn-h-dcases', `${plural(cnNow.dcase.length, 'case')} on file` + (newest ? `, the newest filed ${fmtDate(newest)}.` : '.')); else setPlain('cn-h-dcases', 'Cases');
  if (!cnNow.dcase.length) $('cn-t-dcase').replaceChildren(el('tbody', {}, el('tr', {}, el('td', { className: 'txt dim', textContent: 'No cases match these filters.' }))));
  $('cn-d-more').hidden = cnNow.dcase.length <= F.dlimit; $('cn-d-more').textContent = 'Show more (' + fmt.int(Math.min(F.dlimit, cnNow.dcase.length)) + ' of ' + fmt.int(cnNow.dcase.length) + ')';
  $('cn-d-count').textContent = plural(cnNow.dcase.length, 'case');
  $('cn-d-note').textContent = 'An entry shows that the ' + (isA ? 'attorney' : 'firm\u2019s attorney') + ' appeared for the party on the date given. It does not show who represents the party today.';
}
// ---- for other pages (the case dossier, hover cards). counselReady() resolves once the index is loaded.
function counselReady() { return (!CNS || cnsGen !== cnGen) && !cnsFailed ? counselLoad().then(() => !!cnIndex()) : Promise.resolve(!!cnIndex()); }
// The counsel shown for one case, by side: { sides: [{ side, label, attorneys: [{ key, name, firm, firmKey, status, ended }], proSe }] }.
// Sides without counsel or a pro se party are left out. null when the index does not load.
async function caseCounsel(id) {
  await counselReady(); const X = cnIndex(); if (!X) return null;
  const rows = X.rows.filter((r) => r.case === id);
  const sides = CN_SIDES.map(([k, , label]) => { const L = rows.filter((r) => r.side === k);
    const attorneys = [...d3.group(L.filter((r) => r.atty), (r) => r.pn)].map(([pn, g]) => {
      const best = g.slice().sort((x, y) => (CN_STATUS_RANK[x.status] ?? 9) - (CN_STATUS_RANK[y.status] ?? 9) || y.last.localeCompare(x.last))[0];
      const fr = g.find((r) => r.f >= 0 && !r.fInf) || g.find((r) => r.f >= 0);
      return { key: pn, name: CNS.people[best.p].name, firm: fr ? CNS.firms[fr.f].name : '', firmKey: fr ? fr.fn : '', status: CN_STATUS_LABEL[best.status] || '', ended: g.every((r) => CN_ENDED.has(r.status)) }; })
      .sort((x, y) => Number(x.ended) - Number(y.ended) || x.firm.localeCompare(y.firm) || x.name.localeCompare(y.name));
    return { side: k, label, attorneys, proSe: new Set(L.filter((r) => !r.atty).map((r) => r.party || r.pn)).size }; })
    .filter((x) => x.attorneys.length || x.proSe);
  return { sides };
}
// A short record for a hover card: kind 'attorney' (key: the person key), 'firm' (the firm key), or 'party' (a party
// name). { name, cases, matters, judges: [[code, n]], latest, href }, or null when the index is not loaded or the key is
// not on file. judge (optional) adds `before`, the cases before that judge.
function counselBrief(kind, key, judge) {
  const X = cnIndex(); if (!X || !key) return null;
  const by = kind === 'attorney' ? 'pn' : kind === 'firm' ? 'fn' : 'pk'; const k = by === 'pk' ? cnPartyKey(key) : key;
  const rows = X.rows.filter((r) => r[by] === k); if (!rows.length) return null;
  const cases = new Set(rows.map((r) => r.case)); const jm = new Map();
  cases.forEach((c) => { const j = (X.infoOf(c) || {}).judge; if (j) jm.set(j, (jm.get(j) || 0) + 1); });
  const T = by === 'pn' ? X.persons.get(k) : by === 'fn' ? X.firms.get(k) : X.parties.get(k);
  return { name: T ? T.name : key, cases: cases.size, matters: new Set([...cases].map(X.unit)).size, judges: [...jm].sort((x, y) => y[1] - x[1]),
    latest: rows.reduce((m, r) => (r.last > m ? r.last : m), ''), before: judge ? jm.get(judge) || 0 : undefined,
    href: by === 'pn' ? cnAttyHref(k) : by === 'fn' ? hashFor('counsel', { cn: { firm: k } }) : hashFor('counsel', { cn: { party: key } }) };
}
function cnCsv() {
  const X = cnIndex(); const F = state.cn; const S = state.stats;
  if (!X) return [['Counsel of record has not been collected yet.']];
  if (F.atty || F.firm) {
    const by = F.atty ? 'pn' : 'fn'; const key = F.atty || F.firm;
    const PB = cnPending() || new Map(); const pc = (c, k) => (PB.has(c) ? PB.get(c)[k] : '');
    return [['Case', 'Case name', 'Judge', 'Year filed', 'Attorney', 'Bar number', 'Firm', 'Party', 'Party type', 'Side', 'Status', 'Confidence', 'First seen', 'Latest seen', 'Sources', 'Link', 'Case pending', 'Next setting', 'Next setting entry', 'Motions awaiting a ruling', 'Judge involvement points'],
      ...cnFiltered(X, true).filter((r) => r[by] === key).sort((a, b) => b.last.localeCompare(a.last) || a.case.localeCompare(b.case))
        .map((r) => [r.case, r.title, S.names[r.judge] || '', r.year || '', CNS.people[r.p].name, CNS.people[r.p].bar, r.f >= 0 ? CNS.firms[r.f].name + (r.fInf ? ' (from the attorney\u2019s other filings)' : '') : '', r.party, r.ptype,
          cnSideLabel[r.side], cnStatusShort(r.status, r.last), r.conf, r.first, r.last, cnMethods(r.methods).join('; '), r.url,
          PB.size ? (PB.has(r.case) ? 'yes' : 'no') : '', pc(r.case, 'next'), pc(r.case, 'nextWhat'), pc(r.case, 'awaiting'), pc(r.case, 'score')])];
  }
  const view = F.view || 'attorneys'; const rows = cnFiltered(X);
  if (view === 'cases') return [['Case', 'Case name', 'Judge', 'Year filed', 'Status', 'Next setting', 'Plaintiff-side counsel', 'Defense-side counsel', 'Counsel for other parties', 'Counsel, side not stated', 'Latest seen'],
    ...cnCaseRows(rows).sort((a, b) => b.last.localeCompare(a.last)).map((r) => [r.name, r.title, r.jn, r.year || '', r.st, r.next, ...[r.pla, r.def, r.oth, r.uns].map((L) => L.map(cnCsvName).join('; ')), r.last])];
  const agg = cnAgg(view === 'firms' ? rows.filter((r) => r.fn) : rows, view === 'firms' ? 'fn' : 'pn').sort((a, b) => b.cases.size - a.cases.size || a.name.localeCompare(b.name));
  const PB = cnPending(); const by = view === 'firms' ? 'fn' : 'pn'; const pend = new Map();
  if (PB) rows.forEach((r) => { if (!r[by] || CN_ENDED.has(r.status) || !PB.has(r.case)) return; let x = pend.get(r[by]); if (!x) pend.set(r[by], (x = new Set())); x.add(r.case); });
  return [[view === 'firms' ? 'Firm' : 'Attorney', view === 'firms' ? 'Attorneys' : 'Firm in the latest source', 'Cases', 'Pending cases', 'Plaintiff-side cases', 'Defense-side cases', 'Other-party cases', 'Side-not-stated cases', 'Judges', 'First seen', 'Latest seen'],
    ...agg.map((a) => [a.name, view === 'firms' ? a.people.size : a.firm, a.cases.size, PB ? (pend.get(a.key) || new Set()).size : '', a.side.p.size, a.side.d.size, a.side.o.size, a.side.u.size, a.judges.size, a.first, a.last])];
}

export { CNS, caseCounsel, cnCsv, cnFiltered, cnGet, counselBrief, counselReady, cnGen, cnIndex, cnsFailed, cnsGen, cnxArgued, counselLoad, counselStale, drawCaseCounsel, drawCnDetail, drawCnList, drawCnSugg, renderCounsel };
