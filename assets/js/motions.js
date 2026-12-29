import { cssIn, $, spEmpty, CASE_GROUPS, CL, FEW, KNOWN, MCATS, MO_SUBS, OC_SEGS, OUTCOMES, SUBMIT_LEAD_DAYS, addDays, axisStyle, blockEl, cap, css, dayColumns, daysBetween, drawTable, el, emptyChart, fact, family, findHref, fmt, fmtDate, fmtMDY, fmtShort, frame, hashFor, isMotion, judgeHref, judgesAlpha, kpi, later, legendItem, linkKind, magData, mcatLabel, median, ocBar, ocMatch, ocVar, opinionLink, ord, outcomePill, pctOf, plural, segBars, segText, setHead, slug, state, tipHide, tipShow, todayIso, utc, writeHash } from './shared.js';
import { caseIndex } from './judge.js';
import { REQ_TERMS, caseHref, caseNumLink, dayWord, reqPassages } from './cases.js';
import { nextSubDates } from './notices.js';
import { magHref, magJudges, magOf, thead } from './magistrates.js';
import { chip, drawer, infoPop, stripChart, tabs } from './components.js';
import { downloadCsv } from './csv.js';
import { stdKeyForMo, stdSlot } from './standard.js';
import { spLoad, splitsFor } from './splits.js';
// ------------------------------------------------------------ page: motions
// One section per kind of motion (Rule 12, Rule 56, discovery, then the other categories): how the written rulings
// came out, how long they took, how the district judges compare, and the rulings themselves. Every figure follows
// the filter row (who decided, the motion, the type of case, the period). A ruling belongs to whoever signed it.
// For one magistrate judge the page gives counts and the list of rulings, and no shares, medians, or place in a
// ranking: the owner's Nov. 2026 decision on magistrate judges ("per judge: counts and case lists only").
// MAG_SHARES = true shows the same figures for one magistrate judge as for one district judge.
const MAG_SHARES = false;
const MO_MAIN = ['r12', 'r56', 'discovery'];
const MO_NOUN = { r12: 'Rule 12 motions', r56: 'Rule 56 motions', discovery: 'discovery motions', daubert: 'Daubert and expert motions', limine: 'motions in limine',
  injunction: 'motions for an injunction or a restraining order', remand: 'motions to remand', arbitration: 'motions concerning arbitration', reconsideration: 'motions for reconsideration',
  stay: 'motions to stay', default: 'motions for default judgment', fees: 'motions for attorney fees', othermotion: 'other motions' };
const subsOf = (o) => {
  const defs = MO_SUBS[o.mcat]; if (!defs) return [];
  const hit = defs.filter(([, , , f]) => f && f(o.event || '')).map(([k]) => k); const rest = defs.find(([, , , f]) => !f);
  if (o.mcat === 'r56') return hit.some((k) => k !== 'expert') ? hit : ['full', ...hit];
  return hit.length ? hit : rest ? [rest[0]] : [];
};
const caseLabel = Object.fromEntries(CASE_GROUPS.map(([k, l]) => [k, l])); const caseNoun = Object.fromEntries(CASE_GROUPS.map(([k, , n]) => [k, n]));

function caseGroup(k) {
  if (!k) return 'other';
  const f = k.flags || []; const n = String(k.nos || '').replace(/^\d+\s+/, '');
  if (f.includes('OIL_SPILL')) return 'dwh';
  if (/asbestos/i.test(n) || f.includes('ASBEST')) return 'asbestos';
  if (/^insurance/i.test(n)) return 'insurance';
  if (/marine|admiralty/i.test(n)) return 'maritime';
  if (/civil rights: jobs|disabilities - employment|^labor|fair standards|family and medical/i.test(n)) return 'employment';
  if (/civil rights|prisoner|prison condition|constitutional|habeas|detainee/i.test(n)) return 'civilrights';
  if (/^p\.i\.|personal inj|motor vehicle|airplane|assault|malpractice|prod(?:uct|\.) liability|federal employer|other personal liability/i.test(n)) return 'pi';
  if (/^contract|negotiable instrument|miller act|fraud|consumer credit|truth in lending|banks|recovery/i.test(n)) return 'contract';
  if (/property|torts to land|condemnation|foreclosure|rent lease/i.test(n)) return 'property';
  return 'other';
}
const MO_RANKS = [['granted', 'Granted in full'], ['any', 'Granted in full or in part'], ['denied', 'Denied'], ['days', 'Median days from filing to ruling'],
  ['n', 'Written rulings'], ['rate', 'Written rulings per year'], ['pages', 'Median length of a ruling, in pages'], ['pending', 'Motions awaiting a ruling now']];
const MO_DIMS = [['sub', 'Motion'], ['grp', 'Type of case'], ['year', 'Year decided'], ['signer', 'Who signed']];
const MO_SORTS = [['new', 'Newest first'], ['long', 'Longest ruling first'], ['slow', 'Longest time to ruling first'], ['fast', 'Shortest time to ruling first']];
const MO_OCS = [['', 'All outcomes'], ['granted', 'Granted in full'], ['partial', 'Granted in part'], ['denied', 'Denied'], ['rest', 'Mixed, moot, or other'], ['none', 'Outcome not known']];
const signerName = (code) => (state.stats.names[code] ? 'Judge ' + state.stats.names[code] : magOf(code) ? 'Magistrate Judge ' + magOf(code).short : code);
const signerHref = (code) => (state.stats.names[code] ? judgeHref(code) : magOf(code) ? magHref(code) : '');
const signedTag = (o) => { const t = el('span', { className: 'tag', textContent: 'MJ ' + (magOf(o.mj) ? magOf(o.mj).short : o.mj) }); t.title = 'Signed by ' + signerName(o.mj); return t; };
const setPlain = (id, text) => { const n = $(id); if (!n) return; n.classList.remove('finding'); const t = n.firstChild; if (t && t.nodeType === 3) t.nodeValue = text; else n.prepend(text); };

// Every written ruling on a motion in the period, with who signed it: the district judges' own rulings, rulings a
// magistrate judge signed in a district judge's case, and rulings a magistrate judge signed presiding by consent.
let moMemo = null;
function moBase() {
  const S = state.stats; const D = state.data;
  if (moMemo && moMemo.S === S && moMemo.dk === D.dockets && moMemo.mg === D.magistrates) return moMemo.rows;
  const mags = new Set(magData().judges.map((j) => j.code)); const CI = caseIndex();
  const consent = S.allOpinions.filter((o) => mags.has(o.judge) && isMotion(o) && o.date >= S.since.opinions && o.date <= S.opThrough);
  const rows = S.recent.filter(isMotion).concat(consent).map((o) => { const mj = o.mj || (mags.has(o.judge) ? o.judge : '');
    return { ...o, mj, signer: mj || o.judge, grp: caseGroup(CI.docket.get(o.case)), subs: subsOf(o) }; })
    .sort((a, b) => b.date.localeCompare(a.date) || b.case.localeCompare(a.case) || (+b.doc - +a.doc));
  moMemo = { S, dk: D.dockets, mg: D.magistrates, rows };
  return rows;
}
// The rulings the filter row keeps, before the choice of who decided. skip leaves one filter out, for the chart that
// breaks the rulings down along it.
function moFilter(rows, M, skip = {}) {
  const floor = M.span === '12m' ? addDays(state.stats.opThrough, -364) : '';
  return rows.filter((o) => o.mcat === M.type && (skip.sub || !M.sub || o.subs.includes(M.sub))
    && (skip.grp || !M.grp || (M.grp === '!dwh' ? o.grp !== 'dwh' : o.grp === M.grp))
    && (skip.span || !M.span || (M.span === '12m' ? o.date >= floor : o.date.slice(0, 4) === M.span)));
}
// Who decided: everyone, all district or all magistrate judges, or one judge. base is what one judge is set beside.
function moSel(M = state.mo) {
  const S = state.stats; const w = M.who;
  const kind = !w ? 'all' : w === 'dj' ? 'djs' : w === 'mj' ? 'mjs' : S.names[w] ? 'dj' : magOf(w) ? 'mj' : 'all';
  const who = kind === 'dj' ? 'Judge ' + S.names[w] : kind === 'mj' ? 'Magistrate Judge ' + magOf(w).short : kind === 'djs' ? 'the district judges' : kind === 'mjs' ? 'the magistrate judges' : 'the court';
  return { kind, code: kind === 'dj' || kind === 'mj' ? w : '', who, Who: cap(who), by: kind === 'all' ? '' : ' by ' + who,
    test: kind === 'all' ? () => true : kind === 'djs' ? (o) => !o.mj : kind === 'mjs' ? (o) => !!o.mj : (o) => o.signer === w,
    countsOnly: kind === 'mj' && !MAG_SHARES,
    base: kind === 'dj' ? ['All district judges', (o) => !o.mj] : kind === 'mj' && MAG_SHARES ? ['All magistrate judges', (o) => !!o.mj] : null };
}
// The period the figures cover: as dates, and as a sentence names it.
function moWindow(M) {
  const S = state.stats; const y = /^\d{4}$/.test(M.span) ? M.span : '';
  return [y ? later(y + '-01-01', S.since.opinions) : M.span === '12m' ? later(addDays(S.opThrough, -364), S.since.opinions) : S.since.opinions, y && y + '-12-31' < S.opThrough ? y + '-12-31' : S.opThrough];
}
function moWhen(M, sel) {
  const S = state.stats;
  if (M.span === '12m') return 'in the 12 months to ' + fmtDate(S.opThrough);
  if (/^\d{4}$/.test(M.span)) return 'in ' + M.span;
  if (state.period) return 'in the last ' + state.period + ' days';
  return 'since ' + fmtDate(sel.kind === 'dj' ? (S.opinions.find((r) => r.code === sel.code) || {}).start || S.since.opinions : S.since.opinions);
}
const moNoun = (M) => { const d = (MO_SUBS[M.type] || []).find(([k]) => k === M.sub); return d ? d[2] : MO_NOUN[M.type]; };
const moCases = (M) => (M.grp === '!dwh' ? ' outside the Deepwater Horizon cases' : M.grp ? ' in ' + caseNoun[M.grp] : '');
const moHref = (patch) => hashFor('motions', { mo: { ...state.mo, ...patch } });
function moClean(M = state.mo) {
  const S = state.stats;
  if (!mcatLabel[M.type]) M.type = 'r12';
  if (!(MO_SUBS[M.type] || []).some(([k]) => k === M.sub)) M.sub = '';
  if (M.grp !== '!dwh' && !caseLabel[M.grp]) M.grp = '';
  if (state.period || !(M.span === '12m' || (/^\d{4}$/.test(M.span) && M.span >= S.since.opinions.slice(0, 4) && M.span <= S.opThrough.slice(0, 4)))) M.span = '';
  if (!MO_RANKS.some(([k]) => k === M.rank)) M.rank = '';
  if (!MO_DIMS.some(([k]) => k === M.by)) M.by = '';
  if (!MO_OCS.some(([k]) => k === M.oc)) M.oc = '';
  if (!MO_SORTS.some(([k]) => k === M.sort)) M.sort = '';
  if (M.who && M.who !== 'dj' && M.who !== 'mj' && !S.names[M.who] && !magOf(M.who)) M.who = '';
}



// Rows of rulings, one whole each: a label, the number of rulings, the outcome bar, and the share granted in full.
// A row marked countsOnly (one magistrate judge) draws its count as a plain bar.
function ocRows(rows, { empty = 'No written rulings for this selection.' } = {}) {
  const S = state.stats; const list = rows.filter((r) => r.R.length || r.on);
  if (!list.length) return el('p', { className: 'empty', textContent: empty });
  const max = d3.max(list, (r) => r.R.length) || 1; const anyBar = list.some((r) => !r.countsOnly);
  return el('div', { className: 'ocrows' }, el('div', { className: 'oc-row head' }, el('span'), el('span', { textContent: 'Rulings' }), el('span', { textContent: anyBar ? 'Outcome' : '' }), el('span', { textContent: anyBar ? 'Granted in full' : '' })),
    ...list.map((r) => {
      const t = S.tally(r.R); const few = t.known < FEW;
      const bar = r.countsOnly ? (() => { const tr = el('span', { className: 'sb-track' }); const i = el('i'); i.style.width = (t.n / max) * 100 + '%'; if (t.n) tr.append(i); return tr; })() : ocBar(t, { labels: true });
      const row = el(r.href ? 'a' : 'div', { className: 'oc-row' + (r.on ? ' on' : '') }, el('span', { className: 'or-l', textContent: r.label }), el('span', { className: 'or-n', textContent: fmt.int(t.n) }), el('span', { className: 'or-bar' }, bar),
        el('span', { className: 'or-v' + (few ? ' dim' : ''), textContent: r.countsOnly || !t.known ? '' : fmt.pct0(t.granted / t.known) }));
      if (r.href) row.href = r.href;
      if (r.on) row.setAttribute('aria-current', 'true');
      row.dataset.tip = [r.label, plural(t.n, 'written ruling') + (r.countsOnly ? '' : ' · ' + fmt.int(t.known) + ' with a known outcome')]
        .concat(!r.countsOnly && t.known ? [`Granted in full ${fmt.pct0(t.granted / t.known)} · in part ${fmt.pct0(t.partial / t.known)} · denied ${fmt.pct0(t.denied / t.known)}`] : [],
          !r.countsOnly && t.known && few ? ['Fewer than ' + FEW + ' rulings with a known outcome'] : [], r.href ? [r.on ? 'Click to remove this filter' : 'Click to show only these rulings'] : []).join('\n');
      return row;
    }));
}


