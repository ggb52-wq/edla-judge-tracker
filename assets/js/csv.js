import { JRANKS, OUTCOMES, TABLES, catLabel, daysBetween, el, judgesAlpha, later, linkKind, mcatLabel, opinionLink, state, todayIso } from './shared.js';
import { jrankCalc } from './home.js';
import { finderRows } from './opinions.js';
import { caseLabel, moBase, moFilter, moReadRows, moSel, moWindow, motionRows, signerName } from './motions.js';
import { IDB_FOR, IDB_JURY, IDB_KIND, IDB_NOJ, IDB_ORIGIN, TR_KIND, TR_STATUS, awardText, counselOf, idbRows, trRows, trialStatus, trialWhen } from './trials.js';
import { ACT_LABEL, actFilter, activity, cleanEvent } from './activity.js';
import { CAL_SRC, calRange, calShown, magShort, whatLabel } from './calendar.js';
import { followedText, magIndex, magOf, magRows, rrLabel } from './magistrates.js';
import { cnCsv } from './counsel.js';
import { pendingCsv } from './pending.js';
import { scCsv } from './scorecard.js';
// ------------------------------------------------------------ CSV export
function csvRows(which) {
  const S = state.stats;
  if (which === 'cn') return cnCsv();
  if (which === 'pend') return pendingCsv(state.judge);
  if (which === 'sc') return scCsv();
  if (which === 'op') {
    const head = ['Date', 'Judge', 'Case', 'Doc', 'Ruling type', 'Motion category', 'Ruling', 'Outcome', 'Outcome source', 'Motion filed', 'Days to ruling', 'Pages', 'Hearing set', 'Case name', 'Link'];
    return [head, ...finderRows().map((o) => [o.date, S.names[o.judge], o.case, o.doc, catLabel[o.cat], mcatLabel[o.mcat] || '',
      o.event, OUTCOMES[o.oc] || '', o.ocSrc || '', o.filed, o.days == null ? '' : o.days, o.pages == null ? '' : o.pages, o.hearing == null ? '' : o.hearing ? 'yes' : 'no', o.title, opinionLink(o, linkKind(o))])];
  }
  if (which === 'cal') {
    const R = calRange();
    return [['Date', 'Time', 'Case name', 'Proceeding', 'Judge', 'Magistrate judge', 'Case', 'Courtroom', 'Status', 'Source', 'Text'],
      ...calShown(R.start, R.end).map((e) => [e.date, e.time, e.name, e.cat === 'sub' ? 'Motion submission date' : whatLabel(e.what), S.names[e.judge] || '', e.mj ? magShort(e.mj) : '', e.case || e.short, e.room,
        e.cancelled ? 'Cancelled or continued' : e.src === 'held' || e.held ? 'Held' : '', CAL_SRC[e.src], e.text])];
  }
  if (which === 'act') {
    return [['Date', 'Time', 'Type', 'Event', 'Case', 'Doc', 'Case name', 'Judge'],
      ...actFilter(activity()).filter((r) => !state.act.kind || r.kind === state.act.kind).map((r) => [r.date, r.time, ACT_LABEL[r.kind], cleanEvent(r.event), r.case, r.doc, r.title, S.names[r.judge] || r.judge])];
  }
  if (which === 'tr') {
    const today = todayIso(); const T = trRows();
    return [['Type', 'Case', 'Doc', 'Case name', 'Judge', 'Trial', 'Trial days or setting', 'Status', 'Courtroom', 'Decision date', 'Witnesses named in the decision', 'Law firms', 'Attorneys', 'Opinion PDF'],
      ...T.trials.map((t) => ['trial', t.case, '', t.title || '', S.names[t.judge] || t.judge || '', TR_KIND[t.kind] || '', trialWhen(t), TR_STATUS[trialStatus(t, today)], t.room || '',
        t.decision ? t.decision.date : '', '', counselOf(t.case).firms.join('; '), counselOf(t.case).attorneys.join('; '), '']),
      ...T.decisions.map((d) => ['bench-trial decision', d.case, d.doc, d.title || '', S.names[d.judge] || d.judge || '', 'Bench', d.tried || '', '', '', d.date,
        (d.witnesses || []).map((w) => w.name + (w.expert ? ' (expert)' : '')).join('; '), counselOf(d.case).firms.join('; '), counselOf(d.case).attorneys.join('; '), d.pdf || ''])];
  }
  if (which === 'trh') {
    return [['Closed', 'Case', 'Plaintiff', 'Defendant', 'Judge', 'Disposition', 'Trial date or trial-stage code', 'Trial began', 'Trial ended', 'Judgment for', 'Nature of judgment', 'Amount (thousands of dollars)', 'Demanded (thousands of dollars)', 'Nature of suit', 'Nature of suit code', 'Jury demand', 'Origin', 'Filed', 'Class action alleged', 'Amounts stated in opinions'],
      ...idbRows().map((r) => [r.term, r.case, r.plt, r.def, S.names[r.judge] || r.jname || '', IDB_KIND[r.kind] || '', r.trial ? 'yes' : 'no', r.began || '', r.ended || '', IDB_FOR[r.judgment] || '', IDB_NOJ[r.noj] || '', r.amount == null ? '' : r.amount,
        r.demanded == null ? '' : r.demanded, r.nosText, r.nos == null ? '' : r.nos, IDB_JURY[r.jury] || '', r.origin === 1 ? 'Original' : IDB_ORIGIN[r.origin] || '', r.filed || '', r.classact ? 'yes' : '', awardText(r.case)])];
  }
  if (which === 'mg') {
    return [['Magistrate judge', 'Initials', 'Division', 'Settlement conference entries', 'Referred cases', 'Active referred cases', 'Consent cases', 'Written opinions', 'Reports and recommendations', 'Orders'],
      ...magRows().map((r) => [magOf(r.code).name, r.code, r.division, r.conf, r.referred, r.active, r.consent, r.opinions, r.rr, r.orders])];
  }
  if (which === 'mgc') {
    return [['Entry date', 'Case', 'Doc', 'Case name', 'District judge', 'Referred magistrate judge', 'Also set or reset a hearing', 'What the docket showed afterward'],
      ...magIndex().confs.map((c) => [c.date, c.case, c.doc, c.title, S.names[c.judge] || '', (magOf(c.mj) || {}).name || '', c.reset ? 'yes' : '', followedText(c)])];
  }
  if (which === 'mgo') {
    return [['Date', 'Magistrate judge', 'Case', 'Doc', 'Kind', 'Ruling', 'Report and recommendation subject', 'District judge', 'Consent case', 'Signer source', 'Pages', 'Case name', 'PDF'],
      ...magIndex().ops.filter((o) => o.mj === state.mag).map((o) => [o.date, (magOf(o.mj) || {}).name || o.mj, o.case, o.doc, o.rr ? 'Report and recommendation' : 'Order', o.event, o.rr ? rrLabel[o.about || ''] : '',
        S.names[o.judge] || '', o.consent ? 'yes' : '', o.src === 'pacer_wo' ? 'Written Opinions Report' : 'signature block', o.pages == null ? '' : o.pages, o.title, o.pdf || ''])];
  }
  if (which === 'mo') {
    const M = state.mo; const sel = moSel(); const rows = moReadRows(moFilter(moBase(), M).filter(sel.test));
    return [['Decided', 'Signed by', 'District judge of the case', 'Case', 'Doc', 'Kind of motion', 'Ruling', 'Outcome', 'Outcome source', 'Motion filed', 'Days from filing to ruling', 'Pages', 'Type of case', 'Case name', 'Link'],
      ...rows.map((o) => [o.date, signerName(o.signer), S.names[o.judge] || '', o.case, o.doc, mcatLabel[o.mcat] || '', o.event, OUTCOMES[o.oc] || '', o.ocSrc || '', o.filed, o.days == null ? '' : o.days, o.pages == null ? '' : o.pages, caseLabel[o.grp] || '', o.title, opinionLink(o, linkKind(o))])];
  }
  if (which === 'mor') {
    const M = state.mo; const dj = moFilter(moBase(), M).filter((o) => !o.mj); const win = moWindow(M);
    const pend = d3.rollup(S.motions.filter((m) => m.kind === M.type && !m.ruled), (v) => v.length, (m) => m.judge);
    return [['Judge', 'Written rulings', 'Known outcome', 'Granted in full', 'Granted in part', 'Denied', 'Mixed, moot, or other', 'Share granted in full', 'Share granted in full or in part', 'Share denied',
      'Median days from filing to ruling', 'Rulings with a filing date', 'Median pages', 'Rulings with a page count', 'Years on the bench in the period', 'Written rulings per year', 'Motions awaiting a ruling now'],
      ...judgesAlpha().map((j) => { const t = S.tally(dj.filter((o) => o.signer === j.code)); const start = later((S.opinions.find((r) => r.code === j.code) || {}).start || win[0], win[0]);
        const years = start > win[1] ? 0 : Math.max(1 / 12, (daysBetween(start, win[1]) + 1) / 365.25); const sh = (n) => (t.known ? +(n / t.known).toFixed(4) : '');
        return [j.name, t.n, t.known, t.granted, t.partial, t.denied, t.rest, sh(t.granted), sh(t.granted + t.partial), sh(t.denied), t.medDays == null ? '' : t.medDays, t.nDays, t.medPages == null ? '' : t.medPages, t.nPages,
          +years.toFixed(2), years ? +(t.n / years).toFixed(2) : '', pend.get(j.code) || 0]; })];
  }
  if (which === 'mt') {
    return [['Judge', 'Case', 'Doc', 'Motion', 'Filed', 'Submission date', 'Submission date estimated', 'Days past submission', 'Ruling found', 'Case name'],
      ...motionRows().map((m) => [S.names[m.judge] || '', m.case, m.doc, m.event, m.date, m.submit, m.subEst ? 'yes' : '', m.daysPast == null ? '' : m.daysPast, m.ruled, m.title])];
  }
  if (which !== 'mj' && state.view === 'ranked') {
    const all = JRANKS.map(([k, label]) => [label, jrankCalc(k)]);
    return [['Judge', ...all.flatMap(([label]) => [label, 'Place'])], ...judgesAlpha().map((j) => [j.name, ...all.flatMap(([, R]) => { const r = R.rows.find((x) => x.code === j.code) || {};
      return [r.val == null || !Number.isFinite(r.val) ? '' : +r.val.toFixed(4), r.rank || '']; })])];
  }
  const id = which === 'mj' ? 'mj-table' : { orders: 't-orders', opinions: 't-opinions', outcomes: 't-outcomes', pending: 't-pend', appeals: 't-ca5', weekdays: 't-dow', hours: 't-dow' }[state.view];
  const cfg = TABLES[id]; const all = cfg.rows(); const cols = cfg.cols.filter((c) => !c.nosort && !(c.hide && c.hide(all)));
  return [cols.map((c) => c.label), ...all.slice().sort((a, b) => a.name.localeCompare(b.name)).map((r) => cols.map((c) => (typeof r[c.k] === 'number' ? +r[c.k].toFixed(4) : r[c.k])))];
}
function downloadCsv(which) {
  if (!state.stats) return;
  // Case names and docket text come from whoever files: a value a spreadsheet would read as a formula is kept as text.
  const cell = (v) => { let s = v == null ? '' : String(v); if (typeof v === 'string' && /^[=+\-@\t\r]/.test(s)) s = "'" + s; return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
  const text = csvRows(which).map((row) => row.map(cell).join(',')).join('\n');
  const name = which === 'sc' ? 'motion-record-' + (state.cn.atty ? 'attorney' : state.cn.firm ? 'firm' : 'counsel') : which === 'cn' ? 'counsel-' + (state.cn.atty ? 'attorney' : state.cn.firm ? 'firm' : state.cn.view || 'attorneys') : which === 'op' ? 'opinions' : which === 'cal' ? 'calendar' : which === 'act' ? 'activity' : which === 'mt' ? 'motions-awaiting' : which === 'mo' ? 'motions-' + state.mo.type + (state.mo.who ? '-' + state.mo.who.toLowerCase() : '') : which === 'mor' ? 'motions-' + state.mo.type + '-judges-compared' : which === 'tr' ? 'trials' : which === 'trh' ? 'trials-closed-cases' : which === 'mg' ? 'magistrate-judges' : which === 'mgc' ? 'settlement-conferences' : which === 'mgo' ? 'magistrate-' + state.mag.toLowerCase() + '-opinions' : which === 'mj' ? 'motions-by-judge' : which === 'pend' ? 'pending-cases-' + String(state.judge).toLowerCase() : 'court-' + state.view;
  const a = el('a', { href: URL.createObjectURL(new Blob([text + '\n'], { type: 'text/csv' })), download: `edla-${name}-${state.stats.through}.csv` });
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export { downloadCsv };
