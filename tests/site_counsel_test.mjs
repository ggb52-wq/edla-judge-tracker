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
  'CN_SIDE_PARTY', 'cnPeopleOf', 'cnMedTag', 'cnMedTip', 'cnNameOf', 'CN_SIDE_CODE', 'cnSideOf'];
const body = NAMES.map(lift).join('\n') + `\nreturn { ${NAMES.join(', ')}, setCNS: (c) => { CNS = c; } };`;
// Stand-ins: d3.group as a Map of arrays, fmt as the site's integer and share formats, CNS set per test.
const d3 = { group: (list, key) => { const m = new Map(); list.forEach((r) => { const k = key(r); if (!m.has(k)) m.set(k, []); m.get(k).push(r); }); return m; } };
const fmt = { int: (v) => Math.round(v).toLocaleString('en-US'), pct0: (v) => Math.round(v * 100) + '%' };
const H = new Function('d3', 'fmt', 'let CNS = null;\n' + body)(d3, fmt);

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

console.log(`${n} tests passed`);