// How the written rulings came out, for the selection: the sentence, one bar, the counts behind it, and every ruling
// as a square.
function moOutcomeText(rows, base, sel, M) {
  const S = state.stats; const t = S.tally(rows); const noun = moNoun(M); const cases = moCases(M); const when = moWhen(M, sel);
  const pct = (n) => pctOf(n, t.known); const verb = sel.kind === 'all' ? 'issued' : 'signed';
  let head; const notes = [];
  if (!t.n) head = `${cap(when)}, the record on file does not show a written ruling${sel.by} on ${noun}${cases}.`;
  else if (sel.countsOnly) head = `${cap(when)}, ${sel.who} signed ${plural(t.n, 'written ruling')} on ${noun}${cases}.`;
  else if (t.known < FEW) head = `${cap(when)}, ${sel.who} ${verb} ${plural(t.n, 'written ruling')} on ${noun}${cases}. A share needs ${FEW} rulings with a known outcome.`;
  else {
    head = `${cap(when)}, ${sel.who} granted ${pct(t.granted)} of ${noun} in full${cases}, granted ${pct(t.partial)} in part, and denied ${pct(t.denied)}, across ${fmt.int(t.known)} written rulings with a known outcome.`;
    // Beneath the bar: the comparison, who signed, and the Deepwater Horizon rulings where they weigh on the share.
    const dwh = rows.filter((o) => o.grp === 'dwh').length; const mjs = rows.filter((o) => o.mj).length; const tb = base ? S.tally(base) : null;
    if (tb && tb.known >= FEW) notes.push(`${sel.base[0]} granted ${pctOf(tb.granted, tb.known)} in full (${plural(tb.known, 'ruling')}).`);
    if (sel.kind === 'all' && mjs >= 0.1 * t.n) notes.push(`Magistrate judges signed ${fmt.int(mjs)} of the ${fmt.int(t.n)} rulings.`);
    if (!M.grp && dwh >= 0.1 * t.n) { const t2 = S.tally(rows.filter((o) => o.grp !== 'dwh')); const b2 = base ? S.tally(base.filter((o) => o.grp !== 'dwh')) : null;
      if (t2.known >= FEW) notes.push(`${fmt.int(dwh)} of the ${fmt.int(t.n)} rulings are in Deepwater Horizon cases. In all other cases ${sel.who} granted ${pctOf(t2.granted, t2.known)} in full (${plural(t2.known, 'ruling')})`
        + (b2 && b2.known >= FEW ? `, and ${sel.base[0].toLowerCase()} granted ${pctOf(b2.granted, b2.known)} (${plural(b2.known, 'ruling')}).` : '.')); }
  }
  return { head, notes, t };
}

// v and vb: sorted days from filing to ruling, for the selection and for the comparison.
function moTimeText(v, vb, sel, M) {
  const noun = moNoun(M); const cases = moCases(M); if (!v.length) return { head: '', half: '', cmp: false };
  const med = d3.quantileSorted(v, 0.5);
  const half = `${fmt.int(Math.round(d3.quantileSorted(v, 0.25)))} to ${dayWord(d3.quantileSorted(v, 0.75))}`; const cmp = !!(vb && vb.length >= FEW);
  const head = v.length < FEW ? `A filing date is on file for ${plural(v.length, 'written ruling')}${sel.by} on ${noun}${cases}. A median needs ${FEW}.`
    : cmp ? `${sel.Who} ruled on ${noun}${cases} a median of ${dayWord(med)} after filing (${plural(v.length, 'ruling')} with a filing date); the median for all district judges is ${dayWord(d3.quantileSorted(vb, 0.5))} (${plural(vb.length, 'ruling')}).`
      : `${sel.Who} ruled on ${noun}${cases} a median of ${dayWord(med)} after filing; the middle half took ${half} (${plural(v.length, 'ruling')} with a filing date).`;
  return { head, half, cmp };
}

// The district judges in order on one measure, chosen from the list. A judge with fewer than five rulings behind the
// figure is listed after the ranked judges, in outline. A row picks that judge for the whole page.
function moRankCalc(all, sel, M) {
  const S = state.stats; const k = M.rank || 'granted'; const noun = moNoun(M); const cases = moCases(M);
  const share = k === 'granted' || k === 'any' || k === 'denied'; const needs = share || k === 'days' || k === 'pages';
  const pend = d3.rollup(S.motions.filter((m) => m.kind === M.type && !m.ruled), (v) => v.length, (m) => m.judge);
  const win = moWindow(M); const dj = all.filter((o) => !o.mj);
  const value = (t, years, pending) => (k === 'granted' ? (t.known ? t.granted / t.known : null) : k === 'any' ? (t.known ? (t.granted + t.partial) / t.known : null) : k === 'denied' ? (t.known ? t.denied / t.known : null)
    : k === 'days' ? t.medDays : k === 'n' ? t.n : k === 'rate' ? t.n / years : k === 'pages' ? t.medPages : pending);
  const basisOf = (t) => (share ? t.known : k === 'days' ? t.nDays : k === 'pages' ? t.nPages : t.n);
  const yearsFrom = (start) => Math.max(1 / 12, (daysBetween(start, win[1]) + 1) / 365.25);
  const rows = judgesAlpha().map((j) => {
    const t = S.tally(dj.filter((o) => o.signer === j.code)); const start = later((S.opinions.find((r) => r.code === j.code) || {}).start || win[0], win[0]);
    const off = start > win[1]; const years = yearsFrom(start); const basis = basisOf(t);
    return { code: j.code, name: j.name, t, years, basis, off, val: off ? null : value(t, years, pend.get(j.code) || 0), few: off || (needs && basis < FEW) };
  });
  const tp = S.tally(dj); const pool = { t: tp, val: value(tp, yearsFrom(win[0]), d3.sum(rows, (r) => pend.get(r.code) || 0)), basis: basisOf(tp) };
  const asc = k === 'days';
  const ranked = rows.filter((r) => !r.few && r.val != null).sort((a, b) => (asc ? a.val - b.val : b.val - a.val) || a.name.localeCompare(b.name));
  ranked.forEach((r, i) => { r.rank = i && ranked[i - 1].val === r.val ? ranked[i - 1].rank : i + 1; });
  const rest = rows.filter((r) => r.few || r.val == null);
  const f = (v) => (v == null ? '—' : share ? fmt.pct0(v) : k === 'days' ? dayWord(v) : k === 'rate' ? fmt.d1(v) + ' a year' : k === 'pages' ? fmt.med(v) + (v === 1 ? ' page' : ' pages') : fmt.int(v));
  const nText = (r) => (share ? 'n=' + fmt.int(r.t.known) : k === 'days' ? 'n=' + fmt.int(r.t.nDays) : k === 'pages' ? 'n=' + fmt.int(r.t.nPages) : k === 'rate' ? fmt.int(r.t.n) + ' in ' + fmt.d1(r.years) + ' yr' : '');
  const max = d3.max(ranked.concat(rest), (r) => (share ? 0 : r.val || 0)) || 1;
  const what = { granted: `the share of ${noun}${cases} granted in full`, any: `the share of ${noun}${cases} granted in full or in part`, denied: `the share of ${noun}${cases} denied`,
    days: `median days from filing to a written ruling on ${noun}${cases}`, n: `written rulings on ${noun}${cases}`, rate: `written rulings on ${noun}${cases} per year on the bench`,
    pages: `the median length of a written ruling on ${noun}${cases}`, pending: `${noun} awaiting a ruling on the docket feed` }[k];
  const me = sel.kind === 'dj' ? rows.find((r) => r.code === sel.code) : null; const lo = ranked[asc ? 0 : ranked.length - 1]; const hi = ranked[asc ? ranked.length - 1 : 0];
  const basisIn = (r) => (share || k === 'days' || k === 'pages' ? plural(basisOf(r.t), 'ruling') : k === 'rate' ? nText(r) : '');
  let head = '';
  if (ranked.length >= 2 && me && me.rank) head = `Judge ${me.name} is ${ord(me.rank)} of ${ranked.length} district judges on ${what}${asc ? ', shortest first' : ''}: ${f(me.val)}${basisIn(me) ? ' (' + basisIn(me) + ')' : ''}. The judges run from ${f(lo.val)} to ${f(hi.val)}.`;
  else if (ranked.length >= 2 && me) head = `Judge ${me.name} has fewer than ${FEW} rulings behind this figure. The ${ranked.length} ranked judges run from ${f(lo.val)} to ${f(hi.val)} on ${what}.`;
  else if (ranked.length >= 2) head = `Among the district judges, ${what} runs from ${f(lo.val)} (Judge ${lo.name}${basisIn(lo) ? ', ' + basisIn(lo) : ''}) to ${f(hi.val)} (Judge ${hi.name}${basisIn(hi) ? ', ' + basisIn(hi) : ''}).`;
  return { k, share, needs, win, yearsFrom, ranked, rest, pool, f, nText, max, what, head, basisOf };
}
function drawMoRank(all, sel) {
  const M = state.mo;
  const { k, share, needs, win, yearsFrom, ranked, rest, pool, f, nText, max, what, head } = moRankCalc(all, sel, M);
  const pick = $('mo-rank'); if (!pick.options.length) pick.append(...MO_RANKS.map(([v, l]) => new Option(l, v))); pick.value = k;
  const line = (r, opts = {}) => {
    const on = !opts.pool && sel.kind === 'dj' && sel.code === r.code;
    const bar = share ? (r.t.known ? ocBar(r.t, { labels: true }) : el('span', { className: 'rk-none', textContent: r.off ? 'not on the bench in this period' : 'no rulings with a known outcome' }))
      : (() => { const tr = el('span', { className: 'sb-track' + (r.few ? ' few' : '') }); if (r.val) { const i = el('i'); i.style.width = Math.max(0, Math.min(100, (r.val / max) * 100)) + '%'; tr.append(i); }
        if (!opts.pool && pool.val && k !== 'n' && k !== 'pending') { const b = el('b'); b.style.left = Math.min(100, (pool.val / max) * 100) + '%'; tr.append(b); } return tr; })();
    const row = el(opts.pool ? 'div' : 'a', { className: 'rk-row' + (on ? ' on' : '') + (r.few ? ' few' : '') + (opts.pool ? ' pool' : '') },
      el('span', { className: 'rk-n', textContent: opts.pool ? '' : r.rank ? String(r.rank) : '—' }), el('span', { className: 'rk-name', textContent: opts.pool ? 'All district judges' : r.name }),
      el('span', { className: 'rk-bar' }, bar), el('span', { className: 'rk-v' }, el('b', { textContent: f(r.val) }), nText(r) ? el('small', { textContent: nText(r) }) : null));
    if (!opts.pool) { row.href = moHref({ who: on ? '' : r.code }); if (on) row.setAttribute('aria-current', 'true'); }
    row.dataset.tip = [(opts.pool ? 'All district judges' : 'Judge ' + r.name) + ': ' + f(r.val), cap(what)]
      .concat(nText(r) ? [share ? plural(r.t.known, 'ruling') + ' with a known outcome' : k === 'days' ? plural(r.t.nDays, 'ruling') + ' with a filing date' : k === 'pages' ? plural(r.t.nPages, 'ruling') + ' with a page count' : plural(r.t.n, 'ruling') + ' in ' + fmt.d1(r.years) + ' years'] : [],
        r.few && !r.off && needs ? ['Fewer than ' + FEW + ' rulings behind this figure'] : [], opts.pool ? [] : [on ? 'Click to show all judges' : 'Click to show this judge']).join('\n');
    return row;
  };
  $('mo-rank-list').replaceChildren(line({ ...pool, name: '', years: yearsFrom(win[0]) }, { pool: true }), ...ranked.map((r) => line(r)),
    ...(rest.length && needs ? [el('div', { className: 'rk-sep', textContent: 'Fewer than ' + FEW + ' rulings behind the figure' })] : []), ...rest.map((r) => line(r)));
  { const box = $('mo-rank-list'); clampRows(box, [...box.querySelectorAll(':scope > .rk-row:not(.pool), :scope > .rk-sep')], 'rank', { word: () => 'Show all ' + (ranked.length + rest.length) + ' district judges' }); }
  $('mo-rank-n').textContent = 'rulings each district judge signed';
  if (head) setHead('h-mo-rank', head); else setPlain('h-mo-rank', 'District judges compared');
}

