// Offline test of the legal-standard drafter's site side (assets/js/standard.js): run `node tests/site_standard_test.mjs`.
// The helpers live inside the site's modules, so the test lifts each by name from the source and runs it. The citation
// rules are those of scripts/standards_cite.py (render(), own_cite()); the expected strings below follow its forms.
// Case numbers, docket numbers, and Westlaw numbers below are made up.
import { readFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { tmpdir } from 'node:os';
import { writeFileSync, mkdtempSync, readdirSync } from 'node:fs';
import assert from 'node:assert/strict';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = ['standard.js', 'shared.js'].map((f) => readFileSync(join(root, 'assets', 'js', f), 'utf8')).join('\n');

// The source of one top-level `const NAME = ...;` or `function NAME(...) {...}`, read to the end of the statement
// (brackets counted, string, template, and regular-expression literals skipped).
function lift(name) {
  const m = new RegExp(`^ *(?:const ${name} = |function ${name}\\()`, 'm').exec(SRC);
  assert.ok(m, `${name} not found`);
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

const NAMES = ['STD_CITES', 'stdEmpty', 'stdFromParams', 'stdToParams', 'STD_T12', 'stdCiteDate', 'STD_HEAD', 'STD_DB_RE', 'stdIsDb', 'stdKeyParts', 'STD_SENT_RE', 'STD_SEP_RE', 'STD_JOIN', 'STD_SUPPORT',
  'stdCiteLike', 'stdPush', 'stdSigRuns', 'stdFullRuns', 'stdShortRuns', 'STD_WEIGHT', 'stdTailRuns', 'stdItems', 'stdSegRuns', 'stdDocketNo', 'stdOwnCiteRuns', 'stdOwnRuns', 'stdGroups', 'stdTextBefore',
  'stdOwnPlace', 'stdUnitRuns', 'STD_PREF', 'stdRecentFrom', 'stdChooseOwn', 'stdParas', 'stdRender', 'stdParaRuns', 'stdPlain', 'STD_ESC', 'stdEsc', 'stdHtml', 'stdXml', 'stdDocxXml', 'STD_CRC', 'stdCrc32', 'stdZip',
  'STD_TYPES', 'STD_RELS', 'stdDocx', 'stdSlug', 'stdFileName', 'STD_WORDS', 'STD_SKIP', 'stdWordKey', 'stdForMotion', 'stdKeyForMo', 'STD_ASK_RE', 'STD_ASK_ALL', 'stdQuery', 'stdAuthHref',
  'stdTrimRuns', 'stdBlockParts', 'stdParaParts', 'STD_NOUN', 'STD_PHRASE', 'STD_LABELS', 'stdCutNote', 'stdLcNote', 'stdPnNote'];
const CL = 'https://www.courtlistener.com/';
const H = new Function('CL', NAMES.map(lift).join('\n') + `\nreturn { ${NAMES.join(', ')} };`)(CL);

// ------------------------------------------------------------ a small judge file
const AUTH = [
  { k: '556 U.S. 662', n: 'Ashcroft v. Iqbal', s: 'Iqbal', p: '2009', d: '' },                                  // 0
  { k: '550 U.S. 544', n: 'Bell Atl. Corp. v. Twombly', s: 'Twombly', p: '2007', d: '' },                         // 1
  { k: '2017 WL 615414', n: 'Hi-Tech Elec., Inc. v. T&B Constr. & Elec. Servs., Inc.', s: 'Hi-Tech', p: 'E.D. La. Feb. 15, 2017', d: 'No. 15-3034' }, // 2
  { k: '477 U.S. 317', n: 'Celotex Corp. v. Catrett', s: 'Celotex', p: '1986', d: '' },                           // 3
  { k: '565 F.3d 228', n: 'Lormand v. US Unwired, Inc.', s: 'Lormand', p: '5th Cir. 2009', d: '' },               // 4
];
const RULINGS = [
  { case: '2:25-cv-02451', doc: '20', date: '2026-07-31', name: 'Joseph v. Ericksen Krentel, LLP', short: 'Joseph', no: '25-2451', wl: '', oc: 'partial', pdf: 'https://www.govinfo.gov/x.pdf', pages: 12 },  // 0
  { case: '2:25-cv-01412', doc: '15', date: '2026-03-02', name: 'Smith v. Acme Ins. Co.', short: 'Smith', no: '25-1412', wl: '', oc: 'granted', pdf: '', pages: 9 },                                    // 1
  { case: '2:24-cv-00203', doc: '31', date: '2025-01-27', name: 'Barnum v. Welch', short: 'Barnum', no: '24-203', wl: '', oc: 'denied', pdf: '', pages: 8 },                                           // 2
  { case: '2:23-cv-04000', doc: '44', date: '2024-09-03', name: 'Doe v. Roe', short: 'Doe', no: '23-4000', wl: '2024 WL 9999999', oc: 'granted_leave', pdf: '', pages: 7 },                           // 3
];
const c = (i, pin = '', sig = '', more = {}) => ({ c: i, pin, sig, ...more });
const file = (paras, extra = []) => ({ v: 1, judge: 'LMA', name: 'Africk', auth: AUTH, rulings: RULINGS, topics: { t: { n: 64, since: '2022-01-03', paras, extra, auth: [], recent: [], court: 800 } } });
const draft = (paras, o = {}, extra = []) => H.stdRender(file(paras, extra), 't', o);
const text = (D) => H.stdPlain(D).replace(/^LEGAL STANDARD\n\n/, '');
const unitText = (D, p, u) => D.paras[p].units[u].runs.map((r) => r[0]).join('');
const italics = (D) => D.paras.flatMap((P) => P.units.flatMap((u) => u.runs.filter((r) => r[1]).map((r) => r[0])));
const U = (s, more = {}) => ({ s, n: 10, src: [], lean: '', ...more });

// Full at the first mention, short after, Id. after the same single authority; Id. with no pin takes the sentence's period.
let D = draft([{ u: [U(['A complaint must state a claim. ', c(0, '678'), '.']), U(['It must be plausible. ', c(1, '570'), '.']), U(['Again. ', c(0, '679'), '.']),
  U(['And again. ', c(0, '680'), '.']), U(['Once more. ', c(0), '.'])] }]);
assert.equal(text(D), 'A complaint must state a claim. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009). It must be plausible. Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007). '
  + 'Again. Iqbal, 556 U.S. at 679. And again. Id. at 680. Once more. Id.');
assert.deepEqual(italics(D), ['Ashcroft v. Iqbal', 'Bell Atl. Corp. v. Twombly', 'Iqbal', 'Id.', 'Id.']);
// A short form without a pin gives the first page.
D = draft([{ u: [U(['One. ', c(0, '678'), '.']), U(['Two. ', c(1), '.']), U(['Three. ', c(0), '.'])] }]);
assert.equal(unitText(D, 0, 2), 'Three. Iqbal, 556 U.S. 662.');

// Id. after a citation with a quoting tail: the authority inside the tail does not count as preceding.
D = draft([{ u: [U(['First. ', c(4, '255'), '.']), U(['“Quoted.” ', c(1, '555', '', { tail: [{ rel: 'quoting', c: [c(0, '678')] }] }), '.']), U(['Next. ', c(1, '556'), '.']), U(['Then. ', c(0, '679'), '.'])] }]);
assert.equal(unitText(D, 0, 1), '“Quoted.” Bell Atl. Corp. v. Twombly, 550 U.S. 544, 555 (2007) (quoting Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009)).');
assert.equal(unitText(D, 0, 2), 'Next. Id. at 556.');
assert.equal(unitText(D, 0, 3), 'Then. Iqbal, 556 U.S. at 679.');   // Iqbal was cited in full inside the tail, and Twombly came just before

// A string citation breaks Id.; so does a rule cited between two citations of one authority.
D = draft([{ u: [U(['A. ', c(0, '678'), '; ', c(1, '570'), '.']), U(['B. ', c(0, '679'), '.']), U(['C. ', c(3, '322'), '; ', { lit: 'Fed. R. Civ. P. 56(a)', sig: '' }, '.']), U(['D. ', c(3, '323'), '.'])] }]);
assert.equal(unitText(D, 0, 1), 'B. Iqbal, 556 U.S. at 679.');
assert.equal(unitText(D, 0, 2), 'C. Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986); Fed. R. Civ. P. 56(a).');
assert.equal(unitText(D, 0, 3), 'D. Celotex, 477 U.S. at 323.');
D = draft([{ u: [U(['A. ', c(3, '322'), '.']), U(['“Quote.” ', { lit: 'Fed. R. Civ. P. 56(a)', sig: '' }, '.']), U(['B. ', c(3, '323'), '.'])] }]);
assert.equal(unitText(D, 0, 2), 'B. Celotex, 477 U.S. at 323.');
// A citation inside a textual sentence is never Id.
D = draft([{ u: [U(['A. ', c(1, '555'), '.']), U(['If so, ', c(1, '556', '', { in: 1 }), ', the claim fails.'])] }]);
assert.equal(unitText(D, 0, 1), 'If so, Twombly, 550 U.S. at 556, the claim fails.');

// Westlaw: docket number and star pin in full, the key and pin in short, a star pin after Id.
D = draft([{ u: [U(['A. ', c(2, '*2'), '.']), U(['B. ', c(2, '*3'), '.']), U(['C. ', c(0, '678'), '.']), U(['D. ', c(2), '.'])] }]);
assert.equal(text(D), 'A. Hi-Tech Elec., Inc. v. T&B Constr. & Elec. Servs., Inc., No. 15-3034, 2017 WL 615414, at *2 (E.D. La. Feb. 15, 2017). B. Id. at *3. '
  + 'C. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009). D. Hi-Tech, 2017 WL 615414.');
assert.ok(H.stdIsDb('2017 WL 615414') && H.stdIsDb('2020 U.S. Dist. LEXIS 1234') && !H.stdIsDb('556 U.S. 662'));

// Signals: as written at the start of a citation sentence, lower case after "; "; "See, e.g.," sets its last comma in roman.
D = draft([{ u: [U(['Text. ', { lit: 'Fed. R. Civ. P. 56(a)', sig: '' }, '; ', c(3, '322', 'See also'), '.']), U(['More. ', c(1, '555', 'See, e.g.,'), '.']), U(['Last. ', c(1, '556', 'See'), '.'])] }]);
assert.equal(text(D), 'Text. Fed. R. Civ. P. 56(a); see also Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986). More. See, e.g., Bell Atl. Corp. v. Twombly, 550 U.S. 544, 555 (2007). Last. See id. at 556.');
assert.deepEqual(D.paras[0].units[1].runs, [['More. ', false], ['See, e.g.', true], [', ', false], ['Bell Atl. Corp. v. Twombly', true], [', 550 U.S. 544, 555 (2007).', false]]);
assert.deepEqual(D.paras[0].units[2].runs, [['Last. ', false], ['See', true], [' ', false], ['id.', true], [' at 556.', false]]);
// Tails render in order: strings as written, then "(quoting ...)".
D = draft([{ u: [U(['A. ', c(4, '255–57', '', { tail: ['(5th Cir. en banc)', { rel: 'citing', c: [c(0, '678'), c(1, '570')] }] }), '.'])] }]);
assert.equal(unitText(D, 0, 0), 'A. Lormand v. US Unwired, Inc., 565 F.3d 228, 255–57 (5th Cir. 2009) (5th Cir. en banc) (citing Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009); Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007)).');
// "Compare A, with B" is one citation sentence: "with" is B's signal, and the pair breaks Id.
D = draft([{ u: [U(['A. ', c(0, '678', 'Compare'), ', ', c(1, '570', 'with'), '.']), U(['B. ', c(0, '679'), '.'])] }]);
assert.equal(text(D), 'A. Compare Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009), with Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007). B. Iqbal, 556 U.S. at 679.');
// A record cite is set as written; an explanatory parenthetical holds citations; subsequent history follows a comma.
D = draft([{ u: [U(['R. ', c(4, '255 n.3'), '; ', { rec: 'R. Doc. 12 at 4' }, '.']), U(['X. ', c(0, '678', '', { tail: [{ x: ['holding that ', c(1, '570'), ' applies'] }] }), '.']),
  U(['H. ', c(3, '322', '', { tail: [{ rel: "aff'd", h: 1, c: [c(2)] }] }), '.'])] }]);
assert.equal(text(D), 'R. Lormand v. US Unwired, Inc., 565 F.3d 228, 255 n.3 (5th Cir. 2009); R. Doc. 12 at 4. X. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009) (holding that Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007) applies). '
  + "H. Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986), aff’d, Hi-Tech Elec., Inc. v. T&B Constr. & Elec. Servs., Inc., No. 15-3034, 2017 WL 615414 (E.D. La. Feb. 15, 2017).");
assert.deepEqual(D.paras[0].units[2].runs.slice(0, 4), [['H. ', false], ['Celotex Corp. v. Catrett', true], [', 477 U.S. 317, 322 (1986), ', false], ["aff\u2019d", true]]);
// Subsequent history under the cited case's own name gives no name (a segment's nn; rule 10.7.2).
D = draft([{ u: [U(['H. ', c(3, '322', '', { tail: [{ rel: "aff'd", h: 1, c: [{ ...c(2), nn: 1 }] }] }), '.'])] }]);
assert.equal(text(D), "H. Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986), aff\u2019d, No. 15-3034, 2017 WL 615414 (E.D. La. Feb. 15, 2017).");
// A citation that did not resolve is kept as written and breaks Id.
D = draft([{ u: [U(['A. ', c(0, '678'), '.']), U(['B. ', { c: null, amb: true, raw: 'Id. at 9', pin: '9', sig: '' }, '.']), U(['C. ', c(0, '679'), '.'])] }]);
assert.equal(text(D), 'A. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009). B. Id. at 9. C. Iqbal, 556 U.S. at 679.');
// Weight parentheticals ("(en banc)", "(per curiam)") go with the full citation only: not with the short form or Id.
D = draft([{ u: [U(['A. ', c(4, '255', '', { tail: ['(en banc)', '(per curiam)', { rel: 'quoting', c: [c(0, '678')] }] }), '.']),
  U(['B. ', c(4, '256', '', { tail: ['(en banc)', '(per curiam)'] }), '.']), U(['C. ', c(0, '679'), '.']), U(['D. ', c(4, '257', '', { tail: ['(en banc)'] }), '.'])] }]);
assert.equal(text(D), 'A. Lormand v. US Unwired, Inc., 565 F.3d 228, 255 (5th Cir. 2009) (en banc) (per curiam) (quoting Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009)). '
  + 'B. Id. at 256. C. Iqbal, 556 U.S. at 679. D. Lormand, 565 F.3d at 257.');
// An Id. to a rule or statute stays Id. only where the draft cited the same rule or statute just before; elsewhere it is
// written out.
const LIT = { lit: 'La. Code Civ. P. art. 893', sig: 'See' };
const LID = { lit: 'La. Code Civ. P. art. 893', sig: '', f: 'I' };
D = draft([{ u: [U(['No amount. ', LIT, '.']), U(['A general allegation. ', LID, '.']), U(['Again. ', { ...LID, sig: 'See' }, '.'])] }]);
assert.equal(text(D), 'No amount. See La. Code Civ. P. art. 893. A general allegation. Id. Again. See id.');
assert.deepEqual(italics(D), ['See', 'Id.', 'See', 'id.']);
D = draft([{ u: [U(['No amount. ', LIT, '.']), U(['A rule. ', c(0, '678'), '.']), U(['A general allegation. ', LID, '.'])] }]);
assert.equal(text(D), 'No amount. See La. Code Civ. P. art. 893. A rule. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009). A general allegation. La. Code Civ. P. art. 893.');
D = draft([{ u: [U(['A general allegation. ', LID, '.'])] }, { u: [U(['No amount. ', LIT, '; ', c(0, '678'), '.']), U(['More. ', LID, '.'])] }]);
assert.equal(text(D), 'A general allegation. La. Code Civ. P. art. 893.\n\nNo amount. See La. Code Civ. P. art. 893; Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009). '
  + 'More. La. Code Civ. P. art. 893.');

// A statute cited again just after itself is Id. (standards_cite: IdAndPlaceRound4Test); in a textual sentence, or with
// another citation between them, in full.
const S1332 = { lit: '28 U.S.C. § 1332(a)(1)', sig: '' };
D = draft([{ u: [U(['Diversity. ', S1332, '.']), U(['Complete diversity. ', { ...S1332 }, '.']), U(['Again. ', { ...S1332, sig: 'See' }, '.'])] }]);
assert.equal(text(D), 'Diversity. 28 U.S.C. § 1332(a)(1). Complete diversity. Id. Again. See id.');
D = draft([{ u: [U(['Diversity. ', S1332, '.']), U(['Under ', { ...S1332, in: 1 }, ', the parties must be diverse.'])] }]);
assert.equal(text(D), 'Diversity. 28 U.S.C. § 1332(a)(1). Under 28 U.S.C. § 1332(a)(1), the parties must be diverse.');
D = draft([{ u: [U(['Diversity. ', S1332, '.']), U(['Removal. ', { lit: '28 U.S.C. § 1441(a)', sig: '' }, '.']), U(['Again. ', { ...S1332 }, '.'])] }]);
assert.equal(text(D), 'Diversity. 28 U.S.C. § 1332(a)(1). Removal. 28 U.S.C. § 1441(a). Again. 28 U.S.C. § 1332(a)(1).');
// Round 6: a short form carries no subsequent history (rule 10.9); the full citation keeps it (standards_cite:
// ShortFormHistoryTest). An authority named only in history that was left out is cited in full later.
const HIST = () => ({ rel: 'abrogated on other grounds by', h: 1, c: [c(1)] });
D = draft([{ u: [U(['A rule. ', c(0, '678', '', { tail: [HIST()] }), '.']), U(['B. ', c(3, '322'), '.']), U(['Again. ', c(0, '679', '', { tail: [HIST()] }), '.']),
  U(['Once more. ', c(0, '680', '', { tail: [HIST(), '(citation omitted)'] }), '.']), U(['Then. ', c(1, '570'), '.'])] }]);
assert.equal(unitText(D, 0, 0), 'A rule. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009), abrogated on other grounds by Bell Atl. Corp. v. Twombly, 550 U.S. 544 (2007).');
assert.equal(unitText(D, 0, 2), 'Again. Iqbal, 556 U.S. at 679.');
assert.equal(unitText(D, 0, 3), 'Once more. Id. at 680 (citation omitted).');
assert.equal(unitText(D, 0, 4), 'Then. Twombly, 550 U.S. at 570.');
D = draft([{ u: [U(['A rule. ', c(0, '678'), '.']), U(['B. ', c(3, '322'), '.']), U(['Again. ', c(0, '679', '', { tail: [HIST()] }), '.']), U(['Then. ', c(1, '570'), '.'])] }]);
assert.equal(unitText(D, 0, 2), 'Again. Iqbal, 556 U.S. at 679.');
assert.equal(unitText(D, 0, 3), 'Then. Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007).');
// Round 6: a statute named in the text of a sentence. A full citation after it stays full (SM remand 1.2 had "See id."),
// the judge's own Id. stays, and a statute that is the subject of a sentence is never Id. (standards_cite:
// StatuteInTextTest).
const S1441 = { lit: '28 U.S.C. § 1441', sig: '' };
D = draft([{ u: [U(['A rule. ', c(0, '678'), '; ', c(1, '570'), '.']), U(['Under ', { ...S1441 }, ', a defendant may remove an action. ', { ...S1441, sig: 'See' }, '.'])] }]);
assert.ok(text(D).endsWith('Under 28 U.S.C. § 1441, a defendant may remove an action. See 28 U.S.C. § 1441.'), text(D));
D = draft([{ u: [U(['The time for removal is set forth in ', { ...S1441 }, '.']), U(['It runs from service. ', { ...S1441 }, '.'])] }]);
assert.equal(text(D), 'The time for removal is set forth in 28 U.S.C. § 1441. It runs from service. 28 U.S.C. § 1441.');
D = draft([{ u: [U(['Under ', { ...S1441 }, ', a defendant may remove an action. ', { ...S1441, f: 'I' }, '.'])] }]);
assert.equal(text(D), 'Under 28 U.S.C. § 1441, a defendant may remove an action. Id.');
D = draft([{ u: [U(['Removal. ', { ...S1441 }, '.']), U(['Again. ', { ...S1441 }, '.']), U(['Once more. ', { ...S1441, sig: 'See' }, '.'])] }]);
assert.equal(text(D), 'Removal. 28 U.S.C. § 1441. Again. Id. Once more. See id.');
D = draft([{ u: [U(['Federal law allows removal. ', { ...S1441 }, '. ', { ...S1441 }, ', as amended, currently states: “Except as otherwise provided.”'])] }]);
assert.equal(text(D), 'Federal law allows removal. 28 U.S.C. § 1441. 28 U.S.C. § 1441, as amended, currently states: “Except as otherwise provided.”');
D = draft([{ u: [U(['Federal law allows removal. ', { ...S1441 }, '.']), U([{ ...S1441 }, ', as amended, allows removal.']), U(['It is strictly construed. ', { ...S1441 }, '.'])] }]);
assert.equal(text(D), 'Federal law allows removal. 28 U.S.C. § 1441. 28 U.S.C. § 1441, as amended, allows removal. It is strictly construed. 28 U.S.C. § 1441.');
// the judge's own Id. with text after it stays ("Id. at § 78u-4(b)(2).")
D = draft([{ u: [U(['Removal. ', { ...S1441 }, '.']), U(['“Quoted.” ', { ...S1441, f: 'I' }, ' at § 1441(b).'])] }]);
assert.equal(text(D), 'Removal. 28 U.S.C. § 1441. “Quoted.” Id. at § 1441(b).');
// a link of a full citation's own chain of history keeps what follows it, whatever its form
D = draft([{ u: [U(['First. ', c(0, '678'), '.']), U(['A rule. ', c(3, '322', '', { tail: [{ rel: "aff'd sub nom.", h: 1, c: [c(0, '', '', { tail: [HIST()] })] }] }), '.'])] }]);
assert.equal(unitText(D, 0, 1), 'A rule. Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986), aff’d sub nom. Iqbal, 556 U.S. 662, abrogated on other grounds by Bell Atl. Corp. v. Twombly, 550 U.S. 544 (2007).');
// a statute with a pin after it or with a signal is a citation, as the reader gives them (NJB r9b, GGG arbitration)
D = draft([{ u: [U(['Removal. ', { ...S1441 }, '.']), U(['“Quoted.” ', { ...S1441 }, ' at § 1441(b).'])] }]);
assert.equal(text(D), 'Removal. 28 U.S.C. § 1441. “Quoted.” Id. at § 1441(b).');
D = draft([{ u: [U(['Removal. ', { ...S1441 }, '.']), U(['However, courts may remand, ', { ...S1441, sig: 'See' }, '.'])] }]);
assert.equal(text(D), 'Removal. 28 U.S.C. § 1441. However, courts may remand, see id.');
// a link the text writes out (", on reh'g en banc sub nom.") keeps what follows it; after other words a short form drops it
D = draft([{ u: [U(['First. ', c(0, '678'), '.']), U(['A rule. ', c(3, '322', '', { in: 1 }), ', on reh’g en banc sub nom. ', c(0, '', '', { in: 1, tail: [HIST()] }), '.'])] }]);
assert.ok(unitText(D, 0, 1).includes('Iqbal, 556 U.S. 662, abrogated on other grounds by Bell Atl. Corp. v. Twombly, 550 U.S. 544 (2007).'), unitText(D, 0, 1));
D = draft([{ u: [U(['First. ', c(0, '678'), '.']), U(['A rule. ', c(3, '322', '', { in: 1 }), ', which followed ', c(0, '', '', { in: 1, tail: [HIST()] }), '.'])] }]);
assert.ok(!unitText(D, 0, 1).includes('abrogated'), unitText(D, 0, 1));
// History written as words between two citations: one citation sentence, and the judge's ruling joins it.
D = draft([{ u: [U(['Officers may remove. ', c(0, '678', '', { in: 1 }), ', superseded in part by statutory amendment as indicated in ', c(1, '570', '', { in: 1 }), '.'], { own: 1, src: [[0, 3]] })] }]);
assert.equal(unitText(D, 0, 0), 'Officers may remove. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009), superseded in part by statutory amendment as indicated in Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007); '
  + 'Joseph v. Ericksen Krentel, LLP, No. 25-2451, R. Doc. 20, at 3 (E.D. La. July 31, 2026) (Africk, J.).');
D = draft([{ u: [U(['As the Court held in ', c(0, '678', '', { in: 1 }), ', abrogated on other grounds by ', c(1, '570', '', { in: 1 }), '.'], { own: 1, src: [[0, 3]] })] }]);
assert.equal(unitText(D, 0, 0), 'As the Court held in Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009), abrogated on other grounds by Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007). '
  + 'Joseph v. Ericksen Krentel, LLP, No. 25-2451, R. Doc. 20, at 3 (E.D. La. July 31, 2026) (Africk, J.).');

// The judge's own rulings: R. Doc. (default), ECF No., slip op.; short on the second citation; a ruling with a Westlaw
// number keeps the record form and its page (the page is the CM/ECF page, not a Westlaw star page).
const own = (src) => U(['The standard. ', c(0, '678'), '.'], { own: 1, src });
D = draft([{ u: [own([[0, 2]])] }]);
assert.equal(unitText(D, 0, 0), 'The standard. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009); Joseph v. Ericksen Krentel, LLP, No. 25-2451, R. Doc. 20, at 2 (E.D. La. July 31, 2026) (Africk, J.).');
assert.equal(unitText(draft([{ u: [own([[0, 2]])] }], { cite: 'ecf' }), 0, 0), 'The standard. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009); Joseph v. Ericksen Krentel, LLP, No. 25-2451, ECF No. 20, at 2 (E.D. La. July 31, 2026) (Africk, J.).');
assert.equal(unitText(draft([{ u: [own([[0, 2]])] }], { cite: 'slip' }), 0, 0), 'The standard. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009); Joseph v. Ericksen Krentel, LLP, No. 25-2451, slip op. at 2 (E.D. La. July 31, 2026) (Africk, J.).');
assert.equal(unitText(draft([{ u: [own([[3, 4]])] }]), 0, 0), 'The standard. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009); Doe v. Roe, No. 23-4000, R. Doc. 44, at 4 (E.D. La. Sept. 3, 2024) (Africk, J.).');
for (const [cite, short] of [['rdoc', 'Joseph, No. 25-2451, R. Doc. 20, at 3'], ['ecf', 'Joseph, No. 25-2451, ECF No. 20, at 3'], ['slip', 'Joseph, No. 25-2451, slip op. at 3']]) {
  // the ruling of the own cite just before is never cited again at once: another ruling stands between the two
  D = draft([{ u: [own([[0, 2]]), own([[2, 6]]), U(['Next. ', c(1, '570'), '.'], { own: 1, src: [[0, 3]] })] }], { cite });
  assert.equal(unitText(D, 0, 2), 'Next. Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007); ' + short + '.', cite);
}
D = draft([{ u: [own([[3, 4]]), own([[2, 6]]), U(['Next. ', c(1, '570'), '.'], { own: 1, src: [[3, 5]] })] }]);
assert.equal(unitText(D, 0, 2), 'Next. Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007); Doe, No. 23-4000, R. Doc. 44, at 5.');
// The Westlaw style (once STD_CITES lists it): the Westlaw citation with no pin, and Id. alone after it; a ruling without
// a Westlaw number takes the R. Doc. form.
{
  const runsOf = (r, page, cite, short) => { const out = []; H.stdOwnCiteRuns(r, page, { cite, surname: 'Africk' }, short, (t, it) => H.stdPush(out, t, it)); return out.map((x) => x[0]).join(''); };
  assert.equal(runsOf(RULINGS[3], '4', 'wl', false), 'Doe v. Roe, No. 23-4000, 2024 WL 9999999 (E.D. La. Sept. 3, 2024) (Africk, J.)');
  assert.equal(runsOf(RULINGS[3], '5', 'wl', true), 'Doe, 2024 WL 9999999');
  assert.equal(runsOf(RULINGS[3], '4', 'ecf', false), 'Doe v. Roe, No. 23-4000, ECF No. 44, at 4 (E.D. La. Sept. 3, 2024) (Africk, J.)');
  assert.equal(runsOf(RULINGS[3], '5', 'slip', true), 'Doe, No. 23-4000, slip op. at 5');
  assert.equal(runsOf(RULINGS[0], '2', 'wl', false), 'Joseph v. Ericksen Krentel, LLP, No. 25-2451, R. Doc. 20, at 2 (E.D. La. July 31, 2026) (Africk, J.)');
  for (const [cite, want] of [['wl', 'Id.'], ['rdoc', 'Id. at 5']]) {
    const ctx = { rulings: RULINGS, cite, surname: 'Africk', own: new Set(['r:3']), ownCited: new Set(), last: 'r:3' }; const out = [];
    H.stdOwnRuns({ own: 3, page: 5 }, ctx, (t, it) => H.stdPush(out, t, it), true);
    assert.equal(out.map((x) => x[0]).join(''), want, cite);
  }
}
// Leaving the judge's rulings out.
assert.equal(unitText(draft([{ u: [own([[0, 2]])] }], { own: false }), 0, 0), 'The standard. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009).');

// Where the citation goes: before the final period after the unit's last citation sentence when no citation in it
// carries a signal; before the first citation under a signal of support, with no signal of its own (rule 1.3: citations
// without a signal come first); a citation sentence of its own before a citation sentence that opens with a signal of another type
// (Compare, But see, See generally); a citation sentence of its own after the unit when the unit ends in text, in a
// citation inside a textual sentence, or in a cite to the record. Id. follows a ruling cited alone.
D = draft([{ u: [U(['“The rule.” ', { lit: 'Fed. R. Civ. P. 12(d)', sig: '' }, '.'], { own: 1, src: [[1, 4]] }),
  U(['Between.'], { own: 1, src: [[1, 8]] }),      // only the ruling just cited holds it: no own cite, and the run ends
  U(['A sentence with no citation.'], { own: 1, src: [[1, 5]] }),
  U(['Compare. ', c(0, '678', 'Cf.'), '.'], { own: 1, src: [[2, 6]] }),
  U(['Inside ', c(1, '570', '', { in: 1 }), '.'], { own: 1, src: [[0, 7]] })] }]);
assert.equal(unitText(D, 0, 0), '“The rule.” Fed. R. Civ. P. 12(d); Smith v. Acme Ins. Co., No. 25-1412, R. Doc. 15, at 4 (E.D. La. Mar. 2, 2026) (Africk, J.).');
assert.equal(unitText(D, 0, 1), 'Between.');
assert.equal(unitText(D, 0, 2), 'A sentence with no citation. Smith, No. 25-1412, R. Doc. 15, at 5.');   // Smith was joined to a string citation, so it was not cited alone
assert.equal(unitText(D, 0, 3), 'Compare. Barnum v. Welch, No. 24-203, R. Doc. 31, at 6 (E.D. La. Jan. 27, 2025) (Africk, J.); cf. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009).');
assert.equal(unitText(D, 0, 4), 'Inside Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007). Joseph v. Ericksen Krentel, LLP, No. 25-2451, R. Doc. 20, at 7 (E.D. La. July 31, 2026) (Africk, J.).');

// "See also, e.g.," and "Accord, e.g.,": the ruling first; "Compare ... with": the ruling's sentence first; a record cite
// at the end: the ruling's sentence after.
D = draft([{ u: [U(['A. ', c(0, '678', 'See also, e.g.,'), '.'], { own: 1, src: [[0, 2]] }), U(['B. ', c(0, '679', 'Compare'), ', ', c(1, '570', 'with'), '.'], { own: 1, src: [[1, 3]] }),
  U(['C. ', c(3, '322', 'Accord, e.g.,'), '.'], { own: 1, src: [[2, 4]] }), U(['D. ', c(4, '255'), '; ', { rec: 'R. Doc. 12 at 4' }, '.'], { own: 1, src: [[3, 5]] })] }]);
assert.equal(unitText(D, 0, 0), 'A. Joseph v. Ericksen Krentel, LLP, No. 25-2451, R. Doc. 20, at 2 (E.D. La. July 31, 2026) (Africk, J.); see also, e.g., Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009).');
assert.equal(unitText(D, 0, 1), 'B. Smith v. Acme Ins. Co., No. 25-1412, R. Doc. 15, at 3 (E.D. La. Mar. 2, 2026) (Africk, J.). Compare Iqbal, 556 U.S. at 679, with Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007).');
assert.equal(unitText(D, 0, 2), 'C. Barnum v. Welch, No. 24-203, R. Doc. 31, at 4 (E.D. La. Jan. 27, 2025) (Africk, J.); accord, e.g., Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986).');
assert.equal(unitText(D, 0, 3), 'D. Lormand v. US Unwired, Inc., 565 F.3d 228, 255 (5th Cir. 2009); R. Doc. 12 at 4. Doe v. Roe, No. 23-4000, R. Doc. 44, at 5 (E.D. La. Sept. 3, 2024) (Africk, J.).');
// Before the first citation under a signal, after the citations that carry none: "See Iqbal" gives way to the ruling.
D = draft([{ u: [U(['E. ', c(4, '232'), '; ', c(3, '322', 'See also'), '.'], { own: 1, src: [[0, 3]] }),
  U(['F. ', c(0, '678', 'See'), '; ', c(1, '570'), '; ', c(3, '323', 'See also'), '; ', c(2, '*2'), '.'], { own: 1, src: [[1, 4]] }),
  U(['G. ', c(1, '571', 'But see'), '.'], { own: 1, src: [[0, 5]] }),
  U(['H. ', c(0, '679'), '. ', c(1, '572', 'See generally'), '.'], { own: 1, src: [[1, 6]] }),
  U(['The Court held in ', c(3, '324', '', { in: 1 }), '; ', c(1, '573', 'See also'), '.'], { own: 1, src: [[2, 7]] })] }]);
assert.equal(unitText(D, 0, 0), 'E. Lormand v. US Unwired, Inc., 565 F.3d 228, 232 (5th Cir. 2009); Joseph v. Ericksen Krentel, LLP, No. 25-2451, R. Doc. 20, at 3 (E.D. La. July 31, 2026) (Africk, J.); see also Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986).');
assert.equal(unitText(D, 0, 1), 'F. Smith v. Acme Ins. Co., No. 25-1412, R. Doc. 15, at 4 (E.D. La. Mar. 2, 2026) (Africk, J.); see Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009); Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007); see also Celotex, 477 U.S. at 323; Hi-Tech Elec., Inc. v. T&B Constr. & Elec. Servs., Inc., No. 15-3034, 2017 WL 615414, at *2 (E.D. La. Feb. 15, 2017).');
assert.equal(unitText(D, 0, 2), 'G. Joseph, No. 25-2451, R. Doc. 20, at 5. But see Twombly, 550 U.S. at 571.');
assert.equal(unitText(D, 0, 3), 'H. Iqbal, 556 U.S. at 679. Smith, No. 25-1412, R. Doc. 15, at 6. See generally Twombly, 550 U.S. at 572.');
assert.equal(unitText(D, 0, 4), 'The Court held in Celotex, 477 U.S. at 324; see also Twombly, 550 U.S. at 573. Barnum v. Welch, No. 24-203, R. Doc. 31, at 7 (E.D. La. Jan. 27, 2025) (Africk, J.).');
// Id. around a ruling set inside a citation sentence: first in the next sentence after the same ruling alone; never when a
// citation comes between; a ruling's sentence before a "But see" sentence comes between.
// ("Between." is a sentence only the ruling just cited holds: it takes no own cite and ends the run, so the ruling may return.)
D = draft([{ u: [U(['First.'], { own: 1, src: [[0, 3]] }), U(['Between.'], { own: 1, src: [[0, 8]] }), U(['Second. ', c(3, '322', 'See also'), '.'], { own: 1, src: [[0, 4]] }),
  U(['Between.'], { own: 1, src: [[0, 8]] }), U(['Third. ', c(4, '232'), '; ', c(1, '570', 'See also'), '.'], { own: 1, src: [[0, 5]] }), U(['Fourth. ', c(1, '571'), '.']),
  U(['Between.'], { own: 1, src: [[0, 8]] }), U(['Fifth. ', c(1, '572', 'But see'), '.'], { own: 1, src: [[0, 6]] }), U(['Sixth. ', c(1, '573'), '.'])] }]);
assert.equal(text(D), 'First. Joseph v. Ericksen Krentel, LLP, No. 25-2451, R. Doc. 20, at 3 (E.D. La. July 31, 2026) (Africk, J.). Between. Second. Id. at 4; see also Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986). '
  + 'Between. Third. Lormand v. US Unwired, Inc., 565 F.3d 228, 232 (5th Cir. 2009); Joseph, No. 25-2451, R. Doc. 20, at 5; see also Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007). Fourth. Twombly, 550 U.S. at 571. '
  + 'Between. Fifth. Joseph, No. 25-2451, R. Doc. 20, at 6. But see Twombly, 550 U.S. at 572. Sixth. Id. at 573.');

// A ruling cited in a citation sentence of its own is Id. in the next unit that cites it; a case cited between them breaks Id.
D = draft([{ u: [U(['First.'], { own: 1, src: [[1, 4]] }), U(['Between.'], { own: 1, src: [[1, 8]] }), U(['Second.'], { own: 1, src: [[1, 5]] }), U(['Third. ', c(0, '678'), '.'], { own: 0 }),
  U(['Between.'], { own: 1, src: [[1, 8]] }), U(['Fourth.'], { own: 1, src: [[1, 6]] })] }]);
assert.equal(text(D), 'First. Smith v. Acme Ins. Co., No. 25-1412, R. Doc. 15, at 4 (E.D. La. Mar. 2, 2026) (Africk, J.). Between. Second. Id. at 5. '
  + 'Third. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009). Between. Fourth. Smith, No. 25-1412, R. Doc. 15, at 6.');
// A unit whose sentence only the ruling of the previous own cite holds takes no own cite (Judge Papillion's leave to
// amend). That ends the run: the ruling may return in the unit after.
D = draft([{ u: [U(['First.'], { own: 1, src: [[1, 4]] }), U(['Second.'], { own: 1, src: [[1, 5]] })] }, { u: [U(['Third.'], { own: 1, src: [[1, 6]] })] }]);
assert.equal(text(D), 'First. Smith v. Acme Ins. Co., No. 25-1412, R. Doc. 15, at 4 (E.D. La. Mar. 2, 2026) (Africk, J.). Second.\n\nThird. Id. at 6.');
// Round 5: one ruling was the own cite of two and three paragraphs in a row (nine drafts). The ruling of the paragraph
// before is not a candidate; the outcome order stands among the rest; it returns once another ruling stands between.
D = draft([{ u: [U(['First.'], { own: 1, src: [[1, 4], [0, 2]] })] }, { u: [U(['Second.'], { own: 1, src: [[1, 5], [0, 3]] })] }, { u: [U(['Third.'], { own: 1, src: [[1, 6], [0, 4]] })] }]);
assert.deepEqual(D.paras.map((p) => p.units[0].own.own), [1, 0, 1]);

// Which ruling: the moving party's brief cites the newest grant, then a partial grant; the opposing party's the newest
// denial, then a partial grant; then the newest; a ruling already cited gives way only to one of the same tier.
const src = [[0, 2], [1, 3], [2, 4], [3, 5]];   // partial, granted, denied, granted_leave; newest first
const used = new Set();
assert.deepEqual(H.stdChooseOwn(src, RULINGS, 'move', used), [1, 3]);
used.add(1); assert.deepEqual(H.stdChooseOwn(src, RULINGS, 'move', used), [3, 5]);
// both grants cited: a grant again, not the partial grant or the denial not yet cited (Judge Fallon's Daubert draft)
used.add(3); assert.deepEqual(H.stdChooseOwn(src, RULINGS, 'move', used), [1, 3]);
used.add(0); used.add(2); assert.deepEqual(H.stdChooseOwn(src, RULINGS, 'move', used), [1, 3]);
assert.deepEqual(H.stdChooseOwn(src, RULINGS, 'oppose', new Set()), [2, 4]);
// sources that hold only the ruling of the previous own cite: no own cite (Judge Papillion's leave-to-amend section)
assert.equal(H.stdChooseOwn([[1, 5]], RULINGS, 'move', new Set([1]), '', 1), null);
assert.deepEqual(H.stdChooseOwn([[1, 5], [0, 6]], RULINGS, 'move', new Set([1]), '', 1), [0, 6]);     // never the ruling just cited
assert.deepEqual(H.stdChooseOwn([[1, 5]], RULINGS, 'move', new Set([1]), '', 0), [1, 5]);
{
  // no other ruling holds the sentence: no own cite, the marker null goes into `used`, and the next call may name the ruling again
  const u2 = new Set([1]);
  assert.equal(H.stdChooseOwn([[1, 5]], RULINGS, 'move', u2, '', 1), null);
  assert.ok(u2.has(null));
  assert.deepEqual(H.stdChooseOwn([[1, 6], [0, 2]], RULINGS, 'move', u2, '', 1), [1, 6]);
  assert.ok(!u2.has(null));
  assert.equal(H.stdChooseOwn([], RULINGS, 'move', u2, '', 1), null);        // a unit without sources leaves the run as it is
  assert.ok(!u2.has(null));
}
// A ruling of the last three years before the newest comes before an older one, whatever its outcome (SSV recon).
{
  const R = [{ date: '2026-11-20', oc: 'denied' }, { date: '2022-05-02', oc: 'granted' }, { date: '2023-11-20', oc: 'partial' }, { date: '2023-11-19', oc: 'granted' }];
  assert.equal(H.stdRecentFrom(R), '2023-11-20');
  assert.equal(H.stdRecentFrom([{ oc: 'granted' }]), '');
  assert.deepEqual(H.stdChooseOwn([[1, 2], [3, 1], [0, 4]], R, 'move', new Set()), [0, 4]);
  assert.deepEqual(H.stdChooseOwn([[1, 2], [2, 3], [0, 4]], R, 'move', new Set()), [2, 3]);   // partial, recent, before an old grant
  assert.deepEqual(H.stdChooseOwn([[1, 2], [3, 1]], R, 'move', new Set()), [1, 2]);           // no recent ruling: the old grant
  assert.deepEqual(H.stdChooseOwn([[1, 2], [0, 4]], R, 'move', new Set([0])), [0, 4]);       // the recent ruling cited already: still first
  const R2 = [{ ...R[0], ocs: { daubert: '' } }, R[1]];                                       // decided no Daubert motion
  assert.deepEqual(H.stdChooseOwn([[0, 4], [1, 2]], R2, 'move', new Set(), 'daubert'), [1, 2]);
  assert.deepEqual(H.stdChooseOwn([[0, 4]], R2, 'move', new Set(), 'daubert'), [0, 4]);
}
assert.deepEqual(H.stdChooseOwn(src, RULINGS, 'oppose', new Set([2])), [2, 4]);
assert.deepEqual(H.stdChooseOwn([[9, 1]], RULINGS, 'move', new Set()), null);
// A ruling's outcome on the standard (ocs[key]) comes before its own: Olmstead denied the motion to remand and granted
// the motion to dismiss; "" marks a ruling that decided no motion of the standard's kind.
const ROC = [{ oc: 'granted', ocs: { remand: 'denied', stay: '' } }, { oc: 'denied' }];
assert.deepEqual(H.stdChooseOwn([[0, 3], [1, 4]], ROC, 'oppose', new Set(), 'remand'), [0, 3]);
assert.deepEqual(H.stdChooseOwn([[0, 3], [1, 4]], ROC, 'oppose', new Set(), 'r12b6'), [1, 4]);
assert.deepEqual(H.stdChooseOwn([[0, 3], [1, 4]], ROC, 'move', new Set(), 'r12b6'), [0, 3]);
assert.deepEqual(H.stdChooseOwn([[0, 3], [1, 4]], ROC, 'oppose', new Set(), 'stay'), [1, 4]);
assert.deepEqual(H.stdChooseOwn([[0, 3], [1, 4]], ROC, 'oppose', new Set()), [1, 4]);

// A reporter or name with an apostrophe prints the typographic one, as the reference does.
const runs = (f, ...a) => { const out = []; f(...a, (t, i) => out.push([t, i])); return out.map((r) => r[0]).join(''); };
const APX = { k: "443 F. App'x 829", n: "Smith v. La. Dep't of Transp.", s: 'Smith', p: '4th Cir. 2011', d: '' };
assert.equal(runs(H.stdFullRuns, APX, '832'), 'Smith v. La. Dep\u2019t of Transp., 443 F. App\u2019x 829, 832 (4th Cir. 2011)');
assert.equal(runs(H.stdShortRuns, APX, '832'), 'Smith, 443 F. App\u2019x at 832');

D = draft([{ u: [own(src), own(src), own(src)] }], { side: 'oppose' });
// the denial, then the partial grant (never the ruling just cited), then the denial again: the outcome order before variety
assert.deepEqual(D.paras[0].units.map((u) => u.own.own), [2, 0, 2]);
assert.ok(D.ownCited.has(2) && D.ownCited.has(0) && !D.ownCited.has(1));

// Optional paragraphs go after the paragraph they follow, in the file's order; below 0 at the top, past the end last.
const P = (t) => ({ u: [U([t])] });
const X = (key, after) => ({ key, label: key, after, n: 3, u: [U([key + '.'])] });
const T = { paras: [P('Zero.'), P('One.'), P('Two.')], extra: [X('a', 0), X('b', 0), X('top', -1), X('end', 9), X('mid', 1)] };
assert.deepEqual(H.stdParas(T, ['b', 'a', 'mid', 'top', 'end']).map((p) => p.extra || p.u[0].s[0]), ['top', 'Zero.', 'a', 'b', 'One.', 'mid', 'Two.', 'end']);
assert.deepEqual(H.stdParas(T, []).map((p) => p.u[0].s[0]), ['Zero.', 'One.', 'Two.']);
assert.deepEqual(H.stdParas(T, ['mid']).map((p) => p.extra || p.u[0].s[0]), ['Zero.', 'One.', 'mid', 'Two.']);
// An optional paragraph keeps the judge's paragraph breaks: a unit with p starts a later paragraph of it (cont).
const T2 = { paras: [P('Zero.')], extra: [{ key: 'o', label: 'o', after: 0, n: 3, u: [U(['A.']), U(['B.']), { ...U(['C.']), p: 1 }] }] };
assert.deepEqual(H.stdParas(T2, ['o']).map((p) => [p.u.map((u) => u.s[0]).join(' '), !!p.cont]), [['Zero.', false], ['A. B.', false], ['C.', true]]);
D = draft([{ u: [U(['Base.'])] }], { x: ['o'] }, T2.extra);
assert.equal(text(D), 'Base.\n\nA. B.\n\nC.');
assert.deepEqual(D.paras.map((p) => p.cont), [false, false, true]);
// The full form follows the draft's order: an authority cited first in an optional paragraph is short after it.
D = draft([{ u: [U(['Base. ', c(0, '678'), '.'])] }], { x: ['p'] }, [{ key: 'p', label: 'p', after: -1, n: 2, u: [U(['Extra. ', c(0, '677'), '.'])] }]);
assert.equal(text(D), 'Extra. Ashcroft v. Iqbal, 556 U.S. 662, 677 (2009).\n\nBase. Id. at 678.');

// The address: defaults stay out; unknown values fall back.
const round = (s) => H.stdFromParams(H.stdToParams(s, new URLSearchParams()), (v) => v);
for (const s of [{ judge: 'LMA', motion: 'r12b6', side: 'move', cite: 'rdoc', own: true, x: [] }, { judge: 'SSV', motion: 'r56', side: 'oppose', cite: 'ecf', own: false, x: ['prose', 'notice'] },
  { judge: '', motion: '', side: 'move', cite: 'slip', own: true, x: [] }]) assert.deepEqual(round(s), s);
assert.equal(H.stdToParams({ judge: 'LMA', motion: 'r12b6', side: 'move', cite: 'rdoc', own: true, x: [] }, new URLSearchParams()).toString(), 'judge=LMA&motion=r12b6');
assert.equal(H.stdToParams({ judge: 'LMA', motion: 'r12b6', side: 'oppose', cite: 'slip', own: false, x: ['prose', 'qi'] }, new URLSearchParams()).toString(), 'judge=LMA&motion=r12b6&side=oppose&cite=slip&own=0&x=prose%2Cqi');
assert.deepEqual(H.stdFromParams(new URLSearchParams('judge=LMA&motion=r12b6&side=move&cite=rdoc&own=1&x=prose,qi'), (v) => v), { judge: 'LMA', motion: 'r12b6', side: 'move', cite: 'rdoc', own: true, x: ['prose', 'qi'] });
assert.deepEqual(H.stdFromParams(new URLSearchParams('motion=<b>&side=both&cite=bluebook&x=ok,%3Cscript%3E,ok'), (v) => v), { judge: '', motion: '', side: 'move', cite: 'rdoc', own: true, x: ['ok'] });

// Copy and download: plain text, rich text with italics and escaping, and a .docx a word processor can open.
D = draft([{ u: [U(['A <b> & “c”. ', c(0, '678'), '.'], { own: 1, src: [[0, 2]] })] }, { u: [U(['Second paragraph. ', c(0, '679'), '.'])] }]);
assert.equal(H.stdPlain(D), 'LEGAL STANDARD\n\nA <b> & “c”. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009); Joseph v. Ericksen Krentel, LLP, No. 25-2451, R. Doc. 20, at 2 (E.D. La. July 31, 2026) (Africk, J.).\n\nSecond paragraph. Iqbal, 556 U.S. at 679.');
const html = H.stdHtml(D);
assert.ok(html.includes('A &lt;b&gt; &amp; “c”. <i>Ashcroft v. Iqbal</i>, 556 U.S. 662, 678 (2009); <i>Joseph v. Ericksen Krentel, LLP</i>, No. 25-2451'));
assert.ok(html.includes('<b>LEGAL STANDARD</b>') && html.includes('text-indent:0.5in') && html.includes('Times New Roman') && !html.includes('<b> &'));
assert.equal(H.stdCrc32(new TextEncoder().encode('123456789')), 0xCBF43926);
const when = new Date(2026, 11, 25, 10, 30, 14);
const zip = H.stdDocx(D, when);
// Read the archive back: local headers, sizes, CRCs, the central directory, and the end record.
const dv = new DataView(zip.buffer, zip.byteOffset, zip.byteLength);
const eocd = zip.length - 22; assert.equal(dv.getUint32(eocd, true), 0x06054b50);
const count = dv.getUint16(eocd + 10, true); const cdSize = dv.getUint32(eocd + 12, true); const cdOff = dv.getUint32(eocd + 16, true);
assert.equal(count, 3); assert.equal(cdOff + cdSize, eocd);
const dec = new TextDecoder(); const files = {};
for (let p = cdOff, k = 0; k < count; k += 1) {
  assert.equal(dv.getUint32(p, true), 0x02014b50);
  const crc = dv.getUint32(p + 16, true); const size = dv.getUint32(p + 20, true); const nl = dv.getUint16(p + 28, true); const off = dv.getUint32(p + 42, true);
  const name = dec.decode(zip.subarray(p + 46, p + 46 + nl));
  assert.equal(dv.getUint32(off, true), 0x04034b50); assert.equal(dv.getUint16(off + 8, true), 0, 'stored');
  const data = zip.subarray(off + 30 + nl, off + 30 + nl + size);
  assert.equal(H.stdCrc32(data), crc, name); files[name] = dec.decode(data);
  assert.equal(dv.getUint16(off + 12, true), ((2026 - 1980) << 9) | (12 << 5) | 25);
  p += 46 + nl;
}
assert.deepEqual(Object.keys(files), ['[Content_Types].xml', '_rels/.rels', 'word/document.xml']);
const doc = files['word/document.xml'];
assert.ok(doc.includes('<w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman"/><w:b/><w:sz w:val="24"/>'));
assert.ok(doc.includes('<w:i/><w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr><w:t xml:space="preserve">Ashcroft v. Iqbal</w:t>'));
assert.ok(doc.includes('A &lt;b&gt; &amp; “c”. ') && doc.includes('w:line="480"') && doc.includes('<w:ind w:firstLine="720"/>'));
assert.equal(H.stdXml('a\u000Cb\u0007c'), 'abc');
// Where Python is on hand, its zipfile module and XML parser read the file too.
const docx = join(mkdtempSync(join(tmpdir(), 'std-')), 'x.docx');
writeFileSync(docx, zip);
const py = spawnSync('python3', ['-I', '-c', 'import sys, zipfile, xml.dom.minidom as m; z = zipfile.ZipFile(sys.argv[1]); assert z.testzip() is None; '
  + 'd = m.parseString(z.read("word/document.xml")); [m.parseString(z.read(n)) for n in z.namelist()]; '
  + 'print(len(d.getElementsByTagName("w:p")), len(d.getElementsByTagName("w:i")), z.getinfo("word/document.xml").date_time)', docx], { encoding: 'utf8' });
if (!py.error) {
  assert.equal(py.status, 0, py.stderr);
  assert.equal(py.stdout.trim(), '3 3 (2026, 12, 25, 10, 30, 14)');
}
assert.equal(H.stdFileName('Africk', 'Rule 12(b)(6)'), 'legal-standard-africk-rule-12b6.docx');
assert.equal(H.stdFileName('St. John', 'Remand'), 'legal-standard-st-john-remand.docx');
assert.equal(H.stdAuthHref(AUTH[0]), 'https://www.courtlistener.com/c/U.S./556/662/');
assert.equal(H.stdAuthHref(AUTH[2]), 'https://www.courtlistener.com/?q=%222017%20WL%20615414%22');

// Motion names to standards: the feed's names, the Motions page's kinds, and typed queries.
const FEED = { 'Dismiss/Failure to State a Claim/FRCP12(b)(6)': ['r12b6'], Dismiss: ['r12b6'], 'Dismiss Party': [], 'Dismiss Case': [], 'Summary Judgment': ['r56'], 'Partial Summary Judgment': ['r56'],
  Compel: ['compel'], 'Compel Arbitration': ['arbitration'], 'Remand to State Court': ['remand'], 'Remand to U.S. Agency': [], 'Dismiss/Lack of Jurisdiction': ['r12b1'], 'Judgment on the Pleadings': ['r12c'],
  'In Limine': ['limine'], Exclude: ['daubert'], Strike: ['r12f'], 'Default Judgment': ['default'], 'Preliminary Injunction': ['injunction'], 'Temporary Restraining Order': ['injunction'],
  Reconsideration: ['recon'], 'Alter Judgment AND Leave to File Document': ['r59e'], 'Amend/Correct': ['amend'], 'Leave to File Amended Complaint': ['amend'], 'Leave to File Excess Pages': [],
  'Extension of Time': [], Stay: ['stay'], 'Attorney Fees': ['fees'], Intervene: ['intervene'], 'Transfer Case': ['transfer'], Quash: [], 'Protective Order': ['protective'], 'New Trial': ['newtrial'],
  'Dismiss/Failure to State a Claim/FRCP12(b)(6) AND Dismiss/Lack of Jurisdiction': ['r12b6', 'r12b1'], 'Dismiss for Lack of Personal Jurisdiction': ['r12b2'], 'Certify Class': ['classcert'] };
for (const [name, keys] of Object.entries(FEED)) assert.deepEqual(H.stdForMotion(name), keys, name);
// The standards split by kind (Dec. 26, 2026): stays, sanctions, judgments, scheduling orders, collective actions, and
// settlements, from the feed's names and the written opinions' event names.
const KINDS = { 'Alter Judgment': ['r59e'], 'Alter or Amend the Judgment': ['r59e'], 'Rule 59 Motion to Reconsider/Alter/Amend Judgments Based on': ['r59e'],
  'Reconsideration or Alternatively for Relief from Judgment': ['recon'], 'Dismiss/Lack of Prosecution': ['r41b'], 'Dismiss for Failure to Comply with Court Order': ['r41b'],
  Sanctions: ['sanctions'], 'In Limine AND Sanctions': ['limine', 'sanctions'], 'Sanctions Pursuant to Federal Rule of Civil Procedure 11': ['sanctions'],
  'Sanctions Under 28 U.S.C. 1927': ['s1927'], 'Sanctions Under the Court\'s Inherent Power': ['s1927'], 'Discovery Sanctions Against QBE Specialty Insurance': ['r37b'],
  'Sanctions for Failure to Comply with Discovery Order': ['r37b'], 'Spoliation of Evidence Relief': ['spoliation'], 'exclude evidence for spoliation': ['spoliation'],
  'Stay Pending Appeal': ['stayappeal'], 'Stay Execution of Judgment': ['stayappeal'], 'Stay the Judgment remanding this matter': ['stayappeal'], 'stay pending interlocutory appeal': ['stayappeal'],
  'Stay Discovery': ['staydisc'], 'Protective Order Staying Discovery Pending Resolution': ['staydisc'], 'Lift Stay': ['stay'], 'lift stay pending appeal': ['stay'], 'Stay Proceedings': ['stay'],
  'Joint Motion to Stay': [], 'Stay Pending Arbitration': ['arbitration'], 'Modify Scheduling Order': ['r16b4'], 'Amend/Correct Scheduling Order': ['r16b4'], 'Continue All Scheduling Deadlines': [],
  'Certify a Collective Action': ['flsa'], 'Conditional Certification': ['flsa'], 'Decertify Collective Action': ['flsa'], 'Certify Class': ['classcert'],
  'Joint Motion for Approval of FLSA Settlement': ['settlement'], 'Preliminary Approval of Class Settlement': ['settlement'], 'Approve Settlement Agreements': ['settlement'],
  'Approval of Minor Settlement': [], 'Settlement of Minors\' Claims': [], 'Enforce Settlement Agreement': [], 'Opt-Out of the Streamlined Settlement Program': [],
  'Enforce Forum Selection Clause': ['fsc'], 'Dismiss Based on Forum-Selection Clause': ['fsc'], 'Defer/Deny Summary Judgment': ['r56d'], 'Rule 56(d) Relief': ['r56d'],
  'Appeal of Magistrate Judge Decision to District Court': ['mjreview'], 'Objections to the Magistrate\'s Order': ['mjreview'], 'Objection to Report and Recommendations': ['rrreview'],
  'Certification of Interlocutory Appeal': ['interlocutory'] };
for (const [name, keys] of Object.entries(KINDS)) assert.deepEqual(H.stdForMotion(name), keys, name);
assert.deepEqual(H.stdForMotion('Dismiss', 'procedural'), []);
assert.equal(H.stdKeyForMo('r12', ''), 'r12b6'); assert.equal(H.stdKeyForMo('r12', 'juris'), 'r12b1'); assert.equal(H.stdKeyForMo('r12', '12c'), 'r12c');
assert.equal(H.stdKeyForMo('discovery', 'protect'), 'protective'); assert.equal(H.stdKeyForMo('discovery', 'quash'), null); assert.equal(H.stdKeyForMo('reconsideration', ''), 'recon');
assert.equal(H.stdKeyForMo('r56', 'partial'), 'r56'); assert.equal(H.stdKeyForMo('othermotion', ''), null);
const JUDGES = [{ code: 'LMA', name: 'Africk' }, { code: 'SSV', name: 'Vance' }, { code: 'ASJ', name: 'St. John' }, { code: 'BSL', name: 'Long' }];
assert.deepEqual(H.stdQuery('africk 12(b)(6)', JUDGES), { judge: 'LMA', motion: 'r12b6' });
assert.deepEqual(H.stdQuery('legal standard remand vance', JUDGES), { judge: 'SSV', motion: 'remand' });
assert.deepEqual(H.stdQuery("Judge St. John's summary judgment standard", JUDGES), { judge: 'ASJ', motion: 'r56' });
assert.deepEqual(H.stdQuery('legal standard vance', JUDGES), { judge: 'SSV', motion: '' });
assert.deepEqual(H.stdQuery('daubert standard', JUDGES), { judge: '', motion: 'daubert' });
assert.deepEqual(H.stdQuery('vance stay pending appeal', JUDGES), { judge: 'SSV', motion: 'stayappeal' });
assert.deepEqual(H.stdQuery('africk 1927', JUDGES), { judge: 'LMA', motion: 's1927' });
assert.deepEqual(H.stdQuery('rule 41(b) standard', JUDGES), { judge: '', motion: 'r41b' });
assert.deepEqual(H.stdQuery('legal standard spoliation long', JUDGES), { judge: 'BSL', motion: 'spoliation' });
assert.deepEqual(H.stdQuery('st. john stay of discovery', JUDGES), { judge: 'ASJ', motion: 'staydisc' });
assert.equal(H.stdQuery('africk', JUDGES), null);
assert.equal(H.stdQuery('summary judgment', JUDGES), null);
assert.equal(H.stdQuery('how long does judge long take to rule on a motion for summary judgment', JUDGES), null);

// A textual sentence's name (rule 10.2.1(c)): the authority's "t", in italics; a citation sentence keeps "n", and Id. and
// the short form follow as usual.
{
  const T = { k: '509 U.S. 579', n: 'Daubert v. Merrell Dow Pharms., Inc.', s: 'Daubert', p: '1993', d: '', t: 'Daubert v. Merrell Dow Pharmaceuticals, Inc.' };
  const F2 = { ...file([{ u: [U(['In ', c(5, '589', '', { in: 1, tx: 1 }), ', the Court held so.']), U(['Again. ', c(5, '590'), '.']), U(['A rule. ', c(0, '678'), '.']),
    U(['Later. ', c(5, '591'), '.']), U(['Cited. ', c(5, '592'), '.'])] }]), auth: [...AUTH, T] };
  const D2 = H.stdRender(F2, 't', {});
  assert.equal(text(D2), 'In Daubert v. Merrell Dow Pharmaceuticals, Inc., 509 U.S. 579, 589 (1993), the Court held so. Again. Id. at 590. '
    + 'A rule. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009). Later. Daubert, 509 U.S. at 591. Cited. Id. at 592.');
  assert.deepEqual(italics(D2).slice(0, 2), ['Daubert v. Merrell Dow Pharmaceuticals, Inc.', 'Id.']);
  const F3 = { ...file([{ u: [U(['A rule. ', c(5, '589'), '.'])] }]), auth: [...AUTH, T] };
  assert.equal(text(H.stdRender(F3, 't', {})), 'A rule. Daubert v. Merrell Dow Pharms., Inc., 509 U.S. 579, 589 (1993).');
}

// A "see also" the drafter added (a segment's add): its runs carry the authority's index as a third item, which the page
// marks; the text, the plain-text copy, the rich-text copy, and the .docx print it as any other citation.
{
  const D2 = draft([{ u: [U(['A rule. ', c(0, '678'), '; ', c(4, '255', 'See also', { add: 1 }), '.']), U(['Next. ', c(1, '570'), '.'])] }]);
  assert.equal(text(D2), 'A rule. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009); see also Lormand v. US Unwired, Inc., 565 F.3d 228, 255 (5th Cir. 2009). '
    + 'Next. Bell Atl. Corp. v. Twombly, 550 U.S. 544, 570 (2007).');
  const marked = D2.paras[0].units[0].runs.filter((r) => r.length > 2);
  assert.deepEqual(marked, [['see also', true, 4], [' ', false, 4], ['Lormand v. US Unwired, Inc.', true, 4], [', 565 F.3d 228, 255 (5th Cir. 2009)', false, 4]]);
  assert.ok(D2.paras[0].units[1].runs.every((r) => r.length === 2));
  assert.ok(H.stdParaRuns(D2.paras[0]).every((r) => r.length === 2));
  assert.ok(!/,\s*4\]/.test(JSON.stringify(H.stdParaParts(D2.paras[0]).map((pt) => pt.runs))));
  assert.ok(D2.cited.has(4));
  // The judge's own ruling goes before the added citation, in the same citation sentence.
  const D3 = draft([{ u: [U(['A rule. ', c(0, '678'), '; ', c(4, '255', 'See also', { add: 1 }), '.'], { own: 1, src: [[1, 3]] })] }]);
  assert.equal(text(D3), 'A rule. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009); Smith v. Acme Ins. Co., No. 25-1412, R. Doc. 15, at 3 (E.D. La. Mar. 2, 2026) (Africk, J.); '
    + 'see also Lormand v. US Unwired, Inc., 565 F.3d 228, 255 (5th Cir. 2009).');
}

// A block quotation (a unit's block): the page and the exports set the quotation apart without its quotation marks, and
// the citation and the rest of the paragraph follow at the margin; the plain text keeps the sentence as the judge wrote it.
{
  const Q = 'A witness who is qualified as an expert may testify in the form of an opinion if the proponent shows ‘more likely than not’ that the opinion helps.';
  const D2 = draft([{ u: [U(['The standard is settled. ', c(3, '322'), '.']), U(['Rule 702 provides: “' + Q + '” ', { lit: 'Fed. R. Evid. 702', sig: '' }, '.'], { block: 1 }),
    U(['The court is a gatekeeper. ', c(0, '678'), '.'])] }, { u: [U(['Second paragraph. ', c(1, '570'), '.'])] }]);
  const B = H.stdBlockParts(D2.paras[0].units[1].runs);
  assert.equal(B.before.map((r) => r[0]).join(''), 'Rule 702 provides:');
  assert.equal(B.quote.map((r) => r[0]).join(''), Q);
  assert.equal(B.after.map((r) => r[0]).join(''), 'Fed. R. Evid. 702.');
  const parts = H.stdParaParts(D2.paras[0]);
  assert.deepEqual(parts.map((pt) => [pt.q, pt.cont]), [[false, false], [true, false], [false, true]]);
  assert.equal(parts[0].runs.map((r) => r[0]).join(''), 'The standard is settled. Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986). Rule 702 provides:');
  assert.equal(parts[2].runs.map((r) => r[0]).join(''), 'Fed. R. Evid. 702. The court is a gatekeeper. Ashcroft v. Iqbal, 556 U.S. 662, 678 (1986)'.replace('(1986)', '(2009).'));
  assert.ok(text(D2).includes('Rule 702 provides: “' + Q + '” Fed. R. Evid. 702.'));
  const html = H.stdHtml(D2);
  assert.ok(html.includes(';line-height:normal;margin:0 0.5in 12pt">' + H.stdEsc(Q) + '</p>'));
  assert.ok(html.includes(';text-indent:0">Fed. R. Evid. 702. The court'));
  assert.ok(!html.includes('“A witness'));
  const xml = H.stdDocxXml(D2);
  assert.equal((xml.match(/<w:ind w:left="720" w:right="720"\/>/g) || []).length, 1);
  assert.equal((xml.match(/<w:ind w:firstLine="720"\/>/g) || []).length, 2);   // the first paragraph and the second; the text after the block starts at the margin
  // A block quotation with no citation after it, at the end of its paragraph: the next paragraph is indented as usual.
  const D4 = draft([{ u: [U(['Rule 59(a) provides: “The court may grant a new trial.”'], { block: 1 })] }, { u: [U(['Next. ', c(1, '570'), '.'])] }]);
  assert.deepEqual(D4.paras.flatMap(H.stdParaParts).map((pt) => [pt.q, pt.cont]), [[false, false], [true, false], [false, false]]);
  // A unit marked as a block whose text does not hold a quotation stays in its paragraph.
  assert.equal(H.stdBlockParts([['No quotation here.', false]]), null);
  assert.equal(H.stdParaParts(draft([{ u: [U(['No quotation here. ', c(0), '.'], { block: 1 })] }]).paras[0]).length, 1);
}

// Every standard the data names has a label (the generator's), a noun, and a phrase for the page's sentences.
{
  let IDX = null; try { IDX = JSON.parse(readFileSync(join(root, 'data', 'standards', 'index.json'), 'utf8')); } catch (e) { IDX = null; }
  for (const [k, label] of (IDX && IDX.topics) || []) {
    assert.equal(H.STD_LABELS[k], label, k + ': label');
    assert.ok(H.STD_NOUN[k] && H.STD_NOUN[k] === H.STD_NOUN[k].trim(), k + ': noun');
    assert.ok(/^(?:the|a) /.test(H.STD_PHRASE[k] || ''), k + ': phrase');
  }
}

// The files on disk render: every unit has text, no doubled period, the first citation of each authority is full, and
// every block quotation sets apart; in every side, citation form, and with every optional paragraph.
{
  const dir = join(root, 'data', 'standards'); let files = [];
  try { files = readdirSync(dir).filter((f) => /^[A-Z]{2,5}\.json$/.test(f)); } catch (e) { files = []; }
  let blocks = 0; let adds = 0;
  for (const f of files) {
    const F = JSON.parse(readFileSync(join(dir, f), 'utf8'));
    for (const key of Object.keys(F.topics)) for (const side of ['move', 'oppose']) for (const cite of H.STD_CITES) {
      const R = H.stdRender(F, key, { side, cite, own: true, x: (F.topics[key].extra || []).map((e) => e.key) });
      assert.ok(R.paras.every((p) => p.units.every((u) => u.runs.length)), f + ' ' + key);
      const t = H.stdPlain(R).replace(/\.(?: ?\.){2,}/g, '');
      assert.ok(!/\.\.(?!\.)/.test(t), f + ' ' + key + ': doubled period');
      if (side !== 'move' || cite !== 'rdoc') continue;
      let here = 0;
      R.paras.forEach((P) => P.units.forEach((u) => {
        if (u.u.block) { const B = H.stdBlockParts(u.runs); assert.ok(B && B.quote.length, f + ' ' + key + ': block quotation'); blocks += 1; here += 1; }
        if ((u.u.s || []).some((x) => x && x.add)) { assert.ok(u.runs.some((r) => r.length > 2), f + ' ' + key + ': added citation marked'); adds += 1; }
      }));
      assert.equal((H.stdDocxXml(R).match(/<w:ind w:left="720" w:right="720"\/>/g) || []).length, here, f + ' ' + key + ': block quotations in the .docx');
    }
  }
  if (files.length > 2) assert.ok(blocks > 0 && adds > 0, 'block quotations and added citations on file');
}

// Every pattern runs in linear time on 200 KB inputs.
const BIG = ['a'.repeat(200000), ' '.repeat(200000) + 'x', ';'.repeat(200000), '.'.repeat(200000) + 'x', '('.repeat(100000) + ')'.repeat(100000), '12 (b) ('.repeat(25000), 'leave to file '.repeat(15000) + 'x',
  'remand to the u.s. '.repeat(10000), '- '.repeat(100000), 'stay '.repeat(40000), 'settle approv '.repeat(15000), 'dismiss failed to '.repeat(10000), 'magistrate judge '.repeat(12000),
  'defer '.repeat(30000), 'certify the collective '.repeat(8000), 'joint motion '.repeat(15000), '“'.repeat(100000) + 'x'];
const RES = [...H.STD_WORDS.map((w) => w[1]), H.STD_SKIP, H.STD_SENT_RE, H.STD_SEP_RE, H.STD_DB_RE, H.STD_ASK_RE];
for (const s of BIG) {
  const t0 = Date.now();
  RES.forEach((re) => re.test(s)); H.stdSlug(s); H.stdXml(s); H.stdEsc(s); H.stdForMotion(s); H.stdQuery(s, JUDGES); H.stdKeyParts(s);
  assert.ok(Date.now() - t0 < 1500, 'slow on ' + JSON.stringify(s.slice(0, 20)));
}

// ------------------------------------------------------------ a sentence whose aside about its own case is left out
assert.equal(H.stdCutNote(1), 'The draft leaves out an aside about the case then before the court that one of these rulings adds to the sentence.');
assert.equal(H.stdCutNote(3), 'The draft leaves out an aside about the case then before the court that 3 of these rulings add to the sentence.');
assert.equal(H.stdCutNote(undefined), H.stdCutNote(1));

// Round 6: the card states a leading connective the draft leaves out (a unit's "lc") and the pronouns the judge fits to
// the party of each case (a unit's "pn").
assert.equal(H.stdLcNote('However'), 'The judge\'s rulings open this sentence with “However,” after a sentence that does not come before this one in the draft, so the draft leaves the word out.');
assert.equal(H.stdLcNote('In addition'), 'The judge\'s rulings open this sentence with “In addition,” after a sentence that does not come before this one in the draft, so the draft leaves the word out.');
assert.equal(H.stdLcNote('Second'), 'The judge\'s rulings open this sentence with “Second,” in a numbered list that the draft does not hold whole, so the draft leaves the word out.');
assert.equal(H.stdLcNote('Finally'), 'The judge\'s rulings open this sentence with “Finally,” at the close of a list. The draft places the sentence elsewhere and leaves the word out.');
assert.equal(H.stdPnNote(['his', 'him']), 'Across the judge\'s rulings, “his” and “him” change with the party of the case.');
assert.equal(H.stdPnNote(['he']), 'Across the judge\'s rulings, “he” changes with the party of the case.');
assert.equal(H.stdPnNote(['his', 'him', 'he']), 'Across the judge\'s rulings, “his”, “him” and “he” change with the party of the case.');
assert.equal(H.stdPnNote(undefined), '');
assert.equal(H.stdPnNote(['<b>']), 'Across the judge\'s rulings, “b” changes with the party of the case.');
// the marks do not change a sentence's text
{
  const F = file([{ u: [{ s: ['A plaintiff must plead facts in support of his claim that would entitle him to relief. ', c(0, '678'), '.'], n: 40, src: [[0, 3]], pn: ['his', 'him'], lc: 'However' }] }]);
  const G = file([{ u: [{ s: ['A plaintiff must plead facts in support of his claim that would entitle him to relief. ', c(0, '678'), '.'], n: 40, src: [[0, 3]] }] }]);
  assert.equal(H.stdPlain(H.stdRender(F, 't', { own: false })), H.stdPlain(H.stdRender(G, 't', { own: false })));
}

// Round 5: a textual reference, without a pin, to an authority the draft has cited in full is the short name alone
// (DJP remand 2.2 had "in Home Depot, 587 U.S. 435, distinguished"); the comma that closed a full citation before "and"
// goes, and a series of three keeps its commas.
D = draft([{ u: [U(['A rule. ', c(0, '678'), '; ', c(1, '570'), '; ', c(3, '322'), '.']), U(['The Court, in ', c(0, '', '', { in: 1 }), ', said so. ', c(0, '679'), '.']),
  U(['The decisions in ', c(1, '', '', { in: 1, tx: 1 }), ', and ', c(3, '', '', { in: 1, tx: 1 }), ' govern.']),
  U(['See ', c(0, '', '', { in: 1 }), ', ', c(1, '', '', { in: 1 }), ', and ', c(3, '', '', { in: 1 }), '.']), U(['As held in ', c(3, '324', '', { in: 1 }), ', and since.'])] }]);
assert.equal(unitText(D, 0, 1), 'The Court, in Iqbal, said so. Id. at 679.');
assert.equal(unitText(D, 0, 2), 'The decisions in Twombly and Celotex govern.');
assert.equal(unitText(D, 0, 3), 'See Iqbal, Twombly, and Celotex.');
assert.equal(unitText(D, 0, 4), 'As held in Celotex, 477 U.S. at 324, and since.');
// Subsequent history under another name keeps "sub nom." and runs into the citation.
D = draft([{ u: [U(['A rule. ', { c: 0, pin: '678', sig: '', tail: [{ rel: "aff'd sub nom.", h: 1, c: [{ c: 1, pin: '', sig: '', tail: [] }] }] }, '.'])] }]);
assert.equal(unitText(D, 0, 0), 'A rule. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009), aff\u2019d sub nom. Bell Atl. Corp. v. Twombly, 550 U.S. 544 (2007).');

console.log('site_standard_test: ok');
