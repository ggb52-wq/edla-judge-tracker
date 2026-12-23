// ------------------------------------------------------------ judge page: Procedure (Dec. 23, 2026)
// How a district judge handles the procedural questions a lawyer asks before filing: oral argument, leave to amend on a
// Rule 12 dismissal, unopposed and cross-motions for summary judgment, Rule 56(d) requests, motions to exclude experts,
// and the other kinds of motion. Each question is a card: the answer as a sentence with its count and the same figure
// for all district judges, then the breakdown, then the rulings behind each count with the words each rests on.
//
// Sources. Written rulings since Jan. 3, 2022 (data/opinions.json and outcomes.json, through moBase()), read by
// scripts/procedure.py into data/procedure.json `rulings` (what each ruling's own words state). Docket events since
// Oct. 18, 2026 (`events`: requests for oral argument, orders setting a hearing on a motion, the court calendar's oral
// arguments, minute entries of motion hearings held). A ruling a magistrate judge signed is left out of a district
// judge's figures. Definitions: methodology.html#procedure.
import { $, cssIn, CASE_GROUPS, FEW, KNOWN, addDays, cap, el, emptyFinder, family, fmt, fmtDate, hashFor, linkKind, median, opinionLink, outcomePill, placeText, plural, state } from './shared.js';
import { drawer, findingHead, infoPop } from './components.js';
import { moBase } from './motions.js';
import { caseHref } from './cases.js';

cssIn(el('link', { rel: 'stylesheet', href: new URL('../practice.css' + new URL(import.meta.url).search, import.meta.url).href }));
let PROC = null; let procWait = null;
function procLoad() {
  if (PROC) return Promise.resolve(PROC);
  if (!procWait) procWait = fetch('data/procedure.json', { cache: 'no-cache' }).then((r) => (r.ok ? r.json() : null)).then((d) => {
    PROC = d && d.rulings ? d : { rulings: {}, events: [], feed_since: '2026-10-18' };
    return PROC;
  }).catch(() => { procWait = null; return null; });
  return procWait;
}
const pr = (o) => (PROC && PROC.rulings[o.case + '|' + o.doc]) || {};

// ------------------------------------------------------------ the rulings and the filters
const SPANS = () => {
  const y = +state.stats.opThrough.slice(0, 4);
  return [['', 'since 2022'], ['12m', 'in the last 12 months'], ...[y, y - 1, y - 2, y - 3, y - 4].filter((v) => v >= 2022).map((v) => [String(v), 'in ' + v])];
};
const PF = { grp: '', span: '' };
function prRows() {
  const S = state.stats;
  const floor = PF.span === '12m' ? addDays(S.opThrough, -364) : '';
  return moBase().filter((o) => !o.mj && S.names[o.judge] && (!PF.grp || o.grp === PF.grp)
    && (!PF.span || (PF.span === '12m' ? o.date >= floor : o.date.slice(0, 4) === PF.span)));
}
// "1 ruling denies", "7 rulings deny"
const verb = (n, one, many, capital = true) => { const t = plural(n, 'ruling') + ' ' + (n === 1 ? one : many); return capital ? cap(t) : t; };
const share = (a, n) => (n ? fmt.pct0(a / n) : '—');
const granted = (o) => ['granted', 'granted_leave', 'partial'].includes(o.oc);
const pctText = (a, n) => `${fmt.int(a)} of ${fmt.int(n)}${n >= FEW ? ' (' + fmt.pct0(a / n) + ')' : ''}`;
const placeAmong = (code, rows, num, den) => {
  const S = state.stats; const vals = []; let mine = null;
  Object.keys(S.names).forEach((c) => { const R = rows.filter((o) => o.judge === c); const d = R.filter(den).length; if (d < FEW) return;
    const v = R.filter(num).length / d; vals.push(v); if (c === code) mine = v; });
  if (mine == null || vals.length < 3) return '';
  const t = placeText(vals, mine); return t ? t.charAt(0).toLowerCase() + t.slice(1) : '';
};

