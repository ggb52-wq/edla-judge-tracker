import { $, CASE_GROUPS, CN_SIDE_CODE, RAW, TABLES, cap, drawTable, el, fact, fmt, fmtDate, fmtMDY, fmtShort, hashFor, isDate, joinAnd, judgeHref, judgesAlpha, kpi, normCase, plural, setHead, state, todayIso, writeHash } from './shared.js';
import { caseIndex } from './judge.js';
import { caseGroup, caseNoun, setPlain } from './motions.js';
import { caseHref } from './cases.js';
import { docketOf } from './notices.js';
import { countBars } from './magistrates.js';
import { render } from './main.js';
// ------------------------------------------------------------ counsel of record
// scripts/counsel.py writes three kinds of file, and the site reads each the first time a page needs it.
// data/counsel_index.json: every relationship of high or medium confidence (attorney, case, party, side, status, the
// first and latest dates a source shows, the sources used as bits, and the best source link), with people and firms
// listed once. data/counsel_coverage.json: how many cases have counsel identified, and from which sources.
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
const cnMethodOf = (k) => CN_METHODS.find(([b, name]) => name === k || String(b) === String(k)) || null;
const cnMethodLabel = (k) => { const m = cnMethodOf(k); return m ? m[2] : cnStr(k).replace(/_/g, ' '); };
const cnMethods = (bits) => CN_METHODS.filter(([b]) => bits & b).map(([, , l]) => l);
const CN_SRC = { docket_text: 'Docket entry', courtlistener_parties: 'CourtListener party list', ia_docket_json: 'Archived docket', document_signature: 'Filing',
  civil_cover_sheet: 'Civil cover sheet', opinion_text: 'Opinion', contribution: 'Contribution', mdl_page: 'MDL page', case_report: 'Courthouse News report', westlaw_docket: 'Westlaw docket' };
const CN_SWEEPS = { recent: 'Attorneys added to a party in new entries, searched daily', added: 'Attorneys added to a party', withdraw: 'Withdrawals, substitutions, and terminations', phv: 'Pro hac vice', enroll: 'Motions to enroll' };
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
// A share of cases: "<1%" for a share above zero that rounds to 0%, and ">99%" for one short of all that rounds to 100%.
const cnPct = (n, d) => (!d ? '\u2014' : n > 0 && n / d < 0.005 ? '<1%' : n < d && n / d >= 0.995 ? '>99%' : fmt.pct0(n / d));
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
    cnsWait = Promise.all([cnGet('counsel_index'), cnGet('counsel_coverage').catch(() => null)])
      .then(([ix, cov]) => { CNS = cnBuild(ix, cov); cnMemo = null; cnsFailed = false; return CNS; })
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
  if (ix.info && typeof ix.info === 'object') Object.entries(ix.info).forEach(([id, v]) => { if (normCase(id) === id && Array.isArray(v)) C.info.set(id, [cnStr(v[0]), cnStr(v[1])]); });
  return C;
}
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
  (CNS.info || new Map()).forEach(([j, t], c) => { if (!judge.has(c) && S.names[j]) judge.set(c, j); if (t && !title.has(c)) title.set(c, t); });
  const info = new Map();
  const infoOf = (id) => { let x = info.get(id); if (!x) { const dk = CI.docket.get(id); x = { judge: judge.get(id) || '', year: cnYear(id), grp: dk ? caseGroup(dk) : '', title: title.get(id) || '' }; info.set(id, x); } return x; };
  const rows = CNS.rows.map((r) => { const x = infoOf(r.case); const P = CNS.people[r.p]; const F = r.f >= 0 ? CNS.firms[r.f] : null;
    return { ...r, ...x, pn: P.norm, fn: F ? F.norm : '', hay: [P.name, F ? F.name : '', r.party, r.case, x.title].join(' | ').toLowerCase() }; });
  // Totals per attorney and per firm across every row, for the search box.
  const tally = (key, nameOf) => { const m = new Map();
    rows.forEach((r) => { const k = r[key]; if (!k) return; let a = m.get(k);
      if (!a) m.set(k, (a = { key: k, name: '', at: '', cases: new Set(), people: new Set(), firm: '', firmAt: '' }));
      a.cases.add(r.case); a.people.add(r.pn);
      if (!a.name || r.last > a.at) { a.name = nameOf(r); a.at = r.last; }
      if (r.f >= 0 && (!a.firm || r.last > a.firmAt)) { a.firm = CNS.firms[r.f].name; a.firmAt = r.last; } });
    m.forEach((a) => { a.n = a.cases.size; a.lname = a.name.toLowerCase(); }); return m; };
  cnMemo = { C: CNS, CI, act: D.case_activity, feed: D.feed, rows, info, infoOf,
    persons: tally('pn', (r) => CNS.people[r.p].name), firms: tally('fn', (r) => CNS.firms[r.f].name) };
  return cnMemo;
}
const cnHref = (patch) => hashFor('counsel', { cn: { ...state.cn, q: '', view: '', atty: '', firm: '', ...patch } });
const cnAttyHref = (norm) => hashFor('counsel', { cn: { atty: norm } });
// The rows the filters keep. noQ leaves out the search box (an attorney's or a firm's own page).
function cnFiltered(X, noQ) {
  const F = state.cn; const words = noQ ? [] : F.q.toLowerCase().split(/\s+/).filter(Boolean);
  return X.rows.filter((r) => (!F.side || r.side === F.side) && (!F.judge || r.judge === F.judge) && (!F.year || (F.year === 'tracked' ? cnTracked(r.case) : String(r.year) === F.year))
    && (!F.nos || r.grp === F.nos) && words.every((w) => r.hay.includes(w)));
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
  const S = state.stats; const by = d3.group(rows, (r) => r.case);
  return [...by.entries()].map(([id, list]) => {
    const x = list[0]; const side = (k) => cnPeopleOf(list.filter((r) => r.side === k));
    return { code: id, name: id, href: caseHref(id), title: x.title, judge: x.judge, jn: S.names[x.judge] || '', year: x.year,
      pla: side('p'), def: side('d'), oth: side('o'), uns: side('u'), last: list.reduce((a, r) => (r.last > a ? r.last : a), '') };
  });
}
// A name in a CSV, with the source of a relationship of medium confidence.
const cnCsvName = (x) => x.name + (x.med ? ' (from ' + cnMedTag(x) + ')' : '');
// The coverage counts: tracked cases (filed since 2022) and every case on file. From the coverage file when it is
// there; otherwise counted here from the index and the site's own list of cases.
function cnCoverage() {
  const c = (CNS && CNS.cov) || {};
  const blk = (b) => (b && typeof b === 'object' && Number.isFinite(+b.total) && +b.total > 0 ? b : null);
  const t = blk(c.tracked) || blk(c); const a = blk(c.all);
  if (t) return { t, a, file: c, derived: false };
  return { t: cnCount(true), a: cnCount(false), file: c, derived: true };
}
function cnCount(tracked) {
  const D = state.data; const inv = new Set(); const add = (id) => { if (/-cv-/.test(id || '') && (!tracked || cnTracked(id))) inv.add(id); };
  [D.orders, D.opinions, D.motions, D.feed, D.dockets].forEach((L) => (L || []).forEach((r) => add(r.case)));
  ((D.case_activity || {}).cases || []).forEach((r) => add(r[0]));
  const rows = CNS.rows.filter((r) => !tracked || cnTracked(r.case)); rows.forEach((r) => inv.add(r.case));
  const set = (f) => new Set(rows.filter(f).map((r) => r.case));
  const p = set((r) => r.side === 'p'); const d = set((r) => r.side === 'd');
  const proSe = [...CNS.proSe].filter((id) => !tracked || cnTracked(id));
  proSe.forEach((id) => inv.add(id));
  return { total: inv.size, with_attorney: set(() => true).size, with_plaintiff_counsel: p.size, with_defense_counsel: d.size, with_both: [...p].filter((id) => d.has(id)).size,
    with_firm: set((r) => r.f >= 0).size, pro_se_cases: proSe.length, relationships: rows.length };
}
// The note every figure on the page carries.
function cnNote() {
  const { t } = cnCoverage();
  return `Counsel identified in ${fmt.int(cnNum(t.with_attorney))} of ${fmt.int(cnNum(t.total))} tracked cases (civil cases filed from ${CN_TRACKED_FROM} through ${todayIso().slice(0, 4)}); figures come from available public records.`;
}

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
  shown.forEach((x, i) => span.append(i ? ', ' : '', el('a', { href: cnAttyHref(x.key), textContent: x.name }),
    x.med ? el('span', { className: 'cn-med', textContent: ' (' + cnMedTag(x) + ')', title: cnMedTip(x) }) : ''));
  if (list.length > 3) span.append(' and ' + fmt.int(list.length - 3) + ' more'); if (!list.length) span.append(el('span', { className: 'dim', textContent: '—' })); return span; };
