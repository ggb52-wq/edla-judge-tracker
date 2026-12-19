// Offline test of the Counsel helpers in assets/js/: run `node tests/site_counsel_test.mjs`.
// The helpers live inside the site's page modules, so the test lifts each by name from the source and runs it with small
// stand-ins for d3 and the loaded counsel index. Names and parties below are made up.
import { readFileSync, readdirSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import assert from 'node:assert/strict';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const JS = join(root, 'assets', 'js');
const SRC = readdirSync(JS).filter((f) => f.endsWith('.js')).sort().map((f) => readFileSync(join(JS, f), 'utf8')).join('\n');

// The source of one top-level `const NAME = ...;` or `function NAME(...) {...}` in app.js, read to the end of the
// statement: brackets counted, string and template literals skipped (the helpers' regular expressions keep their
// brackets balanced).
function lift(name) {
  const m = new RegExp(`^ *(?:const ${name} = |function ${name}\\()`, 'm').exec(SRC);
  assert.ok(m, `${name} not found in assets/js`);
  const fn = m[0].trimStart().startsWith('function');
  let i = m.index; let depth = 0; let seen = false;
  const skipStr = (q) => { i += 1; while (i < SRC.length && SRC[i] !== q) { if (SRC[i] === '\\') i += 1; else if (q === '`' && SRC[i] === '$' && SRC[i + 1] === '{') { i += 2; let d = 1; while (d) { if (SRC[i] === '{') d += 1; else if (SRC[i] === '}') d -= 1; else if (SRC[i] === "'" || SRC[i] === '"' || SRC[i] === '`') skipStr(SRC[i]); i += 1; } continue; } i += 1; } };
  for (; i < SRC.length; i += 1) {
    const c = SRC[i];
    if (c === "'" || c === '"' || c === '`') { skipStr(c); continue; }
    if (c === '(' || c === '[' || c === '{') { depth += 1; seen = true; }
    else if (c === ')' || c === ']' || c === '}') { depth -= 1; if (fn && seen && depth === 0 && c === '}') return SRC.slice(m.index, i + 1); }
    else if (c === ';' && depth === 0 && !fn) return SRC.slice(m.index, i + 1);
  }
  throw new Error(`${name}: end of statement not found`);
}

const NAMES = ['joinAnd', 'CN_METHODS', 'cnStr', 'cnPct', 'cnPersonKey', 'CN_MED_FROM', 'cnMedNote', 'CN_MED_SHORT', 'cnMedShort',
  'CN_SIDE_PARTY', 'cnPeopleOf', 'cnMedTag', 'cnMedTip', 'cnNameOf', 'CN_SIDE_CODE', 'cnSideOf',
  'cnYear', 'CN_ENTITY', 'cnPartyKey', 'cnNameKey', 'CN_ENDED', 'CN_DATED_FIRST', 'cnMoves', 'cnIsAtty', 'cnLeaders', 'CN_CLUSTER_MIN', 'cnClusters', 'cnPlaces', 'cnMatchups', 'cnAcross', 'cnJudgeGrid', 'cnCaseOrder', 'CN_CHART_MONTHS', 'cnMonths', 'cnByMonth', 'CN_RIV_N', 'cnRivals', 'CN_TOPIC_GROUPS', 'cnTopicGroup', 'cnGroupOf'];
const body = NAMES.map(lift).join('\n') + `\nreturn { ${NAMES.join(', ')}, setCNS: (c) => { CNS = c; } };`;
// Stand-ins: d3.group as a Map of arrays, fmt as the site's integer and share formats, CNS set per test.
const d3 = { group: (list, key) => { const m = new Map(); list.forEach((r) => { const k = key(r); if (!m.has(k)) m.set(k, []); m.get(k).push(r); }); return m; } };
const fmt = { int: (v) => Math.round(v).toLocaleString('en-US'), pct0: (v) => Math.round(v * 100) + '%' };
const todayIso = () => '2026-12-19';
const H = new Function('d3', 'fmt', 'todayIso', 'let CNS = null;\n' + body)(d3, fmt, todayIso);

let n = 0;
const test = (name, f) => { f(); n += 1; console.log('ok -', name); };

test('a side word is read only from the side table itself, never from an inherited key', () => {
  assert.equal(H.cnSideOf('Plaintiff'), 'p'); assert.equal(H.cnSideOf(' defendant '), 'd'); assert.equal(H.cnSideOf('other'), 'o');
  for (const w of ['constructor', 'toString', '__proto__', 'hasOwnProperty', '', null, undefined]) assert.equal(H.cnSideOf(w), 'u', String(w));
  assert.equal(Object.hasOwn(H.CN_SIDE_CODE, 'constructor'), false);
});

// ---- the source note beside a name in the Counsel page's list of cases
const people = [{ name: 'Jane Roman Doe', norm: 'jane r doe' }, { name: 'John Q. Roe', norm: 'john q roe' }];
H.setCNS({ people });
const row = (p, side, party, conf, methods) => ({ p, pn: people[p].norm, side, party, conf, methods });

test('an attorney whose every entry on the side is medium carries the source alone', () => {
  const [x] = H.cnPeopleOf([row(0, 'p', 'Acme, Inc.', 'medium', 8), row(0, 'p', 'Widget Co.', 'medium', 16)]);
  assert.equal(x.med, true); assert.deepEqual(x.for, []);
  assert.equal(H.cnMedTag(x), 'signature block, cover sheet');
  assert.equal(H.cnMedTip(x), 'From a signature block in a filing and the civil cover sheet.');
});

test('an attorney with a high entry and a medium entry on one side names the party the medium entry covers', () => {
  const [x] = H.cnPeopleOf([row(0, 'p', 'Acme, Inc.', 'high', 2), row(0, 'p', 'Widget Co.', 'medium', 8)]);
  assert.equal(x.med, true); assert.deepEqual(x.for, ['Widget Co.']); assert.equal(x.bits, 8);
  assert.equal(H.cnMedTag(x), 'signature block, for Widget Co.');
  assert.equal(H.cnMedTip(x), 'For Widget Co.: from a signature block in a filing.');
});

test('a medium entry with no party named takes the side in its note', () => {
  const [x] = H.cnPeopleOf([row(0, 'd', 'Acme, Inc.', 'high', 1), row(0, 'd', '', 'medium', 8)]);
  assert.equal(H.cnMedTag(x), 'signature block, for the defense side');
});

test('a medium entry for a party also held at high confidence on the same side is not marked', () => {
  const [x] = H.cnPeopleOf([row(0, 'p', 'Acme, Inc.', 'high', 2), row(0, 'p', 'Acme, Inc.', 'medium', 8)]);
  assert.equal(x.med, false); assert.equal(H.cnMedTag(x), 'medium confidence');
});

test('more than two parties are counted in the short note and listed on hover', () => {
  const [x] = H.cnPeopleOf([row(0, 'p', 'A Co.', 'high', 2), row(0, 'p', 'B Co.', 'medium', 8), row(0, 'p', 'C Co.', 'medium', 8), row(0, 'p', 'D Co.', 'medium', 8)]);
  assert.equal(H.cnMedTag(x), 'signature block, for 3 parties');
  assert.equal(H.cnMedTip(x), 'For B Co., C Co., and D Co.: from a signature block in a filing.');
});

test('high entries alone carry no note, and each person is listed once', () => {
  const xs = H.cnPeopleOf([row(0, 'p', 'Acme, Inc.', 'high', 2), row(1, 'p', 'Acme, Inc.', 'high', 1), row(0, 'p', 'Widget Co.', 'high', 4)]);
  assert.equal(xs.length, 2); assert.ok(xs.every((x) => !x.med));
  assert.deepEqual(xs.map((x) => x.name), ['Jane Roman Doe', 'John Q. Roe']);
});

// ---- the spelling a case page shows: the rule counsel.py's build_index names people by (top_name: most words in the
// normalized name, then most records, then the longest as printed, then code-point order). Each expectation below is
// what top_name gives for the same names and counts.
const norm = (names) => {
  // The normalized names come from scripts/counsel_parse.py when Python is at hand, so the test follows its rules.
  const r = spawnSync('python3', ['-I', '-c', 'import json,sys; sys.path.insert(0, sys.argv[1]); import counsel_parse as cp; print(json.dumps([cp.norm_person(n) for n in json.loads(sys.argv[2])]))',
    join(root, 'scripts'), JSON.stringify(names)], { encoding: 'utf8' });
  if (r.status === 0) return JSON.parse(r.stdout);
  console.log('# python3 not available: normalized names written by hand');
  return names.map((s) => s.replace(/,?\s*(?:T\.\s?A|Jr|Sr|III|II|IV|Esq)\.?$/i, '').toLowerCase().replace(/[^a-z0-9\s]/g, '').replace(/\s+/g, ' ').trim());
};
const recsOf = (names) => { const ns = norm(names); return names.map((attorney_name, i) => ({ attorney_name, attorney_normalized: ns[i] })); };

test('the spelling with more words of the name wins; "T.A." is not a word of the name', () => {
  assert.equal(H.cnNameOf(recsOf(['Jane Doe', 'Jane Roman Doe'])), 'Jane Roman Doe');
  assert.equal(H.cnNameOf(recsOf(['Jane R. Doe, T.A.', 'Jane Roman Doe', 'Jane Roman Doe'])), 'Jane Roman Doe');
});

test('among spellings with as many words, the one the records use most often wins, then the longest', () => {
  assert.equal(H.cnNameOf(recsOf(['Jane R. Doe', 'Jane R. Doe', 'Jane Roman Doe'])), 'Jane R. Doe');
  assert.equal(H.cnNameOf(recsOf(['Jane R. Doe', 'Jane Roman Doe'])), 'Jane Roman Doe');
  assert.equal(H.cnNameOf(recsOf(['Jane R. Doe, T.A.', 'Jane Roman Doe'])), 'Jane R. Doe, T.A.');   // longer as printed
  assert.equal(H.cnNameOf(recsOf(['Jane R. Doe, T.A.', 'Jane R. Doe'])), 'Jane R. Doe, T.A.');
});

test('a record with no name is passed over', () => {
  assert.equal(H.cnNameOf([{ attorney_name: '' }, { attorney_name: null }]), '');
  assert.equal(H.cnNameOf([{ attorney_name: '' }, ...recsOf(['Jane Doe'])]), 'Jane Doe');
});

test('the person key falls back to the normalized name for records written before person_key', () => {
  assert.equal(H.cnPersonKey({ person_key: 'jane r doe', attorney_normalized: 'jane roman doe' }), 'jane r doe');
  assert.equal(H.cnPersonKey({ attorney_normalized: 'jane roman doe' }), 'jane roman doe');
});

test('shares of cases', () => {
  assert.equal(H.cnPct(1, 4846), '<1%'); assert.equal(H.cnPct(4845, 4846), '>99%');
  assert.equal(H.cnPct(25, 4846), '1%'); assert.equal(H.cnPct(0, 0), '\u2014');
});

// ---- the Counsel page's rankings (rows as cnIndex() gives them; names made up)
const R = (c, pn, fn, side, judge) => ({ case: c, pn, fn, side, judge, atty: H.cnIsAtty(pn) });
const rows = [
  R('2:26-cv-00001', 'ann a', 'firm x', 'p', 'AAA'), R('2:26-cv-00001', 'bob b', 'firm y', 'd', 'AAA'), R('2:26-cv-00001', 'cat c', 'firm y', 'd', 'AAA'),
  R('2:26-cv-00002', 'ann a', 'firm x', 'p', 'BBB'), R('2:26-cv-00002', 'ann a', 'firm x', 'p', 'BBB'), R('2:26-cv-00002', 'bob b', 'firm y', 'd', 'BBB'),
  R('2:26-cv-00003', 'dan d', '', 'p', ''), R('2:26-cv-00003', 'ann a', 'firm x', 'd', ''), R('2:26-cv-00003', 'pro se', '', 'p', ''),
  R('2:26-cv-00004', 'eve e', 'firm z', 'o', 'AAA')];

test('the rankings leave out "Pro se" and names that are not names', () => {
  for (const w of ['Pro se', 'pro se', 'Pro. Se', '1,000.', '2:26-Cv-00785', '', null]) assert.equal(H.cnIsAtty(w), false, String(w));
  for (const w of ['Ann A. Example', 'Jane Prosella', 'J. Doe']) assert.equal(H.cnIsAtty(w), true, w);
});

test('leaders count distinct cases on one side, most first, ties by key', () => {
  assert.deepEqual(H.cnLeaders(rows, 'pn', 'p').map((x) => [x.key, x.n]), [['ann a', 2], ['dan d', 1]]);
  assert.deepEqual(H.cnLeaders(rows, 'pn', 'd').map((x) => [x.key, x.n]), [['bob b', 2], ['ann a', 1], ['cat c', 1]]);
  assert.deepEqual(H.cnLeaders(rows, 'fn', 'd').map((x) => [x.key, x.n]), [['firm y', 2], ['firm x', 1]]);
  assert.deepEqual(H.cnPlaces([{ n: 5 }, { n: 3 }, { n: 3 }, { n: 1 }]), [1, 2, 3, 4]);  // ties go to the latest appearance
  const tie = [{ ...R('2:26-cv-00011', 'zed z', '', 'p', ''), last: '2026-12-01' }, { ...R('2:26-cv-00012', 'amy a', '', 'p', ''), last: '2026-11-01' }];
  assert.deepEqual(H.cnLeaders(tie, 'pn', 'p').map((x) => x.key), ['zed z', 'amy a']);
});

test('mass filings: the same plaintiff-side attorneys against the same defendant, five or more, form one group', () => {
  const mass = []; for (let i = 1; i <= 6; i += 1) { const c = '2:26-cv-0010' + i;
    mass.push(R(c, 'dal d', 'dal firm', 'p', ''), { ...R(c, 'cro c', 'gm firm', 'd', ''), party: i % 2 ? 'General Motors LLC' : 'General Motors, LLC', pk: 'general motors' }); }
  mass.push(R('2:26-cv-00200', 'dal d', 'dal firm', 'p', ''), { ...R('2:26-cv-00200', 'cro c', 'gm firm', 'd', ''), party: 'Kia America, Inc.', pk: 'kia america' });
  const cl = H.cnClusters(mass);
  assert.equal(cl.size, 6); assert.equal(cl.get('2:26-cv-00101').n, 6); assert.equal(cl.has('2:26-cv-00200'), false);
  assert.equal(H.cnClusters(mass, 7).size, 0);
  const unit = (c) => (cl.has(c) ? cl.get(c).id : c);
  assert.deepEqual(H.cnLeaders(mass, 'pn', 'p', unit).map((x) => [x.key, x.n, x.nc]), [['dal d', 2, 7]]);  // one group and one case
  assert.deepEqual(H.cnAcross(mass, 'pn', 'cro c', 'pn', false, unit), [{ key: 'dal d', n: 2 }]);
  assert.deepEqual(H.cnMatchups(mass, 'fn', 60, unit), [{ p: 'dal firm', d: 'gm firm', n: 2 }]);
});

test('firm pairs count cases with one firm on each side, plaintiff side first', () => {
  assert.deepEqual(H.cnMatchups(rows, 'fn'), [{ p: 'firm x', d: 'firm y', n: 2 }]);
  assert.deepEqual(H.cnMatchups(rows, 'fn', 0), []);  // every case over the cap
});

test('opposing counsel and co-counsel come from the other side and the same side of the same cases', () => {
  assert.deepEqual(H.cnAcross(rows, 'pn', 'ann a', 'pn', false), [{ key: 'bob b', n: 2 }, { key: 'cat c', n: 1 }, { key: 'dan d', n: 1 }]);
  assert.deepEqual(H.cnAcross(rows, 'pn', 'bob b', 'pn', true), [{ key: 'cat c', n: 1 }]);
  assert.deepEqual(H.cnAcross(rows, 'pn', 'dan d', 'pn', true), []);  // "Pro se" is not co-counsel
  assert.deepEqual(H.cnAcross(rows, 'fn', 'firm y', 'fn', false), [{ key: 'firm x', n: 2 }]);
  assert.deepEqual(H.cnAcross(rows, 'pn', 'eve e', 'pn', false), []);  // another party is on neither side
});

test('the judge grid counts each attorney\u2019s distinct cases before each judge', () => {
  const g = H.cnJudgeGrid(rows, ['ann a', 'bob b']);
  assert.deepEqual([...g.get('ann a')], [['AAA', 1], ['BBB', 1]]);
  assert.deepEqual([...g.get('bob b')], [['AAA', 1], ['BBB', 1]]);
});

test('case numbers sort in filing order across years', () => {
  const ids = ['2:25-cv-09000', '2:26-cv-00785', '2:26-cv-02563', '2:99-cv-00001'];
  assert.deepEqual(ids.slice().sort((a, b) => H.cnCaseOrder(b) - H.cnCaseOrder(a)), ['2:26-cv-02563', '2:26-cv-00785', '2:25-cv-09000', '2:99-cv-00001']);
});

test('clients group by name without the closing entity words', () => {
  assert.equal(H.cnPartyKey('Walmart Inc.'), 'walmart'); assert.equal(H.cnPartyKey('Walmart, Inc'), 'walmart');
  assert.equal(H.cnPartyKey('General Motors LLC'), 'general motors'); assert.equal(H.cnPartyKey('Smith & Sons Co., L.L.C.'), 'smith and sons');
  assert.equal(H.cnPartyKey(''), ''); assert.equal(H.cnPartyKey(null), '');
});

test('a name matches across spellings by its first and last word', () => {
  assert.equal(H.cnNameKey('Jane R. Doe, Jr.'), 'jane doe'); assert.equal(H.cnNameKey('Jane Doe'), 'jane doe');
  assert.equal(H.cnNameKey('Doe'), ''); assert.equal(H.cnNameKey(''), '');
});

test('counsel moves: dated appearances, withdrawals, and firm changes within the window', () => {
  const M = (o) => ({ case: '2:26-cv-00001', p: 0, pn: 'ann a', side: 'p', party: 'Acme', status: 'active_as_of_source_date', first: '', last: '', methods: 0, f: -1, fn: '', ...o });
  const rows = [
    M({ first: '2026-12-10', last: '2026-12-18', methods: 256 }),                           // a news report dates the appearance
    M({ case: '2:26-cv-00002', first: '2026-12-18', last: '2026-12-18', methods: 512 }),   // a Westlaw list alone does not
    M({ case: '2:26-cv-00003', status: 'withdrawn', first: '2026-01-02', last: '2026-12-15', methods: 1 }),
    M({ case: '2:26-cv-00004', side: 'u', first: '2026-12-12', last: '2026-12-12', methods: 1 }),  // no side
    M({ case: '2:26-cv-00005', first: '2026-10-01', last: '2026-10-01', methods: 1 }),     // before the window
    M({ pn: 'bob b', case: '2:25-cv-00001', f: 1, fn: 'old firm llp', first: '2025-03-01', last: '2025-03-01', methods: 8 }),
    M({ pn: 'bob b', case: '2:26-cv-00009', f: 2, fn: 'new firm llc', first: '2026-12-05', last: '2026-12-05', methods: 8 }),
    M({ pn: 'cat c', case: '2:25-cv-00002', f: 3, fn: 'g alloway johnson', first: '2025-03-01', last: '2025-03-01', methods: 8 }),
    M({ pn: 'cat c', case: '2:26-cv-00010', f: 4, fn: 'galloway johnson tompkins', first: '2026-12-05', last: '2026-12-05', methods: 8 })];
  const out = H.cnMoves(rows, '2026-12-19', 30, (r) => r.fn);
  assert.deepEqual(out.map((m) => [m.kind, m.pn, m.case, m.date]), [
    ['withdrew', 'ann a', '2:26-cv-00003', '2026-12-15'], ['appeared', 'ann a', '2:26-cv-00001', '2026-12-10'],
    ['appeared', 'bob b', '2:26-cv-00009', '2026-12-05'], ['moved', 'bob b', '', '2026-12-05'], ['appeared', 'cat c', '2:26-cv-00010', '2026-12-05']]);  // cat c's firms are one firm
  assert.equal(out[3].from, 'old firm llp'); assert.equal(out[3].firm, 'new firm llc');
});

test('cases by month: the filing date first, else a dated appearance; 24 months ending this month', () => {
  assert.deepEqual(H.cnMonths('2026-12-19', 3), ['2026-10', '2026-11', '2026-12']);
  assert.equal(H.cnMonths('2026-12-19', 24)[0], '2025-01');
  const R = (o) => ({ case: '2:26-cv-00001', side: 'p', first: '', methods: 0, ...o });
  const filed = { '2:26-cv-00001': '2026-11-03', '2:26-cv-00003': '2024-06-01' };
  const rows = [R({}), R({ side: 'd' }), R({ case: '2:26-cv-00002', side: 'd', first: '2026-12-02', methods: 8 }),
    R({ case: '2:26-cv-00003' }), R({ case: '2:26-cv-00004', first: '2026-12-01', methods: 512 })];  // a Westlaw list date is not an appearance date
  const M = H.cnByMonth(rows, (c) => ({ filed: filed[c] || '' }), '2026-12-19', 3);
  assert.deepEqual(M.map((x) => [x.m, x.p, x.d]), [['2026-10', 0, 0], ['2026-11', 1, 0], ['2026-12', 0, 1]]);
});

test('rivalry chart: the top firms on each side by shared matters, and only the links between them', () => {
  const pairs = [{ p: 'a', d: 'x', n: 5 }, { p: 'a', d: 'y', n: 2 }, { p: 'b', d: 'x', n: 3 }, { p: 'c', d: 'z', n: 1 }];
  const R = H.cnRivals(pairs, 2);
  assert.deepEqual(R.L.map((x) => [x.key, x.n]), [['a', 7], ['b', 3]]);
  assert.deepEqual(R.R.map((x) => [x.key, x.n]), [['x', 8], ['y', 2]]);
  assert.deepEqual(R.links.map((x) => x.p + x.d), ['ax', 'ay', 'bx']);
});

test('practice group from Westlaw practice areas when the site does not hold the nature of suit', () => {
  assert.equal(H.cnTopicGroup('Contracts, Insurance'), 'insurance');
  assert.equal(H.cnTopicGroup('Torts/Negligence, Personal Injury'), 'pi');
  assert.equal(H.cnTopicGroup('Labor & Employment, FLSA'), 'employment');
  assert.equal(H.cnTopicGroup('Social Security'), 'other'); assert.equal(H.cnTopicGroup(''), '');
  assert.equal(H.cnGroupOf('maritime', 'Insurance'), 'maritime'); assert.equal(H.cnGroupOf('other', 'Contracts'), 'contract'); assert.equal(H.cnGroupOf('', ''), '');
});

console.log(`${n} tests passed`);