// The same outcomes split along one line: the motion within the kind, the type of case, the year, or who signed.
// A row sets that filter for the whole page.
function drawMoBreak(sel) {
  const S = state.stats; const M = state.mo; const base = moBase(); const noun = MO_NOUN[M.type];
  const mjN = base.filter((o) => o.mcat === M.type && o.mj).length;
  const dims = MO_DIMS.filter(([k]) => (k !== 'sub' || MO_SUBS[M.type]) && (k !== 'signer' || mjN >= FEW) && (k !== 'year' || !state.period));
  const dim = dims.some(([k]) => k === M.by) ? M.by : M.type === 'discovery' && dims.some(([k]) => k === 'signer') ? 'signer' : dims[0][0];
  $('mo-break-tabs').replaceChildren(...dims.map(([k, l]) => { const b = el('button', { type: 'button', textContent: l }); b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', String(k === dim)); b.addEventListener('click', () => remo({ by: k })); return b; }));
  const co = sel.countsOnly; let rows = []; let head = ''; let plain = '';
  const g = (R) => { const t = S.tally(R); return t.known >= FEW ? t : null; }; const p = (t) => fmt.pct0(t.granted / t.known);
  if (dim === 'sub') {
    const U = moFilter(base, M, { sub: true }).filter(sel.test);
    rows = MO_SUBS[M.type].map(([k, label, long]) => ({ k, label, long, R: U.filter((o) => o.subs.includes(k)), on: M.sub === k, href: moHref({ sub: M.sub === k ? '' : k }), countsOnly: co }));
    const two = rows.filter((r) => r.k !== 'expert' && g(r.R)).sort((a, b) => b.R.length - a.R.length).slice(0, 2);
    if (!co && two.length === 2) head = `${sel.Who} granted ${p(g(two[0].R))} of ${two[0].long} in full (${plural(g(two[0].R).known, 'ruling')}) and ${p(g(two[1].R))} of ${two[1].long} (${plural(g(two[1].R).known, 'ruling')}).`;
    plain = 'Rulings on each motion within ' + noun;
  } else if (dim === 'grp') {
    const U = moFilter(base, M, { grp: true }).filter(sel.test);
    rows = CASE_GROUPS.map(([k, label]) => ({ k, label, R: U.filter((o) => o.grp === k), on: M.grp === k, href: moHref({ grp: M.grp === k ? '' : k }), countsOnly: co }))
      .sort((a, b) => (a.k === 'other') - (b.k === 'other') || b.R.length - a.R.length);
    const two = rows.filter((r) => r.k !== 'other' && g(r.R)).slice(0, 2);
    if (!co && two.length === 2) head = `In ${caseNoun[two[0].k]}, ${sel.who} granted ${p(g(two[0].R))} of ${moNoun(M)} in full (${plural(g(two[0].R).known, 'ruling')}); in ${caseNoun[two[1].k]}, ${p(g(two[1].R))} (${plural(g(two[1].R).known, 'ruling')}).`;
    plain = 'Rulings on ' + noun + ' in each type of case';
  } else if (dim === 'year') {
    const U = moFilter(base, M, { span: true }).filter(sel.test); const cur = S.opThrough.slice(0, 4);
    rows = d3.range(+S.since.opinions.slice(0, 4), +cur + 1).map(String).map((y) => ({ y, label: y === cur ? y + ' to ' + fmtShort(S.opThrough) : y, R: U.filter((o) => o.date.slice(0, 4) === y), on: M.span === y, href: moHref({ span: M.span === y ? '' : y }), countsOnly: co }));
    const two = rows.filter((r) => g(r.R)); const a = two[0]; const b = two[two.length - 1];
    if (!co && a && b && a !== b) head = `${sel.Who} granted ${p(g(a.R))} of ${moNoun(M)}${moCases(M)} in full in ${a.y} (${plural(g(a.R).known, 'ruling')}) and ${p(g(b.R))} in ${b.y === cur ? b.y + ' to date' : b.y} (${plural(g(b.R).known, 'ruling')}).`;
    plain = 'Rulings on ' + noun + ' in each year';
  } else {
    const U = moFilter(base, M); const d = U.filter((o) => !o.mj); const mj = U.filter((o) => o.mj); const per = d3.group(mj, (o) => o.mj);
    rows = [{ label: 'District judges', R: d, on: M.who === 'dj', href: moHref({ who: M.who === 'dj' ? '' : 'dj' }) }, { label: 'Magistrate judges', R: mj, on: M.who === 'mj', href: moHref({ who: M.who === 'mj' ? '' : 'mj' }) },
      ...magJudges().filter((j) => per.get(j.code)).map((j) => ({ label: 'Magistrate Judge ' + j.short, R: per.get(j.code), on: M.who === j.code, href: moHref({ who: M.who === j.code ? '' : j.code }), countsOnly: !MAG_SHARES }))];
    if (U.length) head = `Magistrate judges signed ${fmt.int(mj.length)} of the ${fmt.int(U.length)} written rulings on ${moNoun(M)}${moCases(M)}; district judges signed ${fmt.int(d.length)}.`;
    plain = 'Rulings on ' + noun + ' signed by district judges and by magistrate judges';
  }
  if (head) setHead('h-mo-break', head); else setPlain('h-mo-break', cap(plain));
  $('mo-break').replaceChildren(ocRows(rows));
  { const box = $('mo-break').firstChild; if (box) clampRows(box, [...box.querySelectorAll(':scope > .oc-row:not(.head)')], 'break:' + dim); }
}

// The docket now, and what a lawyer filing this kind of motion needs first: the motions of this kind the feed has
// shown and whether a ruling followed, then the judge's submission dates, the deadlines the Local Rules hang on them,
// and the passages of the judge's posted requirements that bear on the motion.
function drawMoNow(sel) {
  const S = state.stats; const M = state.mo; const today = todayIso(); const code = sel.kind === 'dj' ? sel.code : ''; const noun = MO_NOUN[M.type];
  const F = S.motions.filter((m) => m.kind === M.type && (!code || m.judge === code));
  const waiting = F.filter((m) => !m.ruled).sort((a, b) => a.date.localeCompare(b.date)); const past = F.filter((m) => m.past);
  const before = code ? ' before Judge ' + S.names[code] : '';
  const shown = `Since ${fmtDate(S.motionsSince)}, the docket feed has shown ${fmt.int(F.length)} ${F.length === 1 ? noun.replace('motions', 'motion') : noun}${before}`;
  if (F.length) setHead('h-mo-now', waiting.length ? `${shown}: ${fmt.int(waiting.length)} ${waiting.length === 1 ? 'awaits' : 'await'} a ruling, and ${fmt.int(past.length)} ${past.length === 1 ? 'is' : 'are'} under submission.`
    : `${shown}, and ${F.length === 1 ? 'the motion' : 'each'} has a matched ruling.`);
  else setHead('h-mo-now', `The docket feed has not shown ${M.type === 'othermotion' ? 'such motions' : noun}${before} since ${S.motionsSince ? fmtDate(S.motionsSince) : 'the site began reading it'}.`);
  $('mo-now-all').href = hashFor('motions', { mo: { type: 'pending' }, mt: { judge: code, view: 'pending' } });
  const parts = [];
  if (F.length) parts.push(el('div', { className: 'facts' }, fact('Filed', fmt.int(F.length), 'since ' + fmtShort(S.motionsSince)), fact('Ruling found', fmt.int(F.length - waiting.length), 'matched to a later order'),
    fact('Awaiting a ruling', fmt.int(waiting.length), waiting.length ? 'oldest filed ' + fmtShort(waiting[0].date) : 'none right now'), fact('Under submission', fmt.int(past.length), past.length ? 'median ' + dayWord(median(past.map((m) => m.daysPast))) + ' past the date' : 'none right now')));
  if (waiting.length) { const w = el('div', { className: 'scroll mo-now-t' }, motionTable(waiting, !code)); clampRows(w, [...w.querySelectorAll('tbody tr')], 'now', { word: (n) => 'Show all ' + fmt.int(n) + ' awaiting a ruling' }); parts.push(w); }
  if (sel.kind === 'mj' || sel.kind === 'mjs') parts.push(el('p', { className: 'foot-note', textContent: 'The feed names the district judge assigned to the case. These motions are from all cases.' }));
  $('mo-now').replaceChildren(...parts);
  // Filing: the first submission date a motion filed today can be noticed for, and the opposition deadline it sets.
  const J = (state.data.submission_dates || {}).judges || {}; const target = addDays(today, SUBMIT_LEAD_DAYS);
  const first = (c) => ((J[c] || {}).dates || []).find((d) => d >= target) || '';
  const file = [];
  if (code && first(code)) {
    const d = first(code); const r = J[code]; const P = state.pages[code];
    file.push(el('p', { className: 'mo-file-l' }, 'A motion filed today, ' + fmtDate(today) + ', can be noticed for submission before Judge ' + S.names[code] + ' on ', el('b', { textContent: fmtDate(d) }), ' at the earliest. An opposition is then due ',
      el('b', { textContent: fmtDate(addDays(d, -8)) }), '.'));
    file.push(el('p', { className: 'foot-note' }, 'Local Rule 7.2 requires filing at least 15 days before the submission date. Local Rule 7.5 makes an opposition due eight days before that date. Next civil submission dates: '
      + nextSubDates(code, 5).map(fmtShort).join(' · ') + '. ', el('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer', textContent: 'The court\'s list ↗' }), ' controls.'));
    const { hits, re } = P && (P.sections || []).length ? reqPassages(code, [M.type]) : { hits: [] };
    const own = hits.filter((h) => (REQ_TERMS[M.type] || []).some((term) => segText(h.block.s).toLowerCase().includes(term)));
    (own.length ? own : hits).slice(0, 3).forEach((h) => file.push(el('div', { className: 'rq-hit' }, el('small', {}, el('a', { href: hashFor('judge', { judge: code, tab: slug(h.section) }), textContent: 'Judge ' + S.names[code] + ' · ' + h.section })), blockEl(h.block, re))));
    file.push(el('p', { className: 'foot-note' }, el('a', { href: judgeHref(code), textContent: 'Judge ' + S.names[code] + '\'s chambers and requirements →' })));
  } else if (!code && Object.keys(J).length) {
    const list = judgesAlpha().filter((j) => first(j.code));
    file.push(el('p', { className: 'mo-file-l', textContent: 'A motion filed today, ' + fmtDate(today) + ', can be noticed for submission no earlier than these dates. Local Rule 7.2 requires filing at least 15 days before the submission date, and Local Rule 7.5 makes an opposition due eight days before that date.' }));
    const ft = el('div', { className: 'scroll mo-file-t' }, el('table', { className: 't' }, thead(['Judge', 'Section', 'Earliest submission date', 'Opposition due']),
      el('tbody', {}, ...list.map((j) => el('tr', {}, el('td', {}, el('a', { className: 'judge', href: moHref({ who: j.code }), textContent: j.name, title: 'Show this judge' })), el('td', { className: 'mono', textContent: J[j.code].section || '' }),
        el('td', { className: 'mono', textContent: fmtDate(first(j.code)) }), el('td', { className: 'mono', textContent: fmtDate(addDays(first(j.code), -8)) }))))));
    clampRows(ft, [...ft.querySelectorAll('tbody tr')], 'file', { word: (n) => 'Show all ' + n + ' judges' }); file.push(ft);
    file.push(el('p', { className: 'foot-note', textContent: 'Dates come from the list the court posts for each section, read once a day. The court\'s list controls.' }));
  }
  $('mo-file').hidden = !file.length; $('mo-file').replaceChildren(...(file.length ? [el('h3', { textContent: 'Filing dates' }), ...file] : []));
}

// The rulings themselves, for reading: the latest grant, the latest denial, and the longest ruling up top, then the
// list, which the outcome filter and the sort order narrow. The search box looks inside the text of these rulings.
function moReadRows(rows) {
  const M = state.mo;
  const L = rows.filter((o) => !M.oc || (M.oc === 'none' ? !KNOWN.includes(o.oc) : ocMatch(o, M.oc)));
  const s = M.sort || 'new'; const by = (f, dir) => (a, b) => { const x = f(a); const y = f(b); return (x == null) - (y == null) || (x - y) * dir || b.date.localeCompare(a.date); };
  return s === 'long' ? L.slice().sort(by((o) => o.pages, -1)) : s === 'slow' ? L.slice().sort(by((o) => (o.days != null && o.days >= 0 ? o.days : null), -1)) : s === 'fast' ? L.slice().sort(by((o) => (o.days != null && o.days >= 0 ? o.days : null), 1)) : L;
}
// Authorities the rulings cite (data/citations.json, built by scripts/citations.py from the opinion texts). Loaded
// the first time a page needs it. For any set of rulings, each authority's count is the number of those rulings
// that cite it at least once.
let CITES = null; let citesWait = null;

function citesLoad() {
  if (CITES) return Promise.resolve(CITES);
  if (!citesWait) citesWait = fetch('data/citations.json', { cache: 'no-cache' }).then((r) => (r.ok ? r.json() : null)).then((d) => {
    CITES = d && Array.isArray(d.auth) ? { auth: d.auth, ops: new Map(Object.entries(d.ops || {})), n: d.opinions || 0 } : { auth: [], ops: new Map(), n: 0 };
    return CITES;
  }).catch(() => { citesWait = null; return null; });
  return citesWait;
}
// [{ i, n, rulings }], most-cited first; ties go to the newer authority. read: rulings whose text has been read.
function citeCounts(rows) {
  const C = CITES; const by = new Map(); let read = 0;
  rows.forEach((o) => { const ids = C.ops.get(o.case + '|' + o.doc); if (!ids) return; read += 1;
    ids.forEach((i) => { let e = by.get(i); if (!e) by.set(i, (e = { i, n: 0, rulings: [] })); e.n += 1; e.rulings.push(o); }); });
  const list = [...by.values()].sort((a, b) => b.n - a.n || (C.auth[b.i][3] || '').localeCompare(C.auth[a.i][3] || ''));
  return { list, read };
}
const AUTH_SCOTUS = / (?:U\.S\.|S\. Ct\.|L\. Ed\. 2d) /;
const authName = (a) => a[1] || a[0];
const authCite = (a) => { const court = AUTH_SCOTUS.test(' ' + a[0] + ' ') ? '' : a[2]; return a[0] + (court || a[3] ? ' (' + [court, a[3]].filter(Boolean).join(' ') + ')' : ''); };
// CourtListener finds a case by its reporter citation; a Westlaw number is searched as text.
const authHref = (a) => { const m = a[0].match(/^(\d+) (.+) (\d+)$/); return m && !/ WL /.test(a[0]) ? CL + 'c/' + encodeURIComponent(m[2]) + '/' + m[1] + '/' + m[3] + '/' : CL + '?q=' + encodeURIComponent('"' + a[0] + '"'); };
function authRow(e, total, k, max, note = '') {
  const C = CITES; const a = C.auth[e.i];
  const track = el('span', { className: 'sb-track' }); const bar = el('i'); bar.style.width = (e.n / max) * 100 + '%'; track.append(bar);
  const cites = e.rulings.slice().sort((x, y) => y.date.localeCompare(x.date));
  return el('details', { className: 'au-row' },
    el('summary', {}, el('span', { className: 'au-n', textContent: String(k) }),
      el('span', { className: 'au-name' }, el('a', { href: authHref(a), target: '_blank', rel: 'noopener noreferrer', textContent: authName(a), title: 'Open the authority on CourtListener' }), el('small', { textContent: authCite(a) + (note ? ' · ' + note : '') })),
      el('span', { className: 'au-bar' }, track), el('span', { className: 'au-v', textContent: fmt.int(e.n) + ' of ' + fmt.int(total) })),
    el('ul', { className: 'au-list' }, ...cites.slice(0, 10).map((o) => el('li', {}, el('a', { href: opinionLink(o, linkKind(o)), target: '_blank', rel: 'noopener noreferrer', textContent: o.title || o.case }),
      el('small', { textContent: [fmtDate(o.date), signerName(o.signer || o.judge), KNOWN.includes(o.oc) ? OUTCOMES[o.oc] : ''].filter(Boolean).join(' · ') }))),
      cites.length > 10 ? el('li', { className: 'dim', textContent: plural(cites.length - 10, 'more ruling') + ' cite this authority.' }) : null));
}
const AU_NOTE = 'The list counts how many of the rulings cite each authority. The list does not check whether an authority remains good law.';
// The legal standard (added Dec. 22, 2026): an authority cited in at least STD_SHARE of the court's written rulings on
// a kind of motion since Jan. 1, 2022 (STD_MIN rulings read at least) is the standard those rulings recite: Celotex
// and Little v. Liquid Air for Rule 56, Twombly and Iqbal for Rule 12. The lists set those apart in one line, so the
// ranked list starts with the authorities a ruling applies to the motion. STD.all is every kind's standard together.
const STD_SHARE = 0.2; const STD_MIN = 20;
let stdMemo = null;
function citeStandard() {
  const S = state.stats; if (!CITES) return { per: new Map(), all: new Set() };
  if (stdMemo && stdMemo.C === CITES && stdMemo.S === S) return stdMemo;
  const per = new Map(); const all = new Set();
  // Reports and recommendations are a pool of their own (Douglass v. USAA, the standard of review), for the opinion search.
  d3.group(S.allOpinions.filter((o) => (isMotion(o) && o.mcat) || Number(o.rr)), (o) => (Number(o.rr) ? 'rr' : o.mcat)).forEach((R, k) => {
    const { list, read } = citeCounts(R); if (read < STD_MIN) return;
    const n = new Map(list.map((e) => [e.i, e.n])); const set = new Set(list.filter((e) => e.n / read >= STD_SHARE).map((e) => e.i));
    set.forEach((i) => all.add(i)); per.set(k, { set, n, read });
  });
  stdMemo = { C: CITES, S, per, all };
  return stdMemo;
}
// The standard's authorities as one line of links, each with its count in these rulings.
function stdLine(std, read, lead) {
  if (!std.length) return null;
  return el('p', { className: 'au-std' }, el('b', { textContent: lead }), ' ', ...std.flatMap((e, k) => { const a = CITES.auth[e.i];
    return [k ? ' · ' : '', el('a', { href: authHref(a), target: '_blank', rel: 'noopener noreferrer', textContent: authName(a), title: authCite(a) }), ' ' + fmt.int(e.n) + ' of ' + fmt.int(read)]; }));
}
function drawMoCites(rows, sel) {
  const M = state.mo; const box = $('mo-cites'); const noun = moNoun(M); const cases = moCases(M); const kindNoun = MO_NOUN[M.type];
  // One district judge's rulings: a link to the draft of the judge's legal standard for this kind of motion.
  stdSlot($('mo-cites-std'), sel.kind === 'dj' ? sel.code : '', stdKeyForMo(M.type, M.sub));
  if (!rows.length) { setPlain('h-mo-cites', 'Authorities most often cited in these rulings'); box.replaceChildren(el('p', { className: 'cap', textContent: 'No written rulings for this selection.' })); return; }
  if (!CITES) { box.replaceChildren(el('p', { className: 'cap', textContent: 'Reading the citations…' })); citesLoad().then((C) => { if (C && state.page === 'motions' && state.mo === M) drawMoCites(rows, sel); }); return; }
  const { list: every, read } = citeCounts(rows);
  const P = citeStandard().per.get(M.type); const isStd = (e) => !!P && P.set.has(e.i);
  const std = every.filter(isStd); const list = every.filter((e) => !isStd(e));
  const top = list[0]; const whose = sel.who + (/s$/.test(sel.who) ? '\'' : '\'s');
  if (top) setHead('h-mo-cites', `Beyond the legal standard, ${whose} ${fmt.int(read)} written rulings on ${noun}${cases} cite ${authName(CITES.auth[top.i])} most often: ${fmt.int(top.n)} of the ${fmt.int(read)}.`);
  else setPlain('h-mo-cites', 'Authorities most often cited in these rulings');
  // The court-wide share beside each authority shows whether the selection leans on it more than the court does.
  const court = (e) => (P && P.read ? `${pctOf(P.n.get(e.i) || 0, P.read)} of the court's ${fmt.int(P.read)} rulings on ${kindNoun}` : '');
  const open = openSet().has('cites'); const limit = open ? state.moCiteLimit || 15 : 8; const max = top ? top.n : 1;
  const toggle = (on) => () => { const S = openSet(); if (on) S.add('cites'); else { S.delete('cites'); state.moCiteLimit = 15; } drawMoCites(rows, sel); };
  const more = list.length > limit ? el('button', { type: 'button', className: 'drawer-more', textContent: open ? 'Show 15 more' : 'Show the ' + Math.min(15, list.length) + ' most cited', onclick: open ? () => { state.moCiteLimit = limit + 15; drawMoCites(rows, sel); } : toggle(true) }) : null;
  const fewer = open ? el('button', { type: 'button', className: 'drawer-more up', textContent: 'Show fewer', onclick: toggle(false) }) : null;
  box.replaceChildren(...[stdLine(std.slice(0, 8), read, 'The legal standard:'),
    ...(list.length ? [el('div', { className: 'au' }, ...list.slice(0, limit).map((e, k) => authRow(e, read, k + 1, max, court(e))))] : [el('p', { className: 'cap', textContent: 'The texts of these rulings do not cite an authority beyond the legal standard that the site can read.' })]),
    el('div', { className: 'mo-au-more' }, ...[more, fewer].filter(Boolean)),
    el('p', { className: 'foot-note pad', textContent: `${AU_NOTE} The legal standard is each authority cited in at least ${fmt.pct0(STD_SHARE)} of the court's written rulings on ${kindNoun} since ${fmtDate(state.stats.since.opinions)}. The text of ${fmt.int(read)} of the ${plural(rows.length, 'ruling')} has been read. Choose an authority to list the rulings that cite it.` })].filter(Boolean));
}
function remo(patch) { state.moCiteLimit = 15; Object.assign(state.mo, { limit: 15 }, patch); if (state.stats) { renderMotions(); writeHash(); } }

// ------------------------------------------------------------ the page as one answer (redesign, Dec. 19, 2026)
// The page opens on one question, built as a sentence whose brackets are the filters ("Rule 56 motions for partial
// summary judgment, decided by Judge Long in insurance cases, since Jan. 1, 2022"), and three answers to it: how the
// rulings came out, how long they took, and where the judge stands among the district judges. Then the rulings to
// read and the authorities they cite. The comparison of judges, the groups, and
// the docket now sit below, one at a time under tabs, each list at five rows with the rest behind "Show all".
// The page builds this layout from the panels index.html already holds, so the filters, figures, and CSV keep their
// ids; its own styles are assets/motions.css, loaded here so the stamp on this module carries to the sheet.
const MO_CSS = (() => {
  const l = el('link', { rel: 'stylesheet', href: new URL('../motions.css' + new URL(import.meta.url).search, import.meta.url).href });
  cssIn(l); return l;
})();
const SUB_PHRASE = { '12b6': 'for failure to state a claim', juris: 'for lack of jurisdiction', '12c': 'for judgment on the pleadings', plain: 'on a ground the docket entry does not name',
  full: 'for summary judgment', partial: 'for partial summary judgment', expert: 'decided with a motion to exclude an expert',
  compel: 'to compel', quash: 'to quash', protect: 'for a protective order', otherdisc: 'of other kinds' };
const SUB_ANY = { r12: 'on any ground', r56: 'of any scope', discovery: 'of any kind' };
const MO_TABS = [['rank', 'District judges compared'], ['break', 'Rulings by group'], ['now', 'On the docket now']];
const TAB_PANEL = { rank: 'mo-p-rank', break: 'mo-p-break', now: 'mo-p-now' };
const WAIT_SHOWN = [30, 60, 90, 180];
const openSet = () => (state.moOpen || (state.moOpen = new Set()));

// Five rows, then a "Show all" button that opens the rest; a row marked .on (the judge picked) stays in view.
function clampRows(box, rows, key, { keep = 5, word } = {}) {
  const list = rows.filter(Boolean); if (list.length <= keep + 1) return;
  const open = openSet().has(key);
  list.forEach((r, i) => { r.hidden = !open && i >= keep && !r.classList.contains('on'); });
  const b = el('button', { type: 'button', className: 'drawer-more', textContent: open ? 'Show fewer' : word ? word(list.length) : 'Show all ' + fmt.int(list.length) });
  b.setAttribute('aria-expanded', String(open));
  b.addEventListener('click', () => { const S = openSet(); if (S.has(key)) S.delete(key); else S.add(key); renderMotions(); });
  box.append(b);
}

// A <select> that reads as part of the sentence: sized to the option shown.
const measureCtx = document.createElement('canvas').getContext('2d');
function sentSelect(id, options, value, onPick, label) {
  const s = el('select', { className: 'mo-pick', id });
  s.setAttribute('aria-label', label);
  options.forEach((o) => s.append(o.tagName ? o : new Option(o[1], o[0])));
  s.value = value; if (s.value !== value && s.options.length) s.selectedIndex = 0;
  s.addEventListener('change', () => onPick(s.value));
  if (!(window.CSS && CSS.supports('field-sizing', 'content'))) requestAnimationFrame(() => {
    if (!s.isConnected) return; const cs = getComputedStyle(s);
    measureCtx.font = cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
    const t = s.options[s.selectedIndex] ? s.options[s.selectedIndex].text : '';
    s.style.width = Math.ceil(measureCtx.measureText(t).width + parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight) + 4) + 'px';
  });
  return s;
}

let shell = null;
function moShell() {
  if (shell && shell.hero.isConnected) return shell;
  const page = $('page-motions'); const type = $('mo-type');
  const hero = el('section', { className: 'mo-hero', id: 'mo-hero' }); hero.setAttribute('aria-labelledby', 'mo-h1');
  const read = el('section', { className: 'mo-sec', id: 'mo-readx' }); read.setAttribute('aria-labelledby', 'mo-read-h');
  const det = el('section', { className: 'mo-sec', id: 'mo-detail' }); det.setAttribute('aria-labelledby', 'mo-det-h');
  const tb = tabs({ items: MO_TABS, active: state.moTab || 'rank', label: 'Detail of the rulings', onChange: (k) => { state.moTab = k; renderMotions(); } });
  const panes = el('div', { className: 'mo-panes' });
  MO_TABS.forEach(([k]) => { const p = $(TAB_PANEL[k]); p.setAttribute('role', 'tabpanel'); p.setAttribute('aria-labelledby', tb.panelId(k)); panes.append(p); });
  det.append(el('header', { className: 'fd' }, el('div', { className: 'fd-eyebrow' }, el('span', { textContent: 'Detail' })),
    el('h2', { className: 'fd-finding mo-det-h', id: 'mo-det-h', textContent: 'District judges and groups of cases compared' })), tb.el, panes);
  const cites = $('mo-p-cites'); cites.classList.add('mo-cites');
  type.prepend(hero, read, cites, det);
  type.querySelectorAll(':scope > .mo-grid').forEach((g) => { g.hidden = true; });
  const ex = type.querySelector(':scope > details.explain'); if (ex) ex.hidden = true;
  page.classList.add('mo-x');
  shell = { hero, read, det, tb, explain: ex ? ex.querySelector('p').cloneNode(true) : null };
  return shell;
}

// The question, as a sentence: kind of motion, the motion within it, who decided, the type of case, and the period.
function drawMoSentence(sel) {
  const S = state.stats; const M = state.mo; const base = moBase(); const typeRows = base.filter((o) => o.mcat === M.type);
  const kinds = MCATS.map(([k]) => [k, cap(MO_NOUN[k])]);
  const parts = [sentSelect('mo-s-type', kinds, M.type, (v) => remo({ type: v, sub: '', by: '', oc: '', sort: '' }), 'Kind of motion')];
  const subs = MO_SUBS[M.type];
  const seg = (...k) => el('span', { className: 'mo-seg' }, ...k);
  if (subs) parts.push(' ', sentSelect('mo-s-sub', [['', SUB_ANY[M.type]], ...subs.map(([k]) => [k, SUB_PHRASE[k]])], M.sub, (v) => remo({ sub: v }), 'Motion'));
  const mjN = d3.rollup(typeRows.filter((o) => o.mj), (v) => v.length, (o) => o.mj);
  const who = [new Option('any judge', ''), ...(mjN.size ? [new Option('a district judge', 'dj'), new Option('a magistrate judge', 'mj')] : []),
    el('optgroup', { label: 'District judges' }, ...judgesAlpha().map((j) => new Option('Judge ' + j.name, j.code))),
    ...(mjN.size || magOf(M.who) ? [el('optgroup', { label: 'Magistrate judges' }, ...magJudges().filter((j) => mjN.get(j.code) || j.code === M.who).map((j) => new Option('Magistrate Judge ' + j.short + (j.former ? ' (former)' : ''), j.code)))] : [])];
  if (M.who === 'dj' && !mjN.size) who.push(new Option('a district judge', 'dj'));
  if (M.who === 'mj' && !mjN.size) who.push(new Option('a magistrate judge', 'mj'));
  parts.push(', decided by ', seg(sentSelect('mo-s-who', who, M.who, (v) => remo({ who: v }), 'Decided by')));
  const have = new Set(typeRows.map((o) => o.grp));
  parts.push(' ', sentSelect('mo-s-grp', [['', 'in any type of case'], ...(have.has('dwh') ? [['!dwh', 'outside the Deepwater Horizon cases']] : []), ...CASE_GROUPS.filter(([k]) => have.has(k) || k === M.grp).map(([k, , n]) => [k, 'in ' + n])], M.grp, (v) => remo({ grp: v }), 'Type of case'));
  if (state.period) parts.push(', in the last ' + state.period + ' days.');
  else {
    const y0 = +S.since.opinions.slice(0, 4); const y1 = +S.opThrough.slice(0, 4);
    parts.push(', ', seg(sentSelect('mo-s-span', [['', 'since ' + fmtDate(S.since.opinions)], ['12m', 'in the last 12 months'], ...d3.range(y1, y0 - 1, -1).map((y) => [String(y), 'in ' + y])], M.span, (v) => remo({ span: v }), 'Decided'), '.'));
  }
  const clear = M.who || M.sub || M.grp || M.span ? el('a', { className: 'mo-clear', href: hashFor('motions', { mo: { type: M.type, rank: M.rank, by: M.by } }), textContent: 'Clear the choices' }) : null;
  shell.hero.replaceChildren(
    el('div', { className: 'fd-eyebrow mo-eyebrow' }, el('h1', { id: 'mo-h1', textContent: 'Motions' }), el('span', { textContent: 'Written rulings since ' + fmtDate(S.since.opinions) + ', through ' + fmtDate(S.opThrough) }),
      shell.explain ? infoPop([shell.explain.cloneNode(true)], { label: 'What these figures count' }) : null),
    el('p', { className: 'mo-sent' }, ...parts),
    el('div', { className: 'mo-sent-foot' }, clear,
      pendChip(sel),
      el('button', { type: 'button', className: 'mo-csv', textContent: 'Export CSV', onclick: () => downloadCsv('mo') })),
    el('div', { className: 'mo-ans', id: 'mo-ans' }));
  $('page-motions').setAttribute('aria-labelledby', 'mo-h1');
}

// The motions of this kind on the docket feed that await a ruling, before the judge picked; opens the docket-now tab.
function pendChip(sel) {
  const S = state.stats; const M = state.mo; const code = sel.kind === 'dj' ? sel.code : '';
  const n = S.motions.filter((m) => m.kind === M.type && !m.ruled && (!code || m.judge === code)).length;
  const noun = n === 1 ? MO_NOUN[M.type].replace('motions', 'motion') : MO_NOUN[M.type];
  const b = el('button', { type: 'button', className: 'mo-pend' }, el('b', { textContent: fmt.int(n) }), ` ${noun}${code ? ' before Judge ' + S.names[code] : ' on the docket feed'} ${n === 1 ? 'awaits' : 'await'} a ruling`);
  b.title = 'Show them under "On the docket now"';
  b.addEventListener('click', () => { state.moTab = 'now'; renderMotions(); $('mo-detail').scrollIntoView({ block: 'start', behavior: 'smooth' }); });
  return b;
}
// One answer: what it answers, the figure, the line under it, and the body (a bar, a curve, or a strip).
function answer({ k, eyebrow, big, unit, line, body = [], info, few }) {
  return el('article', { className: 'mo-a mo-a-' + k + (few ? ' few' : '') },
    el('div', { className: 'fd-eyebrow' }, el('span', { textContent: eyebrow }), info ? infoPop(info) : null),
    el('div', { className: 'mo-a-big' }, big, unit ? el('small', { textContent: unit }) : null),
    line ? el('p', { className: 'mo-a-line' }, line) : null, ...body);
}

// The comparison under the subject's bar: thinner, in gray, with its share and count.
function baseBar(base, sel) {
  const tb = base ? state.stats.tally(base) : null; if (!tb || tb.known < FEW) return [];
  const b = ocBar(tb, { who: sel.base[0] }); b.classList.add('mo-basebar');
  return [el('div', { className: 'mo-base' }, b, el('span', { textContent: `${sel.base[0]}: ${pctOf(tb.granted, tb.known)} granted in full (${plural(tb.known, 'ruling')})` }))];
}
// One judge's share granted in full by year decided; a year with fewer than five known outcomes is drawn in outline.
function yearBars(rows) {
  const S = state.stats; const by = d3.groups(rows, (o) => o.date.slice(0, 4)).sort((a, b) => a[0].localeCompare(b[0]));
  if (by.length < 2) return null;
  const cols = by.map(([y, R]) => { const t = S.tally(R); const few = t.known < FEW; const v = t.known ? t.granted / t.known : 0;
    const bar = el('i'); bar.style.height = Math.max(2, v * 100) + '%';
    const lab = el('b', { textContent: t.known ? fmt.pct0(v) : '–' }); lab.style.bottom = 'calc(' + Math.max(2, v * 100) + '% + 3px)';
    const c = el('div', { className: 'mo-yr' + (few ? ' few' : '') }, el('span', { className: 'mo-yr-t' }, bar, lab), el('span', { textContent: y }), el('small', { textContent: plural(t.known, 'ruling') }));
    c.dataset.tip = `${y}: granted in full ${t.known ? fmt.pct0(v) : '–'}\n${fmt.int(t.granted)} of ${plural(t.known, 'ruling')} with a known outcome` + (few ? `\nFewer than ${FEW} rulings with a known outcome` : '');
    return c; });
  return el('div', { className: 'mo-years' }, el('div', { className: 'mo-years-h', textContent: 'Granted in full, by year decided' }), el('div', { className: 'mo-yrs' }, ...cols));
}
function ansOdds(rows, base, sel) {
  const M = state.mo; const { head, notes, t } = moOutcomeText(rows, base, sel, M); const noun = moNoun(M);
  const info = [head, 'A ruling belongs to the judge who signed it. "Granted in full" includes a grant with leave to amend, and "denied" includes a denial without prejudice. Outcomes are read from the docket text and the order; each ruling\'s PDF controls.'];
  if (sel.countsOnly) return answer({ k: 'odds', eyebrow: 'Outcome', big: fmt.int(t.n), unit: t.n === 1 ? 'written ruling' : 'written rulings', info,
    line: [`${cap(sel.who)} signed ${plural(t.n, 'written ruling')} on ${noun}${moCases(M)}. For one magistrate judge the page gives counts and the list of rulings. `, el('a', { href: moHref({ who: 'mj' }), textContent: 'All magistrate judges together' })] });
  if (t.known < FEW) return answer({ k: 'odds', eyebrow: 'Outcome', big: fmt.int(t.n), unit: t.n === 1 ? 'written ruling' : 'written rulings', few: true, info, line: head });
  const skip = base && state.stats.tally(base).known >= FEW ? 1 : 0;  // the comparison's sentence is drawn as its bar
  const go = (key) => () => { remo({ oc: M.oc === key ? '' : key }); shell.read.scrollIntoView({ block: 'start', behavior: 'smooth' }); };
  const leg = OC_SEGS.map(([key, label]) => { const b = el('button', { type: 'button', className: 'mo-leg-b' + (M.oc === key ? ' on' : ''), onclick: go(key), title: 'List these rulings below' });
    const sw = el('i'); sw.style.background = `var(${ocVar(key)})`; b.append(sw, label + ' ', el('b', { textContent: fmt.int(t[key]) })); return b; });
  const bar = ocBar(t, { labels: true, min: 0.07, who: sel.Who }); bar.classList.add('tall');
  return answer({ k: 'odds', eyebrow: 'Outcome', big: fmt.pct0(t.granted / t.known), unit: 'granted in full', info,
    line: `${pctOf(t.partial, t.known)} granted in part and ${pctOf(t.denied, t.known)} denied, across ${fmt.int(t.known)} written rulings with a known outcome.`,
    body: [bar, ...baseBar(base, sel), el('div', { className: 'mo-leg' }, ...leg), sel.kind === 'dj' ? yearBars(rows) : null, notes.length > skip ? el('p', { className: 'mo-a-note', textContent: notes.slice(skip).join(' ') }) : null,
      t.n > t.known ? el('p', { className: 'mo-a-note', textContent: `${plural(t.n - t.known, 'ruling')} of ${fmt.int(t.n)} without a known outcome ${t.n - t.known === 1 ? 'is' : 'are'} left out of the shares.` }) : null] });
}

// The share decided within each number of days, as a step line, with the four marks a lawyer plans around.
function waitMini(box, v, vb) {
  const H = 150; const m = { t: 10, r: 10, b: 24, l: 34 };
  const { svg, W } = frame(box, H, 'Share of rulings decided within each number of days after the motion was filed');
  const q = (a, p) => d3.quantileSorted(a, p);
  const x = d3.scaleLinear([0, Math.max(200, q(v, 0.9), vb && vb.length >= FEW ? q(vb, 0.9) : 0)], [m.l, W - m.r]).nice();
  const xMax = x.domain()[1]; const y = d3.scaleLinear([0, 1], [H - m.b, m.t]);
  svg.append('g').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).tickValues([0, 0.5, 1]).tickSize(-(W - m.l - m.r)).tickPadding(6).tickFormat(fmt.pct0)).call(axisStyle);
  svg.append('g').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).tickValues(WAIT_SHOWN.filter((d) => d <= xMax)).tickSize(0).tickPadding(7).tickFormat((d) => d + 'd')).call(axisStyle);
  const path = (a) => { const pts = [[0, 0]]; a.forEach((d, i) => { if (d <= xMax) pts.push([d, (i + 1) / a.length]); }); pts.push([xMax, pts[pts.length - 1][1]]);
    return d3.line().x((p) => x(p[0])).y((p) => y(p[1])).curve(d3.curveStepAfter)(pts); };
  const share = (a, d) => d3.bisectRight(a, d) / a.length;
  WAIT_SHOWN.filter((d) => d <= xMax).forEach((d) => svg.append('line').attr('x1', x(d)).attr('x2', x(d)).attr('y1', m.t).attr('y2', H - m.b).style('stroke', 'var(--line-2)').attr('stroke-dasharray', '2 3'));
  if (vb && vb.length >= FEW) svg.append('path').attr('fill', 'none').style('stroke', 'var(--court)').attr('stroke-width', 1.75).attr('d', path(vb));
  svg.append('path').attr('fill', 'none').style('stroke', 'var(--judge)').attr('stroke-width', 2.5).attr('stroke-linejoin', 'round').attr('d', path(v));
  WAIT_SHOWN.filter((d) => d <= xMax).forEach((d) => svg.append('circle').attr('cx', x(d)).attr('cy', y(share(v, d))).attr('r', 4).style('fill', 'var(--judge)').style('stroke', 'var(--panel)').attr('stroke-width', 2)
    .attr('data-tip', `Within ${d} days: ${fmt.pct0(share(v, d))} (${fmt.int(d3.bisectRight(v, d))} of ${fmt.int(v.length)})` + (vb && vb.length >= FEW ? `\nAll district judges: ${fmt.pct0(share(vb, d))}` : '')));
}
function ansWait(rows, base, sel) {
  const M = state.mo; const dated = rows.filter((o) => o.days != null && o.days >= 0); const v = dated.map((o) => o.days).sort(d3.ascending);
  const vb = base ? base.filter((o) => o.days != null && o.days >= 0).map((o) => o.days).sort(d3.ascending) : null;
  if (sel.countsOnly) return answer({ k: 'wait', eyebrow: 'Time from filing to ruling', big: '–', few: true, line: ['Time to ruling is shown for all magistrate judges together. ', el('a', { href: moHref({ who: 'mj' }), textContent: 'All magistrate judges' })] });
  const info = [`A filing date is on file for ${fmt.int(v.length)} of the ${plural(rows.length, 'ruling')}${dated.length ? ', all decided since ' + fmtDate(d3.min(dated, (o) => o.date)) : ''}. The count of days starts when the motion was filed. Local Rule 7.2 sets the submission date at least 15 days after filing.`];
  if (v.length < FEW) return answer({ k: 'wait', eyebrow: 'Time from filing to ruling', big: fmt.int(v.length), unit: v.length === 1 ? 'ruling with a filing date' : 'rulings with a filing date', few: true, info,
    line: v.length ? `A median needs ${FEW}.` : rows.length ? 'A filing date is not on file for these rulings.' : 'No written rulings for this selection.' });
  const { half, cmp } = moTimeText(v, vb, sel, M); const med = d3.quantileSorted(v, 0.5); const share = (a, d) => d3.bisectRight(a, d) / a.length;
  const chart = el('div', { className: 'chart mo-wait-c' });
  const marks = el('div', { className: 'mo-marks' }, ...WAIT_SHOWN.map((d) => el('div', { className: 'mo-mark' }, el('span', { textContent: 'Within ' + d + ' days' }), el('b', { textContent: fmt.pct0(share(v, d)) }),
    el('small', { textContent: fmt.int(d3.bisectRight(v, d)) + ' of ' + fmt.int(v.length) + (cmp ? ' · all ' + fmt.pct0(share(vb, d)) : '') }))));
  requestAnimationFrame(() => { if (chart.isConnected) waitMini(chart, v, cmp ? vb : null); });
  return answer({ k: 'wait', eyebrow: 'Time from filing to ruling', big: fmt.med(Math.round(med)), unit: Math.round(med) === 1 ? 'day, median' : 'days, median', info,
    line: `The middle half of the rulings took ${half}, across ${plural(v.length, 'ruling')} with a filing date.` + (cmp ? ` The median for all district judges is ${dayWord(d3.quantileSorted(vb, 0.5))}.` : ''),
    body: [chart, cmp ? el('div', { className: 'legend mo-a-legend' }, legendItem('var(--judge)', sel.Who, 'line'), legendItem('var(--court)', sel.base[0], 'line')) : null, marks] });
}