// ------------------------------------------------------------ evidence: the rulings behind a count
const titleOf = (o) => (o.title || o.case).replace(/\s+/g, ' ').trim();
function rulingItem(o, words) {
  const S = state.stats;
  const head = el('div', { className: 'pr-ev-h' },
    el('span', { className: 'pr-ev-d', textContent: fmtDate(o.date) }),
    el('a', { className: 'pr-ev-t', href: caseHref(o.case), textContent: titleOf(o), title: 'Open the case page' }),
    el('span', { className: 'pr-ev-n', textContent: o.case + ' · doc. ' + o.doc }));
  const kind = linkKind(o);
  const meta = el('div', { className: 'pr-ev-m' },
    el('span', { textContent: (o.event || 'Order').slice(0, 140) }),
    outcomePill(o),
    o.judge !== state.judge && S.names[o.judge] ? el('span', { className: 'pr-ev-j', textContent: 'Judge ' + S.names[o.judge] }) : null,
    el('a', { href: opinionLink(o, kind), target: '_blank', rel: 'noopener noreferrer', textContent: kind === 'pdf' ? 'Ruling (PDF) ↗' : 'Docket entry ↗' }));
  return el('li', { className: 'pr-ev' }, head, meta, words ? el('blockquote', { className: 'pr-q-w', textContent: words }) : null);
}
// A box under a card's table that lists the rulings of the count clicked last.
function evidenceBox() {
  const box = el('div', { className: 'pr-evbox', hidden: true });
  const show = (label, rows, words) => {
    box.hidden = false;
    const list = rows.slice().sort((a, b) => b.date.localeCompare(a.date) || (+b.doc || 0) - (+a.doc || 0));
    box.replaceChildren(el('div', { className: 'pr-evbox-h' }, el('b', { textContent: cap(label) }), el('span', { textContent: ' · ' + plural(list.length, 'ruling') }),
      el('button', { type: 'button', className: 'pr-x', textContent: 'Close', onclick: () => { box.hidden = true; } })),
      list.length ? drawer(list.map((o) => rulingItem(o, words ? words(o) : '')), { tag: 'ol', className: 'pr-evlist', limit: 8 }) : el('p', { className: 'dim', textContent: 'None.' }));
    box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  };
  return { box, show };
}
const countBtn = (n, onClick, title) => (n ? el('button', { type: 'button', className: 'pr-n', textContent: fmt.int(n), title: title || 'List these rulings', onclick: onClick })
  : el('span', { className: 'pr-n zero', textContent: '0' }));

// A breakdown table: one row per class, the judge's count and share, then all district judges'.
function breakdown(name, lines, mine, all, ev, words) {
  const nM = mine.length; const nA = all.length;
  const head = el('thead', {}, el('tr', {}, el('th', { textContent: '' }), el('th', { className: 'r', textContent: 'Judge ' + name }), el('th', { className: 'r', textContent: 'Share' }),
    el('th', { className: 'r', textContent: 'All district judges' }), el('th', { className: 'r', textContent: 'Share' })));
  const body = el('tbody', {}, ...lines.map(([label, test, note]) => {
    const M = mine.filter(test); const A = all.filter(test);
    return el('tr', {}, el('td', { className: 'txt' }, label, note ? el('small', { className: 'dim', textContent: ' ' + note }) : null),
      el('td', { className: 'num' }, countBtn(M.length, () => ev.show(label + ', Judge ' + name, M, words))), el('td', { className: 'num dim', textContent: share(M.length, nM) }),
      el('td', { className: 'num' }, countBtn(A.length, () => ev.show(label + ', all district judges', A, words))), el('td', { className: 'num dim', textContent: share(A.length, nA) }));
  }), el('tr', { className: 'total' }, el('td', { className: 'txt', textContent: 'Rulings counted' }),
    el('td', { className: 'num' }, countBtn(nM, () => ev.show('every ruling counted, Judge ' + name, mine, words))), el('td', {}),
    el('td', { className: 'num', textContent: fmt.int(nA) }), el('td', {})));
  return el('div', { className: 'scroll' }, el('table', { className: 't pr-t' }, head, body));
}
// The judge's share beside every district judge's, as two bars on one scale.
function pairBars(name, a, n, A, N) {
  const row = (label, x, d, cls) => el('div', { className: 'pr-bar ' + cls + (d < FEW ? ' few' : '') },
    el('span', { className: 'pr-bar-l', textContent: label }),
    el('span', { className: 'pr-bar-track' }, el('span', { className: 'pr-bar-fill', style: `width:${d ? Math.max(1.5, 100 * x / d) : 0}%` })),
    el('span', { className: 'pr-bar-v', textContent: d ? fmt.pct0(x / d) + ' · ' + fmt.int(x) + ' of ' + fmt.int(d) : 'none' }));
  return el('div', { className: 'pr-bars' }, row('Judge ' + name, a, n, 'me'), row('All district judges', A, N, 'all'));
}

// A question card: <details> whose summary is the question and the answer, opened for the breakdown and the rulings.
function card(id, question, answer, parts, { open = false, info } = {}) {
  const d = el('details', { className: 'pr-card', id: 'pr-' + id, open });
  d.append(el('summary', {}, el('span', { className: 'pr-qq' }, question, info ? infoPop(info, { label: 'How this is counted' }) : null),
    el('span', { className: 'pr-ans' }, ...[].concat(answer))), el('div', { className: 'pr-body' }, ...parts.filter(Boolean)));
  return d;
}
function kindChips(opts, cur, onPick, label = 'Kind of motion') {
  const g = el('div', { className: 'pr-chips' }, ...opts.map(([k, l]) => { const b = el('button', { type: 'button', className: 'pr-chip' + (k === cur ? ' on' : ''), textContent: l }); b.setAttribute('aria-pressed', String(k === cur)); b.onclick = () => onPick(k); return b; }));
  g.setAttribute('role', 'group'); g.setAttribute('aria-label', label); return g;
}

