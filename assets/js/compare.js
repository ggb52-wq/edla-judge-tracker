import { $, MCATS, el, findHref, fmt, fmtDate, fmtShort, hashFor, joinAnd, judgeHref, judgesAlpha, legendItem, lineChart, linkKind, magData, median, meritsOf, monthColumns, ocBar, outcomePill, pctOf, plural, sectionOf, setHead, state, utc, zeroCats } from './shared.js';
import { ca5Mix, ca5Rows, ca5Since, judgePlaces } from './home.js';
import { infoPop } from './components.js';
import { caseIndex, topOf } from './judge.js';
import { cjraData, cjraJudge, idbAll, judgmentBar, seriesOf, trialFigures } from './trials.js';
import { nextSubDates, subDates } from './notices.js';
import { magHref, magOf } from './magistrates.js';
import { judgePending, pendingByJudge } from './pending.js';
// ------------------------------------------------------------ page: compare
// The fingerprint for up to four judges (Dec. 19, 2026): one row per measure, every district judge as a gray dot, and
// each judge compared as a lettered marker (A to D). Letters, not colors, tell the judges apart, because no four
// colors stay distinct for every color-blind reader.
const CMP_LETTERS = ['A', 'B', 'C', 'D'];
function drawCmpFingerprint(codes) {
  const S = state.stats; const panel = $('cmp-fp-panel'); panel.hidden = !codes.length; if (!codes.length) return;
  const P = codes.map((c) => judgePlaces(c));
  $('cmp-fp-key').replaceChildren(...codes.map((c, i) => el('span', { className: 'cmp-key' }, el('b', { className: 'cmp-pin', textContent: CMP_LETTERS[i] }), 'Judge ' + S.names[c])));
  $('cmp-fp-i').replaceChildren(infoPop(['Each row places every district judge on one figure; the tick is the median judge. A lettered marker is a judge compared; a marker in outline rests on fewer than 5 rulings. ', el('a', { href: 'methodology.html#fingerprint', textContent: 'Definitions' })]));
  const rows = P[0].map((m, k) => {
    const v = m.rows.filter((r) => r.v != null); const lo = Math.min(0, ...v.map((r) => r.v)); const hi = Math.max(...v.map((r) => r.v), lo + 1e-9);
    const pos = (x) => ((x - lo) / (hi - lo)) * 100;
    const track = el('div', { className: 'jk-track cmp-track' }, el('span', { className: 'jk-base' }));
    const solid = v.filter((r) => !r.few).map((r) => r.v);
    if (solid.length) { const t = el('span', { className: 'jk-med' }); t.style.left = pos(median(solid)) + '%'; t.dataset.tip = 'Median judge: ' + m.fmt(median(solid)); track.append(t); }
    v.filter((r) => !codes.includes(r.code)).forEach((r) => { const a = el('a', { className: 'jk-dot' + (r.few ? ' few' : ''), href: judgeHref(r.code), tabIndex: -1 }); a.style.left = pos(r.v) + '%'; a.dataset.tip = 'Judge ' + r.name + ': ' + m.fmt(r.v); track.append(a); });
    const placed = [];  // markers at the same spot stack upward so each letter stays readable
    codes.forEach((c, i) => { const r = m.rows.find((x) => x.code === c); if (!r || r.v == null) return;
      const a = el('a', { className: 'cmp-pin on' + (r.few ? ' few' : ''), href: judgeHref(c), textContent: CMP_LETTERS[i] }); a.style.left = pos(r.v) + '%';
      const lift = placed.filter((x) => Math.abs(x - pos(r.v)) < 1.6).length; placed.push(pos(r.v)); if (lift) a.style.marginTop = (-9 - 13 * lift) + 'px';
      a.dataset.tip = 'Judge ' + S.names[c] + ': ' + m.fmt(r.v) + (P[i][k].place ? '\n' + P[i][k].place.charAt(0).toUpperCase() + P[i][k].place.slice(1) : ''); track.append(a); });
    const vals = el('span', { className: 'cmp-vals' }, ...codes.map((c, i) => { const q = P[i][k]; return el('span', {}, el('b', { className: 'cmp-pin', textContent: CMP_LETTERS[i] }), el('span', { className: q.value == null ? 'dim' : '', textContent: q.value == null ? 'Too few' : q.text })); }));
    return el('div', { className: 'jk-srow' }, el('span', { className: 'jk-sl', textContent: m.label }), track, vals);
  });
  $('cmp-fp').replaceChildren(el('div', { className: 'jk-stack cmp-stack' }, ...rows));
}
// The latest dispositive rulings each judge signed (Dec. 22, 2026, in place of a chart of opinion lengths): what a
// lawyer reads first to learn how the judge writes on Rule 12 and Rule 56 motions.
const latestOf = (c) => state.stats.recent.filter((o) => o.judge === c && o.merits && !o.mj && !o.rr).sort((a, b) => b.date.localeCompare(a.date));
function latestHead(c) {
  const L = latestOf(c); if (!L.length) return 'The site does not have a dispositive ruling on file for Judge ' + state.stats.names[c] + ' in this period.';
  return `Latest of ${plural(L.length, 'dispositive ruling')}: ${fmtDate(L[0].date)}.`;
}
function latestList(c) {
  const L = latestOf(c).slice(0, 5);
  return el('ol', { className: 'cmp-rl' }, ...L.map((o) => el('li', {},
    el('a', { href: '#case/' + o.case, textContent: o.title || o.case }),
    el('span', { className: 's' }, fmtShort(o.date) + ' · ' + (o.r12 ? 'Rule 12' : o.r56 ? 'Rule 56' : 'After trial') + (o.pages ? ' · ' + plural(o.pages, 'page') : '') + ' ', outcomePill(o) || null,
      linkKind(o) === 'pdf' ? el('a', { href: o.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: ' PDF' }) : null))),
    el('li', {}, el('a', { href: findHref({ judge: c, type: 'merits' }), textContent: 'All dispositive rulings' })));
}
function renderCompare() {
  const S = state.stats; const T = S.totals; const D = state.data; const codes = state.cmp.filter((c) => S.names[c]);
  document.title = 'Compare judges · EDLA Analyzer';
  $('cmp-chips').replaceChildren(...codes.map((c) => el('span', { className: 'fchip' }, 'Judge ' + S.names[c],
    el('a', { href: hashFor('compare', { cmp: codes.filter((x) => x !== c) }), textContent: '×', title: 'Remove', 'aria-label': 'Remove Judge ' + S.names[c] }))));
  const add = $('cmp-add');
  add.replaceChildren(new Option(codes.length >= 4 ? 'Four judges at most' : '+ Add a judge', ''), ...judgesAlpha().filter((j) => !codes.includes(j.code)).map((j) => new Option(j.name, j.code)));
  add.disabled = codes.length >= 4;
  const table = $('cmp-table');
  $('cmp-charts-panel').hidden = !codes.length;
  setHead('h-cmp', codes.length ? `Judges ${joinAnd(codes.map((c) => S.names[c]))} compared.` : '');
  drawCmpFingerprint(codes);
  if (!codes.length) { table.replaceChildren(el('tbody', {}, el('tr', {}, el('td', { className: 'txt dim', textContent: 'Add a judge to begin.' })))); return; }
  const ors = codes.map((c) => S.orders.find((r) => r.code === c)); const ops = codes.map((c) => S.opinions.find((r) => r.code === c));
  const head = el('thead', {}, el('tr', {}, el('th', { textContent: 'Figure' }), ...codes.map((c) => el('th', {}, el('a', { href: judgeHref(c), textContent: 'Judge ' + S.names[c] }))), el('th', { textContent: 'All judges' })));
  const body = el('tbody');
  const grp = (label) => body.append(el('tr', { className: 'grp' }, el('td', { colSpan: codes.length + 2, textContent: label })));
  const row = (label, f, all, tip) => body.append(el('tr', {}, el('td', { textContent: label, title: tip || '' }), ...codes.map((c, i) => { const v = f(i); return el('td', { className: 'num' }, v); }), el('td', { className: 'num dim' }, all)));
  const medAll = (get, f = fmt.med) => f(median(S.opinions.map((r) => get(r.code)))) + ' (median)';
  const dim = (t) => el('span', { className: 'dim', textContent: t });
  grp('Volume, ' + (state.period ? 'last ' + state.period + ' days' : 'all data'));
  row('Civil orders', (i) => fmt.int(ors[i].orders), fmt.int(T.medOrders) + ' (median)');
  row('Orders per working day', (i) => fmt.d1(ors[i].per_day), fmt.d1(T.medPerDay) + ' (median)');
  row('Written opinions', (i) => fmt.int(ops[i].total), fmt.med(T.medTotal) + ' (median)');
  row('Written opinions per week', (i) => fmt.d2(ops[i].per_week), fmt.d2(T.medPerWeek) + ' (median)', 'Excluding magistrate R&Rs');
  row('Dispositive rulings per month', (i) => fmt.d2(ops[i].merits_month), fmt.d2(T.medMerits) + ' (median)', 'Rule 12, Rule 56, and trial rulings per 21 working days');
  row('Orders marked as written opinions', (i) => fmt.pct0(ors[i].written_share), fmt.pct0(T.medWrittenShare) + ' (median)');
  row('Median opinion length', (i) => (ops[i].n_pages ? fmt.med(ops[i].med_pages) + ' pages (n=' + ops[i].n_pages + ')' : 'not yet'), T.medPages ? fmt.med(T.medPages) + ' pages (median)' : '—');
  grp('Granted in full, as a share of rulings with a known outcome');
  const ocCell = (t, who, href) => (t.known ? el('div', { className: 'cv' }, ocBar(t, { who, href }), el('span', { textContent: fmt.pct0(t.granted / t.known) + ' ' }), el('small', { textContent: 'n=' + t.known }))
    : el('span', { className: 'dim', textContent: t.n ? plural(t.n, 'ruling') + ', outcomes not yet read' : 'no rulings' }));
  [['motion', 'All motion rulings'], ...MCATS].filter(([k]) => k === 'motion' || ops.some((o) => o.cats[k].n)).forEach(([k, label]) => {
    const get = (o) => (k === 'motion' ? o.motions : o.cats[k]);
    const pool = k === 'motion' ? S.pooled.motions : S.pooled[k];
    row(label, (i) => ocCell(get(ops[i]), 'Judge ' + S.names[codes[i]], (oc) => findHref({ judge: codes[i], type: k, oc, by: 'dj' })), ocCell(pool, 'All judges'));
  });
  // Time to ruling: the all-motions line as before, then the motion types with a dated ruling for any judge shown.
  grp('Median days from filing to ruling, for written opinions with a filing date');
  const daysCell = (t) => (t.medDays == null ? dim('not yet') : fmt.med(t.medDays) + ' (n=' + t.nDays + ')');
  row('All motions', (i) => daysCell(ops[i].motions), T.medDays == null ? 'not yet' : fmt.med(T.medDays) + ' (median)');
  MCATS.filter(([k]) => k !== 'othermotion' && ops.some((o) => o.cats[k].nDays)).forEach(([k, label]) => {
    const all = S.recent.filter((o) => o.mcat === k && !o.mj && o.days != null && o.days >= 0).map((o) => o.days);
    row(label, (i) => daysCell(ops[i].cats[k]), all.length ? fmt.med(median(all)) + ' (all rulings, n=' + all.length + ')' : '—');
  });
  // The docket now: active cases and the motions the feed has shown.
  const mj = (c) => S.motionsByJudge.find((r) => r.code === c) || { seen: 0, awaiting: 0, past: 0 };
  // Pending civil cases (Dec. 22, 2026, in place of active cases and the report's counts, which read zero for most
  // judges): the count opens the judge's ranked list, and the case with the most of the judge's involvement is named.
  const PB = pendingByJudge(); const pb = (c) => PB.find((r) => r.code === c) || {};
  if ((state.data.pending || {}).as_of) {
    grp('Pending civil cases today');
    row('Pending civil cases', (i) => el('a', { className: 'n', href: judgeHref(codes[i]) + '?view=docket', textContent: fmt.int(pb(codes[i]).n || 0) }), fmt.med(median(PB.map((r) => r.n))) + ' (median)', 'Opens the judge\'s pending cases, ranked by the judge\'s involvement');
    row('With the judge\'s opinion, order, or hearing on file', (i) => { const r = pb(codes[i]); return r.n ? fmt.int(r.acted) + ' (' + pctOf(r.acted, r.n) + ')' : dim('—'); }, fmt.int(d3.sum(PB, (r) => r.acted)) + ' of ' + fmt.int(d3.sum(PB, (r) => r.n)) + ' (all judges)');
    row('Filed more than three years ago', (i) => fmt.int(pb(codes[i]).old3 || 0), fmt.med(median(PB.map((r) => r.old3))) + ' (median)', 'Multidistrict litigation member cases are counted one by one');
    row('Median age, months', (i) => (pb(codes[i]).medAge == null ? dim('—') : fmt.d1(pb(codes[i]).medAge)), fmt.d1(median(PB.filter((r) => r.medAge != null).map((r) => r.medAge))) + ' (median)');
    row('Most involved pending case', (i) => { const t = judgePending(codes[i])[0]; return t && t.score ? el('a', { className: 'n', href: '#case/' + t.case, textContent: (t.title || t.case) + ' (' + plural(t.score, 'point') + ')' }) : dim('—'); }, '', 'Involvement points: written opinion 5, trial day 5, hearing 3, ruling 2, other order 1');
  }
  grp('Motions on the docket now');
  row('Motions awaiting a ruling', (i) => el('a', { className: 'n', href: hashFor('motions', { mt: { judge: codes[i], view: 'pending' } }), textContent: fmt.int(mj(codes[i]).awaiting) + ' of ' + fmt.int(mj(codes[i]).seen) }),
    medAll((c) => mj(c).awaiting), 'Civil motions seen in the feed' + (S.motionsSince ? ' since ' + fmtShort(S.motionsSince) : '') + ' with no later order matched to them');
  row('Under submission, no ruling found', (i) => el('a', { className: 'n', href: hashFor('motions', { mt: { judge: codes[i], view: 'past' } }), textContent: fmt.int(mj(codes[i]).past) }), fmt.int(d3.sum(S.opinions, (r) => mj(r.code).past)) + ' (all judges)', 'Submission dates are estimates where the docket text gives none');
  row('Median days under submission', (i) => (mj(codes[i]).past ? fmt.med(mj(codes[i]).med_past) + ' (n=' + mj(codes[i]).past + ')' : dim('—')), '', 'Days since the submission date, for motions past it with no ruling found');
  const cj = cjraData();
  if (cj.period) {
    const cjOf = (c) => cjraJudge(c) || {};
    row('Reported pending over six months, ' + fmtShort(cj.period), (i) => fmt.int(cjOf(codes[i]).motions || 0), fmt.int(d3.sum(S.opinions, (r) => cjOf(r.code).motions || 0)) + ' (all judges)', 'Civil Justice Reform Act report, Table 8; the list is on the judge\'s page');
  }
  // Trials in closed cases (the Federal Judicial Center's file).
  const allTr = idbAll().filter((r) => r.trial); const trs = codes.map((c) => allTr.filter((r) => r.judge === c));
  if (allTr.length) {
    grp('Trials in cases closed since 2020');
    const mix = (T0) => fmt.int(T0.length) + (T0.length ? ' (' + fmt.int(T0.filter((r) => seriesOf(r) === 'jury').length) + ' jury · ' + fmt.int(T0.filter((r) => seriesOf(r) === 'bench').length) + ' bench)' : '');
    row('Trials', (i) => el('a', { className: 'n', href: hashFor('trials', { tr: { q: '', judge: codes[i], view: 'closed' } }), textContent: mix(trs[i]) }), mix(allTr));
    row('Judgment for', (i) => (trs[i].length ? judgmentBar('Judge ' + S.names[codes[i]], trs[i]) : dim('no trials')), judgmentBar('All judges', allTr));
    const figs = (T0) => trialFigures(T0);
    row('Median months, filing to trial', (i) => { const f = figs(trs[i]); return f.wm.length ? fmt.d1(median(f.wm)) + ' (n=' + f.wm.length + ')' : dim('—'); }, fmt.d1(median(figs(allTr).wm)) + ' (all trials)', 'Original and removed cases');
    row('Median trial length, days', (i) => { const f = figs(trs[i]); return f.lens.length ? fmt.med(median(f.lens)) + ' (n=' + f.lens.length + ')' : dim('—'); }, fmt.med(median(figs(allTr).lens)) + ' (all trials)');
  }
  // Fifth Circuit decisions, by the judge who signed the ruling appealed.
  const c5 = ca5Rows();
  if (c5.length) {
    const mine = (c) => c5.filter((a) => !a.mj && a.signer === c);
    grp('Fifth Circuit decisions on file since ' + fmtDate(ca5Since()));
    row('Appeals decided', (i) => fmt.int(mine(codes[i]).length), fmt.int(c5.length) + ' (all judges)', 'Under the judge who signed the ruling appealed');
    row('Results', (i) => (mine(codes[i]).length ? ca5Mix(mine(codes[i])) : dim('—')), ca5Mix(c5));
  }
  // Cases and chambers.
  const CI = caseIndex(); const dk = (c) => [...(CI.byJudge[c] || [])].map((x) => CI.docket.get(x)).filter(Boolean);
  grp('Cases and chambers');
  row('Most common nature of suit', (i) => { const w = dk(codes[i]).filter((r) => r.nos); if (!w.length) return dim('—'); const [k, n] = topOf(d3.rollup(w, (v) => v.length, (r) => r.nos)); return k + ' (' + pctOf(n, w.length) + ')'; }, '');
  row('Magistrate judge most often referred', (i) => { const w = dk(codes[i]).filter((r) => r.referred); if (!w.length) return dim('—'); const [k, n] = topOf(d3.rollup(w, (v) => v.length, (r) => r.referred));
    const code = (magData().names || {})[k]; const m = code ? magOf(code) : null; const text = (m ? m.short : k) + ' (' + fmt.int(n) + ' of ' + fmt.int(w.length) + ')';
    return m ? el('a', { className: 'n', href: magHref(m.code), textContent: text }) : text; }, '');
  row('Section', (i) => sectionOf(codes[i]) || dim('—'), '');
  row('Civil submission day', (i) => { const r = subDates(codes[i]); return r ? ((r.day || '').replace(/s$/, '') || '—') + (r.time ? ', ' + r.time : '') : dim('—'); }, '');
  row('Next submission dates', (i) => nextSubDates(codes[i], 3).map((d) => d3.utcFormat('%b %-d')(utc(d))).join(' · ') || dim('—'), '');
  row('Posted requirements', (i) => { const n = ((state.pages[codes[i]] || {}).sections || []).length; return n ? el('a', { className: 'n', href: judgeHref(codes[i]), textContent: plural(n, 'tab') }) : dim('Local Rules only'); }, '');
  table.replaceChildren(head, body);

  // Small multiples: one column of charts per judge, each chart on the same scale across the judges shown.
  const weeks = S.weekly; const yW = d3.max(weeks, (w) => d3.max([...codes.map((c) => w[c]), w.median])) || 1;
  const months = S.monthly.slice(-24); const yM = d3.max(months, (m) => d3.max(codes, (c) => d3.sum(Object.values(m.by[c] || {})))) || 1;
  const grid = $('cmp-charts'); grid.style.setProperty('--n', codes.length);
  const cells = codes.map((c) => { const boxes = [el('div', { className: 'chart' }), el('div', { className: 'chart' }), el('div', { className: 'chart' })];
    return { c, boxes, node: el('div', { className: 'cmp-col' }, el('h3', {}, el('a', { href: judgeHref(c), textContent: 'Judge ' + S.names[c] })),
      el('h4', { textContent: `Issues ${fmt.d1(S.orders.find((r) => r.code === c).per_day)} civil orders per working day; the median judge issues ${fmt.d1(T.medPerDay)}.` }), boxes[0],
      el('h4', { textContent: `Issued ${fmt.int(d3.sum(months, (m) => d3.sum(Object.values(m.by[c] || {}))))} written opinions in the last 24 months.` }), boxes[1],
      el('h4', { textContent: latestHead(c) }), boxes[2]) }; });
  grid.replaceChildren(...cells.map((x) => x.node));
  cells.forEach(({ c, boxes }) => {
    const name = S.names[c];
    lineChart(boxes[0], { rows: weeks, series: [{ label: 'Judge ' + name, color: 'var(--judge)', get: (r) => r[c] }, { label: 'Median judge', color: 'var(--court)', get: (r) => r.median }], fmtY: fmt.d1, H: 132, yMax: yW,
      label: 'Civil orders per working day by week, Judge ' + name + ' and the median judge' });
    monthColumns(boxes[1], { rows: months, keys: [{ k: 'merits', label: 'Dispositive rulings', color: 'var(--judge)' }, { k: 'other', label: 'Other opinions and R&Rs', color: 'var(--court)' }],
      get: (r, k) => { const b = r.by[c] || zeroCats(); return k === 'merits' ? meritsOf(b) : b.rr + b.other; }, H: 132, yMax: yM, label: 'Written opinions by month, Judge ' + name,
      href: (r) => findHref({ judge: c, month: r.month }) });
    boxes[2].className = 'cmp-latest'; boxes[2].replaceChildren(latestList(c));
  });
  $('cmp-legend').replaceChildren(legendItem('var(--judge)', 'The judge (by month: dispositive rulings)'), legendItem('var(--court)', 'Median judge, all judges (by month: other opinions)'));
}

export { renderCompare };