function ansPlace(all, sel) {
  const M = state.mo; const R = moRankCalc(all, sel, M); const { k, ranked, rest, f, share } = R;
  const pick = sentSelect('mo-a-rank', MO_RANKS, k, (v) => remo({ rank: v === 'granted' ? '' : v }), 'Measure');
  pick.classList.add('mo-pick-sm');
  const pts = ranked.concat(rest).filter((r) => r.val != null).map((r) => ({ code: r.code, name: 'Judge ' + r.name, v: r.val, few: r.few }));
  const me = sel.kind === 'dj' ? ranked.concat(rest).find((r) => r.code === sel.code) : null;
  const strip = stripChart(pts, { subject: me ? me.code : '', fmt: f, label: '', lowFirst: k === 'days' });
  const short = (x) => (share ? fmt.pct0(x) : k === 'rate' || k === 'pages' || k === 'days' ? fmt.med(Math.round(x * 10) / 10) : fmt.int(x));
  const lo = ranked[k === 'days' ? 0 : ranked.length - 1]; const hi = ranked[k === 'days' ? ranked.length - 1 : 0];
  const unitOf = { days: 'days', pages: 'pages', rate: 'a year', n: 'rulings', pending: 'motions' }[k] || '';
  const body = [el('div', { className: 'mo-a-measure' }, 'Measure: ', pick), strip];
  if (sel.kind !== 'dj') body.push(el('p', { className: 'mo-a-note', textContent: sel.kind === 'all' || sel.kind === 'djs' ? 'Choose a judge in the sentence above to place that judge among the district judges.' : 'The comparison covers the district judges.' }));
  const basisOf = (r) => (share || k === 'days' || k === 'pages' ? plural(R.basisOf(r.t), 'ruling') : k === 'rate' ? fmt.int(r.t.n) + ' in ' + fmt.d1(r.years) + ' years' : '');
  const ends = ranked.length >= 2 ? [el('dl', { className: 'mo-ends' }, ...[[k === 'days' ? 'Shortest' : 'Highest', ranked[0]], [k === 'days' ? 'Longest' : 'Lowest', ranked[ranked.length - 1]]].map(([w, r]) =>
    el('div', {}, el('dt', { textContent: w }), el('dd', {}, el('a', { href: moHref({ who: r.code }), textContent: 'Judge ' + r.name }), ' ' + f(r.val) + (basisOf(r) ? ' · ' + basisOf(r) : '')))))] : [];
  const info = ['The comparison counts the rulings each district judge signed. A figure resting on fewer than ' + FEW + ' rulings is drawn in outline and is not placed. Judges with the same figure share a place.'];
  if (me && me.rank) return answer({ k: 'place', eyebrow: 'Place among the district judges', big: ord(me.rank), unit: ({ days: 'fastest', pages: 'longest', n: 'most', rate: 'most', pending: 'most' }[k] || 'highest') + ' of ' + ranked.length + ' judges', info,
    line: `${cap(R.what)}: ${f(me.val)} for Judge ${me.name}${basisOf(me) ? ' (' + basisOf(me) + ')' : ''}. The ${ranked.length} judges run from ${f(lo.val)} to ${f(hi.val)}${k === 'days' ? ', and the place counts the shortest first' : ''}.`, body: body.concat(ends) });
  if (me) return answer({ k: 'place', eyebrow: 'Place among the district judges', big: '–', few: true, info, line: `Judge ${me.name} has fewer than ${FEW} rulings behind this figure, so the judge is not placed.`, body: body.concat(ends) });
  if (ranked.length < 2) return answer({ k: 'place', eyebrow: 'Place among the district judges', big: '–', few: true, info, line: 'Fewer than two district judges have enough rulings to compare.', body });
  return answer({ k: 'place', eyebrow: 'Place among the district judges', big: short(lo.val) + '–' + short(hi.val), unit: unitOf, info, line: R.head, body: body.concat(ends) });
}