// ------------------------------------------------------------ oral argument
const OA_LINES = [
  ['States the Court heard oral argument', (o) => (pr(o).oa || [])[0] === 'held'],
  ['Denies a request for argument or finds argument unnecessary', (o) => (pr(o).oa || [])[0] === 'declined'],
  ['Cancels an argument the Court had set', (o) => (pr(o).oa || [])[0] === 'cancelled'],
  ['Dismisses a request for argument as moot', (o) => (pr(o).oa || [])[0] === 'moot'],
  ['States the motion was decided on the briefs', (o) => (pr(o).oa || [])[0] === 'briefs', 'with no request stated'],
  ['Notes a request, outcome not stated', (o) => ['requested', 'set'].includes((pr(o).oa || [])[0])],
  ['Does not mention oral argument', (o) => !pr(o).oa],
];
const OA_KINDS = [['', 'All motions'], ['r56', 'Rule 56'], ['r12', 'Rule 12'], ['other', 'Other motions']];
let oaKind = '';
function oaCard(code, name, rows) {
  const sel = (o) => !oaKind || (oaKind === 'other' ? !['r12', 'r56'].includes(o.mcat) : o.mcat === oaKind);
  const all = rows.filter(sel); const mine = all.filter((o) => o.judge === code);
  const held = (o) => (pr(o).oa || [])[0] === 'held'; const dec = (o) => ['declined', 'moot'].includes((pr(o).oa || [])[0]); const can = (o) => (pr(o).oa || [])[0] === 'cancelled';
  const h = mine.filter(held).length; const H = all.filter(held).length;
  const noun = oaKind === 'r56' ? 'Rule 56 rulings' : oaKind === 'r12' ? 'Rule 12 rulings' : oaKind === 'other' ? 'rulings on other motions' : 'motion rulings';
  const place = placeAmong(code, all, held, () => true);
  const ans = [`Judge ${name}'s written ${noun} state that the Court heard oral argument in ${pctText(h, mine.length)}${place ? ', ' + place : ''}. All district judges' rulings state it in ${pctText(H, all.length)}. `,
    `${verb(mine.filter(dec).length, 'denies', 'deny')} a request for argument or find${mine.filter(dec).length === 1 ? 's' : ''} it unnecessary, and ${verb(mine.filter(can).length, 'cancels', 'cancel', false)} an argument the Court had set.`];
  const ev = evidenceBox();
  const body = el('div', {});
  const redraw = () => { const c = oaCard(code, name, rows); c.open = true; $('pr-oa').replaceWith(c); };
  body.append(kindChips(OA_KINDS, oaKind, (k) => { oaKind = k; redraw(); }), pairBars(name, h, mine.length, H, all.length),
    breakdown(name, OA_LINES, mine, all, ev, (o) => (pr(o).oa || [])[1] || ''), ev.box,
    el('p', { className: 'foot-note', textContent: 'A written ruling that does not mention argument is not counted as a denial. Most judges\u2019 rulings do not say how a motion was submitted, so the share that states argument was heard is a floor, and argument held on a motion decided by a minute entry or a short order is not in these rulings.' }));
  return card('oa', 'Does the judge hear oral argument on motions?', ans, [body], { info: ['Read from the words of each written ruling on a motion that the judge signed since Jan. 3, 2022. A sentence that cites a case or speaks of an appeal or a magistrate judge\u2019s hearing is not read.', el('a', { href: 'methodology.html#procedure-oa', textContent: 'Definitions' })] });
}

// Docket events since Oct. 18, 2026: requests filed, hearings set, the calendar's arguments, hearings held, by case.
const EV_KINDS = [['oa_request', 'Request for oral argument filed'], ['hearing_set', 'Order setting a hearing on a motion'], ['oa_calendar', 'Oral argument or motion hearing on the court\u2019s calendar'],
  ['hearing_held', 'Minute entry: motion hearing held'], ['hearings_ended', 'Hearings terminated']];