const cnDateCell = (r) => el('span', { textContent: r.last ? fmtMDY(r.last) : '—' });
const cnJudgeCell = (r) => (r.judge ? el('a', { className: 'judge', href: judgeHref(r.judge), textContent: r.jn }) : el('span', { className: 'dim', textContent: '—' }));
const cnText = (k) => (r) => el('span', { textContent: r[k] || '—', className: r[k] ? '' : 'dim' });
TABLES['cn-t-atty'] = { rows: () => cnNow.atty, sort: { k: 'cases', dir: -1 }, limit: () => state.cn.limit, cols: [
  { k: 'name', label: 'Attorney' },
  { k: 'firm', label: 'Firm in the latest source', cls: 'txt', render: cnText('firm') },
  { k: 'cases', label: 'Cases', f: fmt.int, num: true, bar: true, title: 'Distinct cases' },
  { k: 'pla', label: 'Plaintiff side', f: fmt.int, num: true, title: 'Cases in which the attorney appears for a plaintiff, petitioner, or claimant' },
  { k: 'def', label: 'Defense side', f: fmt.int, num: true, title: 'Cases in which the attorney appears for a defendant or respondent' },
  { k: 'oth', label: 'Other parties', f: fmt.int, num: true, title: 'Cases in which the attorney appears for an intervenor, an interested party, or another party' },
  { k: 'uns', label: 'Side not stated', f: fmt.int, num: true, title: 'Cases in which the attorney appears for a party whose side the sources do not state', hide: (all) => !all.some((r) => r.uns) },
  { k: 'judges', label: 'Judges', f: fmt.int, num: true, title: 'District judges the cases are assigned to' },
  { k: 'last', label: 'Latest seen', cls: 'mono', render: cnDateCell }] };
TABLES['cn-t-firm'] = { rows: () => cnNow.firm, sort: { k: 'cases', dir: -1 }, limit: () => state.cn.limit, cols: [
  { k: 'name', label: 'Firm' },
  { k: 'atts', label: 'Attorneys', f: fmt.int, num: true },
  { k: 'cases', label: 'Cases', f: fmt.int, num: true, bar: true, title: 'Distinct cases' },
  { k: 'pla', label: 'Plaintiff side', f: fmt.int, num: true },
  { k: 'def', label: 'Defense side', f: fmt.int, num: true },
  { k: 'oth', label: 'Other parties', f: fmt.int, num: true, title: 'Cases in which the firm\u2019s attorneys appear for an intervenor, an interested party, or another party' },
  { k: 'uns', label: 'Side not stated', f: fmt.int, num: true, title: 'Cases in which the firm\u2019s attorneys appear for a party whose side the sources do not state', hide: (all) => !all.some((r) => r.uns) },
  { k: 'judges', label: 'Judges', f: fmt.int, num: true },
  { k: 'last', label: 'Latest seen', cls: 'mono', render: cnDateCell }] };