// The rulings to read: the latest grant, the latest denial, and the longest ruling, then every ruling in a drawer.
// A case name that opens the ruling and carries the case's hover card.
function caseTitle(cls, o, href) {
  const a = el('a', { className: cls, href, target: '_blank', rel: 'noopener noreferrer', textContent: o.title || o.case });
  a.dataset.chip = 'case'; a.dataset.id = o.case; return a;
}
function pickCard(kicker, o, sel) {
  if (!o) return null;
  const href = opinionLink(o, linkKind(o));
  return el('article', { className: 'mo-r' },
    el('div', { className: 'mo-r-k' }, el('span', { textContent: kicker }), outcomePill(o)),
    caseTitle('mo-r-t', o, href),
    el('p', { className: 'mo-r-e', textContent: (o.event || '').length > 150 ? o.event.slice(0, 148) + '…' : o.event || '' }),
    el('div', { className: 'mo-r-m' }, el('span', { textContent: fmtDate(o.date) }), sel.code ? null : signerHref(o.signer) ? chip(o.mj ? 'magistrate' : 'judge', { id: o.signer, label: signerName(o.signer), href: signerHref(o.signer) }) : el('span', { textContent: signerName(o.signer) }),
      o.pages ? el('span', { textContent: plural(o.pages, 'page') }) : null, o.days != null && o.days >= 0 ? el('span', { textContent: dayWord(o.days) + ' from filing' }) : null),
    el('div', { className: 'mo-r-go' }, chip('case', { id: o.case, label: o.case, href: caseHref(o.case), note: 'doc ' + o.doc }), el('a', { href, target: '_blank', rel: 'noopener noreferrer', textContent: 'Read the ruling ↗' })));
}
function readRow(o, sel) {
  return el('li', { className: 'mo-li' }, el('span', { className: 'mo-li-d mono', textContent: fmtShort(o.date) + (o.date.slice(0, 4) !== todayIso().slice(0, 4) ? ', ' + o.date.slice(0, 4) : '') }),
    el('span', { className: 'mo-li-t' }, caseTitle('', o, opinionLink(o, linkKind(o))), el('small', { textContent: o.event || '' })),
    el('span', { className: 'mo-li-j' }, sel.code ? '' : (o.mj ? 'MJ ' : '') + (state.stats.names[o.signer] || (magOf(o.signer) || {}).short || o.signer)),
    el('span', { className: 'mo-li-o' }, outcomePill(o)),
    el('span', { className: 'mo-li-n mono', textContent: [o.pages ? o.pages + ' pp.' : '', o.days != null && o.days >= 0 ? o.days + ' days' : ''].filter(Boolean).join(' · ') }));
}
function drawMoReadX(rows, sel) {
  const M = state.mo; const noun = moNoun(M); const L = moReadRows(rows);
  const paged = rows.filter((o) => o.pages); const longest = paged.length ? paged.reduce((a, o) => (o.pages > a.pages ? o : a)) : null;
  const picks = [pickCard('Latest grant', rows.find((o) => family(o.oc) === 'granted'), sel), pickCard('Latest denial', rows.find((o) => family(o.oc) === 'denied'), sel),
    pickCard('Longest ruling', longest, sel)].filter(Boolean);
  const latest = rows[0];
  const head = latest ? `The latest of ${fmt.int(rows.length)} written rulings on ${noun}${moCases(M)}${sel.by} came on ${fmtDate(latest.date)}.` : `The record on file does not show a written ruling${sel.by} on ${noun}${moCases(M)} in this period.`;
  const oc = sentSelect('mo-x-oc', MO_OCS, M.oc, (v) => remo({ oc: v }), 'Outcome'); const so = sentSelect('mo-x-sort', MO_SORTS, M.sort || 'new', (v) => remo({ sort: v === 'new' ? '' : v }), 'Order');
  [oc, so].forEach((s) => s.classList.add('mo-pick-sm'));
  const preset = { type: M.type, judge: sel.kind === 'dj' ? sel.code : '', by: sel.kind === 'dj' || sel.kind === 'djs' ? 'dj' : sel.kind === 'mjs' ? 'mj' : '', oc: M.oc === 'none' ? '' : M.oc };
  const q = el('input', { type: 'search', className: 'mo-q', placeholder: 'Search the text of these rulings', autocomplete: 'off', spellcheck: false }); q.setAttribute('aria-label', 'Search the text of these rulings');
  q.addEventListener('keydown', (e) => { if (e.key === 'Enter' && q.value.trim()) location.hash = findHref({ ...preset, text: q.value.trim() }); });
  const CAP = 300; const items = L.slice(0, CAP).map((o) => readRow(o, sel));
  const list = items.length ? drawer(items, { more: (n) => 'Show ' + (L.length > CAP ? fmt.int(n) + ' of ' + fmt.int(L.length) : 'all ' + fmt.int(n)) }) : el('p', { className: 'empty', textContent: 'No rulings match.' });
  shell.read.replaceChildren(
    el('header', { className: 'fd' }, el('div', { className: 'fd-eyebrow' }, el('span', { textContent: 'Rulings to read' })), el('h2', { className: 'fd-finding', id: 'mo-read-h', textContent: head })),
    picks.length ? el('div', { className: 'mo-picks-x' }, ...picks) : null,
    rows.length ? el('div', { className: 'mo-list' },
      el('div', { className: 'mo-list-bar' }, el('span', { className: 'mo-list-n', textContent: (M.oc ? fmt.int(L.length) + ' of ' : '') + plural(rows.length, 'ruling') }), 'Show ', oc, ', ', so,
        sel.kind === 'mj' ? null : q, el('a', { className: 'more-link', href: findHref(preset), textContent: 'Open in the opinion search →' })), list) : null);
}