function titles() {
  const D = state.data; const T = new Map();
  [...(D.feed || []), ...(D.motions || []), ...(D.orders || []), ...(state.stats.allOpinions || [])].forEach((r) => { if (r.case && r.title && !T.has(r.case)) T.set(r.case, r.title); });
  return T;
}
function docketCard(code, name) {
  const E = (PROC.events || []); const since = PROC.feed_since || '2026-10-18';
  const mine = E.filter((e) => e[3] === code);
  const T = titles();
  const byCase = new Map(); mine.forEach((e) => { if (!byCase.has(e[1])) byCase.set(e[1], []); byCase.get(e[1]).push(e); });
  const reqCases = [...byCase.entries()].filter(([, es]) => es.some((e) => e[4] === 'oa_request'));
  const after = (es, kinds) => { const first = es.filter((e) => e[4] === 'oa_request').map((e) => e[0]).sort()[0]; return es.some((e) => kinds.includes(e[4]) && e[0] >= first); };
  const setAfter = reqCases.filter(([, es]) => after(es, ['hearing_set', 'oa_calendar', 'hearing_held'])).length;
  const heldAfter = reqCases.filter(([, es]) => after(es, ['hearing_held'])).length;
  const n = (k, L = mine) => L.filter((e) => e[4] === k).length;
  const ans = mine.length ? [`Since ${fmtDate(since)}, parties filed ${plural(n('oa_request'), 'request')} for oral argument in ${plural(reqCases.length, 'case')} before Judge ${name}. `,
    reqCases.length ? `In ${fmt.int(setAfter)} of those ${plural(reqCases.length, 'case')} a hearing on a motion was later set or listed on the court's calendar, and in ${plural(heldAfter, 'case')} a motion hearing is recorded as held. ` : '',
    `The court's calendar listed ${plural(n('oa_calendar'), 'oral argument or motion hearing', 'oral arguments or motion hearings')} before Judge ${name}, and the docket shows ${plural(n('hearing_held'), 'minute entry', 'minute entries')} of a motion hearing held.`]
    : [`Since ${fmtDate(since)}, the docket does not show a request for oral argument, a hearing set on a motion, or a motion hearing held before Judge ${name}.`];
  // All judges, one row each: the baseline.
  const S = state.stats; const codes = Object.keys(S.names).sort((a, b) => S.names[a].localeCompare(S.names[b]));
  const head = el('thead', {}, el('tr', {}, el('th', { textContent: 'Judge' }), ...EV_KINDS.slice(0, 4).map(([, l]) => el('th', { className: 'r', textContent: l.replace('Minute entry: ', '').replace(' on the court\u2019s calendar', ' on the calendar') }))));
  const body = el('tbody', {}, ...codes.map((c) => el('tr', { className: c === code ? 'me' : '' }, el('td', { className: 'txt', textContent: S.names[c] }),
    ...EV_KINDS.slice(0, 4).map(([k]) => el('td', { className: 'num', textContent: fmt.int(E.filter((e) => e[3] === c && e[4] === k).length) })))));
  const cases = [...byCase.entries()].sort((a, b) => b[1].map((e) => e[0]).sort().pop().localeCompare(a[1].map((e) => e[0]).sort().pop()));
  const items = cases.map(([cs, es]) => el('li', { className: 'pr-ev' },
    el('div', { className: 'pr-ev-h' }, el('a', { className: 'pr-ev-t', href: caseHref(cs), textContent: T.get(cs) || cs }), el('span', { className: 'pr-ev-n', textContent: cs })),
    el('ol', { className: 'pr-tl' }, ...es.slice().sort((a, b) => a[0].localeCompare(b[0])).map((e) => el('li', {}, el('span', { className: 'pr-ev-d', textContent: fmtDate(e[0]) }),
      el('span', { textContent: (EV_KINDS.find(([k]) => k === e[4]) || ['', e[4]])[1] + (e[2] ? ' (doc. ' + e[2] + ')' : '') + (e[5] ? ' · ' + e[5].trim() : '') }))))));
  return card('oa-docket', 'What does the docket show about argument requests since October 2026?', ans, [
    items.length ? drawer(items, { tag: 'ol', className: 'pr-evlist', limit: 6, more: (k) => 'Show all ' + k + ' cases' }) : null,
    el('h4', { className: 'pr-h4', textContent: 'All district judges since ' + fmtDate(since) }),
    el('div', { className: 'scroll' }, el('table', { className: 't pr-t' }, head, body)),
    el('p', { className: 'foot-note', textContent: 'The court\u2019s feed names each docket entry and does not carry its text, so an entry is tied to its case, not to a motion, and a hearing set later in the case may concern another motion. A request filed before Oct. 18, 2026 is not on file. A hearing held by the magistrate judge is listed under that judge\u2019s case only when the calendar names the district judge.' })],
  { info: ['From the court\u2019s RSS feed (kept since Oct. 18, 2026), the court\u2019s seven-day calendar, and the orders on file. The feed shows each entry\u2019s name only.', el('a', { href: 'methodology.html#procedure-docket', textContent: 'Definitions' })] });
}

