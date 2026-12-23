// Offline test of the motion helpers in assets/js/shared.js: run `node tests/site_motions_test.mjs`.
// The helpers live inside the site's modules, so the test lifts each by name from the source and runs it. Case numbers
// and docket numbers below are made up.
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import assert from 'node:assert/strict';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const JS = join(root, 'assets', 'js');
const SRC = readdirSync(JS).filter((f) => f.endsWith('.js')).sort().map((f) => readFileSync(join(JS, f), 'utf8')).join('\n');

// The source of one top-level `const NAME = ...;` or `function NAME(...) {...}`, read to the end of the statement
// (brackets counted, string, template, and regular-expression literals skipped).
function lift(name) {
  const m = new RegExp(`^ *(?:const ${name} = |function ${name}\\()`, 'm').exec(SRC);
  assert.ok(m, `${name} not found in assets/js`);
  const fn = m[0].trimStart().startsWith('function');
  let i = m.index; let depth = 0; let seen = false;
  const skip = (q) => { i += 1; while (i < SRC.length && SRC[i] !== q) { if (SRC[i] === '\\') i += 1; i += 1; } };
  const regexStart = () => { let j = i - 1; while (j >= 0 && /\s/.test(SRC[j])) j -= 1; return j < 0 || /[(,=:[!&|?{};]/.test(SRC[j]); };
  for (; i < SRC.length; i += 1) {
    const c = SRC[i];
    if (c === "'" || c === '"' || c === '`') { skip(c); continue; }
    if (c === '/' && SRC[i + 1] === '/') { while (i < SRC.length && SRC[i] !== '\n') i += 1; continue; }
    if (c === '/' && regexStart()) { i += 1; let cls = false; while (i < SRC.length && (cls || SRC[i] !== '/')) { if (SRC[i] === '\\') i += 1; else if (SRC[i] === '[') cls = true; else if (SRC[i] === ']') cls = false; i += 1; } continue; }
    if (c === '(' || c === '[' || c === '{') { depth += 1; seen = true; }
    else if (c === ')' || c === ']' || c === '}') { depth -= 1; if (fn && seen && depth === 0 && c === '}') return SRC.slice(m.index, i + 1); }
    else if (c === ';' && depth === 0 && !fn) return SRC.slice(m.index, i + 1);
  }
  throw new Error(`${name}: end of statement not found`);
}

const NAMES = ['splitEvents', 'RELIEF_RE', 'reliefKey', 'reliefKeys', 'DROP_RE', 'RULING_PARTS_RE', 'reliefText', 'matchRulings', 'BARE_DISMISS_RE', 'dismissKind'];
const daysBetween = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 864e5);
const H = new Function('daysBetween', NAMES.map(lift).join('\n') + `\nreturn { ${NAMES.join(', ')} };`)(daysBetween);

const C = '2:26-cv-00100';
const motion = (doc, date, event) => ({ case: C, doc, date, event });
const ruling = (doc, date, event, kind = 'order') => ({ case: C, doc, date, event, kind });
const doc = (map, d) => (map.get(C + '|' + d) || {}).doc;

// One order on a motion to continue rules on one motion, the one filed most recently before it; the other motion
// takes the next order (2:25-cv-02105).
let got = H.matchRulings([motion('31', '2026-11-10', 'Continue'), motion('35', '2026-12-07', 'Continue')],
  [ruling('36', '2026-12-08', 'Order on Motion to Continue'), ruling('41', '2026-12-17', 'Order on Motion to Continue')], new Map());
assert.equal(doc(got, '35'), '36');
assert.equal(doc(got, '31'), '41');

// An older motion whose own order is not on file does not take the order the newer motions drew (2:26-cv-02482).
got = H.matchRulings([motion('30', '2026-10-01', 'Appear Pro Hac Vice'), ...['93', '94', '95', '96'].map((d) => motion(d, '2026-11-19', 'Appear Pro Hac Vice'))],
  [ruling('107', '2026-11-20', Array(3).fill('Order on Motion to Appear Pro Hac Vice').join(' AND ') + ' AND Order on Motion to Appear Pro Hac Vice')], new Map());
assert.deepEqual(['30', '93', '94', '95', '96'].map((d) => doc(got, d)), [undefined, '107', '107', '107', '107']);

// An event cut short at 160 characters ends in part of a name, which matches the names it begins.
const cut = (Array(4).fill('Order on Motion to Appear Pro Hac Vice').join(' AND ') + ' AND Order on Motion to Appear Pro Hac Vice').slice(0, 160);
assert.ok(cut.endsWith('Appear Pro H'));
got = H.matchRulings(['30', '93', '94', '95', '96'].map((d, i) => motion(d, i ? '2026-11-19' : '2026-10-01', 'Appear Pro Hac Vice')), [ruling('107', '2026-11-20', cut)], new Map());
assert.deepEqual(['30', '93', '94', '95', '96'].map((d) => doc(got, d)), [undefined, '107', '107', '107', '107']);

// An order that names two motions rules on both.
got = H.matchRulings([motion('24', '2026-11-09', 'Continue'), motion('25', '2026-11-09', 'Continue')],
  [ruling('26', '2026-11-10', 'Order on Motion to Continue AND Order on Motion to Continue')], new Map());
assert.deepEqual([doc(got, '24'), doc(got, '25')], ['26', '26']);

// Five motions and one order: four do not have a ruling on file.
got = H.matchRulings(['18', '19', '20', '21', '22'].map((d) => motion(d, '2026-10-26', 'Extension of Time to Answer')),
  [ruling('25', '2026-10-27', 'Order on Motion for Extension of Time to Answer')], new Map());
assert.deepEqual([...got.keys()], [C + '|22']);

// The same name first: "Dismiss Party" takes the order on a motion to dismiss a party, the bare "Dismiss" the other.
got = H.matchRulings([motion('228', '2026-11-05', 'Dismiss'), motion('255', '2026-11-06', 'Dismiss Party')],
  [ruling('256', '2026-11-06', 'Order on Motion to Dismiss Party'), ruling('261', '2026-11-07', 'Order on Motion to Dismiss')], new Map());
assert.deepEqual([doc(got, '228'), doc(got, '255')], ['261', '256']);

// An outcome on file that names the motion decides it, and its part is not given to another motion.
got = H.matchRulings([motion('19', '2026-05-01', 'Remand'), motion('21', '2026-05-02', 'Partial Summary Judgment'), motion('40', '2026-05-03', 'Remand')],
  [ruling('82', '2026-06-01', 'Order on Motion to Remand, Order on Motion for Partial Summary Judgment', 'opinion')],
  new Map([[C + '|19', { doc: '82', date: '2026-06-01' }], [C + '|21', { doc: '82', date: '2026-06-01' }]]));
assert.deepEqual([doc(got, '19'), doc(got, '21'), doc(got, '40')], ['82', '82', undefined]);

// A ruling filed before the motion, or with a lower docket number, does not rule on it.
got = H.matchRulings([motion('50', '2026-06-02', 'Compel')], [ruling('49', '2026-06-03', 'Order on Motion to Compel')], new Map());
assert.equal(got.size, 0);

// Bare "Dismiss": procedural when decided within 14 days or younger than 15 days; Rule 12 when a written Rule 12
// ruling decides it or it stays undecided 15 days or more.
const m = motion('7', '2026-11-01', 'Dismiss');
assert.equal(H.dismissKind(m, 'r12', '2026-11-02', '2026-12-23', new Set()), 'procedural');
assert.equal(H.dismissKind(m, 'r12', '', '2026-11-10', new Set()), 'procedural');
assert.equal(H.dismissKind(m, 'r12', '', '2026-12-23', new Set()), 'r12');
assert.equal(H.dismissKind(m, 'r12', '2026-11-02', '2026-12-23', new Set([C + '|7'])), 'r12');
assert.equal(H.dismissKind(motion('8', '2026-11-01', 'Dismiss/Failure to State a Claim/FRCP12(b)(6)'), 'r12', '2026-11-02', '2026-12-23', new Set()), 'r12');
assert.equal(H.dismissKind(motion('9', '2026-11-01', 'Compel'), 'discovery', '', '2026-12-23', new Set()), 'discovery');

console.log('site motion helpers: all checks passed');