// ------------------------------------------------------------ motions awaiting a ruling, in the page's language
// The same sentence (kind, judge, and which motions), one finding, the days each motion has waited against the
// median time to a ruling on that kind of motion, then the motions, oldest first, five at a time. The earlier
// figures (counts, the three charts, the table by judge) follow below. The kind is kept for the visit only.
const MT_VIEWS = [['pending', 'awaiting a ruling'], ['past', 'under submission without a ruling found'], ['all', 'on the docket feed']];
const PEND_KINDS = [['', 'Motions of every kind'], ['contested', 'Contested motions'], ...MCATS.map(([k]) => [k, cap(MO_NOUN[k])]), ['procedural', 'Scheduling and procedural motions']];
let pend = null;
function pendShell() {
  if (pend && pend.hero.isConnected) return pend;
  const box = $('mo-pending');
  const hero = el('section', { className: 'mo-hero', id: 'mo-pend-hero' }); hero.setAttribute('aria-labelledby', 'mo-pend-h1');
  const list = el('section', { className: 'mo-sec', id: 'mo-pend-list' });
  const det = el('header', { className: 'fd mo-pend-det' }, el('div', { className: 'fd-eyebrow' }, el('span', { textContent: 'Detail' })), el('h2', { className: 'fd-finding', textContent: 'Contested motions before each district judge' }));
  box.prepend(hero, list, det);
  pend = { hero, list };
  return pend;
}
function pendKindNoun(k, n) {
  const noun = k === 'procedural' ? 'scheduling and procedural motions' : k === 'contested' ? 'contested motions' : k ? MO_NOUN[k] : 'civil motions';
  return n === 1 ? noun.replace('motions', 'motion') : noun;
}
function drawPendingX() {
  const S = state.stats; const T = state.mt; pendShell();
  // The kind comes from the address (kind=), so a shared link keeps it; an address without one shows every kind.
  const hk = new URLSearchParams(location.hash.split('?')[1] || '').get('kind') || '';
  state.mtKind = PEND_KINDS.some(([k]) => k === hk) ? hk : '';
  const kind = state.mtKind; const code = S.names[T.judge] ? T.judge : '';
  const rerender = () => { writeHash(); renderMotions(); };
  const parts = [sentSelect('mt-s-kind', PEND_KINDS, kind, (v) => { state.mtKind = v; rerender(); }, 'Kind of motion'), ' before ',
    el('span', { className: 'mo-seg' }, sentSelect('mt-s-judge', [['', 'any judge'], ...judgesAlpha().map((j) => [j.code, 'Judge ' + j.name])], code, (v) => { T.judge = v; rerender(); }, 'Judge')), ' ',
    el('span', { className: 'mo-seg' }, sentSelect('mt-s-view', MT_VIEWS, T.view, (v) => { T.view = v; rerender(); }, 'Which motions'), '.')];
  const back = hashFor('motions', { mo: { type: kind && mcatLabel[kind] ? kind : state.moLastType || 'r12', who: code } });
  pend.hero.replaceChildren(
    el('div', { className: 'fd-eyebrow mo-eyebrow' }, el('h1', { id: 'mo-pend-h1', textContent: 'Motions' }), el('span', { textContent: 'Civil motions on the docket feed since ' + fmtDate(S.motionsSince) }),
      infoPop(['A motion counts as ruled on once a later order in the same case names the same type of motion. A motion that was withdrawn or decided by minute entry can still show as awaiting a ruling.', 'A submission date marked "est." is the judge\'s first civil submission date at least 15 days after filing (Local Rule 7.2).', el('p', {}, el('a', { href: 'methodology.html#motions', textContent: 'How we count' }))], { label: 'How motions are matched to rulings' })),
    el('p', { className: 'mo-sent' }, ...parts),
    el('div', { className: 'mo-sent-foot' }, el('a', { className: 'mo-pend', href: back }, 'Written rulings on ' + (kind && mcatLabel[kind] ? MO_NOUN[kind] : 'motions') + (code ? ' by Judge ' + S.names[code] : '') + ' →'),
      el('button', { type: 'button', className: 'mo-csv', textContent: 'Export CSV', onclick: () => downloadCsv('mt') })));
  $('page-motions').setAttribute('aria-labelledby', 'mo-pend-h1');
  // The motions the sentence names.
  const base = S.motions.filter((m) => (!kind || (kind === 'contested' ? contested(m) : m.kind === kind)) && (!code || m.judge === code));
  const q = T.q.trim().toLowerCase();
  const rows = base.filter((m) => (T.view === 'all' || (T.view === 'pending' ? !m.ruled : m.past)) && (!q || (m.case + ' ' + m.title + ' ' + m.event).toLowerCase().includes(q)));
  const today = S.through; const waitOf = (m) => daysBetween(m.date, today);
  const open = rows.filter((m) => !m.ruled).sort((a, b) => a.date.localeCompare(b.date));
  // The reference: the median time to a written ruling on this kind (the judge's own with five or more dated rulings,
  // else all district judges'), else the median for rulings matched on the docket feed.
  let ref = null;
  if (kind && mcatLabel[kind]) {
    const W = moBase().filter((o) => o.mcat === kind && !o.mj && o.days != null && o.days >= 0);
    const own = code ? W.filter((o) => o.signer === code) : [];
    const use = own.length >= FEW ? own : W;
    if (use.length >= FEW) ref = { v: median(use.map((o) => o.days)), n: use.length, who: own.length >= FEW ? `Judge ${S.names[code]}'s median` : 'The median for all district judges', what: 'written rulings on ' + MO_NOUN[kind] };
  }
  if (!ref && kind) { const W = base.filter((m) => m.daysToRule != null && m.daysToRule >= 0); if (W.length >= FEW) ref = { v: median(W.map((m) => m.daysToRule)), n: W.length, who: 'The median', what: 'rulings matched on the docket feed' }; }
  const noun = pendKindNoun(kind, rows.length); const before = code ? ' before Judge ' + S.names[code] : '';
  const longer = ref ? open.filter((m) => waitOf(m) > ref.v).length : 0;
  let head;
  if (!rows.length) head = `The docket feed does not show ${pendKindNoun(kind, 2)}${before} ${MT_VIEWS.find(([k]) => k === T.view)[1]} since ${fmtDate(S.motionsSince)}.`;
  else if (T.view === 'all') head = `Since ${fmtDate(S.motionsSince)}, the docket feed has shown ${fmt.int(rows.length)} ${noun}${before}: ${fmt.int(rows.filter((m) => m.ruled).length)} have a matched ruling, and ${fmt.int(open.length)} await one.`;
  else if (T.view === 'past') head = `${fmt.int(rows.length)} ${noun}${before} ${rows.length === 1 ? 'is' : 'are'} under submission without a ruling found, a median of ${dayWord(median(rows.map((m) => m.daysPast)))} past the submission date.`;
  else head = `${fmt.int(rows.length)} ${noun}${before} ${rows.length === 1 ? 'awaits' : 'await'} a ruling on the docket feed; the oldest was filed ${fmtDate(open[0].date)}.`;
  const sub = ref && open.length ? `${longer ? fmt.int(longer) + ' of the ' + plural(open.length, 'motion') : 'None of the ' + plural(open.length, 'motion')} awaiting a ruling ${longer === 1 ? 'has' : 'have'} waited longer than ${ref.who.replace(/^The /, 'the ')} of ${dayWord(ref.v)} for ${ref.what} (${plural(ref.n, 'ruling')}).` : '';
  const chart = el('div', { className: 'chart mo-pend-c' });
  if (open.length) requestAnimationFrame(() => { if (chart.isConnected) waitDots(chart, open, waitOf, ref); });
  const items = open.length || T.view === 'all' ? (T.view === 'all' ? rows.slice().sort((a, b) => a.date.localeCompare(b.date)) : open).map((m) => pendRow(m, waitOf, !code)) : [];
  const input = el('input', { type: 'search', className: 'mo-q', value: T.q, placeholder: 'Party, case number, or motion', autocomplete: 'off' }); input.setAttribute('aria-label', 'Search these motions');
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { T.q = input.value; rerender(); } });
  input.addEventListener('search', () => { T.q = input.value; rerender(); });
  pend.list.replaceChildren(
    el('header', { className: 'fd' }, el('h2', { className: 'fd-finding', textContent: head }), sub ? el('p', { className: 'fd-sub', textContent: sub }) : null),
    open.length ? el('div', { className: 'mo-pend-chart' }, chart) : null,
    el('div', { className: 'mo-list' }, el('div', { className: 'mo-list-bar' }, el('span', { className: 'mo-list-n', textContent: plural(items.length, 'motion') + (T.view === 'all' ? ', oldest first' : ', longest waiting first') }), input),
      items.length ? drawer(items, { more: (n) => 'Show all ' + fmt.int(n) }) : el('p', { className: 'empty', textContent: 'No motions match.' })));
  drawPending();
}
// One dot per motion awaiting a ruling, by days since filing, with the median time to a ruling as a line.
function waitDots(box, open, waitOf, ref) {
  const H = 132; const m = { t: 26, r: 16, b: 30, l: 12 };
  const { svg, W } = frame(box, H, 'Days each motion has waited since filing' + (ref ? ', against the median time to a ruling' : ''));
  const max = Math.max(d3.max(open, waitOf), ref ? ref.v * 1.15 : 0, 30);
  const x = d3.scaleLinear([0, max], [m.l, W - m.r]).nice();
  svg.append('g').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).ticks(Math.max(3, Math.floor(W / 90))).tickSize(0).tickPadding(8).tickFormat((d) => d + 'd')).call(axisStyle);
  svg.append('line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', H - m.b + 0.5).attr('y2', H - m.b + 0.5).style('stroke', 'var(--line-2)');
  if (ref) {
    const rx = x(ref.v);
    svg.append('line').attr('x1', rx).attr('x2', rx).attr('y1', m.t - 8).attr('y2', H - m.b).style('stroke', 'var(--court)').attr('stroke-dasharray', '3 3').attr('stroke-width', 1.5);
    svg.append('text').attr('class', 'lbl').attr('x', rx + (rx > W - 220 ? -6 : 6)).attr('y', m.t - 12).attr('text-anchor', rx > W - 220 ? 'end' : 'start').text(ref.who + ' ' + dayWord(ref.v));
  }
  const used = new Map(); const r = 4.5; const step = 2 * r + 1; const rowsMax = Math.floor((H - m.b - m.t) / step);
  open.slice().sort((a, b) => waitOf(a) - waitOf(b)).forEach((mo) => {
    const cx = x(waitOf(mo)); const b = Math.round(cx / step); const n = used.get(b) || 0; used.set(b, n + 1);
    const late = ref && waitOf(mo) > ref.v;
    svg.append('a').attr('href', caseHref(mo.case)).append('circle').attr('cx', cx).attr('cy', H - m.b - r - 2 - (n % rowsMax) * step).attr('r', r)
      .style('fill', late ? 'var(--judge)' : 'transparent').style('stroke', 'var(--judge)').attr('stroke-width', 1.5)
      .attr('data-tip', [mo.title || mo.case, mo.event, 'Filed ' + fmtDate(mo.date) + ' · ' + dayWord(waitOf(mo)) + ' ago', mo.submit ? 'Submission ' + fmtDate(mo.submit) + (mo.subEst ? ' (est.)' : '') : '', 'Click to open the case'].filter(Boolean).join('\n'));
  });
}
function pendRow(m, waitOf, withJudge) {
  const S = state.stats; const t = el('a', { href: caseHref(m.case), textContent: m.title || m.case }); t.dataset.chip = 'case'; t.dataset.id = m.case;
  const status = m.ruled ? 'Ruling found ' + fmtShort(m.ruled) : m.past ? 'Under submission' : m.submit ? 'Not yet submitted' : 'Awaiting';
  return el('li', { className: 'mo-li mo-pli' }, el('span', { className: 'mo-li-d mono', textContent: fmtShort(m.date) + (m.date.slice(0, 4) !== todayIso().slice(0, 4) ? ', ' + m.date.slice(0, 4) : '') }),
    el('span', { className: 'mo-li-t' }, t, el('small', { textContent: m.event })),
    el('span', { className: 'mo-li-j' }, withJudge ? (m.judge ? S.names[m.judge] : 'Judge not on file') : ''),
    el('span', { className: 'mo-li-o' }, el('span', { className: 'pill' + (m.past && !m.ruled ? ' warn' : m.ruled ? '' : ' none'), textContent: status })),
    el('span', { className: 'mo-li-n mono', textContent: (m.ruled ? dayWord(m.daysToRule) + ' to ruling' : dayWord(waitOf(m)) + ' waiting') + (m.submit ? ' · sub. ' + fmtShort(m.submit) + (m.subEst ? ' est.' : '') : '') }));
}