// ------------------------------------------------------------ Rule 12: leave to amend, prejudice, renewed motions
function r12Cards(code, name, rows) {
  const all = rows.filter((o) => o.mcat === 'r12' && granted(o)); const mine = all.filter((o) => o.judge === code);
  const R = (o) => pr(o).r12 || {};
  const leave = (o) => o.oc === 'granted_leave' || R(o).leave === 'granted';
  const l = mine.filter(leave).length; const L = all.filter(leave).length;
  const place = placeAmong(code, all, leave, () => true);
  const ev = evidenceBox(); const words = (o) => R(o).q || '';
  const lines = [['Gives leave to amend', leave], ['Denies leave to amend', (o) => !leave(o) && R(o).leave === 'denied'],
    ['Dismisses with prejudice only', (o) => R(o).pj === 'with'], ['Dismisses without prejudice only', (o) => R(o).pj === 'without'],
    ['Dismisses some claims with prejudice and some without', (o) => R(o).pj === 'both'], ['Decree does not state prejudice', (o) => !R(o).pj]];
  const c1 = card('r12-leave', 'When the judge grants a motion to dismiss, does the ruling give leave to amend?',
    [`When Judge ${name} granted a Rule 12 motion in full or in part, the ruling gave leave to amend in ${pctText(l, mine.length)}${place ? ', ' + place : ''}. All district judges gave leave in ${pctText(L, all.length)}. `,
      `Judge ${name}'s rulings dismissed with prejudice only in ${plural(mine.filter((o) => R(o).pj === 'with').length, 'ruling')} and without prejudice only in ${fmt.int(mine.filter((o) => R(o).pj === 'without').length)}.`],
    [pairBars(name, l, mine.length, L, all.length), breakdown(name, lines, mine, all, ev, words), ev.box,
      el('p', { className: 'foot-note', textContent: 'Read from the ruling\u2019s conclusion and decretal sentences. A ruling may give leave in an earlier section, or in a later order, that this reading does not see; a dismissal for lack of jurisdiction is without prejudice by law even where the decree does not say so.' })],
    { info: ['Rule 12 rulings granted in full or in part, signed by the district judge, since Jan. 3, 2022.', el('a', { href: 'methodology.html#procedure-r12', textContent: 'Definitions' })] });

  // Renewed motions: a Rule 12 ruling in a case where an earlier Rule 12 ruling gave leave to amend.
  const r12all = moBase().filter((o) => o.mcat === 'r12' && !o.mj);
  const byCase = new Map(); r12all.forEach((o) => { if (!byCase.has(o.case)) byCase.set(o.case, []); byCase.get(o.case).push(o); });
  const renewedSet = new Set(); const twice = new Set();
  byCase.forEach((L0) => {
    const list = L0.slice().sort((a, b) => a.date.localeCompare(b.date) || (+a.doc - +b.doc)); let gave = 0;
    list.forEach((o) => { if (gave) renewedSet.add(o.case + '|' + o.doc); if (granted(o) && leave(o)) { gave += 1; if (gave >= 2) twice.add(o.case); } });
  });
  const renAll = rows.filter((o) => o.mcat === 'r12' && renewedSet.has(o.case + '|' + o.doc) && KNOWN.includes(o.oc)); const renMine = renAll.filter((o) => o.judge === code);
  const g = (L0, f) => L0.filter((o) => family(o.oc) === f).length;
  const twiceMine = [...twice].filter((cs) => (byCase.get(cs) || []).some((o) => o.judge === code));
  const ev2 = evidenceBox();
  const lines2 = [['Granted in full', (o) => family(o.oc) === 'granted'], ['Granted in part', (o) => o.oc === 'partial'], ['Denied', (o) => family(o.oc) === 'denied'], ['Moot, mixed, or other', (o) => !['granted', 'partial', 'denied'].includes(family(o.oc))]];
  const c2 = card('r12-renewed', 'What happens to a renewed motion to dismiss after amendment?',
    renMine.length ? [`On a Rule 12 motion decided after an earlier Rule 12 ruling in the case gave leave to amend, Judge ${name} granted dismissal in full in ${pctText(g(renMine, 'granted'), renMine.length)}, in part in ${fmt.int(renMine.filter((o) => o.oc === 'partial').length)}, and denied ${fmt.int(g(renMine, 'denied'))}. `,
      `All district judges granted it in full in ${pctText(g(renAll, 'granted'), renAll.length)}. Judge ${name} gave leave to amend two or more times in ${plural(twiceMine.length, 'case')}.`]
      : [`The written rulings do not show a renewed Rule 12 motion before Judge ${name} after an earlier ruling gave leave to amend. All district judges granted such a motion in full in ${pctText(g(renAll, 'granted'), renAll.length)}.`],
    [breakdown(name, lines2, renMine, renAll, ev2, (o) => (pr(o).r12 || {}).q || ''), ev2.box,
      twiceMine.length ? el('p', { className: 'foot-note' }, `Cases in which Judge ${name} gave leave to amend two or more times: `, ...twiceMine.flatMap((cs, i) => [i ? ', ' : '', el('a', { href: caseHref(cs), textContent: cs })]), '.') : null,
      el('p', { className: 'foot-note', textContent: 'A renewed motion is any later Rule 12 ruling in the same case; the ruling that gave leave may have been on another party\u2019s motion.' })]);
  return [c1, c2];
}

