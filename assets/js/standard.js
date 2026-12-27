// Legal standards (Dec. 25, 2026): the "Legal Standard" section of a brief, drafted from one district judge's own
// rulings on one kind of motion. scripts/legal_standard.py writes data/standards/index.json (rulings by judge and
// standard) and data/standards/<CODE>.json (each standard's paragraphs as units: one of the judge's sentences, the
// rulings it recurs in with the page it is on, and its citations as segments). The draft is extractive: this file
// sets the judge's sentences in the judge's order and sets each citation again for the draft's own order (full form,
// short form, Id.). The citation rules are those of scripts/standards_cite.py, and the two must give the same text
// (tests/site_standard_test.mjs tests this file's side).
import { $, CL, STD_CITES, css, cssIn, el, fmt, fmtDate, hashFor, inkOn, judgesAlpha, outcomePill, setHead, state, writeHash } from './shared.js';
import { chip, drawer, findingHead, infoPop } from './components.js';

cssIn(el('link', { rel: 'stylesheet', href: new URL('../standard.css' + new URL(import.meta.url).search, import.meta.url).href }));

// ------------------------------------------------------------ citations (pure: no page, no state)
// A port of render() in scripts/standards_cite.py, the reference: the two must give the same runs for the same
// segments. A segment is a string (the judge's text) or a citation: {c, pin, sig, tail, in} for a case (c indexes the
// file's auth), {lit, sig} for a rule, statute, or treatise, {rec} for a cite to the record, {c: null, raw} for a citation
// that did not resolve. Runs are [text, italic] pairs.
// Bluebook T12 month abbreviations, for the date in a citation to one of the judge's rulings.
const STD_T12 = ['Jan.', 'Feb.', 'Mar.', 'Apr.', 'May', 'June', 'July', 'Aug.', 'Sept.', 'Oct.', 'Nov.', 'Dec.'];
const stdCiteDate = (s) => (/^\d{4}-\d{2}-\d{2}/.test(s || '') ? STD_T12[+s.slice(5, 7) - 1] + ' ' + +s.slice(8, 10) + ', ' + s.slice(0, 4) : '');
const STD_HEAD = 'LEGAL STANDARD';
// A Westlaw or Lexis key ("2026 WL 2023814"), whose pins are star pages.
const STD_DB_RE = / WL | LEXIS /;
const stdIsDb = (k) => STD_DB_RE.test(String(k || ''));
// A reporter key "556 U.S. 662": volume, reporter, first page.
function stdKeyParts(k) {
  const sp = String(k || '').split(' ');
  if (sp.length < 3 || !/^\d+$/.test(sp[0]) || !/^\d+$/.test(sp[sp.length - 1])) return null;
  return { vol: sp[0], rep: sp.slice(1, -1).join(' '), page: sp[sp.length - 1] };
}
// The text before a citation sentence ends a sentence: its signal or Id. is capitalized.
const STD_SENT_RE = /(?:[.?!]|[.?!][”’"')\]]{1,3})$/;
// Citations joined only by "; " (or "; and ") form one citation sentence.
const STD_SEP_RE = /^\s?;\s?(?:and\s)?$/;
// The judge's own ruling holds the sentence itself, so it is cited with no signal (rule 1.2(a)), joined only to
// citations that carry none, and before the first citation that carries one (stdOwnPlace(); JOIN_SIGNALS in the
// reference): "[ruling]; see Iqbal ...", not "See Iqbal ...; [ruling]".
const STD_JOIN = [''];
// Signals of support (Bluebook rule 1.2(a)); a citation sentence that opens with a signal of another type keeps it to
// itself (rule 1.3), and the judge's ruling goes in a sentence before it.
const STD_SUPPORT = ['', 'E.g.,', 'Accord', 'Accord, e.g.,', 'See', 'See, e.g.,', 'See also', 'See also, e.g.,', 'Cf.', 'Cf., e.g.,'];
const stdCiteLike = (s) => !!s && typeof s === 'object' && ('c' in s || 'lit' in s || 'rec' in s);
// runs: [text, italic] pairs; a run in the same style as the last one joins it. add: the authority's index on the runs of
// a "see also" citation the drafter added (a segment's add), a third item that only the page reads.
function stdPush(runs, t, it, add) {
  if (!t) return runs;
  const L = runs[runs.length - 1]; const m = add == null ? undefined : add;
  if (L && L[1] === !!it && L[2] === m) L[0] += t; else runs.push(m === undefined ? [t, !!it] : [t, !!it, m]);
  return runs;
}
function stdSigRuns(sig, cap, put) {
  const s = cap ? sig : sig.charAt(0).toLowerCase() + sig.slice(1);
  if (s.endsWith(',')) { put(s.slice(0, -1), true); put(', ', false); } else { put(s, true); put(' ', false); }
}
// textual: the citation stands inside a textual sentence, where the name is the authority's textual form (a.t: rule
// 10.2.1(c) abbreviates only eight words there) when the file has one.
// A citation's straight apostrophes print as typographic ones (typo() in the reference): keys keep the canonical
// "F. App'x", and the draft prints "F. App’x", as its names print "Ass’n".
// noname: subsequent history under the cited case's own name, which the citation leaves out (rule 10.7.2: "aff’d, 182
// F.3d 353"; a segment's nn).
function stdFullRuns(a, pin, put, textual = false, noname = false) {
  const ty = (t) => String(t || '').replace(/'/g, '\u2019');
  const k = String(a.k || ''); let body = (a.d ? a.d + ', ' : '') + k;
  if (pin) body += stdIsDb(k) ? ', at ' + pin : ', ' + pin;
  if (a.p) body += ' (' + a.p + ')';
  const n = noname ? '' : (textual && a.t) || a.n;
  if (!n) { put(ty(body), false); return; }
  put(ty(n), true); put(', ' + ty(body), false);
}
function stdShortRuns(a, pin, put) {
  const ty = (t) => String(t || '').replace(/'/g, '\u2019');
  const k = String(a.k || ''); const s = a.s || a.n || ''; const sp = k.split(' ');
  const body = stdIsDb(k) ? k + (pin ? ', at ' + pin : '') : sp[0] + ' ' + sp.slice(1, -1).join(' ') + ' ' + (pin ? 'at ' + pin : sp[sp.length - 1]);
  if (!s) { put(ty(body), false); return; }
  put(ty(s), true); put(', ' + ty(body), false);
}
// Tails in order: "(per curiam)" as written; {rel, c} as " (quoting A; B)"; {x} an explanatory parenthetical; {h}
// subsequent history after a comma, the phrase in italics.
// A citation's parentheticals and history. full: the citation is in its full form, the only form that carries the
// weight parentheticals ("(en banc)", rule 10.6.1) and subsequent history (rule 10.9).
const STD_WEIGHT = new Set(['(en banc)', '(per curiam)', '(plurality opinion)']);
function stdTailRuns(tails, ctx, put, full = true) {
  (tails || []).forEach((tl) => {
    if (typeof tl === 'string') { if (full || !STD_WEIGHT.has(tl.toLowerCase())) put(' ' + tl, false); return; }
    if (!tl || typeof tl !== 'object') return;
    // Subsequent history (rule 10.7, T8): "aff’d, 834 F. App’x 124"; a phrase ending in "by", "in", or "sub nom." runs into the citation.
    // A short form carries no subsequent history (rule 10.9); the full citation keeps it, and a link of a full citation's
    // own chain of history keeps what follows it, whatever its form (ctx.hist).
    if (tl.h && !full && !ctx.hist) return;
    if (tl.h) { const rel = String(tl.rel || '').replace(/'/g, '\u2019'); put(', ', false); put(rel, true); put(/\b(?:by|in)$|\bsub nom\.$/.test(rel) ? ' ' : ', ', false); ctx.hist = (ctx.hist || 0) + 1; stdItems(tl.c, ctx, put, '; '); ctx.hist -= 1; }
    else if ('rel' in tl) { put(' (' + tl.rel + ' ', false); stdItems(tl.c, ctx, put, '; '); put(')', false); }
    else if ('x' in tl) { put(' (', false); (tl.x || []).forEach((it) => stdSegRuns(it, ctx, put, false, false)); put(')', false); }
  });
}
function stdItems(items, ctx, put, sep) { (items || []).forEach((it, k) => { if (k) put(sep, false); stdSegRuns(it, ctx, put, false, false); }); }
// One segment. Full form at an authority's first mention in the draft (a tail's citations count), short form after,
// Id. when allowed (the first citation of a citation sentence, not inside a textual sentence) and the citation sentence
// just before cited this authority alone.
function stdSegRuns(seg, ctx, put, allowId, cap, sole = false) {
  if (typeof seg === 'string') { put(seg, false); return; }
  if (!seg || typeof seg !== 'object') return;
  if ('rec' in seg) { put(String(seg.rec || ''), false); return; }
  const sig = seg.sig || '';
  if ('lit' in seg) {
    if (sig) { stdSigRuns(sig, cap, put); cap = false; }
    // Id. to a statute or rule, where the citation just before it in the draft is that one: the judge's Id., or a full
    // citation of it standing alone in its citation sentence. A full citation stays full when the only mention before
    // it is in the text of a sentence (ctx.lastTx): "Under 28 U.S.C. § 1441, a defendant may remove ... See 28 U.S.C.
    // § 1441."
    if (allowId && ctx.last === 'lit:' + seg.lit && (seg.f === 'I' || (sole && !ctx.lastTx))) put(cap ? 'Id.' : 'id.', true); else put(String(seg.lit || ''), false);
    stdTailRuns(seg.tail, ctx, put); return;
  }
  const c = seg.c; const a = c == null ? null : ctx.auth[c];
  if (!a) { if (sig) stdSigRuns(sig, cap, put); put(String(seg.raw || ''), false); return; }
  const pin = seg.pin || '';
  if (sig) { stdSigRuns(sig, cap, put); cap = false; }
  // "Id." alone when the citation just before it in the draft gave the same page.
  let full = false;
  if (allowId && ctx.last === 'c:' + c) { put(cap ? 'Id.' : 'id.', true); if (pin && pin !== ctx.lastpin) put(' at ' + pin, false); }
  else if (ctx.full.has(c)) {
    // In the text of a sentence, without a pin, an authority the draft has cited in full is its short name alone ("The
    // Supreme Court, in Home Depot, distinguished ..."); stdUnitRuns() reads ctx.bare for the comma before "and".
    const sn = a.s || a.n || '';
    if ((seg.in || seg.tx) && !pin && sn && !(seg.tail && seg.tail.length)) { put(String(sn).replace(/'/g, '\u2019'), true); ctx.bare = true; } else stdShortRuns(a, pin, put);
  } else { stdFullRuns(a, pin, put, !!seg.tx, !!seg.nn); ctx.full.add(c); full = true; }
  stdTailRuns(seg.tail, ctx, put, full);
  ctx.cited.add(c);
}
// "25-2451" from the ruling's own field, else from its case number.
function stdDocketNo(r) {
  if (r.no) return String(r.no);
  const m = /^\d:(\d\d)-[a-z]{2}-0*(\d+)$/.exec(r.case || '');
  return m ? m[1] + '-' + m[2] : String(r.case || '');
}
// A citation to one of the judge's own rulings, at the page the sentence is on (own_cite() in the reference). cite:
// "rdoc" (R. Doc. 20, at 4), "ecf" (ECF No. 20, at 4), "slip" (slip op. at 4), or "wl", the ruling's Westlaw citation
// with no pin ("No. 25-2451, 2026 WL 1234567 (E.D. La. ...)"): the page is the ruling's CM/ECF page, and Westlaw's star
// pages run on their own. "wl" for a ruling without a Westlaw number is the R. Doc. form.
function stdOwnCiteRuns(r, page, ctx, short, put) {
  const no = stdDocketNo(r); const tail = ' (E.D. La. ' + stdCiteDate(r.date) + ') (' + ctx.surname + ', J.)';
  let body;
  if (ctx.cite === 'wl' && r.wl) body = short ? ', ' + r.wl : ', No. ' + no + ', ' + r.wl + tail;
  else if (ctx.cite === 'slip') body = ', No. ' + no + ', slip op. at ' + page + (short ? '' : tail);
  else body = ', No. ' + no + ', ' + (ctx.cite === 'ecf' ? 'ECF No.' : 'R. Doc.') + ' ' + (r.doc || '') + ', at ' + page + (short ? '' : tail);
  put(short ? r.short || r.name : r.name, true); put(body, false);
}
function stdOwnRuns(own, ctx, put, cap) {
  const r = ctx.rulings[own.own]; if (!r) return;
  const id = 'r:' + own.own; const page = own.page == null ? '' : String(own.page);
  if (ctx.last === id) { put(cap ? 'Id.' : 'id.', true); const pin = ctx.cite === 'wl' && r.wl ? '' : page; if (pin) put(' at ' + pin, false); }
  else if (ctx.own.has(id)) stdOwnCiteRuns(r, page, ctx, true, put);
  else { ctx.own.add(id); stdOwnCiteRuns(r, page, ctx, false, put); }
  ctx.ownCited.add(own.own);
}
// The citation sentences of a unit: lists of segment indexes joined only by "; ", and "Compare A, with B" (the
// signal "with" after a comma or nothing).
function stdGroups(segs) {
  const groups = []; let cur = null;
  segs.forEach((s, i) => {
    if (!stdCiteLike(s)) return;
    if (cur) {
      const mid = segs.slice(cur[cur.length - 1] + 1, i); const between = mid.join('');
      if (mid.every((x) => typeof x === 'string') && (STD_SEP_RE.test(between) || (s.sig === 'with' && (between.trim() === ',' || between.trim() === '')))) { cur.push(i); return; }
    }
    cur = [i]; groups.push(cur);
  });
  return groups;
}
function stdTextBefore(segs, i) { let k = i - 1; const parts = []; while (k >= 0 && typeof segs[k] === 'string') { parts.push(segs[k]); k -= 1; } return [parts.reverse().join(''), k < 0]; }
// Where the judge's ruling goes in a unit (own_place() in the reference): ['end'] joined to the unit's last citation
// sentence with "; " before the final period, no citation of that sentence under a signal (STD_JOIN); ['in', i]
// before citation i of that sentence, the first under a signal; ['start', i] first in that sentence when its first
// citation carries a signal of support; ['before', i] a citation sentence of its own before that sentence when its
// first citation carries a signal of another type; ['after'] a citation sentence of its own after the unit (no
// closing citation sentence, a citation inside a textual sentence, or a cite to the record).
function stdOwnPlace(segs, groups) {
  const L = segs.length;
  if (!(groups.length && L >= 2 && typeof segs[L - 1] === 'string' && segs[L - 1].trim() === '.' && groups[groups.length - 1].slice(-1)[0] === L - 2)) return ['after', -1];
  const g = groups[groups.length - 1]; const last = segs[L - 2];
  // History the judge writes as words between two citations ("..., superseded in part by statutory amendment as
  // indicated in Chevron ..."): one citation sentence, though both citations are marked as inside a textual sentence
  // (standards_cite._history_sentence()).
  const hist = () => {
    const i = g[0]; const p = segs[i - 2];
    if (i < 2 || typeof segs[i - 1] !== 'string' || !/^,\s(?:superseded|abrogated|overruled|modified|vacated|reversed|rev[’']d|aff[’']d)(?:\sin\spart)?(?:\son\sother\sgrounds)?(?:\sby\s(?:statute|statutory\samendment|rule))?,?\s(?:as\s(?:stated|recognized|indicated|noted)\sin|by|in)\s$/.test(segs[i - 1])) return false;
    if (!(stdCiteLike(p) && 'c' in p && p.c != null) || p.sig) return false;
    const [b, atS] = stdTextBefore(segs, i - 2);
    return (atS && !b.trim()) || STD_SENT_RE.test(b.trimEnd());
  };
  if (!(('c' in last && last.c != null) || 'lit' in last) || ((last.in || segs[g[0]].in) && !hist())) return ['after', -1];
  const k = g.find((i) => !('rec' in segs[i]) && !STD_JOIN.includes(segs[i].sig || ''));
  if (k === undefined) return ['end', -1];
  if (k !== g[0]) return ['in', k];
  const [before, atStart] = stdTextBefore(segs, k);
  if (!((atStart && !before.trim()) || STD_SENT_RE.test(before.trimEnd()))) return ['after', -1];
  return [STD_SUPPORT.includes(segs[k].sig) ? 'start' : 'before', k];
}
// One unit's runs (render_unit() in the reference). own ({own: ruling index, page}) is the judge's ruling to cite
// in the unit, where stdOwnPlace() puts it.
function stdUnitRuns(U, ctx, own) {
  const segs = (U && U.s) || []; const runs = []; const L = segs.length;
  // A period that would follow a period ("Id." before the sentence's own ".") is dropped.
  const put = (t, it) => { if (t && t[0] === '.' && t[1] !== '.' && runs.length && runs[runs.length - 1][0].endsWith('.')) t = t.slice(1); stdPush(runs, t, it, ctx.add); };
  const groups = stdGroups(segs); const gid = new Map(); groups.forEach((g, n) => g.forEach((i) => gid.set(i, n)));
  const [place, at] = own ? stdOwnPlace(segs, groups) : ['', -1];
  segs.forEach((seg, i) => {
    const bare = ctx.bare; ctx.bare = false;
    if (place === 'end' && i === L - 1) { put('; ', false); stdOwnRuns(own, ctx, put, false); put(seg, false); return; }
    if (!stdCiteLike(seg)) {
      // "decisions in Daubert, 509 U.S. 579 (1993), and Kumho Tire ..." as short names: "decisions in Daubert and Kumho
      // Tire" (the comma closed the full citation; a series of three keeps it).
      const cut = bare && typeof seg === 'string' && /^, (?:and|or) /.test(seg) && !(i >= 3 && segs[i - 2] === ', ' && stdCiteLike(segs[i - 3]));
      stdSegRuns(cut ? seg.slice(1) : seg, ctx, put, false, false); return;
    }
    const idxs = groups[gid.get(i)]; const first = idxs[0] === i;
    const [before, atStart] = stdTextBefore(segs, idxs[0]);
    const starts = (atStart && !before.trim()) || STD_SENT_RE.test(before.trimEnd());
    let cap = first && starts;
    if (i === at && place === 'before') {
      if (before && !/\s$/.test(before)) put(' ', false);
      stdOwnRuns(own, ctx, put, true); put('. ', false); ctx.last = 'r:' + own.own;
    } else if (i === at && place === 'start') {
      stdOwnRuns(own, ctx, put, cap); put('; ', false); ctx.last = null; cap = false;
    } else if (i === at && place === 'in') {
      // The citations before it in the sentence come between it and any earlier citation of it.
      ctx.last = null; stdOwnRuns(own, ctx, put, false); put('; ', false);
    }
    const nxt = typeof segs[i + 1] === 'string' ? segs[i + 1] : '';
    const sole = idxs.length === 1 && !before.trimEnd().endsWith(';') && !nxt.trimStart().startsWith(';');
    // A statute or rule named in the text of a sentence (its subject, or after "Under"): text runs on after it, or no
    // sentence ends before it. Written in full there, it is never turned into Id. ("28 U.S.C. § 1441(a), as amended,
    // currently states:"); the judge's own Id. stays ("Id. at § 78u-4(b)(2).").
    // A statute with a signal ("..., see 9 U.S.C. § 4.") or with a pin after it ("Id. at § 78u-4(b)(2).") is a citation.
    const nx = nxt.trimStart();
    const textual = 'lit' in seg && !seg.sig && !(starts && (['', '.', ';'].includes(nx.charAt(0)) || nx.startsWith('at ')));
    // A citation the text gives as a link of a chain of history (", on reh'g en banc sub nom. ...") keeps what follows it.
    const chain = 'c' in seg && /,\s*(?:on reh[’']g|aff[’']d|rev[’']d|vacated|modified|cert\. (?:denied|granted)|overruled|abrogated|superseded)\b[^;]{0,60}$/.test(typeof segs[i - 1] === 'string' ? segs[i - 1] : '');
    if (chain) ctx.hist = (ctx.hist || 0) + 1;
    ctx.add = seg.add && seg.c != null ? seg.c : undefined; stdSegRuns(seg, ctx, put, first && !seg.in, cap, sole && !textual); ctx.add = undefined;
    if (chain) ctx.hist -= 1;
    if (idxs[idxs.length - 1] === i) {
      const after = typeof segs[i + 1] === 'string' ? segs[i + 1] : '';
      const multi = idxs.length > 1 || before.trimEnd().endsWith(';') || after.trimStart().startsWith(';');
      const it = segs[idxs[0]];
      ctx.last = !multi && 'c' in it && it.c != null ? 'c:' + it.c : null;
      if (ctx.last) ctx.lastpin = it.pin || '';
      else if (!multi && 'lit' in it) { ctx.last = 'lit:' + it.lit; ctx.lastTx = textual; }
    }
  });
  // A citation sentence of two authorities or more: no Id. after it.
  if (place === 'end' || place === 'in' || place === 'start') ctx.last = null;
  else if (place === 'after') {
    const tail = typeof segs[L - 1] === 'string' ? segs[L - 1] : '';
    put(tail.endsWith(' ') ? '' : ' ', false); stdOwnRuns(own, ctx, put, true); put('.', false); ctx.last = 'r:' + own.own;
  }
  return runs;
}
// Which of the judge's rulings a unit cites: for the moving party the newest ruling that granted the motion, then one
// that granted it in part; for the opposing party the newest that denied it, then in part; then the newest. The outcome
// order comes first: a ruling already cited in the draft gives way only to one of the same tier that is not. `last`,
// the ruling of the draft's previous own cite, is never a candidate, so no two paragraphs in a row cite one ruling.
// None when no other ruling holds the sentence: the paragraph carries no own cite, and that ends the run (the marker
// null in `used`), so the ruling may return in the paragraph after (standards_cite.choose_own()).
const STD_PREF = { move: [['granted', 'granted_leave'], ['partial']], oppose: [['denied', 'denied_wop'], ['partial']] };
// The first day of the last three years before the newest ruling in the file ("2023-11-20" for Nov. 20, 2026), or ""
// (standards_cite.recent_from()): stdChooseOwn() cites a ruling of those years before an older one.
function stdRecentFrom(rulings) {
  const top = (rulings || []).reduce((m, r) => ((r && r.date) > m ? r.date : m), '');
  return /^\d{4}-/.test(top) ? String(Number(top.slice(0, 4)) - 3).padStart(4, '0') + top.slice(4) : '';
}
// A ruling's outcome on the standard `key`: ocs[key] where the file has one (the motions of that standard's kind the
// ruling decided; "" when it decided none), else the ruling's own oc.
function stdChooseOwn(src, rulings, side, used, key, last) {
  let list = (src || []).filter((x) => Array.isArray(x) && rulings[x[0]]);
  if (!list.length) return null;
  if (used.has(null)) last = null;
  if (last != null) list = list.filter((x) => x[0] !== last);
  if (!list.length) { used.add(null); return null; }
  used.delete(null);
  const oc = (r) => (key && r.ocs && Object.prototype.hasOwnProperty.call(r.ocs, key) ? r.ocs[key] : r.oc);
  const pref = STD_PREF[side] || STD_PREF.move; const cut = stdRecentFrom(rulings);
  const fresh = list.filter((x) => !cut || (rulings[x[0]].date || '') >= cut); const old = list.filter((x) => !fresh.includes(x));
  const kind = (x) => { const o = rulings[x[0]].ocs; return !(key && o && Object.prototype.hasOwnProperty.call(o, key) && !o[key]); };
  const tiers = pref.map((t) => fresh.filter((x) => t.includes(oc(rulings[x[0]])))).concat([fresh.filter(kind)],
    pref.map((t) => old.filter((x) => t.includes(oc(rulings[x[0]])))), [old.filter(kind), list]);
  for (const t of tiers) if (t.length) return t.find((x) => !used.has(x[0])) || t[0];
  return null;
}
// Paragraphs in draft order: each optional paragraph that is on goes after the paragraph it follows ("after", an index
// into the standard's paragraphs; below 0 at the top, past the end at the bottom), in the file's order. An optional
// paragraph keeps the judge's paragraph breaks: a unit with "p" starts a later paragraph of it (cont).
function stdParas(T, x) {
  const base = (T.paras || []).map((p) => ({ extra: '', label: '', n: 0, u: (p && p.u) || [] }));
  const on = new Set(x || []); const head = []; const after = base.map(() => []);
  (T.extra || []).forEach((e) => {
    if (!e || !on.has(e.key)) return;
    const Ps = [];
    (e.u || []).forEach((u, i) => {
      if (!Ps.length || (i && u && u.p)) Ps.push({ extra: e.key, label: e.label || e.key, n: e.n || 0, u: [], cont: Ps.length > 0 });
      Ps[Ps.length - 1].u.push(u);
    });
    if (!Ps.length) Ps.push({ extra: e.key, label: e.label || e.key, n: e.n || 0, u: [], cont: false });
    const a = Number.isInteger(e.after) ? e.after : base.length - 1;
    (a < 0 || !base.length ? head : after[Math.min(a, base.length - 1)]).push(...Ps);
  });
  return head.concat(...base.map((p, i) => [p, ...after[i]]));
}
// The draft: o = {side: move|oppose, cite: rdoc|ecf|slip|wl (as STD_CITES allows), own: false to leave out the judge's
// rulings, x: extra keys}.
// Returns paragraphs of units, each with its runs, and the authorities and rulings the draft cites.
function stdRender(F, key, o = {}) {
  const T = F && F.topics ? F.topics[key] : null; if (!T) return null;
  const ctx = { auth: F.auth || [], rulings: F.rulings || [], cite: STD_CITES.includes(o.cite) ? o.cite : 'rdoc', surname: F.name || '',
    full: new Set(), own: new Set(), last: null, lastpin: '', cited: new Set(), ownCited: new Set() };
  const used = new Set(); const side = o.side === 'oppose' ? 'oppose' : 'move'; let last = null;
  const paras = stdParas(T, o.x).map((P) => ({ extra: P.extra, label: P.label, n: P.n, cont: !!P.cont, units: P.u.map((U) => {
    let own = null;
    if (o.own !== false && U && U.own) { const pick = stdChooseOwn(U.src, ctx.rulings, side, used, key, last); if (pick) { own = { own: pick[0], page: pick[1] }; used.add(pick[0]); last = pick[0]; } }
    return { runs: stdUnitRuns(U || {}, ctx, own), u: U || {}, own };
  }) }));
  return { key, topic: T, paras, cited: ctx.cited, ownCited: ctx.ownCited };
}
// Units join with one space; paragraphs with a blank line. The plain text keeps a block quotation in its quotation marks,
// inside its paragraph, as the judge's sentence reads.
const stdParaRuns = (P) => { const runs = []; P.units.forEach((u) => { if (!u.runs.length) return; if (runs.length) stdPush(runs, ' ', false); u.runs.forEach((r) => stdPush(runs, r[0], r[1])); }); return runs; };
const stdPlain = (D) => [STD_HEAD, ...D.paras.map((P) => stdParaRuns(P).map((r) => r[0]).join('')).filter(Boolean)].join('\n\n');
// Runs with the white space at one end taken off (end: the last run's end, else the first run's start).
function stdTrimRuns(rs, end) {
  while (rs.length) { const k = end ? rs.length - 1 : 0; const t = end ? rs[k][0].trimEnd() : rs[k][0].trimStart(); if (t) { rs[k][0] = t; break; } rs.splice(k, 1); }
  return rs;
}
// A block quotation (a unit's block): the words before the quotation, the quotation without its quotation marks, and the
// words after it (the citation); null when the unit's text does not hold an opening and a closing quotation mark.
function stdBlockParts(runs) {
  const text = (runs || []).map((r) => r[0]).join(''); const a = text.indexOf('“'); const b = text.lastIndexOf('”');
  if (a < 0 || b <= a) return null;
  const cut = (from, to) => { const out = []; let i = 0;
    runs.forEach((r) => { const s0 = Math.max(from, i); const e0 = Math.min(to, i + r[0].length); if (e0 > s0) stdPush(out, r[0].slice(s0 - i, e0 - i), r[1], r[2]); i += r[0].length; });
    return out; };
  return { before: stdTrimRuns(cut(0, a), true), quote: stdTrimRuns(stdTrimRuns(cut(a + 1, b), false), true), after: stdTrimRuns(cut(b + 1, text.length), false) };
}
// A paragraph's parts for the rich-text copy and the .docx: {q, cont, runs}. A block quotation (q) is a part of its own,
// and the text after it (cont) starts at the margin, as Bluebook rule 5.1(a) sets a block quotation and its citation.
function stdParaParts(P) {
  const out = []; let cur = { q: false, cont: false, runs: [] };
  const add = (rs) => { if (!rs.length) return; if (cur.runs.length) stdPush(cur.runs, ' ', false); rs.forEach((r) => stdPush(cur.runs, r[0], r[1])); };
  P.units.forEach((u) => {
    if (!u.runs.length) return;
    const B = u.u && u.u.block ? stdBlockParts(u.runs) : null;
    if (!B || !B.quote.length) { add(u.runs); return; }
    add(B.before); if (cur.runs.length) out.push(cur);
    const q = []; B.quote.forEach((r) => stdPush(q, r[0], r[1])); out.push({ q: true, cont: false, runs: q });
    cur = { q: false, cont: true, runs: [] }; add(B.after);
  });
  if (cur.runs.length) out.push(cur);
  return out;
}
const STD_ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };
const stdEsc = (t) => String(t).replace(/[&<>"]/g, (c) => STD_ESC[c]);
// The clipboard's rich text: Times New Roman 12 point, double spaced, the heading centered and bold; a block quotation
// single spaced and indented half an inch on both sides.
function stdHtml(D) {
  const P = 'margin:0;line-height:200%;font-family:\'Times New Roman\',Times,serif;font-size:12pt';
  const body = D.paras.flatMap(stdParaParts).map((pt) => '<p style="' + P + (pt.q ? ';line-height:normal;margin:0 0.5in 12pt' : ';text-indent:' + (pt.cont ? '0' : '0.5in')) + '">'
    + pt.runs.map((r) => (r[1] ? '<i>' + stdEsc(r[0]) + '</i>' : stdEsc(r[0]))).join('') + '</p>');
  return '<div style="' + P + '"><p style="' + P + ';text-align:center"><b>' + STD_HEAD + '</b></p>' + body.join('') + '</div>';
}
// ------------------------------------------------------------ .docx: a minimal WordprocessingML package, zipped by hand
const stdXml = (t) => String(t).replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]/g, '').replace(/[&<>"]/g, (c) => STD_ESC[c]);
function stdDocxXml(D) {
  const run = (t, it, b) => '<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman"/>' + (b ? '<w:b/>' : '') + (it ? '<w:i/>' : '') +
    '<w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr><w:t xml:space="preserve">' + stdXml(t) + '</w:t></w:r>';
  const sp = '<w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="auto"/>';
  const head = '<w:p><w:pPr><w:keepNext/>' + sp + '<w:jc w:val="center"/></w:pPr>' + run(STD_HEAD, false, true) + '</w:p>';
  // A block quotation: single spaced, indented half an inch on both sides, a line after it; the text after it at the margin.
  const bq = '<w:spacing w:before="0" w:after="240" w:line="240" w:lineRule="auto"/><w:ind w:left="720" w:right="720"/>';
  const paras = D.paras.flatMap(stdParaParts).map((pt) => '<w:p><w:pPr>' + (pt.q ? bq : sp + (pt.cont ? '' : '<w:ind w:firstLine="720"/>')) + '</w:pPr>' + pt.runs.map((r) => run(r[0], r[1], false)).join('') + '</w:p>');
  return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + head + paras.join('') +
    '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>';
}
const STD_CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n += 1) { let c = n; for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
function stdCrc32(b) { let c = 0xFFFFFFFF; for (let i = 0; i < b.length; i += 1) c = STD_CRC[(c ^ b[i]) & 0xFF] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; }
// A zip archive of stored (uncompressed) files: [[name, text or bytes], ...], names in UTF-8, dated `when`.
function stdZip(files, when = new Date()) {
  const enc = new TextEncoder(); const parts = []; const central = []; let off = 0;
  const u16 = (v) => [v & 0xFF, (v >>> 8) & 0xFF]; const u32 = (v) => [v & 0xFF, (v >>> 8) & 0xFF, (v >>> 16) & 0xFF, (v >>> 24) & 0xFF];
  const time = (when.getHours() << 11) | (when.getMinutes() << 5) | (when.getSeconds() >> 1);
  const date = ((Math.max(1980, when.getFullYear()) - 1980) << 9) | ((when.getMonth() + 1) << 5) | when.getDate();
  files.forEach(([name, data]) => {
    const nb = enc.encode(name); const db = typeof data === 'string' ? enc.encode(data) : data; const crc = stdCrc32(db);
    const common = [...u16(20), ...u16(0x0800), ...u16(0), ...u16(time), ...u16(date), ...u32(crc), ...u32(db.length), ...u32(db.length), ...u16(nb.length), ...u16(0)];
    const local = Uint8Array.from([...u32(0x04034b50), ...common]);
    parts.push(local, nb, db);
    central.push(Uint8Array.from([...u32(0x02014b50), ...u16(20), ...common, ...u16(0), ...u16(0), ...u16(0), ...u32(0), ...u32(off)]), nb);
    off += local.length + nb.length + db.length;
  });
  const size = central.reduce((s, p) => s + p.length, 0);
  const end = Uint8Array.from([...u32(0x06054b50), ...u16(0), ...u16(0), ...u16(files.length), ...u16(files.length), ...u32(size), ...u32(off), ...u16(0)]);
  const all = [...parts, ...central, end]; const out = new Uint8Array(all.reduce((s, p) => s + p.length, 0)); let i = 0;
  all.forEach((p) => { out.set(p, i); i += p.length; });
  return out;
}
const STD_TYPES = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>';
const STD_RELS = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>';
const stdDocx = (D, when) => stdZip([['[Content_Types].xml', STD_TYPES], ['_rels/.rels', STD_RELS], ['word/document.xml', stdDocxXml(D)]], when);
const stdSlug = (t) => String(t || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[().’']/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const stdFileName = (name, label) => ['legal-standard', stdSlug(name), stdSlug(label)].filter(Boolean).join('-') + '.docx';

// ------------------------------------------------------------ which standard a motion calls for (pure)
// A motion's name ("Dismiss/Failure to State a Claim/FRCP12(b)(6)", "Compel Arbitration", a typed "12(b)(6)") to the
// standard's key; the first pattern that matches decides, so the narrower names come first.
const STD_WORDS = [
  ['arbitration', /arbitra/i],
  // The kinds of stay come before the motions a stay would hold back; lifting a stay is the stay of proceedings.
  ['stay', /\blift(?:ing)?\b.{0,12}\bstay\b/i],
  ['stayappeal', /\bstay\w*\b.{0,40}\bappeal|\bstay\w*\b(?: of)?(?: the)? (?:execution|enforcement|judgment)|supersedeas|\b62 ?\([bd]\)/i],
  ['staydisc', /\bstay\w*\b.{0,30}\bdiscovery\b|\bdiscovery\b.{0,15}\bstay/i],
  ['remand', /\bremand(?:ed|ing)?\b(?! to (?:the )?(?:u\.?s\.? )?agency)/i],
  ['joinder', /(?:improper|fraudulent)(?:ly)? join|smallwood/i],
  ['fsc', /forum[- ]selection|forum clause|choice[- ]of[- ]forum/i],
  // Approval of a class or collective-action settlement; a minor's settlement and enforcing a settlement are other matters.
  ['settlement', /^(?!.*\bminors?\b)(?:(?=.*\bsettle).*\b(?:approv|fairness)|.*\bapprov\w* (?:of )?(?:an? |the )?(?:flsa|fair labor standards)\b)/i],
  ['flsa', /collective (?:action|certif)|(?:de)?certif\w* (?:of )?(?:the |a |an )?(?:conditional )?collective|conditional(?:ly)? certif|216 ?\(b\)|\bflsa\b|fair labor standards/i],
  ['classcert', /class cert|certif(?:y|ication of) (?:a |the )?class/i],
  ['interlocutory', /interlocutory|1292 ?\(b\)/i],
  // A magistrate judge's order (Rule 72(a)) before an objection, which is most often to a report and recommendation.
  ['mjreview', /magistrate(?: judge)?(?:'?s)? (?:judge(?:'?s)? )?(?:order|ruling|decision)|appeal\w*\b.{0,20}\bmagistrate|72 ?\(a\)/i],
  ['rrreview', /objection|report and recommendation|\br ?& ?r\b|72 ?\(b\)/i],
  ['mjreview', /magistrate|72 ?\(a\)/i],
  ['bkappeal', /bankruptcy/i],
  ['r56d', /\b56 ?\(d\)|\b56d\b|\bdefer\w*\b.{0,40}(?:summary judgment|ruling|consideration)|\bdeny(?:ing)? or defer/i],
  ['r56', /summary judg|\bmsj\b|rule 56|\b56\b/i],
  ['r12c', /judgment on the pleadings|12 ?\(c\)|\b12c\b/i],
  ['r12e', /more definite|12 ?\(e\)|\b12e\b/i],
  ['spoliation', /spoliat|adverse[- ]inference/i],
  ['limine', /limine/i],
  ['daubert', /daubert|expert|\b702\b|\bexclude\b/i],
  ['r12f', /\bstrike\b|12 ?\(f\)|\b12f\b/i],
  ['r12b2', /personal jurisdiction|12 ?\(b\) ?\(2\)|\b12b2\b/i],
  ['r12b1', /subject[- ]matter|jurisdiction|12 ?\(b\) ?\(1\)|\b12b1\b/i],
  ['r12b3', /improper venue|12 ?\(b\) ?\(3\)|\b12b3\b|1406/i],
  ['transfer', /transfer|1404/i],
  ['r12b3', /\bvenue\b/i],
  ['r12b5', /insufficien|service of process|12 ?\(b\) ?\([45]\)|\b12b[45]\b/i],
  ['r9b', /9 ?\(b\)|\b9b\b|particularity/i],
  ['fnc', /forum non|\bfnc\b/i],
  ['injunction', /injunct|restraining|\btro\b|rule 65/i],
  // Altering or amending a judgment is Rule 59(e); reconsidering an interlocutory order is Rule 54(b).
  ['r59e', /\balter\b|amend (?:the |a |this court'?s )?judgment|\b59 ?\(e\)|\b59e\b/i],
  ['recon', /reconsider|54 ?\(b\)|\brecon\b/i],
  ['r16b4', /scheduling order|\b16 ?\(b\)|\b16b4?\b/i],
  ['r60b', /60 ?\(b\)|\b60b\b|relief from (?:a |the )?(?:final )?judgment|vacate|set aside/i],
  ['newtrial', /new trial|59 ?\(a\)/i],
  ['jmol', /matter of law|\bjmol\b|rule 50\b/i],
  ['qi', /qualified immunity|\bqi\b/i],
  ['amend', /\bamend|15 ?\(a\)/i],
  ['compel', /\bcompel\b/i],
  ['protective', /protective|26 ?\(c\)/i],
  ['stay', /\bstay\b/i],
  ['default', /default/i],
  ['fees', /\bfees?\b|lodestar/i],
  // Dismissal for failure to prosecute or to obey an order (Rule 41(b)) before the sanctions for disobeying one (Rule 37(b)).
  ['r41b', /\b41 ?\(b\)|\b41b\b|prosecut|dismiss\w*\b.{0,40}\bfail\w* to (?:comply|obey|follow)/i],
  ['r37b', /\b37 ?\(b\)|\b37b\b|fail\w* to (?:comply|obey) (?:with )?(?:a |an |the |this )?(?:court'?s? )?(?:discovery )?order|discovery sanction/i],
  ['s1927', /\b1927\b|inherent (?:power|authority)|vexatious/i],
  ['sanctions', /sanction|rule 11\b/i],
  ['intervene', /interven/i],
  ['abstain', /abstain|abstention|colorado river|burford|younger/i],
  ['r12b6', /12 ?\(b\) ?\(6\)|\b12b6\b|failure to state|\bdismiss/i],
];
// Motions decided without a legal-standard section of their own: time, counsel, sealing, consent dismissals. A joint
// motion to approve a settlement has one.
const STD_SKIP = /extension|extend|continu|leave to file(?! (?:an? |the )?(?:first |second |third |fourth )?(?:supplemental and )?amended)|enroll|withdraw|substitut|pro hac|\bseal|expedit|forma pauperis|appoint|consolidat|miscellaneous|dismiss (?:party|case)|entry of default|reopen|voluntar|stipulat|status conference|oral argument|joint motion(?!.{0,40}\b(?:approv|settle))/i;
const stdWordKey = (t) => (STD_WORDS.find((w) => w[1].test(t)) || [])[0] || '';
function stdForMotion(name, kind) {
  if (kind === 'procedural') return [];
  const out = [];
  String(name || '').split(/ AND |,/).forEach((part) => {
    const t = part.replace(/\s+/g, ' ').trim(); if (!t || STD_SKIP.test(t)) return;
    const k = stdWordKey(t); if (k && !out.includes(k)) out.push(k);
  });
  return out;
}
// The Motions page's kind and motion (state.mo type and sub) to a standard.
function stdKeyForMo(type, sub) {
  if (type === 'r12') return { '': 'r12b6', '12b6': 'r12b6', plain: 'r12b6', juris: 'r12b1', '12c': 'r12c' }[sub || ''] || null;
  if (type === 'discovery') return { '': 'compel', compel: 'compel', protect: 'protective' }[sub || ''] || null;
  return { r56: 'r56', remand: 'remand', arbitration: 'arbitration', daubert: 'daubert', limine: 'limine', injunction: 'injunction', reconsideration: 'recon', stay: 'stay', default: 'default', fees: 'fees' }[type] || null;
}
// A typed query naming a judge and a standard ("africk 12(b)(6)", "legal standard remand vance"): {judge, motion}, either
// one empty when the query asks for legal standards without it; null when it does not ask for a draft.
const STD_ASK_RE = /\b(?:legal standards?|standards?|draft)\b/i;
const STD_ASK_ALL = /\b(?:legal standards?|standards?|draft(?: the)?|judge)\b/gi;
function stdQuery(q, judges) {
  const norm = (s) => ' ' + String(s || '').toLowerCase().replace(/['’]s\b/g, '').replace(/[.’']/g, '').replace(/\s+/g, ' ').trim() + ' ';
  const Q = norm(q); if (Q.trim().length < 3) return null;
  const j = (judges || []).find((x) => Q.includes(norm(x.name)) || Q.includes(' ' + String(x.code || '').toLowerCase() + ' '));
  let rest = Q;
  if (j) rest = rest.replace(norm(j.name), ' ').replace(' ' + String(j.code).toLowerCase() + ' ', ' ');
  const asked = STD_ASK_RE.test(rest);
  const key = stdWordKey(rest.replace(STD_ASK_ALL, ' '));
  if (!asked && (!j || !key || Q.trim().split(' ').length > 6)) return null;
  if (!j && !key) return null;
  return { judge: j ? j.code : '', motion: key };
}
// Words for the page's sentences: "rulings on Rule 12(b)(6) motions", "has recited the Rule 12(b)(6) standard". Every
// standard in scripts/standards_text.py TOPICS has an entry in each (tests/site_standard_test.mjs checks index.json).
const STD_NOUN = { r12b6: 'Rule 12(b)(6) motions', r12b1: 'Rule 12(b)(1) motions', r12b2: 'Rule 12(b)(2) motions', r12b3: 'motions to dismiss for improper venue',
  r12b5: 'motions to dismiss for insufficient process or service', r12c: 'Rule 12(c) motions', r12e: 'motions for a more definite statement', r12f: 'motions to strike',
  r9b: 'motions under Rule 9(b)', r56: 'motions for summary judgment', r56d: 'requests to defer summary judgment under Rule 56(d)', remand: 'motions to remand', joinder: 'claims of improper joinder',
  arbitration: 'motions to compel arbitration', daubert: 'motions to exclude expert testimony', limine: 'motions in limine', injunction: 'motions for injunctive relief',
  recon: 'motions to reconsider an interlocutory order', r59e: 'motions to alter or amend a judgment', r60b: 'Rule 60(b) motions', amend: 'motions for leave to amend',
  r16b4: 'motions to modify a scheduling order', transfer: 'motions to transfer venue', fsc: 'motions to enforce a forum-selection clause', fnc: 'motions to dismiss for forum non conveniens',
  stay: 'motions to stay proceedings', stayappeal: 'motions to stay a judgment or order pending appeal', staydisc: 'motions to stay discovery', default: 'motions for default judgment',
  fees: 'motions for attorney\'s fees', compel: 'motions to compel discovery', protective: 'motions for a protective order or to quash', newtrial: 'motions for a new trial',
  jmol: 'motions for judgment as a matter of law', classcert: 'motions for class certification', flsa: 'motions to certify or decertify an FLSA collective action',
  settlement: 'motions to approve a class or collective-action settlement', mjreview: 'appeals of magistrate judges\' orders', rrreview: 'objections to reports and recommendations',
  qi: 'qualified immunity defenses', sanctions: 'motions for sanctions under Rule 11', spoliation: 'motions for spoliation sanctions',
  r37b: 'motions for sanctions under Rule 37(b)', s1927: 'motions for sanctions under 28 U.S.C. § 1927 or the court\'s inherent power',
  r41b: 'motions to dismiss for failure to prosecute or to comply with an order', intervene: 'motions to intervene', bkappeal: 'bankruptcy appeals', abstain: 'motions to abstain',
  interlocutory: 'motions to certify an interlocutory appeal', other: 'other motions' };
const STD_PHRASE = { r12b6: 'the Rule 12(b)(6) standard', r12b1: 'the Rule 12(b)(1) standard', r12b2: 'the Rule 12(b)(2) standard', r12b3: 'the standard for dismissal for improper venue',
  r12b5: 'the standard for dismissal for insufficient process or service', r12c: 'the Rule 12(c) standard', r12e: 'the Rule 12(e) standard', r12f: 'the Rule 12(f) standard', r9b: 'the Rule 9(b) standard',
  r56: 'the summary judgment standard', r56d: 'the Rule 56(d) standard', remand: 'the standard for remand', joinder: 'the improper joinder standard', arbitration: 'the standard for compelling arbitration',
  daubert: 'the Rule 702 standard', limine: 'the standard for motions in limine', injunction: 'the standard for injunctive relief', recon: 'the standard for reconsideration of an interlocutory order',
  r59e: 'the Rule 59(e) standard', r60b: 'the Rule 60(b) standard', amend: 'the standard for leave to amend', r16b4: 'the Rule 16(b)(4) standard', transfer: 'the standard for transfer of venue',
  fsc: 'the standard for enforcing a forum-selection clause', fnc: 'the forum non conveniens standard', stay: 'the standard for a stay of proceedings', stayappeal: 'the standard for a stay pending appeal',
  staydisc: 'the standard for a stay of discovery', default: 'the default judgment standard', fees: 'the lodestar standard', compel: 'the standard for compelling discovery',
  protective: 'the Rule 26(c) standard', newtrial: 'the standard for a new trial', jmol: 'the Rule 50 standard', classcert: 'the Rule 23 standard',
  flsa: 'the standard for certifying an FLSA collective action', settlement: 'the standard for approving a class or collective-action settlement',
  mjreview: 'the standard for review of a magistrate judge\'s order', rrreview: 'the standard for review of a report and recommendation', qi: 'the qualified immunity standard',
  sanctions: 'the Rule 11 standard', spoliation: 'the spoliation standard', r37b: 'the Rule 37(b) standard', s1927: 'the standard for sanctions under section 1927 and the court\'s inherent power',
  r41b: 'the Rule 41(b) standard', intervene: 'the Rule 24 standard', bkappeal: 'the standard of review in a bankruptcy appeal', abstain: 'the abstention standard',
  interlocutory: 'the section 1292(b) standard', other: 'a legal standard' };
// Labels until index.json, which carries the generator's own, has loaded (the command bar can ask first); the same as
// TOPICS in scripts/standards_text.py.
const STD_LABELS = { r12b6: 'Rule 12(b)(6)', r12b1: 'Rule 12(b)(1)', r12b2: 'Rule 12(b)(2)', r12b3: 'Rule 12(b)(3)', r12b5: 'Rule 12(b)(4)-(5)', r12c: 'Rule 12(c)', r12e: 'Rule 12(e)', r12f: 'Rule 12(f)',
  r9b: 'Rule 9(b)', r56: 'Rule 56', r56d: 'Rule 56(d)', remand: 'Remand', joinder: 'Improper joinder', arbitration: 'Arbitration', daubert: 'Rule 702', limine: 'Motions in limine', injunction: 'Injunctions',
  recon: 'Reconsideration', r59e: 'Rule 59(e)', r60b: 'Rule 60(b)', amend: 'Leave to amend', r16b4: 'Rule 16(b)(4)', transfer: 'Transfer', fsc: 'Forum-selection clauses', fnc: 'Forum non conveniens',
  stay: 'Stay of proceedings', stayappeal: 'Stay pending appeal', staydisc: 'Stay of discovery', default: 'Default judgment', fees: 'Attorney\'s fees', compel: 'Motions to compel',
  protective: 'Protective orders', newtrial: 'New trial', jmol: 'Rule 50', classcert: 'Class certification', flsa: 'FLSA collective actions', settlement: 'Settlement approval',
  mjreview: 'Rule 72(a)', rrreview: 'Rule 72(b)', qi: 'Qualified immunity', sanctions: 'Rule 11', spoliation: 'Spoliation', r37b: 'Rule 37(b)', s1927: 'Section 1927 and inherent power',
  r41b: 'Rule 41(b)', intervene: 'Intervention', bkappeal: 'Bankruptcy appeals', abstain: 'Abstention', interlocutory: 'Section 1292(b)', other: 'Other' };
// An authority on CourtListener: a reporter citation opens the case; a Westlaw number is searched as text.
const stdAuthHref = (a) => { const p = stdIsDb(a.k) ? null : stdKeyParts(a.k); return p ? CL + 'c/' + encodeURIComponent(p.rep) + '/' + p.vol + '/' + p.page + '/' : CL + '?q=' + encodeURIComponent('"' + a.k + '"'); };

// ------------------------------------------------------------ data: read the first time a page or a link needs it
let STD_IDX = null; let stdIdxWait = null; const STD_FILES = new Map(); const stdFileWait = new Map();
const STD_CODE_RE = /^[A-Z]{2,5}$/;
function stdIndexLoad() {
  if (!stdIdxWait) stdIdxWait = fetch('data/standards/index.json', { cache: 'no-cache' }).then((r) => (r.ok ? r.json() : null)).catch(() => null)
    .then((d) => { STD_IDX = d && typeof d === 'object' && d.judges && Array.isArray(d.topics) ? d : { v: 1, topics: [], judges: {}, missing: true }; return STD_IDX; });
  return stdIdxWait;
}
const stdIndex = () => STD_IDX;
function stdFileLoad(code) {
  if (!STD_CODE_RE.test(code || '')) { STD_FILES.set(code, null); return Promise.resolve(null); }
  if (!stdFileWait.has(code)) stdFileWait.set(code, fetch('data/standards/' + code + '.json', { cache: 'no-cache' }).then((r) => (r.ok ? r.json() : null)).catch(() => null)
    .then((d) => { const F = d && d.topics && d.judge === code ? d : null; STD_FILES.set(code, F); return F; }));
  return stdFileWait.get(code);
}
const stdTopics = () => ((STD_IDX && STD_IDX.topics) || []).filter((t) => Array.isArray(t) && t[0]);
const stdTopic = (k) => stdTopics().find((t) => t[0] === k);
const stdLabel = (k) => (stdTopic(k) || [])[1] || STD_LABELS[k] || k;
const stdNoun = (k) => STD_NOUN[k] || String((stdTopic(k) || [])[2] || 'motions').toLowerCase();
const stdPhrase = (k) => STD_PHRASE[k] || 'the ' + stdLabel(k) + ' standard';
const stdRow = (code, k) => { const r = STD_IDX && STD_IDX.judges && STD_IDX.judges[code] && STD_IDX.judges[code][k]; return Array.isArray(r) ? r : null; };
const stdCount = (code, k) => +((stdRow(code, k) || [])[0]) || 0;
const stdLatest = (code, k) => (stdRow(code, k) || [])[1] || '';
const stdName = (code) => (state.stats && state.stats.names[code]) || ((state.data && state.data.judges.find((j) => j.code === code)) || {}).name || code;
const stdHref = (o) => hashFor('standard', { std: { judge: '', motion: '', side: 'move', cite: 'rdoc', own: true, x: [], ...o } });
const stdPct = (v) => (Math.max(0, Math.min(1, +v || 0)) * 100).toFixed(1) + '%';
const stdMed = (a) => { const s = a.slice().sort((x, y) => x - y); const n = s.length; return n ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : 0; };
const STD_INFO = (name) => [
  `Each sentence is Judge ${name}'s own, from the legal-standard sections of the judge's written rulings on this kind of motion: the version of the section the judge uses now, each sentence in the wording the judge uses most. The bar beside a sentence is its share of those rulings.`,
  'Citations are set again for the draft\'s own order: full at the first mention, short after, and Id. after the same single authority. A dotted underline marks a “see also” citation the draft adds from the judge\'s other sentences on the same rule. The site does not check the later history of an authority.',
  el('a', { href: 'methodology.html#legal-standard', textContent: 'How the draft is built' })];

// ------------------------------------------------------------ page: #standard
function renderStandard() {
  const page = $('page-standard'); if (!page) return;
  const s = state.std || {};
  if (!STD_IDX) { page.replaceChildren(findingHead({ eyebrow: 'Legal standards', level: 1, finding: 'Reading the legal standards…', id: 'ls-title' })); stdIndexLoad().then(() => { if (state.page === 'standard') renderStandard(); }); return; }
  if (!s.judge || !s.motion) { stdDrawPicker(page); return; }
  if (!STD_FILES.has(s.judge)) {
    page.replaceChildren(findingHead({ eyebrow: 'Legal standard', level: 1, finding: 'Reading Judge ' + stdName(s.judge) + '\'s rulings…', id: 'ls-title' }));
    stdFileLoad(s.judge).then(() => { if (state.page === 'standard' && state.std.judge === s.judge) renderStandard(); });
    return;
  }
  stdDrawDraft(page, STD_FILES.get(s.judge));
}

// With no judge or standard named: a grid of the district judges by the standards they recite, each cell a draft.
let stdPickAll = false;
function stdDrawPicker(page) {
  const S = state.stats; const J = judgesAlpha(); const s = state.std || {};
  const cols = stdTopics().map(([k, label, long]) => { const ns = J.map((j) => stdCount(j.code, k)); return { k, label, long, ns, total: ns.reduce((a, b) => a + b, 0), judges: ns.filter(Boolean).length }; })
    .filter((c) => c.total > 0);
  if (!cols.length) {
    page.replaceChildren(findingHead({ eyebrow: 'Legal standards', level: 1, id: 'ls-title', finding: 'The legal standards are not on file yet.' }),
      el('p', { className: 'ls-note', textContent: 'The drafts appear here once the site has read the legal-standard sections of the judges\' rulings.' }));
    return;
  }
  const top = cols.slice().sort((a, b) => b.total - a.total)[0];
  const finding = `Since ${fmtDate(S.since.opinions)}, ${top.judges === 1 ? 'one district judge has' : fmt.int(top.judges) + ' district judges have'} recited ${stdPhrase(top.k)} in ${fmt.int(top.total)} written rulings, more than any other standard.`;
  cols.sort((a, b) => b.total - a.total);
  const shown = stdPickAll ? cols : cols.filter((c, i) => i < 10 || c.k === s.motion);
  const max = Math.max(1, ...shown.flatMap((c) => c.ns));
  const shade = d3.interpolateRgb(css('--panel'), css('--judge'));
  const tone = (n) => shade(0.1 + 0.75 * Math.sqrt(n / max));
  const cell = (j, c, i) => {
    const n = c.ns[i]; const td = el('td', { className: c.k === s.motion ? 'on' : '' });
    if (!n) { td.className += ' z'; td.textContent = '–'; td.title = `Judge ${j.name}: no rulings on file reciting ${stdPhrase(c.k)}`; return td; }
    const bg = tone(n); const a = el('a', { className: 'ls-cell', href: stdHref({ judge: j.code, motion: c.k }), textContent: fmt.int(n) });
    a.style.background = bg; a.style.color = inkOn(bg);
    a.setAttribute('aria-label', `Judge ${j.name}, ${c.label}: ${fmt.int(n)} rulings. Open the draft`);
    a.title = `Judge ${j.name} has recited ${stdPhrase(c.k)} in ${fmt.int(n)} written rulings${stdLatest(j.code, c.k) ? '; latest ' + fmtDate(stdLatest(j.code, c.k)) : ''}.`;
    td.append(a); return td;
  };
  const steps = [1, Math.round(max / 8), Math.round(max / 3), max].filter((v, i, a) => v >= 1 && a.indexOf(v) === i);
  const table = el('table', { className: 'ls-grid' },
    el('thead', {}, el('tr', {}, el('th', { scope: 'col', className: 'ls-gj', textContent: 'Judge' }),
      ...shown.map((c) => { const th = el('th', { scope: 'col', className: c.k === s.motion ? 'on' : '', title: c.long || c.label }, el('span', { textContent: c.label }), el('small', { textContent: fmt.int(c.total) })); return th; }))),
    el('tbody', {}, ...J.map((j, i) => el('tr', { className: j.code === s.judge ? 'on' : '' }, el('th', { scope: 'row' }, el('a', { href: hashFor('judge', { judge: j.code, jtab: 'standards' }), textContent: j.name })), ...shown.map((c) => cell(j, c, i))))));
  const more = cols.length > 10 ? el('button', { type: 'button', className: 'ls-more', textContent: stdPickAll ? 'The 10 most recited standards' : 'All ' + cols.length + ' standards',
    onclick: () => { stdPickAll = !stdPickAll; stdDrawPicker(page); } }) : null;
  page.replaceChildren(
    findingHead({ eyebrow: 'Legal standards', level: 1, id: 'ls-title', finding, info: ['Each cell counts the judge\'s written rulings whose legal-standard section recites that standard, and opens a draft of the section built from those rulings.', el('a', { href: 'methodology.html#legal-standard', textContent: 'How the draft is built' })] }),
    el('div', { className: 'ls-pick' }, table),
    el('div', { className: 'ls-pfoot' }, el('div', { className: 'ls-key' }, el('span', { textContent: 'Rulings' }), ...steps.map((v) => { const sw = el('i'); sw.style.background = tone(v); return el('span', {}, sw, fmt.int(v)); })), more));
}

// The draft of one judge's standard: controls, the page of the brief with a support rail beside each sentence, the
// optional paragraphs, and beside it the authorities the judge cites and the judge's latest rulings.
function stdDrawDraft(page, F) {
  const s = state.std; const code = s.judge; const name = (F && F.name) || stdName(code); const key = s.motion;
  const T = F && F.topics ? F.topics[key] : null;
  const mine = stdTopics().filter(([k]) => stdCount(code, k) > 0 || (F && F.topics && F.topics[k]));
  const ctl = el('div', { className: 'ls-ctl' });
  const jSel = el('select', { className: 'ls-sel' }, ...judgesAlpha().map((j) => el('option', { value: j.code, selected: j.code === code, textContent: j.name + (stdCount(j.code, key) ? ' · ' + fmt.int(stdCount(j.code, key)) : '') })));
  jSel.addEventListener('change', () => { location.hash = stdHref({ ...state.std, judge: jSel.value, x: [] }); });
  const tSel = el('select', { className: 'ls-sel' }, ...(mine.some(([k]) => k === key) ? [] : [el('option', { value: key, selected: true, textContent: stdLabel(key) })]),
    ...mine.map(([k, label]) => el('option', { value: k, selected: k === key, textContent: label + (stdCount(code, k) ? ' · ' + fmt.int(stdCount(code, k)) : '') })));
  tSel.addEventListener('change', () => { location.hash = stdHref({ ...state.std, motion: tSel.value, x: [] }); });
  ctl.append(el('label', { className: 'ls-f' }, el('span', { textContent: 'Judge' }), jSel), el('label', { className: 'ls-f' }, el('span', { textContent: 'Standard' }), tSel));
  if (!F || !T) {
    const has = mine.filter(([k]) => F && F.topics && F.topics[k]);
    page.replaceChildren(findingHead({ eyebrow: 'Legal standard', level: 1, id: 'ls-title', finding: F ? `The site does not have a draft of Judge ${name}'s legal standard on ${stdNoun(key)}.` : `The site does not have Judge ${name}'s legal standards on file yet.` }),
      ctl, has.length ? el('div', { className: 'ls-alt' }, el('span', { textContent: 'Drafts on file for Judge ' + name }), ...has.map(([k, label]) => el('a', { className: 'ls-chip', href: stdHref({ ...state.std, motion: k, x: [] }) }, el('span', { textContent: label }), el('small', { textContent: fmt.int((F.topics[k] || {}).n || 0) }))))
        : el('p', { className: 'ls-note' }, el('a', { href: stdHref({}), textContent: 'All judges and standards' })));
    return;
  }
  const N = Math.max(1, T.n || 0);
  // Switches: the brief's side, the record-cite form, and the citations to the judge's rulings; each redraws the draft.
  const seg = (label, opts, get, set) => {
    const box = el('div', { className: 'seg ls-seg' }); box.setAttribute('role', 'group'); box.setAttribute('aria-label', label);
    const bs = opts.map(([v, t]) => { const b = el('button', { type: 'button', textContent: t }); b.addEventListener('click', () => { set(v); bs.forEach((x, i) => x.setAttribute('aria-pressed', String(opts[i][0] === get()))); paint(); writeHash(); }); return b; });
    bs.forEach((b, i) => b.setAttribute('aria-pressed', String(opts[i][0] === get())));
    box.append(...bs); return el('div', { className: 'ls-f' }, el('span', { textContent: label }), box);
  };
  const ownB = el('button', { type: 'button', className: 'ls-sw' }, el('i'), 'Cite Judge ' + name + '\'s rulings');
  ownB.setAttribute('aria-pressed', String(s.own !== false));
  ownB.addEventListener('click', () => { state.std.own = state.std.own === false; ownB.setAttribute('aria-pressed', String(state.std.own !== false)); paint(); writeHash(); });
  let D = null;
  const act = (label, fn) => { const b = el('button', { type: 'button', className: 'ls-act', textContent: label }); b.addEventListener('click', async () => {
    const ok = await fn(); b.textContent = ok === false ? 'Copy blocked' : ok === 'saved' ? 'Saved' : 'Copied'; b.classList.add('done');
    setTimeout(() => { b.textContent = label; b.classList.remove('done'); }, 1600); }); return b; };
  ctl.append(seg('Brief for', [['move', 'Moving party'], ['oppose', 'Opposing party']], () => state.std.side, (v) => { state.std.side = v; }),
    seg('Record cites', [['rdoc', 'R. Doc.'], ['ecf', 'ECF No.'], ['slip', 'slip op.'], ['wl', 'Westlaw']].filter((o) => STD_CITES.includes(o[0])), () => state.std.cite, (v) => { state.std.cite = v; }),
    el('div', { className: 'ls-f' }, el('span', { textContent: 'Own rulings' }), ownB),
    el('div', { className: 'ls-acts' }, act('Copy', () => stdCopy(D, true)), act('Copy plain text', () => stdCopy(D, false)),
      act('Download .docx', () => { stdDownload(D, name, stdLabel(key)); return 'saved'; })));
  // The page and its rails.
  const sheet = el('div', { className: 'ls-sheet' }); const rails = el('div', { className: 'ls-rails' }); rails.setAttribute('aria-hidden', 'true');
  const side = el('aside', { className: 'ls-side' }); side.setAttribute('aria-label', 'Authorities and rulings');
  const extras = (T.extra || []).filter((e) => e && e.key && (e.u || []).length);
  const xBox = extras.length ? el('div', { className: 'ls-x' }, el('span', { className: 'ls-xh', textContent: 'Optional paragraphs' }), ...extras.map((e) => {
    const on = () => (state.std.x || []).includes(e.key);
    const bar = el('b'); bar.style.width = stdPct((e.n || 0) / N);
    const b = el('button', { type: 'button', className: 'ls-chip', title: `In ${fmt.int(e.n || 0)} of Judge ${name}'s ${fmt.int(N)} rulings on ${stdNoun(key)}` }, el('span', { textContent: e.label || e.key }), el('i', { className: 'ls-cb' }, bar), el('small', { textContent: fmt.int(e.n || 0) }));
    b.setAttribute('aria-pressed', String(on()));
    b.addEventListener('click', () => toggleX(e.key));
    return b;
  })) : null;
  const toggleX = (k) => { const x = (state.std.x || []).filter((v) => v !== k); state.std.x = x.length === (state.std.x || []).length ? [...x, k] : x; paint(); writeHash(); };
  const paint = () => {
    lsCardHide();
    D = stdRender(F, key, state.std);
    const paper = stdPaperEl(D, F, key, name, N, toggleX);
    sheet.replaceChildren(rails, paper);
    side.replaceChildren(...[stdAuthPanel(D, F, T, name, key), stdRecentPanel(D, F, T, name, key)].filter(Boolean));
    if (xBox) xBox.querySelectorAll('button').forEach((b, i) => b.setAttribute('aria-pressed', String((state.std.x || []).includes(extras[i].key))));
    requestAnimationFrame(() => stdPlaceRails(sheet, rails, N));
  };
  const finding = [`Judge ${name} has recited ${stdPhrase(key)} in ${fmt.int(T.n || 0)} written ${T.n === 1 ? 'ruling' : 'rulings'}${T.since ? ' since ' + fmtDate(T.since) : ''}.`];
  // One ruling's section: the judge's sections on the standard do not repeat sentences, so the draft is one section,
  // the one of the three newest whose sentences the judge states most in other rulings (fallback() in the drafter).
  if (T.one) {
    const R = F.rulings || []; const u0 = ((T.paras || [])[0] || {}).u || []; const src = ((u0[0] || {}).src || [])[0];
    const r = R[Array.isArray(src) ? src[0] : (T.recent || [])[0]];
    finding.push(' ', el('span', { className: 'ls-one', textContent: 'One ruling' }), infoPop([
      `${T.one === 2
        ? `Judge ${name}'s newest rulings on ${stdPhrase(key)} do not use the section that the judge's earlier rulings repeat${T.old ? ', last stated on ' + fmtDate(T.old) : ''}.`
        : `Judge ${name}'s sections on ${stdPhrase(key)} do not repeat sentences from one ruling to the next.`} The draft is one of the judge's three newest sections on the standard${r ? ', from ' + (r.short || r.name) + ' (' + fmtDate(r.date) + ')' : ''}: the one whose sentences the judge states most often in other rulings. The sentences specific to that case are left out.`,
      el('a', { href: 'methodology.html#legal-standard', textContent: 'How the draft is built' })], { label: 'About a draft from one ruling' }));
  }
  // Rule 702: the draft quotes the rule as amended where the judge quotes the earlier text (cur); a sentence of the
  // judge's that follows the earlier text stays and is marked (stale).
  const units = (T.paras || []).flatMap((P) => P.u || []);
  if (units.some((u) => u.cur || u.stale)) {
    const cur = units.some((u) => u.cur); const stale = units.filter((u) => u.stale && !u.cur).length;
    finding.push(' ', el('span', { className: 'ls-one', textContent: 'Rule 702' }), infoPop([
      cur ? `Judge ${name}'s rulings on file quote Rule 702 as it read before its amendment of Dec. 1, 2023. The draft quotes the rule as amended.` : '',
      stale ? `${stale === 1 ? 'One sentence' : fmt.int(stale) + ' sentences'} of the draft ${stale === 1 ? 'follows' : 'follow'} the rule as it read before the amendment. The draft underlines ${stale === 1 ? 'that sentence' : 'those sentences'}.` : '',
      el('a', { href: 'methodology.html#legal-standard', textContent: 'How the draft is built' })].filter(Boolean), { label: 'About Rule 702 in this draft' }));
  }
  page.replaceChildren(findingHead({ eyebrow: 'Legal standard · ' + stdLabel(key), level: 1, id: 'ls-title', finding, info: STD_INFO(name) }), ctl,
    el('div', { className: 'ls-body' }, el('div', { className: 'ls-main' }, xBox, sheet), side));
  paint();
  stdWireSheet(sheet, N, name, key);
  if (stdSheetObs) stdSheetObs.disconnect();
  stdSheetObs = new ResizeObserver(() => stdPlaceRails(sheet, rails, N)); stdSheetObs.observe(sheet);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => stdPlaceRails(sheet, rails, N));
}
let stdSheetObs = null;
const STD_UNIT = new WeakMap();
// The title of a "see also" the drafter added: how often the judge cites the authority in rulings on the standard.
function stdAddTitle(F, key, name, N, ai) {
  const T = (F.topics || {})[key] || {}; const a = (F.auth || [])[ai]; if (!a) return '';
  const row = (T.auth || []).find((r) => Array.isArray(r) && r[0] === ai);
  return (row ? `Judge ${name} cites ${a.n || a.s || a.k} in ${fmt.int(row[1])} of ${fmt.int(N)} rulings on ${stdNoun(key)}. ` : '') + 'The draft adds the citation here as “see also.”';
}
// The words of a sentence that the judge fits to the party of each case (a unit's pn: "his", "him"), each in a marked
// span; the text is the same with or without the marks.
function stdPnNodes(text, pn) {
  const ws = (Array.isArray(pn) ? pn : []).map((w) => String(w).replace(/[^A-Za-z]/g, '')).filter(Boolean);
  if (!ws.length) return document.createTextNode(text);
  const rx = new RegExp('\\b(?:' + ws.join('|') + ')\\b', 'g'); const f = document.createDocumentFragment(); let k = 0; let m;
  while ((m = rx.exec(text))) {
    if (m.index > k) f.append(text.slice(k, m.index));
    f.append(el('span', { className: 'ls-pn', textContent: m[0] })); k = m.index + m[0].length;
  }
  if (k < text.length) f.append(text.slice(k));
  return f;
}
// A block quotation (a unit's block) is set apart and indented, without its quotation marks, and the citation and the
// rest of the paragraph follow at the margin; its three pieces are one sentence for the rail and the card (parts).
function stdPaperEl(D, F, key, name, N, toggleX) {
  const paper = el('article', { className: 'ls-paper' }); paper.setAttribute('aria-label', 'Draft of the legal standard section');
  paper.append(el('h2', { className: 'ls-ph', textContent: STD_HEAD }));
  const runEls = (runs, pn) => { const out = []; let k = 0;
    const one = (r) => (r[1] ? el('i', { textContent: r[0] }) : stdPnNodes(r[0], pn));
    while (k < runs.length) {
      const ai = runs[k][2];
      if (ai === undefined) { out.push(one(runs[k])); k += 1; continue; }
      const box = el('span', { className: 'ls-add', title: stdAddTitle(F, key, name, N, ai) });
      while (k < runs.length && runs[k][2] === ai) { box.append(one(runs[k])); k += 1; }
      out.push(box);
    }
    return out; };
  const piece = (box, runs, data, head) => {
    if (box.childNodes.length) box.append(' ');
    const span = el('span', { className: (head ? 'ls-u' : 'ls-u ls-u2') + (data.u && data.u.cur ? ' ls-cur' : data.u && data.u.stale ? ' ls-stale' : '') });
    if (head) { span.tabIndex = 0; span.setAttribute('aria-describedby', 'ls-card-t'); }
    span.append(...runEls(runs, data.u && data.u.pn)); STD_UNIT.set(span, data); box.append(span); return span;
  };
  D.paras.forEach((P) => {
    const units = P.units.filter((u) => u.runs.length); if (!units.length) return;
    if (P.extra && !P.cont) {
      const rm = el('button', { type: 'button', className: 'ls-xrm', textContent: 'Remove', title: 'Leave this paragraph out' });
      rm.addEventListener('click', () => toggleX(P.extra));
      paper.append(el('div', { className: 'ls-xl' }, el('span', { textContent: 'Optional · ' + P.label + ' · ' + fmt.int(P.n) + ' of ' + fmt.int(N) }), rm));
    }
    const cls = 'ls-p' + (P.extra ? ' ls-xp' : '');
    let p = el('p', { className: cls });
    units.forEach((u) => {
      const data = { u: u.u, own: u.own, F, key, name, N };
      const B = u.u && u.u.block ? stdBlockParts(u.runs) : null;
      if (!B || !B.quote.length) { piece(p, u.runs, data, true); return; }
      const parts = [];
      if (B.before.length) parts.push(piece(p, B.before, data, true));
      if (p.childNodes.length) paper.append(p);
      const bq = el('blockquote', { className: 'ls-bq' });
      parts.push(piece(bq, B.quote, data, !parts.length)); paper.append(bq);
      p = el('p', { className: cls + ' ls-cont' });
      if (B.after.length) parts.push(piece(p, B.after, data, false));
      data.parts = parts;
    });
    if (p.childNodes.length) paper.append(p);
  });
  return paper;
}
// The first piece of a sentence, which holds the rail and the card, and every piece of it.
const stdHeadOf = (span) => { const d = span && STD_UNIT.get(span); return d && d.parts && d.parts[0] ? d.parts[0] : span; };
const stdPartsOf = (span) => { const d = span && STD_UNIT.get(span); return d && d.parts ? d.parts : span ? [span] : []; };
// A rail in the margin beside each sentence's first line: the share of the judge's rulings on the standard that hold it.
function stdPlaceRails(sheet, layer, N) {
  if (!sheet.isConnected) return;
  const box = sheet.getBoundingClientRect(); let last = -99;
  const out = [...sheet.querySelectorAll('.ls-u:not(.ls-u2)')].map((span) => {
    const r = span.getClientRects()[0]; const d = STD_UNIT.get(span); if (!r || !d) return null;
    let top = r.top - box.top + r.height / 2 - 3; if (top - last < 7) top = last + 7; last = top;
    const fill = el('i'); fill.style.width = stdPct(Math.max(0.04, (d.u.n || 0) / N));
    const rail = el('span', { className: 'ls-rail' + (span.classList.contains('on') ? ' on' : '') }, fill); rail.style.top = top + 'px';
    STD_RAIL.set(rail, span); return rail;
  }).filter(Boolean);
  layer.replaceChildren(...out);
}
const STD_RAIL = new WeakMap();

// ------------------------------------------------------------ the sentence card: support, the rulings, and their pages
let lsCard = null; let lsCardFor = null; let lsShowT = 0; let lsHideT = 0;
function lsCardEl() {
  if (lsCard) return lsCard;
  lsCard = el('div', { className: 'ls-card', id: 'ls-card', hidden: true }); lsCard.setAttribute('role', 'dialog'); lsCard.setAttribute('aria-label', 'Rulings that hold this sentence');
  lsCard.addEventListener('pointerenter', () => clearTimeout(lsHideT));
  lsCard.addEventListener('pointerleave', (e) => { if (e.pointerType === 'mouse') lsLeave(); });
  lsCard.addEventListener('keydown', (e) => { if (e.key === 'Escape') { const f = lsCardFor; lsCardHide(); if (f) f.focus(); } });
  lsCard.addEventListener('focusout', (e) => { if (!lsCard.contains(e.relatedTarget) && e.relatedTarget !== lsCardFor) lsCardHide(); });
  document.body.append(lsCard);
  addEventListener('hashchange', lsCardHide);
  // A tap outside the card and the sentences closes it.
  document.addEventListener('pointerdown', (e) => { if (lsCard.hidden || lsCard.contains(e.target) || (e.target.closest && e.target.closest('.ls-u'))) return; lsCardHide(); });
  return lsCard;
}
// The sentence card's note for a unit marked "cut": the number of listed rulings that add an aside about their own case
// ("—here, Pittman—", "When, as here, the plaintiff"), which the draft leaves out.
function stdCutNote(n) {
  n = Math.max(1, Number(n) || 1);
  return `The draft leaves out an aside about the case then before the court that ${n === 1 ? 'one of these rulings adds' : n + ' of these rulings add'} to the sentence.`;
}
// The sentence card's note for a unit marked "lc": the connective the judge's sentence opens with ("However",
// "First", "Finally"), which the draft leaves out (strips() in scripts/legal_standard.py).
function stdLcNote(w) {
  const open = `The judge's rulings open this sentence with “${w},”`;
  if (/^(?:First|Second|Third|Fourth|Fifth)$/.test(w)) return `${open} in a numbered list that the draft does not hold whole, so the draft leaves the word out.`;
  if (/^(?:Finally|Lastly)$/.test(w)) return `${open} at the close of a list. The draft places the sentence elsewhere and leaves the word out.`;
  return `${open} after a sentence that does not come before this one in the draft, so the draft leaves the word out.`;
}
// The note for a unit marked "pn": the pronouns the judge fits to the party of each case.
function stdPnNote(pn) {
  const ws = (Array.isArray(pn) ? pn : []).map((w) => String(w).replace(/[^A-Za-z]/g, '')).filter(Boolean).map((w) => `“${w}”`);
  if (!ws.length) return '';
  const list = ws.length > 1 ? ws.slice(0, -1).join(', ') + ' and ' + ws[ws.length - 1] : ws[0];
  return `Across the judge's rulings, ${list} ${ws.length > 1 ? 'change' : 'changes'} with the party of the case.`;
}
function lsCardShow(span) {
  const at = span; span = stdHeadOf(span); const d = STD_UNIT.get(span); if (!d) return;
  const c = lsCardEl(); clearTimeout(lsHideT); clearTimeout(lsShowT);
  if (lsCardFor && lsCardFor !== span) stdPartsOf(lsCardFor).forEach((x) => x.classList.remove('on'));
  lsCardFor = span; stdPartsOf(span).forEach((x) => x.classList.add('on'));
  span.closest('.ls-sheet').querySelectorAll('.ls-rail').forEach((r) => r.classList.toggle('on', STD_RAIL.get(r) === span));
  const R = d.F.rulings || []; const src = (d.u.src || []).filter((x) => Array.isArray(x) && R[x[0]]).slice(0, 8);
  const n = d.u.n || 0; const latest = src.length ? R[src[0][0]].date : '';
  const bar = el('b'); bar.style.width = stdPct(n / d.N);
  const lean = d.u.lean === 'm' ? 'Favors the movant' : d.u.lean === 'o' ? 'Favors the opposing party' : '';
  // The "see also" citations the drafter added to the sentence, each with the rulings on the standard that cite it.
  const T = (d.F.topics || {})[d.key] || {}; const A = d.F.auth || [];
  const adds = (d.u.s || []).filter((x) => x && typeof x === 'object' && x.add && A[x.c]).map((x) => [A[x.c], ((T.auth || []).find((r) => Array.isArray(r) && r[0] === x.c) || [])[1] || 0]);
  c.replaceChildren(...[
    el('p', { className: 'ls-ct', id: 'ls-card-t', textContent: d.u.cur
      ? `Rule 702 as amended Dec. 1, 2023. Judge ${d.name} quotes the rule as it read before the amendment in ${fmt.int(n)} of ${fmt.int(d.N)} rulings on ${stdNoun(d.key)}${latest ? '; latest ' + fmtDate(latest) : ''}.`
      : `In ${fmt.int(n)} of Judge ${d.name}'s ${fmt.int(d.N)} rulings on ${stdNoun(d.key)}${latest ? '; latest ' + fmtDate(latest) : ''}.` }),
    d.u.stale && !d.u.cur ? el('p', { className: 'ls-cstale', textContent: 'The sentence follows Rule 702 as it read before the amendment of Dec. 1, 2023.' }) : null,
    // an aside about the case then before the court, which the drafter leaves out of the judge's sentence (cut_asides)
    d.u.cut ? el('p', { className: 'ls-cstale', textContent: stdCutNote(d.u.cut) }) : null,
    // a leading connective the draft leaves out, and pronouns the judge fits to the party
    d.u.lc && !d.u.cur ? el('p', { className: 'ls-cstale', textContent: stdLcNote(String(d.u.lc)) }) : null,
    stdPnNote(d.u.pn) ? el('p', { className: 'ls-cstale', textContent: stdPnNote(d.u.pn) }) : null,
    el('div', { className: 'ls-cbar' }, bar),
    lean ? el('span', { className: 'ls-lean ' + d.u.lean, textContent: lean }) : null,
    adds.length ? el('p', { className: 'ls-cadd' }, el('b', { textContent: 'Added “see also”' }),
      ...adds.flatMap(([a, k], i) => [i ? '; ' : ' ', el('i', { textContent: a.s || a.n || a.k }), k ? `, cited in ${fmt.int(k)} of ${fmt.int(d.N)} rulings` : ''].filter(Boolean))) : null,
    src.length ? el('ol', { className: 'ls-csrc' }, ...src.map(([ri, pg]) => {
      const r = R[ri]; const href = /^https:\/\//.test(r.pdf || '') ? r.pdf + (pg ? '#page=' + pg : '') : '#case/' + r.case;
      return el('li', { className: d.own && d.own.own === ri ? 'cited' : '' }, el('a', { href, target: '_blank', rel: 'noopener noreferrer', textContent: r.short || r.name }),
        el('span', { textContent: fmtDate(r.date) + (pg ? ' · p. ' + pg : '') }), d.own && d.own.own === ri ? el('em', { textContent: 'Cited here' }) : null);
    })) : null].filter(Boolean));
  c.hidden = false;
  // Beside the piece pointed at or tapped (a block quotation's own piece), else the sentence.
  const a = (at && at.isConnected ? at : span).getBoundingClientRect(); const r = c.getBoundingClientRect();
  const L = Math.min(Math.max(8, a.left), innerWidth - r.width - 8);
  let top = a.bottom + 8; if (top + r.height > innerHeight - 8 && a.top - r.height - 8 > 8) top = a.top - r.height - 8;
  c.style.left = L + scrollX + 'px'; c.style.top = top + scrollY + 'px';
}
function lsCardHide() {
  clearTimeout(lsShowT); clearTimeout(lsHideT);
  if (lsCard) lsCard.hidden = true;
  if (lsCardFor) { stdPartsOf(lsCardFor).forEach((x) => x.classList.remove('on')); const sh = lsCardFor.closest('.ls-sheet'); if (sh) sh.querySelectorAll('.ls-rail.on').forEach((r) => r.classList.remove('on')); }
  lsCardFor = null;
}
const lsLeave = () => { clearTimeout(lsShowT); lsHideT = setTimeout(lsCardHide, 220); };
function stdWireSheet(sheet) {
  const unitOf = (t) => (t && t.closest ? stdHeadOf(t.closest('.ls-u')) || STD_RAIL.get(t.closest('.ls-rail')) : null);
  sheet.addEventListener('pointerover', (e) => {
    if (e.pointerType !== 'mouse') return;
    const u = unitOf(e.target); if (!u) return;
    clearTimeout(lsHideT); if (lsCardFor === u) return;
    const piece = e.target.closest('.ls-u') || u;
    clearTimeout(lsShowT); lsShowT = setTimeout(() => lsCardShow(piece), 120);
  });
  sheet.addEventListener('pointerout', (e) => { if (e.pointerType !== 'mouse') return; const u = unitOf(e.target); if (u && unitOf(e.relatedTarget) !== u && !(lsCard && lsCard.contains(e.relatedTarget))) lsLeave(); });
  sheet.addEventListener('click', (e) => { if (e.pointerType === 'mouse') return; const u = unitOf(e.target); if (!u) return; if (lsCardFor === u) lsCardHide(); else lsCardShow(e.target.closest('.ls-u') || u); });
  sheet.addEventListener('focusin', (e) => { const u = e.target.closest && stdHeadOf(e.target.closest('.ls-u')); if (u) lsCardShow(u); });
  sheet.addEventListener('focusout', (e) => { const u = e.target.closest && e.target.closest('.ls-u'); if (u && !(lsCard && lsCard.contains(e.relatedTarget)) && !(e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest('.ls-u'))) lsCardHide(); });
  sheet.addEventListener('keydown', (e) => {
    const u = e.target.closest && stdHeadOf(e.target.closest('.ls-u')); if (!u) return;
    if (e.key === 'Escape') lsCardHide();
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (lsCardFor !== u) lsCardShow(u); const a = lsCard && lsCard.querySelector('a'); if (a) a.focus(); }
  });
}

// ------------------------------------------------------------ side column
function stdAuthPanel(D, F, T, name, key) {
  const N = Math.max(1, T.n || 0); const rows = (T.auth || []).filter((r) => Array.isArray(r) && F.auth[r[0]]);
  if (!rows.length) return null;
  const a0 = F.auth[rows[0][0]];
  const list = rows.map(([ai, n, share]) => {
    const a = F.auth[ai]; const fill = el('b'); fill.style.width = stdPct(n / N);
    const tick = share > 0 ? el('em') : null; if (tick) tick.style.left = stdPct(share);
    const row = el('a', { className: 'ls-ab' + (D.cited.has(ai) ? ' in' : ''), href: stdAuthHref(a), target: '_blank', rel: 'noopener noreferrer' },
      el('span', { className: 'ls-an' }, el('i', { textContent: a.s || a.n })), el('span', { className: 'ls-at' }, fill, tick), el('span', { className: 'ls-av', textContent: fmt.int(n) }));
    row.title = `${a.n}, ${a.k}${a.p ? ' (' + a.p + ')' : ''}: in ${fmt.int(n)} of Judge ${name}'s ${fmt.int(N)} rulings; in ${Math.round((share || 0) * 100)}% of all district judges' ${fmt.int(T.court || 0)} rulings on ${stdNoun(key)}.`;
    return row;
  });
  const key2 = el('div', { className: 'ls-akey' }, el('span', {}, el('i', { className: 'in' }), 'In the draft'), el('span', {}, el('i'), 'Not in the draft'), el('span', {}, el('i', { className: 't' }), 'All judges'));
  return el('section', { className: 'ls-sp' }, el('h2', { className: 'ls-sh' }, 'Judge ' + name + ' cites ', el('i', { textContent: a0.s || a0.n }), ` in ${fmt.int(rows[0][1])} of ${fmt.int(N)} rulings.`),
    drawer(list, { limit: 10, className: 'ls-al' }), key2);
}
function stdRecentPanel(D, F, T, name, key) {
  const R = (T.recent || []).map((i) => [i, F.rulings[i]]).filter((x) => x[1]);
  if (!R.length) return null;
  const rows = R.map(([i, r]) => el('div', { className: 'ls-r' + (D.ownCited.has(i) ? ' in' : '') },
    el('span', { className: 'ls-rd', textContent: fmtDate(r.date) }), chip('case', { id: r.case, label: r.case, href: '#case/' + r.case }),
    el('a', { className: 'ls-rn', href: /^https:\/\//.test(r.pdf || '') ? r.pdf : '#case/' + r.case, target: '_blank', rel: 'noopener noreferrer', textContent: r.name }),
    el('span', { className: 'ls-ro' }, outcomePill({ oc: r.oc || '' }), D.ownCited.has(i) ? el('em', { textContent: 'In the draft' }) : null)));
  return el('section', { className: 'ls-sp' }, el('h2', { className: 'ls-sh', textContent: `Judge ${name} last recited ${stdPhrase(key)} on ${fmtDate(R[0][1].date)}.` }),
    stdKeepDrawer(rows, R.map(([i]) => D.ownCited.has(i)), 8, 'ls-rl'));
}
// A list in date order whose first `limit` rows, and every row marked in `keep`, show; the rest open in place.
function stdKeepDrawer(nodes, keep, limit, className) {
  const items = nodes.map((n) => el('li', {}, n)); const list = el('ol', { className: 'drawer-list ' + className }, ...items);
  const box = el('div', { className: 'drawer' }, list);
  const rest = items.filter((li, i) => i >= limit && !keep[i]);
  if (!rest.length) return box;
  rest.forEach((li) => { li.hidden = true; });
  const b = el('button', { type: 'button', className: 'drawer-more', textContent: 'Show all ' + fmt.int(items.length) }); b.setAttribute('aria-expanded', 'false');
  b.addEventListener('click', () => { const open = b.getAttribute('aria-expanded') !== 'true'; rest.forEach((li) => { li.hidden = !open; }); b.setAttribute('aria-expanded', String(open)); b.textContent = open ? 'Show fewer' : 'Show all ' + fmt.int(items.length); box.classList.toggle('open', open); });
  box.append(b); return box;
}

// ------------------------------------------------------------ copy and download
async function stdCopy(D, rich) {
  if (!D) return false;
  const text = stdPlain(D); const html = rich ? stdHtml(D) : '';
  try {
    if (rich && navigator.clipboard && window.ClipboardItem) {
      await navigator.clipboard.write([new ClipboardItem({ 'text/html': new Blob([html], { type: 'text/html' }), 'text/plain': new Blob([text], { type: 'text/plain' }) })]);
      return true;
    }
    if (!rich && navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(text); return true; }
  } catch (e) { /* the copy event below, then the plain-text call */ }
  // Older browsers: a copy event that sets both forms.
  let ok = false;
  const on = (e) => { e.clipboardData.setData('text/plain', text); if (html) e.clipboardData.setData('text/html', html); e.preventDefault(); ok = true; };
  document.addEventListener('copy', on, true);
  try { document.execCommand('copy'); } catch (e) { ok = false; }
  document.removeEventListener('copy', on, true);
  if (!ok && navigator.clipboard && navigator.clipboard.writeText) { try { await navigator.clipboard.writeText(text); ok = true; } catch (e) { ok = false; } }
  return ok;
}
function stdDownload(D, name, label) {
  if (!D) return;
  const blob = new Blob([stdDocx(D, new Date())], { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' });
  const a = el('a', { href: URL.createObjectURL(blob), download: stdFileName(name, label) });
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

// ------------------------------------------------------------ entry points on other pages
// A link to a draft, filled once index.json has loaded and only when the judge's rulings recite that standard.
function stdSlot(box, code, key, label) {
  if (!box) return;
  const want = code && key ? code + '|' + key : ''; box.dataset.std = want; box.replaceChildren();
  if (!want) return;
  const fill = () => {
    if (box.dataset.std !== want) return;
    const n = stdCount(code, key); if (!n) { box.replaceChildren(); return; }
    const a = el('a', { className: 'ls-go', href: stdHref({ judge: code, motion: key }), textContent: (label || 'Draft the legal standard') + ' →' });
    a.title = `Judge ${stdName(code)} has recited ${stdPhrase(key)} in ${fmt.int(n)} written rulings.`;
    box.replaceChildren(a);
  };
  if (STD_IDX) fill(); else stdIndexLoad().then(fill);
}
// Case page: one link for each standard the motion calls for.
function stdMotionSlot(code, m) {
  const keys = code ? stdForMotion(m.event, m.kind).slice(0, 2) : [];
  if (!keys.length) return null;
  const box = el('span', { className: 'ls-mslot' });
  keys.forEach((k) => { const sp = el('span'); box.append(sp); stdSlot(sp, code, k, 'Draft the ' + stdLabel(k) + ' standard'); });
  return box;
}
// Judge page, "Legal standards" tab: the judge's rulings by standard, each bar opening the draft.
function drawJudgeStandards(code, name) {
  const box = $('j-std'); if (!box) return;
  if (!STD_IDX) { box.replaceChildren(el('p', { className: 'ls-note', textContent: 'Reading the legal standards…' })); stdIndexLoad().then(() => { if (state.page === 'judge' && state.judge === code) drawJudgeStandards(code, name); }); return; }
  const J = judgesAlpha();
  const rows = stdTopics().map(([k, label, long]) => ({ k, label, long, n: stdCount(code, k), latest: stdLatest(code, k), med: stdMed(J.map((j) => stdCount(j.code, k))) }))
    .filter((r) => r.n > 0).sort((a, b) => b.n - a.n || a.label.localeCompare(b.label));
  const h = el('h2', { id: 'h-jstd' }, 'Legal standards'); h.dataset.eyebrow = 'Legal standards';
  const head = el('div', { className: 'ph' }, h, el('a', { className: 'more-link', href: 'methodology.html#legal-standard', textContent: 'How the draft is built' }));
  if (!rows.length) { box.replaceChildren(head, el('p', { className: 'ls-note', textContent: `The site does not have legal-standard sections from Judge ${name}'s rulings on file yet.` })); return; }
  const max = Math.max(...rows.map((r) => Math.max(r.n, r.med)), 1);
  const bars = rows.map((r) => {
    const fill = el('b'); fill.style.width = stdPct(r.n / max); const tick = el('em'); tick.style.left = stdPct(r.med / max);
    const a = el('a', { className: 'ls-jb', href: stdHref({ judge: code, motion: r.k }) }, el('span', { className: 'ls-jl', textContent: r.label }), el('span', { className: 'ls-jt' }, fill, tick), el('span', { className: 'ls-jv', textContent: fmt.int(r.n) }));
    a.title = `${r.long || r.label}: ${fmt.int(r.n)} rulings${r.latest ? ', latest ' + fmtDate(r.latest) : ''}; the median judge, ${fmt.int(Math.round(r.med))}. Open the draft.`;
    return a;
  });
  box.replaceChildren(head, el('div', { className: 'ls-jbars' }, drawer(bars, { limit: 12, className: 'ls-jlist' }),
    el('div', { className: 'ls-akey' }, el('span', {}, el('i', { className: 'in' }), 'Judge ' + name), el('span', {}, el('i', { className: 't' }), 'Median judge'))));
  const top = rows[0];
  setHead('h-jstd', `Judge ${name} has recited ${stdPhrase(top.k)} in ${fmt.int(top.n)} written rulings, more than any other standard.`);
}
// Command bar: a draft for a query that names a judge and a standard.
function stdOmni(q) {
  const hit = stdQuery(q, judgesAlpha()); if (!hit) return [];
  if (!STD_IDX) stdIndexLoad();
  const { judge, motion } = hit;
  if (judge && motion) {
    const n = stdCount(judge, motion);
    return [{ kind: 'Standard', label: 'Judge ' + stdName(judge) + ': ' + stdLabel(motion), sub: STD_IDX ? (n ? `Draft from ${fmt.int(n)} written rulings` + (stdLatest(judge, motion) ? ', latest ' + fmtDate(stdLatest(judge, motion)) : '') : 'The site does not have this draft') : 'Draft the legal standard section', href: stdHref({ judge, motion }) }];
  }
  if (judge) return [{ kind: 'Standard', label: 'Judge ' + stdName(judge) + '\'s legal standards', sub: 'Every standard the judge recites', href: hashFor('judge', { judge, jtab: 'standards' }) }];
  return [{ kind: 'Standard', label: stdLabel(motion) + ': every judge', sub: 'Pick a judge to draft the section', href: stdHref({ motion }) }];
}

export { STD_WORDS, drawJudgeStandards, renderStandard, stdChooseOwn, stdDocx, stdFileName, stdForMotion, stdHref, stdHtml, stdIndex, stdIndexLoad, stdKeyForMo, stdLabel, stdMotionSlot, stdOmni,
  stdParas, stdPlain, stdQuery, stdRender, stdSlot, stdUnitRuns, stdZip };
