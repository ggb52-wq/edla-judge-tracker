// Offline test of the counsel scorecard's helpers in assets/js/scorecard.js: run `node tests/site_scorecard_test.mjs`.
// The helpers are lifted by name from the source and run with stand-ins. Names below are made up.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import assert from 'node:assert/strict';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = readFileSync(join(root, 'assets', 'js', 'scorecard.js'), 'utf8');

// The source of one top-level `const NAME = ...;` or `function NAME(...) {...}`, read to the end of the statement.
function lift(name) {
  const m = new RegExp(`^(?:const ${name} = |function ${name}\\()`, 'm').exec(SRC);
  assert.ok(m, `${name} not found in scorecard.js`);
  const fn = m[0].startsWith('function');
  let i = m.index; let depth = 0; let seen = false;
  const skipStr = (q) => { i += 1; while (i < SRC.length && SRC[i] !== q) { if (SRC[i] === '\\') i += 1; else if (q === '`' && SRC[i] === '$' && SRC[i + 1] === '{') { i += 2; let d = 1; while (d) { if (SRC[i] === '{') d += 1; else if (SRC[i] === '}') d -= 1; if (d) i += 1; } } i += 1; } };
  for (; i < SRC.length; i += 1) {
    const c = SRC[i];
    if (c === "'" || c === '"' || c === '`') { skipStr(c); continue; }
    if (c === '/' && SRC[i + 1] === '/') { while (SRC[i] !== '\n') i += 1; continue; }
    if (c === '/' && /[=(,:!&|?{};]\s*$/.test(SRC.slice(Math.max(0, i - 3), i))) { i += 1; while (SRC[i] !== '/') { if (SRC[i] === '\\') i += 1; else if (SRC[i] === '[') { while (SRC[i] !== ']') { if (SRC[i] === '\\') i += 1; i += 1; } } i += 1; } continue; }
    if (c === '(' || c === '[' || c === '{') { depth += 1; seen = true; }
    else if (c === ')' || c === ']' || c === '}') { depth -= 1; if (fn && seen && depth === 0 && c === '}') return SRC.slice(m.index, i + 1); }
    else if (c === ';' && depth === 0 && !fn) return SRC.slice(m.index, i + 1);
  }
  throw new Error(`${name}: end of statement not found`);
}

const NAMES = ['SC_RESULT', 'SC_FLIP', 'SC_HOW', 'SC_MIN', 'scStr', 'scYear', 'SC_FUNNEL', 'scBuild', 'scZero', 'scTally', 'scGroup', 'scLeaders', 'scPlaces', 'scMovant'];
const body = NAMES.map(lift).join('\n') + `\nreturn { ${NAMES.join(', ')} };`;
const mcatLabel = { r12: 'Rule 12', r56: 'Rule 56', remand: 'Remand', othermotion: 'Other motions' };
const todayIso = () => '2026-12-24';
const H = new Function('mcatLabel', 'todayIso', body)(mcatLabel, todayIso);

let n = 0;
const test = (name, f) => { f(); n += 1; console.log('ok -', name); };

const C = '2:25-cv-01234';
const FILE = {
  updated: '2026-12-23', coverage: { tied: 3 },
  motions: [
    [C, '30', '12', '2026-03-02', 'EEF', 'r12', 'granted', 'd', 'Acme Insurance Company', 'opinion'],
    [C, '41', '35', '2026-05-04', 'EEF', 'r56', 'partial', 'p', 'John Smith', 'wo'],
    [C, '52', '48', '2026-06-01', 'EEF', 'remand', 'denied', 'p', 'John Smith', 'wo'],
    ['not a case', '1', '1', '2026-01-01', 'EEF', 'r12', 'granted', 'd', '', ''],
    [C, '60', '58', '2026-07-01', 'EEF', 'constructor', 'granted_leave', 'd', '', ''],
    [C, '61', '59', '2026-07-02', 'EEF', 'r12', 'denied_wop', 'd', '', ''],
    [C, '62', '60', '2026-07-03', 'EEF', 'r12', 'granted', '', '', ''],
  ],
  ties: [
    [0, 'alex roe', 'roe firm', 'm', 'p', 0], [0, 'dana doe', 'doe firm', 'o', 's', 1],
    [1, 'dana doe', 'doe firm', 'm', 's', 1], [1, 'alex roe', 'roe firm', 'o', 'f', 1],
    [2, 'dana doe', 'doe firm', 'm', 's', 1], [2, 'alex roe', 'roe firm', 'o', 'f', 0], [2, 'sam poe', 'poe firm', 'o', 'f', 1],
    [3, 'alex roe', 'roe firm', 'm', 'p', 1], [4, 'alex roe', 'roe firm', 'm', 'p', 1], [5, 'alex roe', 'roe firm', 'm', 'p', 1],
    [6, 'alex roe', 'roe firm', 'm', 'p', 1], [0, '', 'roe firm', 'm', 'p', 1], [99, 'alex roe', 'roe firm', 'm', 'p', 1], 'junk',
  ],
};

test('results are the client\u2019s: a grant wins for the movant\u2019s counsel and loses for the opponent\u2019s', () => {
  const B = H.scBuild(FILE);
  assert.equal(B.none, false);
  const r = (pn, doc) => B.ties.filter((t) => t.pn === pn && t.m.doc === doc).map((t) => [t.role, t.res, t.side]);
  assert.deepEqual(r('alex roe', '30'), [['m', 'won', 'd']]);
  assert.deepEqual(r('dana doe', '30'), [['o', 'lost', 'p']]);
  assert.deepEqual(r('dana doe', '41'), [['m', 'split', 'p']]);
  assert.deepEqual(r('alex roe', '41'), [['o', 'split', 'd']]);
  assert.deepEqual(r('alex roe', '52'), [['o', 'won', 'd']]);
  assert.deepEqual(r('dana doe', '52'), [['m', 'lost', 'p']]);
});

test('rows that cannot be scored are dropped, and an unknown motion type is read as other motions', () => {
  const B = H.scBuild(FILE);
  assert.equal(B.motions[3], null);                                   // not a case number
  const docs = new Set(B.ties.map((t) => t.m.doc));
  assert.ok(docs.has('60'));                                          // granted with leave to amend: a win
  assert.equal(B.ties.find((t) => t.m.doc === '60').m.kind, 'othermotion');
  assert.ok(!docs.has('61'));                                         // denied without prejudice
  assert.ok(!docs.has('62'));                                         // no moving side
  assert.equal(B.ties.filter((t) => !t.pn).length, 0);
  assert.equal(H.scBuild(null).none, true);
  assert.equal(H.scBuild({ motions: 'x', ties: [] }).none, true);
});

test('a firm counts a motion once, and a firm on both sides of one motion is left out of it', () => {
  const B = H.scBuild(FILE);
  const G = H.scGroup(B.ties, 'fn');
  const doe = G.get('doe firm');
  assert.deepEqual(doe.map((x) => x.m.doc).sort(), ['30', '41', '52']);
  const m52 = doe.find((x) => x.m.doc === '52');
  assert.equal(m52.role, 'm');
  assert.deepEqual([...m52.people].sort(), ['dana doe']);
  // sam poe opposed 52 at the same firm that moved: the firm is on both sides of that motion
  const both = H.scGroup([...B.ties, { ...B.ties.find((t) => t.pn === 'sam poe'), pn: 'sam poe', fn: 'doe firm', role: 'o' }], 'fn');
  assert.ok(!both.get('doe firm').some((x) => x.m.doc === '52' && x.role === 'o'));
  // a firm motion is dated when any of its attorneys' ties is dated
  const fake = [{ m: B.motions[0], pn: 'a', fn: 'f', role: 'm', dated: false, res: 'won', how: 'f' }, { m: B.motions[0], pn: 'b', fn: 'f', role: 'm', dated: true, res: 'won', how: 'f' }];
  assert.equal(H.scGroup(fake, 'fn').get('f')[0].dated, true);
});

test('the board ranks by motions, or by share won among those with 10 or more', () => {
  const m = (i, oc) => ({ case: C, doc: String(i), motion: String(i), date: '2026-01-' + String(10 + (i % 18)).padStart(2, '0'), judge: 'EEF', kind: i % 2 ? 'r12' : 'r56', oc, side: 'd' });
  const ties = [];
  for (let i = 0; i < 12; i += 1) ties.push({ m: m(i, 'granted'), pn: 'busy', fn: 'big', role: i < 8 ? 'm' : 'o', res: i < 8 ? 'won' : 'lost', dated: true, how: 'p' });
  for (let i = 20; i < 30; i += 1) ties.push({ m: m(i, 'granted'), pn: 'sharp', fn: 'small', role: 'm', res: 'won', dated: true, how: 'p' });
  for (let i = 40; i < 43; i += 1) ties.push({ m: m(i, 'granted'), pn: 'few', fn: 'tiny', role: 'm', res: 'won', dated: true, how: 'p' });
  const most = H.scLeaders(ties, 'pn');
  assert.deepEqual(most.map((x) => [x.key, x.n, x.won, x.lost]), [['busy', 12, 8, 4], ['sharp', 10, 10, 0], ['few', 3, 3, 0]]);
  assert.deepEqual(most[0].m, { n: 8, won: 8, split: 0, lost: 0 });
  assert.deepEqual(most[0].o, { n: 4, won: 0, split: 0, lost: 4 });
  const share = H.scLeaders(ties, 'pn', { sort: 'share' });
  assert.deepEqual(share.map((x) => x.key), ['sharp', 'busy']);       // "few" has fewer than SC_MIN
  assert.deepEqual(H.scLeaders(ties, 'pn', { role: 'o' }).map((x) => [x.key, x.n]), [['busy', 4]]);
  assert.deepEqual(H.scLeaders(ties, 'pn', { kind: 'r12' }).map((x) => [x.key, x.n]), [['busy', 6], ['sharp', 5], ['few', 1]]);
  assert.deepEqual(H.scPlaces([{ n: 5 }, { n: 5 }, { n: 3 }, { n: 3 }, { n: 1 }], (x) => x.n), [1, 1, 3, 3, 5]);
});

test('the moving party\u2019s name is tidied for a list and kept whole', () => {
  assert.equal(H.scMovant('Malikah Asante -Chioke'), 'Malikah Asante-Chioke');
  assert.equal(H.scMovant('Flood Protection Authority- East'), 'Flood Protection Authority-East');
  assert.equal(H.scMovant('EMSCO Sales, LLC\u2019s'), 'EMSCO Sales, LLC');
  assert.equal(H.scMovant("STI's request to stay MGMTL"), 'STI');
  assert.equal(H.scMovant('Plaintiffs'), 'the plaintiffs');
  assert.equal(H.scMovant('the Defendant'), 'the defendant');
  assert.equal(H.scMovant('C.P. and J.B., minors'), 'C.P. and J.B., minors');
  assert.equal(H.scMovant('Widget Roe Cahill LLC , James Roe, and Stu Moe'), 'Widget Roe Cahill LLC, James Roe, and Stu Moe');
  assert.equal(H.scMovant(null), '');
});

test('the coverage of every motion decided is read by motion type, judge, and year filed', () => {
  const funnel = { from: '2022-01-03', fields: ['kind', 'judge', 'year', 'decided', 'scored', 'counsel', 'side', 'tied'],
    rows: [['r12', 'EEF', '24', 10, 9, 5, 4, 3], ['constructor', 'BSL', '99', 2, 2, 1, 1, 0], ['r56', 'EEF', '26', 4, 4, -1, 0, 0],
      ['r56', 'EEF', '25', 1, 1, 1, 1], 'junk', ['r56', 'EEF', 'xx', 3, 3, 2, 2, 1.5]] };
  const B = H.scBuild({ ...FILE, coverage: { tied: 3, funnel } });
  assert.equal(B.from, '2022-01-03');
  assert.deepEqual(B.funnel, [{ kind: 'r12', judge: 'EEF', year: 2024, c: [10, 9, 5, 4, 3] }, { kind: 'othermotion', judge: 'BSL', year: 1999, c: [2, 2, 1, 1, 0] }]);
  assert.deepEqual(H.scBuild({ ...FILE, coverage: { funnel: { ...funnel, fields: ['kind', 'judge'] } } }).funnel, []);   // another layout: not read
  assert.deepEqual(H.scBuild(FILE).funnel, []);
  assert.equal(H.scYear('27'), 2027);
  assert.equal(H.scYear('28'), 1928);                                // more than a year ahead: the last century
  assert.equal(H.scYear('x1'), 0);
});

console.log(`${n} tests passed`);