// ------------------------------------------------------------ Rule 56: opposition, cross-motions, Rule 56(d), time
function r56Cards(code, name, rows) {
  const all = rows.filter((o) => o.mcat === 'r56' && KNOWN.includes(o.oc)); const mine = all.filter((o) => o.judge === code);
  const un = (o) => !!pr(o).unopposed; const gIn = (L0) => L0.filter((o) => family(o.oc) === 'granted').length;
  const mu = mine.filter(un); const mo = mine.filter((o) => !un(o)); const au = all.filter(un); const ao = all.filter((o) => !un(o));
  const ev = evidenceBox();
  const lines = [['Granted in full', (o) => family(o.oc) === 'granted'], ['Granted in part', (o) => o.oc === 'partial'], ['Denied', (o) => family(o.oc) === 'denied'], ['Moot, mixed, or other', (o) => !['granted', 'partial', 'denied'].includes(family(o.oc))]];
  const tbl = (label, M, A) => [el('h4', { className: 'pr-h4', textContent: label }), breakdown(name, lines, M, A, ev, (o) => pr(o).unopposed || '')];
  const c1 = card('r56-opp', 'How does the judge rule on opposed and unopposed motions for summary judgment?',
    [`Judge ${name} granted in full ${pctText(gIn(mu), mu.length)} Rule 56 motions the ruling states were unopposed, and ${pctText(gIn(mo), mo.length)} of the others. `,
      `All district judges: ${pctText(gIn(au), au.length)} unopposed, ${pctText(gIn(ao), ao.length)} others.`],
    [...tbl('Ruling states the motion was unopposed', mu, au), ...tbl('All other Rule 56 rulings', mo, ao), ev.box,
      el('p', { className: 'foot-note', textContent: 'A ruling counts as unopposed when its opening pages state that the motion is unopposed or that no opposition was filed. A ruling that does not say so is counted with the others, opposed or not. Under Local Rule 7.5 an unopposed motion is not granted by default: the Court still asks whether the movant shows it is entitled to judgment.' })],
    { info: ['Rule 56 rulings with a known outcome, signed by the district judge, since Jan. 3, 2022.', el('a', { href: 'methodology.html#procedure-r56', textContent: 'Definitions' })] });

  const xa = rows.filter((o) => o.mcat === 'r56' && pr(o).cross); const xm = xa.filter((o) => o.judge === code);
  const d56a = rows.filter((o) => o.mcat === 'r56' && pr(o).r56d); const d56m = d56a.filter((o) => o.judge === code);
  const ev2 = evidenceBox(); const ev3 = evidenceBox();
  const c2 = card('r56-cross', 'Cross-motions for summary judgment and Rule 56(d) requests',
    [`Judge ${name} decided cross-motions for summary judgment in ${plural(xm.length, 'written ruling')} (all district judges, ${fmt.int(xa.length)}) and took up a party's Rule 56(d) request for time to take discovery in ${plural(d56m.length, 'ruling')} (all district judges, ${fmt.int(d56a.length)}).`],
    [breakdown(name, lines, xm.filter((o) => KNOWN.includes(o.oc)), xa.filter((o) => KNOWN.includes(o.oc)), ev2, (o) => pr(o).cross || ''), ev2.box,
      el('h4', { className: 'pr-h4', textContent: 'Rulings that take up a Rule 56(d) request' }),
      el('p', {}, countBtn(d56m.length, () => ev3.show('Rule 56(d) requests, Judge ' + name, d56m, (o) => pr(o).r56d || '')), ` before Judge ${name} · `,
        countBtn(d56a.length, () => ev3.show('Rule 56(d) requests, all district judges', d56a, (o) => pr(o).r56d || '')), ' before all district judges'), ev3.box,
      el('p', { className: 'foot-note', textContent: 'The site lists the rulings that take up a Rule 56(d) request and does not count how the Court ruled on it: a Rule 56(d) motion asks the Court to deny or defer the motion for summary judgment, so the words of the request and of the ruling are the same, and an automatic reading was wrong in 12 of 17 rulings checked.' })]);

  const days = (L0) => L0.map((o) => o.days).filter((d) => d != null && d >= 0);
  const dm = days(mine); const da = days(all);
  const fast = (L0, n) => L0.filter((d) => d <= n).length;
  const c3 = dm.length ? card('r56-time', 'How long does the judge take to decide a motion for summary judgment?',
    [`Judge ${name} decided Rule 56 motions a median of ${fmt.med(median(dm))} days after filing (${plural(dm.length, 'ruling')} with a filing date); all district judges, ${fmt.med(median(da))} days (${fmt.int(da.length)}). `,
      `Judge ${name} decided ${pctText(fast(dm, 60), dm.length)} within 60 days and ${pctText(fast(dm, 120), dm.length)} within 120 days.`],
    [el('p', { className: 'foot-note' }, 'Days from the motion\u2019s filing to the written ruling, for rulings whose motion has a filing date on file (written opinions since Sept. 2025, and earlier rulings whose docket text names the motion). ',
      el('a', { href: hashFor('motions', { mo: { type: 'r56', who: code } }), textContent: `Judge ${name} on Rule 56 motions: the time curve and every ruling →` }))]) : null;
  return [c1, c2, c3];
}

// ------------------------------------------------------------ experts
let expField = '';
function expertCard(code, name, rows) {
  const base = rows.filter((o) => o.mcat === 'daubert' && KNOWN.includes(o.oc));
  const fields = new Map(); base.forEach((o) => ((pr(o).expert || {}).fields || []).forEach((f) => fields.set(f, (fields.get(f) || 0) + 1)));
  const sel = (o) => !expField || ((pr(o).expert || {}).fields || []).includes(expField);
  const all = base.filter(sel); const mine = all.filter((o) => o.judge === code);
  const fam = (L0, f) => L0.filter((o) => family(o.oc) === f).length;
  const ev = evidenceBox();
  const lines = [['Excluded the testimony in full', (o) => family(o.oc) === 'granted', 'motion granted'], ['Limited the testimony', (o) => o.oc === 'partial', 'granted in part'],
    ['Denied the motion', (o) => family(o.oc) === 'denied'], ['Moot, mixed, or other', (o) => !['granted', 'partial', 'denied'].includes(family(o.oc))]];
  const fieldWord = expField ? ` on ${expField} experts` : '';
  const ans = [`On motions to exclude or limit expert testimony${fieldWord}, Judge ${name} excluded the testimony in full in ${pctText(fam(mine, 'granted'), mine.length)} written rulings with a known outcome, limited it in ${fmt.int(mine.filter((o) => o.oc === 'partial').length)}, and denied ${fmt.int(fam(mine, 'denied'))}. `,
    `All district judges excluded in full in ${pctText(fam(all, 'granted'), all.length)}.`];
  const redraw = () => { const c = expertCard(code, name, rows); c.open = true; $('pr-exp').replaceWith(c); };
  const opts = [['', 'Any field'], ...[...fields.entries()].sort((a, b) => b[1] - a[1]).map(([f]) => [f, cap(f)])];
  return card('exp', 'Does the judge exclude expert testimony?', ans,
    [kindChips(opts, expField, (k) => { expField = k; redraw(); }, 'Field of the expert'), pairBars(name, fam(mine, 'granted'), mine.length, fam(all, 'granted'), all.length),
      breakdown(name, lines, mine, all, ev, (o) => (pr(o).expert || {}).q || ((pr(o).expert || {}).fields || []).map(cap).join(', ')), ev.box,
      el('p', { className: 'foot-note', textContent: 'Motions whose name asks to exclude or limit an expert or invokes Daubert, decided in a written ruling. The field is read from the words the ruling\u2019s opening pages use for the experts (a ruling can name several); it is a filter for finding rulings, and a ruling on two experts in different fields counts under both. Excluded in full means the motion was granted, which may reach one expert of several.' })],
    { info: ['Rulings with a known outcome, signed by the district judge, since Jan. 3, 2022.', el('a', { href: 'methodology.html#procedure-experts', textContent: 'Definitions' })] });
}