function renderMotions() {
  const M = state.mo; const pending = M.type === 'pending';
  if (!pending) moClean();
  const sh = moShell();
  $('mo-type').hidden = pending; $('mo-pending').hidden = !pending;
  if (pending) { document.title = 'Motions awaiting a ruling · EDLA Analyzer'; drawPendingX(); return; }
  state.moLastType = M.type;
  const sel = moSel();
  document.title = cap(MO_NOUN[M.type]) + (sel.code ? ' · ' + sel.Who : '') + ' · EDLA Analyzer';
  drawMoSentence(sel);
  const all = moFilter(moBase(), M); const rows = all.filter(sel.test); const base = sel.base ? all.filter(sel.base[1]) : null;
  $('mo-ans').replaceChildren(ansOdds(rows, base, sel), ansWait(rows, base, sel), ansPlace(all, sel));
  drawMoSplits(M.type);
  drawMoReadX(rows, sel);
  const tab = MO_TABS.some(([k]) => k === state.moTab) ? state.moTab : 'rank'; sh.tb.set(tab);
  MO_TABS.forEach(([k]) => { $(TAB_PANEL[k]).hidden = k !== tab; });
  // Every panel is drawn, so the headings and the CSV stay current; the one shown is drawn at its real width.
  drawMoRank(all, sel);
  drawMoBreak(sel);
  drawMoNow(sel);
  drawMoCites(rows, sel);
}