TABLES['cn-t-case'] = { rows: () => cnNow.case, sort: { k: 'last', dir: -1 }, limit: () => state.cn.limit, cols: [
  { k: 'name', label: 'Case' },
  { k: 'title', label: 'Name', cls: 'ev', render: cnText('title') },
  { k: 'jn', label: 'Judge', cls: 'txt', render: cnJudgeCell },
  { k: 'year', label: 'Filed', num: true, f: (v) => (v ? String(v) : '—') },
  { k: 'pla', label: 'Plaintiff-side counsel', cls: 'wrap', render: (r) => cnNames(r.pla), sortVal: (r) => r.pla.length },
  { k: 'def', label: 'Defense-side counsel', cls: 'wrap', render: (r) => cnNames(r.def), sortVal: (r) => r.def.length },
  { k: 'oth', label: 'Counsel for other parties', cls: 'wrap', render: (r) => cnNames(r.oth), sortVal: (r) => r.oth.length, hide: (all) => !all.some((r) => r.oth.length) },
  { k: 'uns', label: 'Counsel, side not stated', cls: 'wrap', render: (r) => cnNames(r.uns), sortVal: (r) => r.uns.length, hide: (all) => !all.some((r) => r.uns.length) },
  { k: 'last', label: 'Latest seen', cls: 'mono', render: cnDateCell }] };
TABLES['cn-t-dcase'] = { rows: () => cnNow.dcase, sort: { k: 'last', dir: -1 }, limit: () => state.cn.dlimit, cols: [
  { k: 'name', label: 'Case' },
  { k: 'title', label: 'Name', cls: 'ev', render: cnText('title') },
  { k: 'jn', label: 'Judge', cls: 'txt', render: cnJudgeCell },
  { k: 'year', label: 'Filed', num: true, f: (v) => (v ? String(v) : '—') },
  { k: 'atts', label: 'Attorneys', cls: 'wrap', render: (r) => cnNames(r.atts), sortVal: (r) => r.atts.length, hide: () => !state.cn.firm },
  { k: 'party', label: 'Party represented', cls: 'wrap cn-party', render: cnText('party') },
  { k: 'sideL', label: 'Side', cls: 'txt', render: cnText('sideL') },
  { k: 'statusL', label: 'Status', cls: 'wrap cn-status', sortVal: (r) => r.rank, render: (r) => el('span', {}, el('span', { className: 'cn-stat' + (r.ended ? ' ended' : ''), textContent: r.statusL }),
    r.note ? el('span', { className: 'cn-conf', textContent: r.note }) : null) },
  { k: 'last', label: 'Latest seen', cls: 'mono', render: cnDateCell },
  { k: 'src', label: 'Source', cls: 'txt', nosort: true, render: (r) => (r.url ? el('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', textContent: 'Source ↗', title: r.methods }) : el('span', { className: 'dim', textContent: r.methods || '—' })) }] };
