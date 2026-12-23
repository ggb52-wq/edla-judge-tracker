// Runs a research question's searches over the opinions' own text, off the page's main thread (assets/js/research.js
// starts it). A classic worker, not a module: the page sends { base, docs: [{ key, file }], searches }, and the worker
// fetches each opinion's text, removes the CM/ECF page stamps, joins words broken across lines, folds the white space,
// and runs every search. Before it runs the searches on one opinion it posts { type: 'start', key }, and after it
// posts { type: 'doc', key, hits, chars }; the page ends a worker that stays on one opinion too long (a pattern that
// backtracks without end) and starts another for the rest. Opinion text is court text and is handled as plain text.
/* eslint-env worker */
const HITS_PER_SEARCH = 4;
const flatten = (t) => String(t || '')
  .replace(/^\s*Case \d:\d\d-[a-z]{2}-\d+\S*\s+Document \S+\s+Filed \S+\s+Page \d+ of \d+.*$/gim, ' ')
  .replace(/([a-z])-\n\s*([a-z])/g, '$1$2')
  .replace(/\s+/g, ' ').trim();
// Words before a period that do not end a sentence in an opinion: citations, names, and Latin abbreviations.
const ABBR = /(?:^|[\s(])(?:v|vs|no|nos|inc|co|corp|ltd|llc|l\.l\.c|la|cir|ct|f|supp|app|ann|stat|rev|civ|proc|crim|evid|art|arts|r|rec|doc|docs|p|pp|para|id|ibid|e\.g|i\.e|cf|see|mr|mrs|ms|dr|jr|sr|st|ft|u\.s|s|n|cl|sec|ed|ex|fed|tex|miss|ala|fla|ga|cal|mass|ill|ord|seq|al|etc|nat|ass['’]n|dep['’]t|gov['’]t|int['’]l|bros|mfg|ins|cas|indem|mut|ry|r\.r|tr|hr['’]g|dist|super|ref|ch|vol|amend|const|n\.d|s\.d|e\.d|w\.d|m\.d|d|jan|feb|mar|apr|aug|sept|sep|oct|nov|dec|[a-z])$/i;
// The sentence ends in a stretch of text, as offsets just past each end.
function sentenceEnds(text, from, to) {
  const END = /[.?!]["”’)]?\s+(?=["“‘(]?[A-Z0-9])/g; const out = [];
  END.lastIndex = from; let m;
  while ((m = END.exec(text)) && m.index < to) {
    if (text[m.index] === '.') { const before = text.slice(Math.max(0, m.index - 14), m.index); if (ABBR.test(before)) continue; }
    out.push(m.index + m[0].length);
  }
  return out;
}
// The sentence boundaries around a span: back over `back` sentence ends and forward over `fwd`, within `cap` characters.
function around(text, i, len, back, fwd, cap) {
  let a = Math.max(0, i - cap);
  const ends = sentenceEnds(text, a, i).filter((e) => e <= i);
  if (ends.length >= back) a = ends[ends.length - back]; else if (a > 0) { const sp = text.indexOf(' ', a); if (sp > 0 && sp < i) a = sp + 1; }
  let b = Math.min(text.length, i + len + cap);
  const after = sentenceEnds(text, i + len, b);
  if (after.length >= fwd) b = after[fwd - 1] - 1;
  else if (b < text.length) { const sp = text.lastIndexOf(' ', b); if (sp > i + len) b = sp; }
  return [a, Math.max(b, i + len)];
}
function compile(s) {
  try {
    return { re: new RegExp(s.regex, 'g' + (s.flags || '')), near: s.near ? new RegExp(s.near, s.near_flags || '') : null, nearChars: s.near_chars || 400 };
  } catch (e) { return null; }
}
function scan(text, searches) {
  const hits = [];
  searches.forEach((s, si) => {
    if (!s) return;
    s.re.lastIndex = 0; let m; let n = 0; let tries = 0;
    while ((m = s.re.exec(text)) && n < HITS_PER_SEARCH && tries < 400) {
      tries += 1;
      if (!m[0]) { s.re.lastIndex += 1; continue; }
      // The mark starts at the first letter, digit, quotation mark, or bracket the pattern matched (a pattern that
      // finds the start of a sentence also matches the period and space before it).
      const lead = m[0].search(/[\p{L}\p{N}"“‘'[(]/u); const trail = m[0].length - m[0].trimEnd().length;
      const i = m.index + Math.max(0, lead); const len = Math.max(1, m[0].length - Math.max(0, lead) - trail);
      if (s.near) { const w = text.slice(Math.max(0, i - s.nearChars), i + len + s.nearChars); if (!s.near.test(w)) continue; }
      const same = hits.find((x) => i < x.i + x.len + 40 && x.i < i + len + 40);   // another search found the same place
      if (same) { if (same.s !== si && !same.also.includes(si)) same.also.push(si); continue; }
      const [a, b] = around(text, i, len, 2, 2, 420);       // the passage shown and sent for review: the sentence before through the sentence after
      const [ca, cb] = around(text, i, len, 4, 5, 1400);    // the wider context the reader can open
      hits.push({ s: si, also: [], i, len, a, b, ca, cb, text: text.slice(ca, cb), off: ca });
      n += 1;
    }
  });
  return hits.map((h) => ({ s: h.s, also: h.also, at: h.i - h.off, len: h.len, pa: h.a - h.off, pb: h.b - h.off, text: h.text, pos: h.i }));
}
self.onmessage = async (e) => {
  const { base, docs, searches: raw } = e.data;
  const searches = raw.map(compile);
  let next = 0;
  const texts = new Map();
  const fetchOne = async (d) => { try { const r = await fetch(new URL(d.file, base)); texts.set(d.key, r.ok ? await r.text() : ''); } catch (err) { texts.set(d.key, ''); } };
  // Fetch a few ahead; run the searches in order, one opinion at a time.
  const ahead = [];
  const pump = () => { while (ahead.length < 6 && next < docs.length) { const d = docs[next]; next += 1; ahead.push({ d, p: fetchOne(d) }); } };
  pump();
  while (ahead.length) {
    const { d, p } = ahead.shift(); await p; pump();
    const raw = texts.get(d.key); texts.delete(d.key);
    if (!raw) { self.postMessage({ type: 'doc', key: d.key, hits: [], chars: 0 }); continue; }
    self.postMessage({ type: 'start', key: d.key });
    const text = flatten(raw);
    self.postMessage({ type: 'doc', key: d.key, hits: scan(text, searches), chars: text.length });
  }
  self.postMessage({ type: 'done' });
};