// ------------------------------------------------------------ other motions, one row each
const OTHER = [
  ['remand', 'Motion to remand', (o) => o.mcat === 'remand'],
  ['arbitration', 'Motion to compel arbitration', (o) => o.mcat === 'arbitration'],
  ['reconsideration', 'Motion for reconsideration', (o) => o.mcat === 'reconsideration'],
  ['stay', 'Motion to stay', (o) => o.mcat === 'stay'],
  ['injunction', 'TRO or preliminary injunction', (o) => o.mcat === 'injunction'],
  ['default', 'Default judgment', (o) => o.mcat === 'default'],
  ['fees', 'Attorney\u2019s fees', (o) => o.mcat === 'fees'],
  ['limine', 'Motion in limine', (o) => o.mcat === 'limine'],
  ['discovery', 'Discovery motion', (o) => o.mcat === 'discovery'],
  ['sanctions', 'Sanctions', (o) => /sanction/i.test(o.event || '')],
  ['disqualify', 'Disqualify counsel', (o) => /disqualif/i.test(o.event || '')],
  ['settle', 'Enforce a settlement', (o) => /enforce\w*\s+(?:the\s+|a\s+)?settlement/i.test(o.event || '')],
  ['amend', 'Leave to amend a pleading', (o) => /leave\s+to\s+(?:file\s+(?:an?\s+|its\s+|his\s+|her\s+|their\s+)?)?(?:first\s+|second\s+|third\s+)?amend|amend(?:ed)?\s+(?:complaint|answer|petition|pleading)/i.test(o.event || '')],
];
function otherCard(code, name, rows) {
  const ev = evidenceBox();
  const tr = ([k, label, test]) => {
    const A = rows.filter(test); const M = A.filter((o) => o.judge === code);
    const kn = (L0) => L0.filter((o) => KNOWN.includes(o.oc)); const g = (L0) => L0.filter((o) => family(o.oc) === 'granted');
    const days = (L0) => L0.map((o) => o.days).filter((d) => d != null && d >= 0);
    const dM = days(M); const dA = days(A); const KM = kn(M); const KA = kn(A);
    return el('tr', { className: M.length ? '' : 'dimrow' }, el('td', { className: 'txt', textContent: label }),
      el('td', { className: 'num' }, countBtn(M.length, () => ev.show(label + ', Judge ' + name, M))),
      el('td', { className: 'num' + (KM.length < FEW ? ' dim' : '') }, KM.length ? el('span', {}, countBtn(g(KM).length, () => ev.show(label + ' granted in full, Judge ' + name, g(KM))), ' of ' + fmt.int(KM.length) + (KM.length >= FEW ? ' · ' + fmt.pct0(g(KM).length / KM.length) : '')) : '—'),
      el('td', { className: 'num dim', textContent: KA.length ? fmt.pct0(g(KA).length / KA.length) + ' of ' + fmt.int(KA.length) : '—' }),
      el('td', { className: 'num' + (dM.length < FEW ? ' dim' : ''), textContent: dM.length ? fmt.med(median(dM)) + ' (n=' + dM.length + ')' : '—' }),
      el('td', { className: 'num dim', textContent: dA.length ? fmt.med(median(dA)) : '—' }));
  };
  const cats = OTHER.filter(([, , t]) => rows.some(t));
  const head = el('thead', {}, el('tr', {}, ...['Motion', 'Rulings', 'Granted in full', 'All district judges', 'Median days to ruling', 'All judges'].map((c, i) => el('th', { className: i ? 'r' : '', textContent: c }))));
  const remand = rows.filter(OTHER[0][2]); const rm = remand.filter((o) => o.judge === code);
  const rd = rm.map((o) => o.days).filter((d) => d != null && d >= 0);
  return card('other', 'How does the judge rule on remand, arbitration, reconsideration, and other motions?',
    [`${cats.length} kinds of motion. `, rd.length ? `Judge ${name} decided motions to remand a median of ${fmt.med(median(rd))} days after filing (${plural(rd.length, 'ruling')} with a filing date).` : ''],
    [el('div', { className: 'scroll' }, el('table', { className: 't pr-t' }, head, el('tbody', {}, ...cats.map(tr)))), ev.box,
      el('p', { className: 'foot-note', textContent: 'Written rulings signed by the district judge, by the motion\u2019s name in the docket text. Granted in full counts rulings with a known outcome; a figure on fewer than five is shown as a count. Most of these motions are also decided by short orders that are not written opinions, and those are not counted here.' })]);
}