function cnSelect(sel, opts, v) {
  const sig = opts.map((o) => o[0] + '=' + o[1]).join('|');
  if (sel.dataset.sig !== sig) { sel.replaceChildren(...opts.map(([k, l]) => new Option(l, k))); sel.dataset.sig = sig; }
  sel.value = v; if (sel.value !== v) sel.value = '';
}
// The filters in words, for the line under each heading.
function cnScope() {
  const F = state.cn; const S = state.stats;
  return [F.judge ? 'cases before Judge ' + S.names[F.judge] : '', F.nos ? caseNoun[F.nos] : '', F.year === 'tracked' ? 'filed since ' + CN_TRACKED_FROM : F.year ? 'filed in ' + F.year : '', F.side ? cnSideLabel[F.side].toLowerCase() : '',
    F.q && !F.atty && !F.firm ? 'matching \u201c' + F.q + '\u201d' : ''].filter(Boolean);
}
function renderCounsel() {
  document.title = 'Counsel · EDLA Analyzer';
  const F = state.cn; const msg = $('cn-msg');
  const panes = ['cn-cov-panel', 'cn-bar', 'cn-list-panel', 'cn-detail'];
  if ((!CNS || cnsGen !== cnGen) && !cnsFailed) counselLoad().then(() => { if (state.page === 'counsel') renderCounsel(); });
  if (!CNS || CNS.none) {
    panes.forEach((id) => { $(id).hidden = true; });
    msg.hidden = false; msg.className = 'status' + (cnsFailed && !CNS ? ' err' : '');
    if (cnsFailed && !CNS) msg.replaceChildren('The counsel data did not load. ', el('button', { type: 'button', className: 'linklike', textContent: 'Try again', onclick: () => { cnsFailed = false; renderCounsel(); } }));
    else msg.textContent = !CNS ? 'Reading the counsel records…' : 'Counsel of record has not been collected yet. The updater adds attorneys and firms from public records as it reads them, and this page lists them once the first records are written.';
    return;
  }
  msg.hidden = true; msg.textContent = '';
  const detail = !!(F.atty || F.firm);
  $('cn-cov-panel').hidden = detail; $('cn-bar').hidden = false;  // an attorney's or a firm's page carries the coverage note below its own figures
  if (!detail) drawCnCoverage();
  drawCnFilters();
  $('cn-detail').hidden = !detail; $('cn-list-panel').hidden = detail;
  if (detail) drawCnDetail(); else drawCnList();
}
// A list of tracked cases, from a figure on the coverage panel: the filters on the page do not apply to those figures.
const cnKpiHref = (patch) => hashFor('counsel', { cn: { year: 'tracked', view: 'cases', ...patch } });
function drawCnCoverage() {
  const { t, a, file, derived } = cnCoverage(); const N = cnNum(t.with_attorney); const M = cnNum(t.total);
  if (M) setHead('h-cn-cov', `Counsel is identified in ${fmt.int(N)} of ${fmt.int(M)} civil cases filed since ${CN_TRACKED_FROM} (${cnPct(N, M)}).`);
  else setPlain('h-cn-cov', 'Cases with counsel identified');
  const when = cnDay(file.updated || CNS.updated);
  $('cn-cov-when').textContent = when ? 'as of ' + fmtDate(when) : '';
  const of = (v) => 'of ' + fmt.int(M) + ' cases · ' + cnPct(cnNum(v), M);
  // Each linked figure opens the list of the same tracked cases it counts.
  $('cn-kpis').replaceChildren(
    kpi({ label: 'Counsel identified', value: fmt.int(N), sub: of(N), href: N ? cnKpiHref({}) : null }),
    kpi({ label: 'Plaintiff-side counsel', value: fmt.int(cnNum(t.with_plaintiff_counsel)), sub: of(t.with_plaintiff_counsel), href: cnNum(t.with_plaintiff_counsel) ? cnKpiHref({ side: 'p' }) : null }),
    kpi({ label: 'Defense-side counsel', value: fmt.int(cnNum(t.with_defense_counsel)), sub: of(t.with_defense_counsel), href: cnNum(t.with_defense_counsel) ? cnKpiHref({ side: 'd' }) : null }),
    kpi({ label: 'Both sides', value: fmt.int(cnNum(t.with_both)), sub: of(t.with_both) }),
    kpi({ label: 'Firm identified', value: fmt.int(cnNum(t.with_firm)), sub: of(t.with_firm), href: cnNum(t.with_firm) ? cnKpiHref({ view: 'firms' }) : null }),
    kpi({ label: 'Pro se party', value: fmt.int(cnNum(t.pro_se_cases)), sub: of(t.pro_se_cases) }));
  // Cases by source: the coverage file's counts, else the methods recorded on the index rows.
  const by = t.by_method && typeof t.by_method === 'object' ? t.by_method : null;
  let src = [];
  if (by) src = Object.entries(by).map(([k, v]) => ({ label: cnMethodLabel(k), m: cnMethodOf(k), n: cnNum(v) }));
  else { const rows = CNS.rows.filter((r) => cnTracked(r.case)); src = CN_METHODS.map((m) => ({ label: m[2], m, n: new Set(rows.filter((r) => r.methods & m[0]).map((r) => r.case)).size })); }
  src = src.filter((r) => r.n).sort((x, y) => y.n - x.n);
  // A method's count is a share of the cases with counsel identified; a file whose count runs past N (one written before
  // pro se cases were kept out of the method counts) gets the plain heading.
  if (src.length === 1 && src[0].m && N && src[0].n <= N) setHead('cn-h-src', `${src[0].m[3]} counsel in ${fmt.int(src[0].n)} of these ${fmt.int(N)} cases.`);
  else if (src.length > 1 && src[0].m && N && src[0].n <= N && src[1].n < src[0].n) setHead('cn-h-src', `${src[0].m[3]} counsel in more of these cases than any other source: ${fmt.int(src[0].n)} of ${fmt.int(N)}.`);
  else setPlain('cn-h-src', 'Cases by source of the record');
  $('cn-src').replaceChildren(src.length ? countBars(src) : el('p', { className: 'empty', textContent: 'No sources recorded yet.' }));
  const only = t.only_method && typeof t.only_method === 'object' ? Object.entries(t.only_method).map(([k, v]) => ({ label: cnMethodLabel(k).toLowerCase(), n: cnNum(v && typeof v === 'object' ? v.cases : v) })).filter((x) => x.n) : [];
  $('cn-src-note').textContent = 'A case counts once under each source that names counsel in it.' + (only.length ? ' Cases in which one source alone names counsel: ' + only.sort((x, y) => y.n - x.n).map((x) => x.label + ' ' + fmt.int(x.n)).join(', ') + '.' : '');
  const ia = file.ia && typeof file.ia === 'object' ? file.ia : {};
  // no_information counts cases every source that applies has checked; awaiting, cases not yet checked. A file written
  // before the two were kept apart counted the unchecked cases in both, and the sum then runs past the cases without counsel.
  const awaiting = t.awaiting != null ? cnNum(t.awaiting) : null;
  let noInfo = t.no_information != null ? cnNum(t.no_information) : null;
  if (noInfo != null && awaiting != null && noInfo + awaiting > M - N) noInfo = Math.max(0, noInfo - awaiting);
  const facts = [['Relationships shown', t.relationships, 'attorney, case, and party, high or medium confidence'],
    ['Held back', t.relationships_low, 'low confidence; stored and not shown'],
    ['No counsel found', noInfo, 'cases every source that applies has checked; none names counsel or a pro se party'],
    ['Not yet checked', awaiting, 'cases with no record found that at least one source that applies has not checked yet'],
    ['All civil cases on file', a ? cnNum(a.with_attorney) : null, a ? 'with counsel identified, of ' + fmt.int(cnNum(a.total)) + ' (' + cnPct(cnNum(a.with_attorney), cnNum(a.total)) + ')' : ''],
    ['Archived filings read', ia.pdfs_read, 'Internet Archive copies of filings'],
    ['Stored filings read', ia.storage_pdfs, 'filings read from CourtListener\u2019s file store'],
    // OCR reads scanned filings from either source, so its count stands apart from both.
    ['Pages read by OCR', cnNum(ia.ocr_pages) ? ia.ocr_pages : null, 'scanned pages of archived and stored filings']]
    .filter(([, v]) => v != null && v !== '').map(([k, v, s]) => fact(k, fmt.int(cnNum(v)), s));
  $('cn-facts').replaceChildren(...(facts.length ? facts : [fact('Relationships shown', fmt.int(CNS.rows.length), 'attorney, case, and party')]));
  const sweeps = file.sweeps && typeof file.sweeps === 'object' ? Object.entries(file.sweeps) : [];
  const prog = [];
  const sweepText = ([k, v]) => { const o = v && typeof v === 'object' ? v : {};
    // The daily search of new entries runs again each day: its record carries the day of its last complete run.
    if (k === 'recent') return CN_SWEEPS.recent + (cnDay(o.last_recent) ? ', last complete ' + fmtDate(cnDay(o.last_recent)) : o.in_progress ? ', under way' : ', not yet run');
    return (CN_SWEEPS[k] || cap(k.replace(/_/g, ' '))) + ', ' + plural(cnNum(o.pages), 'page') + ' read' + (cnDay(o.finished) ? ', finished ' + fmtDate(cnDay(o.finished)) : cnDay(o.started) ? ', under way' : ', not started'); };
  if (sweeps.length) prog.push(el('p', {}, 'CourtListener searches of docket text: ' + sweeps.map(sweepText).join('; ') + '.'));
  if (Object.keys(ia).length) prog.push(el('p', {}, `Internet Archive: ${plural(cnNum(ia.mapped), 'case')} matched to an archived docket; ${plural(cnNum(ia.verified), 'archived item')} confirmed for the case by CourtListener\u2019s docket number, by a docket file that names the case, or by the CM/ECF stamp on a filing; ${plural(cnNum(ia.listed), 'file list')} read; ${plural(cnNum(ia.pdfs_read), 'filing')} read.`));
  if (ia.storage_pdfs != null) prog.push(el('p', {}, `CourtListener\u2019s public file store: ${plural(cnNum(ia.storage_pdfs), 'filing')} read, without API calls.`));
  if (cnNum(ia.ocr_pages)) prog.push(el('p', {}, `Scanned filings from either source: ${plural(cnNum(ia.ocr_pages), 'page')} read by OCR.`));
  if (file.cl_calls_24h != null) prog.push(el('p', {}, `CourtListener calls for counsel in the last 24 hours: ${fmt.int(cnNum(file.cl_calls_24h))}.`));
  if (derived) prog.push(el('p', {}, 'The coverage file is not on file, so these counts come from the counsel index and the site\u2019s own list of cases.'));
  $('cn-progress').hidden = !prog.length; $('cn-progress-body').replaceChildren(...prog);
  $('cn-cov-note').textContent = cnNote();
}
function drawCnFilters() {
  const F = state.cn; const X = cnIndex();
  if (document.activeElement !== $('cn-q')) $('cn-q').value = F.q;
  $('cn-q').closest('label').hidden = !!(F.atty || F.firm);
  cnSelect($('cn-side'), [['', 'All sides'], ...CN_SIDES.map(([k, , l]) => [k, l])], F.side);
  cnSelect($('cn-judge'), [['', 'All judges'], ...judgesAlpha().map((j) => [j.code, 'Judge ' + j.name])], F.judge);
  const years = [...new Set(X.rows.map((r) => r.year).filter(Boolean))].sort((a, b) => b - a).map(String);
  if (F.year && F.year !== 'tracked' && !years.includes(F.year)) years.unshift(F.year);
  cnSelect($('cn-year'), [['', 'All years'], ['tracked', 'Filed since ' + CN_TRACKED_FROM], ...years.map((y) => [y, y])], F.year);
  const grps = new Set(X.rows.map((r) => r.grp));
  cnSelect($('cn-nos'), [['', 'All types of case'], ...CASE_GROUPS.filter(([k]) => grps.has(k) || k === F.nos).map(([k, l]) => [k, l])], F.nos);
  const any = F.q || F.side || F.judge || F.year || F.nos;
  $('cn-clear').hidden = !any; $('cn-clear').href = hashFor('counsel', { cn: { view: F.view, atty: F.atty, firm: F.firm } });
}
function cnTopText(list, noun, total) {
  if (!list.length) return '';
  const n = list[0].cases; const top = list.filter((r) => r.cases === n);
  if (n < 2 || top.length > 3) return '';
  return top.length === 1 ? `${top[0].name} appears in more of these cases than any other ${noun}: ${fmt.int(n)} of ${fmt.int(total)}.`
    : `${joinAnd(top.map((r) => r.name))} appear in the most of these cases: ${fmt.int(n)} of ${fmt.int(total)} each.`;
}
function drawCnList() {
  const X = cnIndex(); const F = state.cn; const rows = cnFiltered(X); const view = F.view || 'attorneys';
  const scopeTail = () => (F.year === 'tracked' ? ' filed since ' + CN_TRACKED_FROM : F.year ? ' filed in ' + F.year : '');
  const cases = new Set(rows.map((r) => r.case)); const people = new Set(rows.map((r) => r.pn)); const firms = new Set(rows.filter((r) => r.fn).map((r) => r.fn));
  const firmCases = new Set(rows.filter((r) => r.fn).map((r) => r.case));  // the firms view counts the cases that name a firm
  const count = { attorneys: people.size, firms: firms.size, cases: cases.size };
  $('cn-tabs').replaceChildren(...CN_VIEWS.map(([k, l]) => { const b = el('button', { type: 'button', role: 'tab' }, l, el('span', { className: 'tabn', textContent: fmt.int(count[k]) }));
    b.setAttribute('aria-selected', String(k === view)); b.addEventListener('click', () => { state.cn.view = k === 'attorneys' ? '' : k; state.cn.limit = 100; renderCounsel(); writeHash(); }); return b; }));
  const byCases = (a, b) => b.cases - a.cases || a.name.localeCompare(b.name);
  cnNow.atty = view === 'attorneys' ? cnAgg(rows, 'pn').map((a) => ({ code: a.key, name: a.name, href: cnHref({ atty: a.key }), firm: a.firm, cases: a.cases.size, pla: a.side.p.size, def: a.side.d.size, oth: a.side.o.size, uns: a.side.u.size, judges: a.judges.size, last: a.last })).sort(byCases) : [];
  cnNow.firm = view === 'firms' ? cnAgg(rows.filter((r) => r.fn), 'fn').map((a) => ({ code: a.key, name: a.name, href: cnHref({ firm: a.key }), atts: a.people.size, cases: a.cases.size, pla: a.side.p.size, def: a.side.d.size, oth: a.side.o.size, uns: a.side.u.size, judges: a.judges.size, last: a.last })).sort(byCases) : [];
  cnNow.case = view === 'cases' ? cnCaseRows(rows) : [];
  const list = view === 'attorneys' ? cnNow.atty : view === 'firms' ? cnNow.firm : cnNow.case;
  const head = view === 'attorneys' ? cnTopText(cnNow.atty, 'attorney', cases.size) : view === 'firms' ? cnTopText(cnNow.firm, 'firm', firmCases.size) : '';
  // With a side picked, the list holds that side's counsel alone, so the heading counts those cases.
  const sideHead = { p: 'Plaintiff-side counsel is identified in', d: 'Defense-side counsel is identified in', o: 'Counsel for other parties is identified in', u: 'Counsel for a party whose side the sources do not state appears in' }[F.side];
  if (view === 'cases' && cases.size && sideHead) setHead('h-cn-list', `${sideHead} ${plural(cases.size, 'case')}${scopeTail()}.`);
  else if (view === 'cases' && cases.size) { const both = cnNow.case.filter((r) => r.pla.length && r.def.length).length; setHead('h-cn-list', `Counsel is identified on both sides in ${fmt.int(both)} of these ${plural(cases.size, 'case')}.`); }
  else if (head) setHead('h-cn-list', head);
  else setPlain('h-cn-list', view === 'firms' ? 'Firms' : view === 'cases' ? 'Cases' : 'Attorneys');
  $('cn-count').textContent = plural(list.length, view === 'attorneys' ? 'attorney' : view === 'firms' ? 'firm' : 'case') + (view !== 'cases' ? ' · ' + plural((view === 'firms' ? firmCases : cases).size, 'case') : '');
  const scope = cnScope();
  $('cn-list-cap').textContent = (scope.length ? cap(scope.join(' · ')) + '. ' : '') + (view === 'attorneys' ? 'Each attorney\u2019s distinct cases, by the side of the party represented. A case with an attorney on both sides counts once on each.'
    : view === 'firms' ? 'Each firm\u2019s distinct cases, from the firm named in each case\u2019s source. Firms are not tracked over time; an attorney can appear under several firms.'
      : 'Each case with counsel identified, and the attorneys on each side. A source in parentheses beside a name marks an entry of medium confidence that rests on that source. When the parentheses also name a party, the entry for that party is the one of medium confidence.');
  [['attorneys', 'cn-w-atty', 'cn-t-atty'], ['firms', 'cn-w-firm', 'cn-t-firm'], ['cases', 'cn-w-case', 'cn-t-case']].forEach(([k, w, t]) => { $(w).hidden = k !== view; if (k === view) drawTable(t); });
  if (!list.length) $(view === 'attorneys' ? 'cn-t-atty' : view === 'firms' ? 'cn-t-firm' : 'cn-t-case').replaceChildren(el('tbody', {}, el('tr', {}, el('td', { className: 'txt dim', textContent: 'No counsel on file matches these filters.' }))));
  $('cn-more').hidden = list.length <= F.limit; $('cn-more').textContent = 'Show more (' + fmt.int(Math.min(F.limit, list.length)) + ' of ' + fmt.int(list.length) + ')';
  $('cn-list-note').textContent = cnNote();
}
function drawCnDetail() {
  const X = cnIndex(); const F = state.cn; const S = state.stats; const isA = !!F.atty; const key = isA ? F.atty : F.firm; const by = isA ? 'pn' : 'fn';
  const all = X.rows.filter((r) => r[by] === key); const rows = cnFiltered(X, true).filter((r) => r[by] === key);
  const noun = isA ? 'attorney' : 'firm';
  $('cn-back').textContent = isA ? 'All attorneys' : 'All firms'; $('cn-back').href = cnHref({ view: isA ? '' : 'firms' });
  const bars = ['cn-d-judges', 'cn-d-groups', 'cn-d-years', 'cn-d-atts'];
  if (!all.length) {
    setPlain('h-cn-detail', isA ? 'Attorney not found' : 'Firm not found');
    $('cn-d-sub').textContent = `The counsel records do not name ${isA ? 'an attorney' : 'a firm'} by that name. Search the lists for another spelling.`;
    $('cn-d-kpis').replaceChildren(); bars.forEach((id) => $(id).replaceChildren()); $('cn-d-bars').hidden = true;
    cnNow.dcase = []; drawTable('cn-t-dcase'); $('cn-d-more').hidden = true; $('cn-d-note').textContent = cnNote();
    return;
  }
  $('cn-d-bars').hidden = false;
  const whole = cnAgg(all, by)[0]; const a = cnAgg(rows, by)[0] || { cases: new Set(), side: cnSideSets(), judges: new Set(), people: new Set(), last: '', first: '' };
  const name = whole.name; const n = a.cases.size;
  document.title = name + ' · Counsel · EDLA Analyzer';
  const sides = [[a.side.p.size, 'on the plaintiff side'], [a.side.d.size, 'on the defense side'], [a.side.o.size, 'for other parties'], [a.side.u.size, 'for a party whose side the sources do not state']]
    .filter(([v]) => v).map(([v, w]) => fmt.int(v) + ' ' + w);
  const scope = cnScope();
  if (n) setHead('h-cn-detail', (isA ? `${name} appears as counsel in ` : `Attorneys at ${name} appear as counsel in `) + plural(n, 'civil case') + ' on file' + (sides.length ? ': ' + joinAnd(sides) : '') + '.');
  else setPlain('h-cn-detail', name);
  const P = isA ? [...new Set(all.map((r) => CNS.people[r.p].bar))].filter(Boolean) : [];
  const firmList = isA ? [...d3.rollup(all.filter((r) => r.f >= 0), (v) => ({ name: CNS.firms[v[0].f].name, last: d3.max(v, (r) => r.last) || '' }), (r) => r.fn)].sort((x, y) => y[1].last.localeCompare(x[1].last)) : [];
  $('cn-d-sub').replaceChildren(...[
    scope.length ? cap(scope.join(' · ')) + ` (${plural(whole.cases.size, 'case')} in all).` : '',
    firmList.length ? (scope.length ? ' ' : '') + 'Firms named in the sources, latest first: ' : '', ...firmList.flatMap(([norm, f], i) => [i ? '; ' : '', el('a', { href: cnHref({ firm: norm }), textContent: f.name })]),
    firmList.length ? '.' : '',
    P.length ? ' Bar number' + (P.length > 1 ? 's' : '') + ' in the filings: ' + P.join(', ') + '.' + (P.length > 1 ? ' More than one attorney may share this name.' : '') : '',
    !isA ? ' ' + plural(whole.people.size, 'attorney') + ' in the sources.' : ''].filter((x) => x !== ''));
  const dHref = (patch) => cnHref({ [isA ? 'atty' : 'firm']: key, ...patch });
  $('cn-d-kpis').replaceChildren(
    kpi({ label: 'Cases', value: fmt.int(n), sub: 'distinct cases on file' }),
    kpi({ label: 'Plaintiff side', value: fmt.int(a.side.p.size), sub: 'plaintiffs, petitioners, claimants' }),
    kpi({ label: 'Defense side', value: fmt.int(a.side.d.size), sub: 'defendants and respondents' }),
    kpi({ label: 'Other parties', value: fmt.int(a.side.o.size), sub: 'intervenors and others' }),
    // A party whose side the sources do not state takes the place of the judges' count (the chart below lists the judges).
    a.side.u.size ? kpi({ label: 'Side not stated', value: fmt.int(a.side.u.size), sub: 'the sources do not state the side' })
      : kpi({ label: 'Judges', value: fmt.int(a.judges.size), sub: 'district judges assigned' }),
    kpi({ label: 'Latest seen', value: a.last ? fmtShort(a.last) : '—', sub: a.last ? a.last.slice(0, 4) + (a.first ? ' · first ' + fmtDate(a.first) : '') : 'no date in the sources' }));
  // Distinct cases by judge, type of case, and year in the case number.
  const caseOf = new Map(rows.map((r) => [r.case, r]));
  const tallyBy = (f) => d3.rollup([...caseOf.values()], (v) => v.length, f);
  const jt = tallyBy((r) => r.judge || '');
  const jrows = [...jt].filter(([k]) => k).map(([k, v]) => ({ label: 'Judge ' + S.names[k], n: v, href: dHref({ judge: k }) })).sort((x, y) => y.n - x.n || x.label.localeCompare(y.label));
  if (jt.get('')) jrows.push({ label: 'Judge not on file', n: jt.get('') });
  const named = jrows.filter((r) => r.href);         // the judges, without the row for cases whose judge is not on file
  const tied = named.length ? named.filter((r) => r.n === named[0].n).length : 0;
  if (named.length && n) setHead('cn-h-dj', (tied > 1 ? `${tied} judges each have ${fmt.int(named[0].n)} of these cases` : `${named[0].label} has the most of these cases: ${fmt.int(named[0].n)} of ${fmt.int(n)}`) + '.');
  else setPlain('cn-h-dj', 'Cases by judge');
  $('cn-d-judges').replaceChildren(jrows.length ? countBars(jrows) : el('p', { className: 'empty', textContent: 'None.' }));
  const gt = tallyBy((r) => r.grp || '');
  const grows = CASE_GROUPS.filter(([k]) => gt.get(k)).map(([k, l]) => ({ k, label: l, n: gt.get(k), href: dHref({ nos: k }) })).sort((x, y) => y.n - x.n);
  if (gt.get('')) grows.push({ label: 'Type of case not on file', n: gt.get('') });
  const gtop = grows.filter((r) => r.k)[0];
  if (gtop && n && grows.filter((r) => r.k && r.n === gtop.n).length === 1) setHead('cn-h-dg', `The largest group is ${caseNoun[gtop.k]}: ${fmt.int(gtop.n)} of ${fmt.int(n)}.`); else setPlain('cn-h-dg', 'Type of case');
  $('cn-d-groups').replaceChildren(grows.length ? countBars(grows) : el('p', { className: 'empty', textContent: 'None.' }));
  const yt = tallyBy((r) => r.year);
  const yrows = [...yt].filter(([y]) => y).sort((x, y) => y[0] - x[0]).map(([y, v]) => ({ label: String(y), n: v, href: dHref({ year: String(y) }) }));
  const ytop = yrows.slice().sort((x, y) => y.n - x.n)[0];
  if (ytop && n > 1 && yrows.filter((r) => r.n === ytop.n).length === 1) setHead('cn-h-dy', `More of these cases were filed in ${ytop.label} than in any other year: ${fmt.int(ytop.n)} of ${fmt.int(n)}.`); else setPlain('cn-h-dy', 'Year filed');
  $('cn-d-years').replaceChildren(yrows.length ? countBars(yrows) : el('p', { className: 'empty', textContent: 'None.' }));
  $('cn-d-atts-w').hidden = isA;
  if (!isA) {
    const ag = cnAgg(rows, 'pn').map((x) => ({ label: x.name, n: x.cases.size, href: cnAttyHref(x.key) })).sort((x, y) => y.n - x.n || x.label.localeCompare(y.label));
    if (ag.length === 1 && n) setHead('cn-h-da', `${ag[0].label} is the only attorney at the firm in these cases.`);
    else if (ag.length && n) setHead('cn-h-da', ag[1].n === ag[0].n ? `${plural(ag.length, 'attorney')} at the firm appear in these cases.` : `${ag[0].label} appears in more of these cases than anyone else at the firm: ${fmt.int(ag[0].n)} of ${fmt.int(n)}.`);
    else setPlain('cn-h-da', 'Attorneys at the firm');
    $('cn-d-atts').replaceChildren(ag.length ? countBars(ag.slice(0, 15)) : el('p', { className: 'empty', textContent: 'None.' }),
      ag.length > 15 ? el('p', { className: 'foot-note', textContent: plural(ag.length - 15, 'more attorney') + ' in the case list below.' }) : '');
  }
  // One row per case, with the parties represented and the status of the latest relationship.
  cnNow.dcase = [...d3.group(rows, (r) => r.case).entries()].map(([id, list]) => {
    const best = list.slice().sort((x, y) => (CN_STATUS_RANK[x.status] ?? 9) - (CN_STATUS_RANK[y.status] ?? 9) || y.last.localeCompare(x.last))[0];
    const parties = [...new Set(list.map((r) => r.party || CN_SIDE_PARTY[r.side]))];
    const x = list[0];
    // Relationships of medium confidence carry a note naming their source: for every party in the row when all are
    // medium, else for the parties that rest on medium sources alone.
    const med = list.filter((r) => r.conf === 'medium'); const bits = med.reduce((b, r) => b | r.methods, 0);
    const medFor = [...new Set(med.map((r) => r.party).filter(Boolean))];
    const note = !med.length ? '' : med.length === list.length ? cnMedNote(bits) : (medFor.length ? 'For ' + joinAnd(medFor) + ': ' + cnMedNote(bits).replace(/^F/, 'f') : cnMedNote(bits));
    return { code: id, name: id, href: caseHref(id), title: x.title, judge: x.judge, jn: S.names[x.judge] || '', year: x.year,
      atts: cnPeopleOf(list), note,
      party: parties.join('; '), sideL: CN_SIDE_KEYS.filter((k) => list.some((r) => r.side === k)).map((k) => ({ p: 'Plaintiff', d: 'Defense', o: 'Other', u: 'Side not stated' }[k])).join(', '),
      statusL: cnStatusShort(best.status, best.last), rank: CN_STATUS_RANK[best.status] ?? 9,
      ended: list.every((r) => CN_ENDED.has(r.status)), last: list.reduce((m, r) => (r.last > m ? r.last : m), ''), url: best.url || (list.find((r) => r.url) || {}).url || '',
      methods: 'From ' + joinAnd([...new Set(list.flatMap((r) => cnMethods(r.methods)))].map((s) => s.toLowerCase())) };
  });
  drawTable('cn-t-dcase');
  if (!cnNow.dcase.length) $('cn-t-dcase').replaceChildren(el('tbody', {}, el('tr', {}, el('td', { className: 'txt dim', textContent: 'No cases match these filters.' }))));
  $('cn-d-more').hidden = cnNow.dcase.length <= F.dlimit; $('cn-d-more').textContent = 'Show more (' + fmt.int(Math.min(F.dlimit, cnNow.dcase.length)) + ' of ' + fmt.int(cnNow.dcase.length) + ')';
  $('cn-d-note').textContent = cnNote() + ' An entry shows that the ' + (isA ? 'attorney' : 'firm\u2019s attorney') + ' appeared for the party on the date given. It does not show who represents the party today.';
}
function cnCsv() {
  const X = cnIndex(); const F = state.cn; const S = state.stats;
  if (!X) return [['Counsel of record has not been collected yet.']];
  if (F.atty || F.firm) {
    const by = F.atty ? 'pn' : 'fn'; const key = F.atty || F.firm;
    return [['Case', 'Case name', 'Judge', 'Year filed', 'Attorney', 'Bar number', 'Firm', 'Party', 'Party type', 'Side', 'Status', 'Confidence', 'First seen', 'Latest seen', 'Sources', 'Link'],
      ...cnFiltered(X, true).filter((r) => r[by] === key).sort((a, b) => b.last.localeCompare(a.last) || a.case.localeCompare(b.case))
        .map((r) => [r.case, r.title, S.names[r.judge] || '', r.year || '', CNS.people[r.p].name, CNS.people[r.p].bar, r.f >= 0 ? CNS.firms[r.f].name : '', r.party, r.ptype,
          cnSideLabel[r.side], cnStatusShort(r.status, r.last), r.conf, r.first, r.last, cnMethods(r.methods).join('; '), r.url])];
  }
  const view = F.view || 'attorneys'; const rows = cnFiltered(X);
  if (view === 'cases') return [['Case', 'Case name', 'Judge', 'Year filed', 'Plaintiff-side counsel', 'Defense-side counsel', 'Counsel for other parties', 'Counsel, side not stated', 'Latest seen'],
    ...cnCaseRows(rows).sort((a, b) => b.last.localeCompare(a.last)).map((r) => [r.name, r.title, r.jn, r.year || '', ...[r.pla, r.def, r.oth, r.uns].map((L) => L.map(cnCsvName).join('; ')), r.last])];
  const agg = cnAgg(view === 'firms' ? rows.filter((r) => r.fn) : rows, view === 'firms' ? 'fn' : 'pn').sort((a, b) => b.cases.size - a.cases.size || a.name.localeCompare(b.name));
  return [[view === 'firms' ? 'Firm' : 'Attorney', view === 'firms' ? 'Attorneys' : 'Firm in the latest source', 'Cases', 'Plaintiff-side cases', 'Defense-side cases', 'Other-party cases', 'Side-not-stated cases', 'Judges', 'First seen', 'Latest seen'],
    ...agg.map((a) => [a.name, view === 'firms' ? a.people.size : a.firm, a.cases.size, a.side.p.size, a.side.d.size, a.side.o.size, a.side.u.size, a.judges.size, a.first, a.last])];
}

export { CNS, cnCsv, cnGen, cnIndex, cnsFailed, cnsGen, cnxArgued, counselLoad, counselStale, drawCaseCounsel, drawCnDetail, drawCnList, renderCounsel };