// Splits on this kind of motion (data/splits.json): questions on which judges of this court have taken different
// positions, each opening its entry on #splits. Hidden when no entry names the kind.
function drawMoSplits(type) {
  const ans = $('mo-ans'); if (!ans) return;
  let box = $('mo-splits');
  if (!box) { box = el('section', { className: 'panel mo-splits', id: 'mo-splits', hidden: true }); ans.after(box); }
  spLoad().then(() => {
    if (state.page !== 'motions' || state.mo.type !== type) return;
    const L = splitsFor({ motion: type }); box.hidden = !L.length; if (!L.length) return;
    box.replaceChildren(el('div', { className: 'ph' }, el('h2', { className: 'finding', textContent: `Judges of this court have taken different positions on ${L.length === 1 ? 'one question that arises' : plural(L.length, 'question') + ' that arise'} on ${MO_NOUN[type] || 'these motions'}` }),
      el('a', { className: 'more-link', href: hashFor('splits', { sp: { ...spEmpty(), motion: type } }), textContent: 'All splits →' })),
      el('div', { className: 'pb' }, el('ul', { className: 'sp-jl' }, ...L.map((e) => el('li', {},
        el('a', { href: hashFor('splits', { sp: { ...spEmpty(), id: e.id } }), textContent: e.issue }),
        el('span', { className: 'sp-jp', textContent: e.status + ' · ' + e.positions.map((p) => p.opinions.length).reduce((a, b) => a + b, 0) + ' opinions' }))))));
  });
}

// ------------------------------------------------------------ motions awaiting a ruling (the Motions page's last tab)
function motionTable(rows, withJudge) {
  const S = state.stats;
  const cols = (withJudge ? ['Judge'] : []).concat(['Case · doc', 'Motion', 'Filed', 'Submission', 'Days past', 'Status', 'Case name']);
  return el('table', { className: 't' }, el('thead', {}, el('tr', {}, ...cols.map((c) => el('th', { textContent: c, className: c === 'Days past' ? 'r' : '' })))),
    el('tbody', {}, ...rows.map((m) => el('tr', {},
      withJudge ? el('td', { className: 'txt' }, m.judge ? el('a', { className: 'judge', href: judgeHref(m.judge), textContent: S.names[m.judge] }) : el('span', { className: 'dim', textContent: 'Not yet known' })) : null,
      el('td', { className: 'txt' }, caseNumLink(m.case, m.doc)),
      el('td', { className: 'ev', textContent: m.event }),
      el('td', { className: 'mono', textContent: fmtMDY(m.date) }),
      el('td', { className: 'mono' + (m.submit && !m.subEst ? '' : ' dim'), textContent: m.submit ? fmtMDY(m.submit) + (m.subEst ? ' est.' : '') : 'not stated',
        title: m.subEst ? 'Estimated: the judge\'s first civil submission date 15 or more days after filing' + (m.subInferred ? ' (date inferred from the section\'s schedule)' : '') : '' }),
      el('td', { className: 'num' + (m.daysPast == null ? ' dim' : ''), textContent: m.daysPast == null ? '—' : fmt.int(m.daysPast) }),
      el('td', { className: 'txt' }, m.ruled ? el('span', { className: 'pill' }, (() => { const i = el('i'); i.style.background = css('--o-partial'); return i; })(), 'Ruling found ' + fmtShort(m.ruled))
        : m.past ? el('span', { className: 'pill warn' }, el('i'), 'Under submission') : el('span', { className: 'pill none', textContent: m.submit ? 'Not yet submitted' : 'Awaiting' })),
      el('td', { className: 'wrap', textContent: m.title })))));
}
function motionRows() {
  const S = state.stats; const M = state.mt; const q = M.q.trim().toLowerCase();
  return S.motions.filter((m) => (!M.judge || m.judge === M.judge) && (M.view === 'all' || (M.view === 'pending' ? !m.ruled : m.past))
    && (!q || (m.case + ' ' + m.title + ' ' + m.event).toLowerCase().includes(q)));
}
// Contested motions by judge (Dec. 22, 2026, in place of the feed's counts by day, by kind, and the kpis): for each
// district judge, the contested motions (every kind but scheduling and procedural) that await a ruling and those under
// submission, how long past the submission date, and the motion waiting longest. A median time to a matched ruling
// was left out: with the feed read since Oct. 18, 2026, only the motions decided quickly have a ruling yet.
// Each count opens the motions behind it.
const contested = (m) => m.kind !== 'procedural';
const pendHref = (judge, view) => hashFor('motions', { mo: { type: 'pending' }, mt: { judge, view, kind: 'contested' } });
function pendJudgeRows() {
  const S = state.stats; const today = S.through; const C = S.motions.filter(contested);
  return [...judgesAlpha().map((j) => ({ code: j.code, name: j.name })), { code: '', name: 'Judge not on file' }].map((j) => {
    const M = C.filter((m) => (m.judge || '') === j.code); const open = M.filter((m) => !m.ruled).sort((a, b) => a.date.localeCompare(b.date) || +a.doc - +b.doc);
    const past = M.filter((m) => m.past);
    return { ...j, filed: M.length, open, past, medPast: past.length ? median(past.map((m) => m.daysPast)) : null, oldest: open[0] || null, oldDays: open[0] ? daysBetween(open[0].date, today) : null };
  }).filter((r) => r.code || r.filed);
}
function drawPending() {
  const S = state.stats; const T = state.mt; const box = $('mj-table');
  const rows = pendJudgeRows().sort((a, b) => !a.code - !b.code || b.past.length - a.past.length || b.open.length - a.open.length || a.name.localeCompare(b.name));
  $('mt-judges-p').hidden = !S.motions.length; if (!S.motions.length) return;
  const named = rows.filter((r) => r.code); const top = named[0]; const nOpen = d3.sum(rows, (r) => r.open.length); const nPast = d3.sum(rows, (r) => r.past.length);
  if (top && top.past.length) setHead('h-mt-judges', `Judge ${top.name} has the most contested motions under submission without a ruling found: ${fmt.int(top.past.length)}, a median of ${dayWord(top.medPast)} past the submission date. Across the court, ${fmt.int(nOpen)} contested motions await a ruling and ${fmt.int(nPast)} are under submission.`);
  else setPlain('h-mt-judges', 'Contested motions awaiting a ruling, by judge');
  const num = (n, href, title) => (n && href ? el('a', { href, textContent: fmt.int(n), title }) : el('span', { className: n ? '' : 'dim', textContent: fmt.int(n) }));
  const th = (t, r) => el('th', { textContent: t, className: r ? 'r' : '' });
  box.replaceChildren(el('thead', {}, el('tr', {}, th('Judge'), th('Filed', 1), th('Ruling found', 1), th('Awaiting a ruling', 1), th('Under submission', 1), th('Median days past submission', 1), th('Waiting longest'))),
    el('tbody', {}, ...rows.map((r) => {
      const o = r.oldest; const t = o ? el('a', { href: caseHref(o.case), textContent: o.title || o.case }) : null; if (t) { t.dataset.chip = 'case'; t.dataset.id = o.case; }
      const tr = el('tr', { className: r.code && r.code === T.judge ? 'on' : '' },
        el('td', { className: 'txt' }, r.code ? el('a', { className: 'judge', href: judgeHref(r.code), textContent: r.name }) : el('span', { className: 'dim', textContent: r.name })),
        el('td', { className: 'num' }, num(r.filed, r.code && pendHref(r.code, 'all'), 'List these motions')),
        el('td', { className: 'num' }, fmt.int(r.filed - r.open.length)),
        el('td', { className: 'num' }, num(r.open.length, r.code && pendHref(r.code, 'pending'), 'List these motions')),
        el('td', { className: 'num' }, num(r.past.length, r.code && pendHref(r.code, 'past'), 'List these motions')),
        el('td', { className: 'num' + (r.medPast == null ? ' dim' : ''), textContent: r.medPast == null ? '—' : fmt.med(r.medPast) }),
        el('td', { className: 'wrap' }, ...(o ? [t, el('small', { className: 'dim', textContent: ' ' + o.event + ' · filed ' + fmtShort(o.date) + ' · ' + dayWord(r.oldDays) })] : [el('span', { className: 'dim', textContent: '—' })])));
      return tr;
    })));
  $('mt-judges-note').textContent = `Contested motions are every kind but scheduling and procedural motions (continuances, extensions, leave to file). A ruling is found when a later order in the same case names the same relief. A count opens the motions behind it. The docket feed has been read since ${fmtDate(S.motionsSince)}, so a motion filed before that date does not appear.`;
  const csvBtn = $('mt-judges-p').querySelector('[data-csv]'); if (csvBtn) { csvBtn.removeAttribute('data-csv'); csvBtn.onclick = () => pendJudgeCsv(); }
}
function pendJudgeCsv() {
  const S = state.stats; const cell = (v) => { let x = v == null ? '' : String(v); if (/^[=+\-@\t\r]/.test(x)) x = "'" + x; return /[",\n\r]/.test(x) ? '"' + x.replace(/"/g, '""') + '"' : x; };
  const lines = [['Judge', 'Contested motions filed', 'Ruling found', 'Awaiting a ruling', 'Under submission', 'Median days past submission', 'Waiting longest: case', 'Waiting longest: doc', 'Waiting longest: motion', 'Waiting longest: filed', 'Days waiting'],
    ...pendJudgeRows().map((r) => [r.name, r.filed, r.filed - r.open.length, r.open.length, r.past.length, r.medPast, r.oldest && r.oldest.case, r.oldest && r.oldest.doc, r.oldest && r.oldest.event, r.oldest && r.oldest.date, r.oldDays])];
  const a = el('a', { href: URL.createObjectURL(new Blob([lines.map((l) => l.map(cell).join(',')).join('\n') + '\n'], { type: 'text/csv' })), download: `edla-contested-motions-by-judge-${S.through}.csv` });
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export { AU_NOTE, CITES, authRow, citeStandard, stdLine, MO_MAIN, MO_NOUN, MO_RANKS, authCite, authHref, authName, caseGroup, caseLabel, caseNoun, citeCounts, citesLoad, moBase, moCases, moClean, moFilter, moNoun, moOutcomeText, moRankCalc, moReadRows, moSel, moTimeText, moWhen, moWindow, motionRows, motionTable, remo, renderMotions, setPlain, signedTag, signerName };