// ------------------------------------------------------------ "Has the judge granted this relief?"
function reliefBox(code, name) {
  const inp = el('input', { type: 'search', placeholder: 'e.g. "leave to file a surreply", "Rule 35 examination", spoliation' }); inp.setAttribute('aria-label', 'Relief to search for');
  const go = (oc) => { const q = inp.value.trim(); if (!q) { inp.focus(); return; } location.hash = hashFor('opinions', { f: { ...emptyFinder(), judge: code, oc, text: q } }); };
  inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') go('granted'); });
  return el('form', { className: 'pr-relief', onsubmit: (e) => { e.preventDefault(); go('granted'); } },
    el('label', { textContent: `Has Judge ${name} granted the relief you are about to request?` }),
    el('div', { className: 'pr-relief-row' }, inp, el('button', { type: 'submit', className: 'btn', textContent: 'Rulings granted' }),
      el('button', { type: 'button', className: 'btn ghost', textContent: 'Rulings denied', onclick: () => go('denied') })),
    el('small', { className: 'dim', textContent: 'Searches the full text of the judge\u2019s written rulings; put a phrase in quotation marks.' }));
}

// ------------------------------------------------------------ the tab
function drawJudgePractice(code, name) {
  const box = $('j-practice'); if (!box) return;
  if (!PROC) { box.replaceChildren(el('p', { className: 'dim pad', textContent: 'Loading the rulings\u2026' }));
    procLoad().then((d) => { if (d && state.judge === code) drawJudgePractice(code, name); else if (!d) box.replaceChildren(el('p', { className: 'dim pad', textContent: 'The procedure file did not load. Reload the page to try again.' })); }); return; }
  const rows = prRows(); const S = state.stats;
  const mineN = rows.filter((o) => o.judge === code).length;
  const sel = (id, opts, cur, on, label) => { const s = el('select', { id, className: 'mo-pick mo-pick-sm' }, ...opts.map(([k, l]) => new Option(l, k))); s.value = cur; s.setAttribute('aria-label', label); s.onchange = () => on(s.value); return s; };
  const have = new Set(rows.map((o) => o.grp));
  const filters = el('p', { className: 'pr-filt' }, 'Written rulings ', sel('pr-grp', [['', 'in any type of case'], ...CASE_GROUPS.filter(([k]) => have.has(k) || k === PF.grp).map(([k, , n]) => [k, 'in ' + n])], PF.grp, (v) => { PF.grp = v; drawJudgePractice(code, name); }, 'Type of case'),
    ' decided ', sel('pr-span', SPANS(), PF.span, (v) => { PF.span = v; drawJudgePractice(code, name); }, 'Decided'),
    PF.grp || PF.span ? el('button', { type: 'button', className: 'pr-clear', textContent: 'Clear', onclick: () => { PF.grp = ''; PF.span = ''; drawJudgePractice(code, name); } }) : null);
  const first = rows.length ? rows.reduce((m, o) => (o.date < m ? o.date : m), rows[0].date) : S.since.opinions;
  const head = findingHead({ eyebrow: 'Procedure', finding: `How Judge ${name} handles the motions in ${plural(mineN, 'written motion ruling')}${PF.grp ? ' in ' + ((CASE_GROUPS.find(([k]) => k === PF.grp) || [])[2] || '') : ''} since ${fmtDate(first)}, and on the docket since ${fmtDate(PROC.feed_since)}.`,
    sub: 'Each question shows the judge beside all district judges. Open a question for the breakdown; click a count for the rulings and the words each rests on.',
    info: ['The written rulings are the district judge\u2019s own signed opinions on motions; a ruling a magistrate judge signed is left out. The docket section reads entry names from the court\u2019s feed.', el('a', { href: 'methodology.html#procedure', textContent: 'Definitions and limits' })] });
  box.replaceChildren(head, filters, reliefBox(code, name),
    el('h3', { className: 'pr-sec', textContent: 'Oral argument' }), oaCard(code, name, rows), docketCard(code, name),
    el('h3', { className: 'pr-sec', textContent: 'Motions to dismiss' }), ...r12Cards(code, name, rows),
    el('h3', { className: 'pr-sec', textContent: 'Summary judgment' }), ...r56Cards(code, name, rows).filter(Boolean),
    el('h3', { className: 'pr-sec', textContent: 'Expert testimony' }), expertCard(code, name, rows),
    el('h3', { className: 'pr-sec', textContent: 'Other motions' }), otherCard(code, name, rows),
    el('p', { className: 'foot-note pad', textContent: 'Not shown, because the records the site holds do not support it: which side moved (the docket text names it in about a third of Rule 56 rulings), the outcome of a motion decided by a short order or a minute entry (the feed names the entry and not its result), continuances and their length, extensions after a deadline, surreplies and oversized briefs, and hourly rates approved (most fee motions are decided on a magistrate judge\u2019s report).' }));
}

export { drawJudgePractice, procLoad };
