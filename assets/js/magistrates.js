import { $, ACTIVE_DAYS, OUTCOMES, outcomePill, CL, CL_PDF, GOV_PDF, MCATS, MCAT_LONG, SAFE_URL, TABLES, addDays, blockEl, daysBetween, docKind, drawTable, el, fmt, fmtDate, fmtMDY, fmtShort, hashFor, iso, judgeHref, judgesAlpha, legendItem, magData, motionCategory, pctOf, plural, setHead, slug, state, todayIso, utc } from './shared.js';
import { capKids, noteMark, shareBars } from './judge.js';
import { factTile, infoPop, tabs } from './components.js';
import { cleanEvent } from './activity.js';
import { caseNumLink } from './cases.js';
// ------------------------------------------------------------ pages: magistrate judges
// data/magistrates.json: the roster, referred-case counts, the opinions each magistrate judge signed, and the settlement
// conference log with what each case's docket showed afterward. Per judge the site shows counts and case lists only:
// no settlement percentage for a magistrate judge and no rate of reports and recommendations adopted or rejected
// (the owner's decision, Nov. 2026). One share is shown, for all magistrate judges combined.
const MAG_LIST = 'https://www.laed.uscourts.gov/judges-information/magistrate-judges';
const SIGN_WINDOW = 60;  // days after a case's first conference in which a settlement filing or dismissal is counted
const SIGN_LABEL = { settlement: 'Settlement filing', dismissal: 'Dismissal', party: 'Party dismissed', trial: 'Trial entry', judgment: 'Judgment' };
const RR_ABOUT = [['habeas', 'Habeas petitions'], ['complaint', 'Complaints'], ['social', 'Social Security appeals'], ['r12', 'Motions to dismiss'],
  ['r56', 'Summary judgment motions'], ['motion', 'Other motions'], ['', 'Not named in the docket text']];
const rrLabel = Object.fromEntries(RR_ABOUT);
const magJudges = () => magData().judges.slice().sort((a, b) => a.short.localeCompare(b.short));
const magOf = (code) => magData().judges.find((j) => j.code === code) || null;
const magHref = (code) => hashFor('magistrate', { mag: code });
const magPage = (code) => (((state.data.magistrate_pages || {}).judges) || []).find((r) => r.code === code) || null;
const magTitle = (j) => { const t = ((magPage(j.code) || {}).title || '').replace(/^The Honorable\s+/i, ''); const m = t.match(/,\s*(.+)$/); return m ? m[1] : (j.former ? 'Former Magistrate Judge' : 'Magistrate Judge'); };
const isFreshMag = (d) => { const since = (state.data.magistrate_pages || {}).since || ''; return !!d && d > since && d >= addDays(todayIso(), -60); };
let magMemo = null;
// Everything the two pages draw, worked out once per data load.
function magIndex() {
  const D = state.data; const M = magData(); const S = state.stats;
  if (magMemo && magMemo.src === D.magistrates && magMemo.ops0 === D.opinions && magMemo.act0 === D.case_activity && magMemo.dk0 === D.dockets && magMemo.day === todayIso()) return magMemo;
  const today = todayIso();
  const onFile = new Map(D.opinions.map((o) => [o.case + '|' + o.doc, o]));
  const ops = M.opinions.map((r) => {
    const o = onFile.get(r.case + '|' + r.doc) || {}; const e = r.event || '';
    const r56 = !r.rr && (Number(o.r56) || /summary judgment/i.test(e)) ? 1 : 0;
    const r12 = !r.rr && !r56 && (Number(o.r12) || /motion to dismiss(?!\s+(?:party|case))|judgment on the pleadings/i.test(e)) ? 1 : 0;
    const row = { ...r, pdf: o.pdf, url: o.url, pages: o.pages, r12, r56 };
    row.mcat = r.rr ? '' : motionCategory(row);
    return row;
  });
  const referred = new Map();
  (D.dockets || []).forEach((k) => { const c = k.referred && M.names[k.referred]; if (c) referred.set(k.case, c); });
  const info = new Map(state.cases.map((c) => [c.case, c]));
  const A = D.case_activity || {}; const floor = addDays(today, -(ACTIVE_DAYS - 1));
  const active = (A.cases || []).filter((r) => r[2] >= floor && referred.has(r[0])).map((r) => { const c = info.get(r[0]) || {};
    return { case: r[0], mj: referred.get(r[0]), judge: S.names[r[1]] ? r[1] : (c.judge || ''), last: r[2], title: c.title || '' }; })
    .sort((a, b) => b.last.localeCompare(a.last) || a.case.localeCompare(b.case));
  // Each sign belongs to the latest conference entry in its case dated on or before it.
  const confs = M.conferences.map((c) => ({ ...c, after: [] }));
  const byCase = d3.group(confs, (c) => c.case);
  M.signs.forEach((s) => { const list = (byCase.get(s.case) || []).filter((c) => c.date <= s.date); const c = list[list.length - 1];
    if (c) c.after.push({ ...s, days: daysBetween(c.date, s.date) }); });
  // Court-wide: cases with a conference entry, and those whose docket then showed a settlement filing or a dismissal
  // within SIGN_WINDOW days of the first one.
  const cases = [...byCase.entries()].map(([id, list]) => {
    const first = list.reduce((a, c) => (c.date < a ? c.date : a), '9999');
    const hit = M.signs.find((s) => s.case === id && (s.sign === 'settlement' || s.sign === 'dismissal') && s.date >= first && s.date <= addDays(first, SIGN_WINDOW));
    return { case: id, first, hit: hit || null, open: !hit && addDays(first, SIGN_WINDOW) >= today };
  });
  magMemo = { src: D.magistrates, ops0: D.opinions, act0: D.case_activity, dk0: D.dockets, day: today, ops, referred, active, confs, cases,
    lastReport: M.opinions.reduce((a, r) => (r.src === 'pacer_wo' && r.date > a ? r.date : a), '') };
  return magMemo;
}
const followedCell = (c) => {
  if (!c.after.length) return el('td', { className: 'wrap dim', textContent: 'The docket shows nothing further · ' + plural(Math.max(0, daysBetween(c.date, todayIso())), 'day') + ' since' });
  return el('td', { className: 'wrap' }, ...c.after.map((s) => el('div', {}, el('span', { className: 'pill' + (s.sign === 'settlement' || s.sign === 'dismissal' ? '' : ' none') }, el('i'), SIGN_LABEL[s.sign] || s.sign),
    el('span', { className: 'dim', textContent: ' ' + cleanEvent(s.event) + ' · doc ' + s.doc + ' · ' + fmtShort(s.date) + ' (' + (s.days === 0 ? 'same day' : plural(s.days, 'day') + ' later') + ')' }))));
};
const followedText = (c) => c.after.map((s) => (SIGN_LABEL[s.sign] || s.sign) + ': ' + cleanEvent(s.event) + ', ' + s.date + ' (' + s.days + ' days later)').join('; ');
const djCell = (code) => el('td', { className: 'txt' }, state.stats.names[code] ? el('a', { className: 'judge', href: judgeHref(code), textContent: state.stats.names[code] }) : el('span', { className: 'dim', textContent: '—' }));
const thead = (cols) => el('thead', {}, el('tr', {}, ...cols.map((h) => el('th', { textContent: h }))));
const noRows = (n, msg) => [el('tr', {}, el('td', { className: 'txt dim', colSpan: n, textContent: msg }))];
function confTable(id, rows, withMag) {
  const cols = ['Entry', 'Case · doc', 'Name', 'District judge'].concat(withMag ? ['Referred magistrate judge'] : [], ['What the docket showed afterward']);
  const body = el('tbody', {}, ...(rows.length ? rows.slice().sort((a, b) => b.date.localeCompare(a.date) || b.case.localeCompare(a.case)).map((c) => { const j = magOf(c.mj);
    return el('tr', {},
      el('td', { className: 'mono', textContent: fmtMDY(c.date) }),
      el('td', { className: 'txt' }, caseNumLink(c.case, c.doc, 'case'), c.reset ? el('span', { className: 'tag', textContent: 'SET/RESET', title: 'The entry also set or reset a hearing' }) : null),
      el('td', { className: 'ev', textContent: c.title || '' }),
      djCell(c.judge),
      withMag ? el('td', { className: 'txt' }, j ? el('a', { className: 'judge', href: magHref(j.code), textContent: j.short }) : el('span', { className: 'dim', textContent: 'Not on file' })) : null,
      followedCell(c)); })
    : noRows(cols.length, 'None seen yet.')));
  $(id).replaceWith(el('table', { className: 't', id }, thead(cols), body));
}
const magRows = () => { const X = magIndex(); const M = magData();
  return magJudges().filter((j) => !j.former).map((j) => { const R = M.referred.by[j.code] || { cases: 0, consent: 0 }; const mine = X.ops.filter((o) => o.mj === j.code);
    return { code: j.code, name: j.short, href: magHref(j.code), division: j.division || '', referred: R.cases, active: X.active.filter((c) => c.mj === j.code).length, consent: R.consent,
      opinions: mine.length, await: mgAwaitingRows(j.code).length, rr: mine.filter((o) => o.rr).length, orders: mine.filter((o) => !o.rr).length, conf: X.confs.filter((c) => c.mj === j.code).length }; }); };
TABLES['t-mags'] = { rows: magRows, sort: { k: 'name', dir: 1 }, foot: [['All magistrate judges', (c, all) => (c.sum ? c.f(d3.sum(all, (r) => r[c.k])) : '')]], cols: [
  { k: 'name', label: 'Magistrate judge' },
  { k: 'division', label: 'Division', f: (v) => v || '—', num: true, title: 'The division number on the court\'s listing' },
  { k: 'conf', label: 'Conference entries', f: fmt.int, num: true, sum: true, title: 'Settlement conference docket entries seen in the judge\'s referred cases since the feed was first kept' },
  { k: 'referred', label: 'Referred cases', f: fmt.int, num: true, sum: true, title: 'Civil cases on file that name the judge as referred magistrate judge' },
  { k: 'active', label: 'Active referred', f: fmt.int, num: true, sum: true, title: 'Referred cases with a docket entry in the last ' + ACTIVE_DAYS + ' days' },
  { k: 'await', label: 'Discovery motions awaiting', f: fmt.int, num: true, sum: true, href: (r) => r.href, title: 'Discovery motions the court\'s feed has shown in the judge\'s referred cases with no ruling on file; the judge\'s page lists them' },
  { k: 'consent', label: 'Consent cases', f: fmt.int, num: true, sum: true, title: 'Cases a Written Opinions Report shows the judge presiding over by consent, since 2022' },
  { k: 'opinions', label: 'Written opinions', f: fmt.int, num: true, sum: true, title: 'Written opinions the judge signed, since Jan. 1, 2022' },
  { k: 'rr', label: 'R&Rs', f: fmt.int, num: true, sum: true, title: 'Reports and recommendations' },
  { k: 'orders', label: 'Orders', f: fmt.int, num: true, sum: true, title: 'Orders and reasons and other written orders' },
] };
function renderMagistrates() {
  document.title = 'Magistrate judges · EDLA Analyzer';
  const M = magData(); const X = magIndex(); const today = todayIso(); const rows = magRows();
  const months = d3.range(11, -1, -1).map((i) => { const d = utc(today.slice(0, 8) + '01'); d.setUTCMonth(d.getUTCMonth() - i); return iso(d).slice(0, 7); });
  const byMonth = d3.rollup(X.ops.filter((o) => o.date.slice(0, 7) >= months[0]), (v) => ({ n: v.length, rr: v.filter((o) => o.rr).length }), (o) => o.mj, (o) => o.date.slice(0, 7));
  const top = d3.max([...byMonth.values()].flatMap((m) => [...m.values()].map((x) => x.n))) || 1;
  const latest = d3.rollup(X.ops, (v) => v.reduce((a, o) => (o.date > a.date ? o : a)), (o) => o.mj);
  const since = M.feed_since ? fmtShort(M.feed_since) : '';
  const stat = (label, value, tip) => { const n = el('div', { className: 'jc-stat' }, el('span', { textContent: label }), el('b', { textContent: value })); n.dataset.tip = tip; return n; };
  // Compact tiles, as on the judges index: name, division, written opinions by month for 12 months (orders blue,
  // reports and recommendations gray), and three counts.
  const cur = magJudges().filter((j) => !j.former);
  const spark = (m) => { const W = 120; const H = 34; const bw = W / 12; const svg = d3.create('svg').attr('class', 'jx-spark').attr('viewBox', `0 0 ${W} ${H}`).attr('preserveAspectRatio', 'none').attr('aria-hidden', 'true');
    months.forEach((mo, i) => { const c = m.get(mo) || { n: 0, rr: 0 }; const h = (c.n / top) * (H - 2); const ho = ((c.n - c.rr) / top) * (H - 2);
      svg.append('rect').attr('x', i * bw + 1).attr('width', bw - 2).attr('y', H - h).attr('height', Math.max(0, h - ho));
      svg.append('rect').attr('class', 'm').attr('x', i * bw + 1).attr('width', bw - 2).attr('y', H - ho).attr('height', ho); });
    return svg.node(); };
  const fig = (v, l, tip) => { const n = el('div', { className: 'jx-fig' }, el('b', { textContent: v }), el('span', { textContent: l })); n.dataset.tip = tip; return n; };
  $('mcards').replaceChildren(...cur.map((j) => { const r = rows.find((x) => x.code === j.code); const lo = latest.get(j.code);
    const total = d3.sum([...(byMonth.get(j.code) || new Map()).values()], (x) => x.n);
    const card = el('div', { className: 'jcard jx', id: 'mcard-' + j.code },
      el('a', { className: 'jx-name', href: magHref(j.code), textContent: j.short }),
      j.division ? el('span', { className: 'jx-sec', title: 'Division ' + j.division, textContent: j.division }) : null,
      el('span', { className: 'jx-full', textContent: j.name.replace(/^Judge\s+/, '') }),
      spark(byMonth.get(j.code) || new Map()),
      el('div', { className: 'jx-figs' },
        fig(fmt.int(total), 'opinions, year', plural(total, 'written opinion') + ' in the last 12 months' + (lo ? '\nLatest: ' + fmtShort(lo.date) + ' · ' + lo.title : '')),
        fig(fmt.int(r.active), 'active referred', 'Referred civil cases with a docket entry in the last ' + ACTIVE_DAYS + ' days'),
        fig(fmt.int(r.conf), 'conferences', 'Settlement conference docket entries in the judge\'s referred cases since ' + since)));
    card.setAttribute('href', magHref(j.code)); return card; }));
  const opsYear = X.ops.filter((o) => o.date.slice(0, 7) >= months[0]);
  const most = cur.map((j) => [j, opsYear.filter((o) => o.mj === j.code).length]).sort((x, y) => y[1] - x[1])[0];
  $('m-lede').textContent = `The court's ${cur.length} magistrate judges signed ${fmt.int(opsYear.length)} written opinions in the last 12 months` + (most && most[1] ? `; Judge ${most[0].short} signed the most, ${fmt.int(most[1])}.` : '.');
  $('m-rule-i').replaceChildren(infoPop(['The pages for magistrate judges show counts and case lists. The site does not compute a settlement rate for any one magistrate judge or a rate at which district judges adopt reports and recommendations. ', el('a', { href: 'methodology.html#magistrates', textContent: 'How we count' })], { label: 'What these pages count' }));
  $('mlegend').replaceChildren(legendItem('var(--judge)', 'Orders'), legendItem('var(--judge-2)', 'Reports and recommendations, last 12 months'));
  const former = magJudges().filter((j) => j.former); const unlisted = (state.data.magistrate_pages || {}).unlisted || [];
  $('m-former').replaceChildren(...former.flatMap((j, i) => [i ? ' · ' : 'Former: ', el('a', { href: magHref(j.code), textContent: j.name }), ' (' + plural(X.ops.filter((o) => o.mj === j.code).length, 'opinion') + ' on file)']),
    unlisted.length ? (former.length ? ' · ' : '') + 'The court\'s listing also names ' + unlisted.join(', ') + ', not yet followed here.' : '');
  $('m-former').hidden = !former.length && !unlisted.length;
  // Court-wide: every magistrate judge combined, cases with a known referral or not.
  const C = X.cases; const hits = C.filter((c) => c.hit); const open = C.filter((c) => c.open).length;
  $('m-court-kpis').replaceChildren(
    factTile({ value: fmt.int(X.confs.length), label: 'Conference entries', count: 'since ' + since }),
    factTile({ value: fmt.int(C.length), label: 'Cases with a conference', count: plural(X.confs.filter((c) => !c.mj).length, 'entry', 'entries') + ' with no referral on file' }),
    factTile({ value: fmt.int(hits.length), unit: 'of ' + fmt.int(C.length), label: 'Settlement filing or dismissal within ' + SIGN_WINDOW + ' days', count: (C.length ? pctOf(hits.length, C.length) + ' · ' : '') + 'all magistrate judges combined' }),
    factTile({ value: fmt.int(open), label: SIGN_WINDOW + '-day window still open', count: 'cases with no such entry yet' }));
  $('m-court-cap').replaceChildren(`The court's feed lists a docket entry named "Settlement Conference" and the case's referred magistrate judge. The entry shows that a conference took place and does not say how the conference ended. A case is counted below when a settlement notice or a dismissal follows within ${SIGN_WINDOW} days. The share is shown for the court as a whole. `,
    el('a', { href: 'methodology.html#magistrates', textContent: 'What the count includes' }));
  setHead('h-m-court', `Since ${fmtDate(M.feed_since)}, the docket shows ${fmt.int(X.confs.length)} settlement conference entries in ${fmt.int(C.length)} cases; ${fmt.int(hits.length)} of those cases saw a settlement notice or a dismissal within ${SIGN_WINDOW} days.`);
  $('m-conf-count').textContent = plural(X.confs.length, 'entry', 'entries') + ' · ' + plural(C.length, 'case');
  confTable('m-conf-table', X.confs, true);
  { const t = $('m-conf-table').querySelector('tbody'); capKids(t, 5, 'Show all ' + t.children.length + ' entries', $('m-conf-table').parentNode); }
  noteMark('h-m-court', $('m-court-cap').textContent);
  drawTable('t-mags');
  const R = M.referred;
  $('m-table-note').textContent = R.civil ? `Referral is on file for ${fmt.int(R.named)} of ${fmt.int(R.civil)} civil cases (${pctOf(R.named, R.civil)}). Counts only.` : '';
}
// Counts as bars, in the order given; no shares.
function countBars(rows) {
  const max = d3.max(rows, (r) => r.n) || 1;
  return el('div', { className: 'sbars' }, ...rows.map((r) => { const track = el('span', { className: 'sb-track' }); const bar = el('i'); bar.style.width = (r.n / max) * 100 + '%'; if (r.n) track.append(bar);
    const row = el(r.href ? 'a' : 'div', { className: 'sb-row' }, el('span', { className: 'sb-l', textContent: r.label }), track, el('span', { className: 'sb-v', textContent: fmt.int(r.n) }));
    if (r.href) row.href = r.href; row.dataset.tip = r.label + '\n' + fmt.int(r.n) + (r.onclick ? '\nClick to list them' : '');
    if (r.onclick && r.n) { row.setAttribute('role', 'button'); row.tabIndex = 0; row.style.cursor = 'pointer'; row.addEventListener('click', r.onclick); row.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); r.onclick(); } }); }
    return row; }));
}
function yearColumns(box, rows, onPick) {
  const W = Math.max(260, Math.min(520, box.clientWidth || 360)); const H = 140; const padT = 16; const top = d3.max(rows, (r) => r.orders + r.rr) || 1; const bw = W / rows.length;
  const svg = d3.create('svg').attr('class', 'jc-chart ychart').attr('viewBox', `0 0 ${W} ${H + padT + 18}`).attr('role', 'img')
    .attr('aria-label', 'Written opinions by year: ' + rows.map((r) => r.y + ' ' + (r.orders + r.rr)).join(', '));
  svg.append('line').attr('class', 'base').attr('x1', 0).attr('x2', W).attr('y1', padT + H + 0.5).attr('y2', padT + H + 0.5);
  rows.forEach((r, i) => { const x = i * bw + bw * 0.18; const w = bw * 0.64; const ho = (r.orders / top) * H; const hr = (r.rr / top) * H;
    if (r.orders) svg.append('rect').attr('class', 'mer').attr('x', x).attr('width', w).attr('y', padT + H - ho).attr('height', ho);
    if (r.rr) svg.append('rect').attr('class', 'oth').attr('x', x).attr('width', w).attr('y', padT + H - ho - hr).attr('height', Math.max(0, hr - 1));
    svg.append('text').attr('class', 'yr').attr('x', x + w / 2).attr('y', padT + H - ho - hr - 4).attr('text-anchor', 'middle').text(fmt.int(r.orders + r.rr));
    svg.append('text').attr('x', x + w / 2).attr('y', padT + H + 13).attr('text-anchor', 'middle').text(r.y + (r.part ? '*' : ''));
    const hit = svg.append('rect').attr('class', 'hit').attr('x', i * bw).attr('width', bw).attr('y', 0).attr('height', H + padT + 18)
      .attr('data-tip', [r.y + (r.part ? ' (' + r.part + ')' : ''), plural(r.orders + r.rr, 'written opinion'), fmt.int(r.orders) + ' orders · ' + fmt.int(r.rr) + ' reports and recommendations'].concat(onPick ? ['Click to list them'] : []).join('\n'));
    if (onPick && r.orders + r.rr) hit.style('cursor', 'pointer').on('click', () => onPick(String(r.y))); });
  box.replaceChildren(svg.node());
}
function drawMagRules(j) {
  const P = magPage(j.code);
  $('mg-rules-src').href = P && SAFE_URL.test(P.url) ? P.url : MAG_LIST;
  if (!P) {
    $('mg-contact').replaceChildren(); $('mg-rtabs').replaceChildren(); $('mg-docs').replaceChildren();
    $('mg-rbody').replaceChildren(el('p', { className: 'empty', textContent: j.former ? 'No longer on the court\'s listing.' : 'Not read yet.' }));
    $('mg-rules-note').textContent = '';
    return;
  }
  const c = P.contact || {}; const item = (k, v) => el('span', {}, el('b', { textContent: k }), v);
  $('mg-contact').replaceChildren(...[
    c.division && item('Division', c.division),
    c.room && item('Chambers', 'Room ' + c.room + ', 500 Poydras St.'),
    c.phone && item('Phone', el('a', { href: 'tel:' + c.phone.replace(/[^\d]/g, ''), textContent: c.phone })),
    c.email && item('Email', el('a', { href: 'mailto:' + c.email, textContent: c.email })),
  ].filter(Boolean));
  const secs = P.sections || [];
  if (!secs.some((x) => slug(x.title) === state.mtab)) { const sc = secs.find((x) => /settlement/i.test(x.title)) || secs[0]; state.mtab = sc ? slug(sc.title) : ''; }
  $('mg-rtabs').replaceChildren(...secs.map((x) => {
    const b = el('button', { type: 'button', textContent: x.title }); b.setAttribute('role', 'tab'); b.setAttribute('aria-selected', String(slug(x.title) === state.mtab));
    if (isFreshMag(x.changed)) b.append(el('span', { className: 'badge', textContent: 'Updated', title: 'Changed on the court\'s website ' + fmtDate(x.changed) }));
    b.addEventListener('click', () => { state.mtab = slug(x.title); drawMagRules(j); });
    return b;
  }));
  const cur = secs.find((x) => slug(x.title) === state.mtab);
  $('mg-rbody').replaceChildren(...(cur ? cur.blocks.map((b) => blockEl(b)) : [el('p', { className: 'rb-p dim', textContent: 'No requirements posted on the judge\'s page.' })]));
  const docs = (P.docs || []).filter((d) => SAFE_URL.test(d.url));
  $('mg-docs').replaceChildren(...(docs.length ? [el('span', { className: 'l', textContent: 'Guidelines and forms posted on the judge\'s page' }), ...docs.map((d) => el('a', { className: 'doc', href: d.url, target: '_blank', rel: 'noopener noreferrer', title: d.title + ' (' + d.section + ')' },
    el('span', { className: 'tag', textContent: docKind(d.url) }), el('span', { className: 'dt', textContent: d.title }), isFreshMag(d.first_seen) ? el('span', { className: 'badge', textContent: 'New', title: 'First seen ' + fmtDate(d.first_seen) }) : null))] : []));
  $('mg-rules-note').textContent = `Copied from the court's website, checked ${fmtDate(P.checked)}${P.changed ? '; last changed ' + fmtDate(P.changed) : ''}. The court's page controls.`;
}
// ---- Rulings by motion type and outcome, and the opinion list they open (since Dec. 22, 2026). Counts only, per the
// owner's decision for one magistrate judge: no share granted or denied is computed.
const OC_FAM = [['granted', 'Granted', (v) => v === 'granted' || v === 'granted_leave'], ['partial', 'In part', (v) => v === 'partial'], ['denied', 'Denied', (v) => v === 'denied' || v === 'denied_wop'],
  ['other', 'Moot or other', (v) => ['mixed', 'moot', 'other', 'unclear'].includes(v)], ['none', 'Outcome not read', (v) => !v]];
const OC_WORD = { granted: 'granted', partial: 'granted in part', denied: 'denied', other: 'moot or other', none: 'outcome not read' };
let mgF = { code: '', cat: '', oc: '', rr: null, year: '' };
let ocMemo = null;
const ocOf = (o) => { const A = state.stats.allOpinions || []; if (!ocMemo || ocMemo.src !== A) ocMemo = { src: A, by: new Map(A.map((x) => [x.case + '|' + x.doc, x])) };
  return (ocMemo.by.get(o.case + '|' + o.doc) || {}).oc || ''; };
const ocFam = (o) => (OC_FAM.find(([, , f]) => f(ocOf(o))) || OC_FAM[4])[0];
const catName = (k) => (MCAT_LONG[k] || (MCATS.find(([c]) => c === k) || [k, k])[1]);
// "discovery motions", "Rule 12 motions", "other motions": the short label in a sentence.
const catNoun = (k) => { const l = (MCATS.find(([c]) => c === k) || [k, k])[1].replace(/\s+motions$/i, ''); return (/^(Rule|Daubert)/.test(l) ? l : l.toLowerCase()) + ' motions'; };
function drawMgGrid(j, named, onPick) {
  const cats = d3.groups(named, (o) => o.mcat).map(([k, v]) => ({ k, v, by: d3.rollup(v, (x) => x.length, ocFam) })).sort((a, b) => b.v.length - a.v.length);
  const cell = (c, fam) => { const n = fam ? c.by.get(fam) || 0 : c.v.length; const td = el('td', { className: 'num' });
    if (!n) { td.append(el('span', { className: 'dim', textContent: '—' })); return td; }
    td.append(el('button', { type: 'button', className: 'linklike', textContent: fmt.int(n), title: 'List ' + (fam ? 'the rulings with the outcome ' + OC_WORD[fam] : 'every ruling') + ' on ' + catNoun(c.k), onclick: () => onPick(c.k, fam || '') })); return td; };
  const body = el('tbody', {}, ...cats.map((c) => el('tr', {}, el('td', { className: 'txt', textContent: catName(c.k) }), cell(c, ''), ...OC_FAM.map(([f]) => cell(c, f)))));
  const tot = el('tr', { className: 'tot' }, el('td', { className: 'txt', textContent: 'All named motions' }), el('td', { className: 'num', textContent: fmt.int(named.length) }),
    ...OC_FAM.map(([f]) => el('td', { className: 'num', textContent: fmt.int(named.filter((o) => ocFam(o) === f).length) })));
  $('mg-types').replaceChildren(cats.length ? el('div', { className: 'scroll' }, el('table', { className: 't' }, el('thead', {}, el('tr', {}, ...['Motion', 'Rulings', ...OC_FAM.map(([, l]) => l)].map((h, i) => el('th', { className: i ? 'num' : '', textContent: h })))), body, el('tfoot', {}, tot)))
    : el('p', { className: 'empty', textContent: 'None on file.' }));
  const d = cats.find((c) => c.k === 'discovery') || cats[0];
  if (d) { const g = (f) => fmt.int(d.by.get(f) || 0);
    setHead('h-mg-types', `Judge ${j.short}'s written orders decided ${fmt.int(d.v.length)} ${catNoun(d.k)}: ${g('granted')} granted, ${g('partial')} granted in part, and ${g('denied')} denied` + (d.by.get('none') ? `; the outcome of ${g('none')} is not on file.` : '.')); }
}
function drawMgOps(j, ops) {
  const S = state.stats; const F = mgF;
  const rows = ops.filter((o) => (!F.cat || (!o.rr && o.mcat === F.cat)) && (!F.oc || (!o.rr && ocFam(o) === F.oc)) && (F.rr == null || (o.rr && (o.about || '') === F.rr)) && (!F.year || o.date.slice(0, 4) === F.year))
    .sort((a, b) => b.date.localeCompare(a.date) || b.case.localeCompare(a.case));
  const what = [F.cat ? 'on ' + catNoun(F.cat) : '', F.year ? 'in ' + F.year : '', F.oc ? 'with the outcome ' + OC_WORD[F.oc] : '', F.rr != null ? 'as reports and recommendations on ' + (rrLabel[F.rr] || '').toLowerCase() : ''].filter(Boolean);
  const filtered = !!what.length;
  const ocols = ['Date', 'Case · doc', 'Name', 'Kind', 'Ruling', 'Outcome', 'District judge', 'Opinion'];
  $('mg-ops-table').replaceWith(el('table', { className: 't', id: 'mg-ops-table' }, thead(ocols), el('tbody', {}, ...(rows.length ? rows.map((o) => { const full = (ocMemo && ocMemo.by.get(o.case + '|' + o.doc)) || null;
    return el('tr', {},
      el('td', { className: 'mono', textContent: fmtMDY(o.date) }),
      el('td', { className: 'txt' }, caseNumLink(o.case, o.doc, 'case')),
      el('td', { className: 'ev', textContent: o.title || '' }),
      el('td', { className: 'txt', textContent: o.rr ? 'R&R' : 'Order' }),
      el('td', { className: 'wrap', textContent: o.rr ? (o.about ? rrLabel[o.about] : 'Report and recommendation') : cleanEvent(o.event) }),
      el('td', { className: 'txt' }, !o.rr && full ? (outcomePill(full) || el('span', { className: 'dim', textContent: '—' })) : el('span', { className: 'dim', textContent: '—' })),
      o.consent && !S.names[o.judge] ? el('td', { className: 'txt dim', textContent: 'Consent case' }) : djCell(o.judge),
      el('td', { className: 'txt' }, typeof o.pdf === 'string' && (o.pdf.startsWith(GOV_PDF) || o.pdf.startsWith(CL_PDF)) ? el('a', { href: o.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF ↗' })
        : typeof o.url === 'string' && o.url.startsWith(CL + 'docket/') ? el('a', { href: o.url, target: '_blank', rel: 'noopener noreferrer', textContent: 'Docket ↗' }) : el('span', { className: 'dim', textContent: '—' }),
        o.pages ? el('span', { className: 'dim', textContent: ' ' + o.pages + ' pp.' }) : null)); })
      : noRows(ocols.length, 'None on file.')))));
  $('mg-ops-count').replaceChildren(plural(rows.length, 'opinion'), filtered ? el('button', { type: 'button', className: 'btn sm', style: 'margin-left:8px', textContent: 'Show all', onclick: () => { mgF = { ...mgF, cat: '', oc: '', rr: null, year: '' }; drawMgOps(j, ops); } }) : '');
  setHead('h-mg-ops', filtered ? `Judge ${j.short} signed ${plural(rows.length, 'written opinion')} ${what.join(' ')}.` : rows.length ? `Judge ${j.short}'s latest written opinion is dated ${fmtDate(rows[0].date)}.` : 'Latest written opinions');
  const t = $('mg-ops-table').querySelector('tbody'); if (t.children.length > 10) capKids(t, 10, 'Show all ' + fmt.int(t.children.length), $('mg-ops-table').parentNode);
}
// Discovery motions in the judge's referred cases that the feed shows filed and that do not have a ruling on file.
function mgAwaitingRows(code) {
  const X = magIndex(); const S = state.stats;
  return (S.allMotions || []).filter((m) => m.kind === 'discovery' && !m.ruled && X.referred.get(m.case) === code).sort((a, b) => a.date.localeCompare(b.date) || a.case.localeCompare(b.case));
}
function drawMgAwaiting(j) {
  const S = state.stats; const today = todayIso(); const rows = mgAwaitingRows(j.code);
  const since = (S.allMotions || []).reduce((a, m) => (m.date < a ? m.date : a), today);
  const cols = ['Filed', 'Case · doc', 'Name', 'Motion', 'District judge', 'Submission date', 'Days since filing'];
  $('mg-await-table').replaceWith(el('table', { className: 't', id: 'mg-await-table' }, thead(cols), el('tbody', {}, ...(rows.length ? rows.map((m) => el('tr', {},
    el('td', { className: 'mono', textContent: fmtMDY(m.date) }),
    el('td', { className: 'txt' }, caseNumLink(m.case, m.doc, 'case')),
    el('td', { className: 'ev', textContent: m.title || '' }),
    el('td', { className: 'wrap', textContent: cleanEvent(m.event) }),
    djCell(m.judge),
    el('td', { className: 'mono' }, m.submit ? fmtMDY(m.submit) : '—', m.submit && m.subEst ? el('span', { className: 'dim', textContent: ' est.', title: 'Estimated from the section\'s submission dates (Local Rule 7.2)' }) : null),
    el('td', { className: 'num', textContent: fmt.int(daysBetween(m.date, today)) })))
    : noRows(cols.length, j.former ? 'None.' : 'The feed does not show a discovery motion awaiting a ruling in a case referred to Judge ' + j.short + '.')))));
  $('mg-await-count').textContent = plural(rows.length, 'motion');
  setHead('h-mg-await', rows.length ? `Since ${fmtDate(since)}, the court's feed shows ${plural(rows.length, 'discovery motion')} filed in cases referred to Judge ${j.short} that do not have a ruling on file; the oldest was filed ${fmtDate(rows[0].date)}.`
    : `The court's feed does not show a discovery motion awaiting a ruling in a case referred to Judge ${j.short}.`);
  noteMark('h-mg-await', `Discovery motions (to compel, for a protective order, to quash, and the like) that the court's feed has shown since ${fmtDate(since)}, in civil cases that name Judge ${j.short} as referred magistrate judge, with no later order or opinion in the case that names the same relief. The docket entry does not say whether the district judge referred the motion; in this court discovery motions in a referred case usually go to the magistrate judge. Referral is on file for most civil cases, not all.`);
  const t = $('mg-await-table').querySelector('tbody'); if (t.children.length > 10) capKids(t, 10, 'Show all ' + fmt.int(t.children.length) + ' motions', $('mg-await-table').parentNode);
  return rows;
}
const MG_TABS = [['opinions', 'Written opinions'], ['awaiting', 'Discovery motions awaiting'], ['referred', 'Referred cases'], ['conferences', 'Settlement conferences'], ['requirements', 'Requirements']];
let mgTabs = null; let mgTab = 'opinions';
function showMgTab() { mgTabs.set(mgTab); document.querySelectorAll('#page-magistrate .mg-pane').forEach((p) => { p.hidden = p.dataset.tab !== mgTab; p.setAttribute('aria-labelledby', mgTabs.panelId(p.dataset.tab)); }); }
function renderMagistrate() {
  const j = magOf(state.mag); const M = magData(); const X = magIndex(); const S = state.stats; const today = todayIso();
  document.title = j.name + ' · Magistrate judges · EDLA Analyzer';
  $('mg-crumb').textContent = j.short; $('mg-name').textContent = j.name; $('mg-code').textContent = j.code;
  $('mg-div').hidden = !j.division; $('mg-div').textContent = j.division ? 'Division ' + j.division : '';
  $('mg-full').textContent = magTitle(j) + (j.former ? ' of this court until December 2022' : '');
  const pick = $('mg-pick'); pick.replaceChildren(...magJudges().map((x) => new Option(x.short + (x.former ? ' (former)' : ''), x.code))); pick.value = j.code;
  const R = M.referred.by[j.code] || { cases: 0, consent: 0, judges: {} };
  const ops = X.ops.filter((o) => o.mj === j.code); const confs = X.confs.filter((c) => c.mj === j.code); const active = X.active.filter((c) => c.mj === j.code);
  const since = M.feed_since ? fmtShort(M.feed_since) : '';
  const meta = 'The page shows counts and case lists. The site does not compute a settlement rate for any one magistrate judge or a rate at which district judges adopt reports and recommendations.';
  $('mg-meta').textContent = meta; $('mg-meta-i').replaceChildren(infoPop([meta, ' ', el('a', { href: 'methodology.html#magistrates', textContent: 'How we count' })], { label: 'What this page counts' }));
  const nRR = ops.filter((o) => o.rr).length;
  { const yr = ops.filter((o) => o.date >= addDays(today, -365)); const latestOp = ops.reduce((a, o) => (o.date > a ? o.date : a), ''); const wait = j.former ? [] : mgAwaitingRows(j.code);
    $('mg-lede').textContent = j.former ? `Magistrate Judge ${j.short} signed ${plural(ops.length, 'written opinion')} on file since Jan. 1, 2022 (${fmt.int(nRR)} reports and recommendations and ${fmt.int(ops.length - nRR)} orders).`
      : `Judge ${j.short} signed ${plural(yr.length, 'written opinion')} in the last 12 months` + (latestOp ? `, the latest on ${fmtDate(latestOp)}` : '') + '. '
      + (wait.length ? `The court's feed shows ${plural(wait.length, 'discovery motion')} awaiting a ruling in cases referred to Judge ${j.short}, the oldest filed ${fmtDate(wait[0].date)}.` : `The court's feed does not show a discovery motion awaiting a ruling in a case referred to Judge ${j.short}.`); }
  $('mg-kpis').replaceChildren(...[
    j.former ? null : factTile({ value: fmt.int(confs.length), label: 'Settlement conference entries', count: 'since ' + since }),
    factTile({ value: fmt.int(active.length), label: 'Active referred cases', count: 'docket entry in the last ' + ACTIVE_DAYS + ' days' }),
    factTile({ value: fmt.int(R.cases), label: 'Referred cases', count: 'civil cases on file' }),
    factTile({ value: fmt.int(R.consent), label: 'Consent cases', count: 'with a written opinion, since 2022' })].filter(Boolean));
  // Tabs: the panes draw with the page; a tab only shows and hides them.
  if (!mgTabs) { mgTabs = tabs({ items: MG_TABS, active: 'opinions', label: 'Sections of the magistrate judge page', onChange: (k) => { mgTab = k; showMgTab(); } }); $('mg-tabs').replaceChildren(mgTabs.el); }
  showMgTab();
  drawMagRules(j);
  $('mg-conf-count').textContent = plural(confs.length, 'entry', 'entries');
  $('mg-conf-cap').replaceChildren(`Docket entries named "Settlement Conference" since ${since} in cases referred to Judge ${j.short}, with what each case's docket showed afterward. The feed does not give the entry's text or say who held the conference. A dismissal or settlement notice after a conference does not show that the case settled at the conference. `,
    el('a', { href: 'methodology.html#magistrates', textContent: 'Method' }));
  confTable('mg-conf-table', confs, false);
  noteMark('h-mg-conf', $('mg-conf-cap').textContent);
  if (confs.length) setHead('h-mg-conf', `The docket shows ${plural(confs.length, 'settlement conference entry', 'settlement conference entries')} since ${fmtDate(M.feed_since)} in cases referred to Judge ${j.short}.`);
  { const t = $('mg-conf-table').querySelector('tbody'); capKids(t, 5, 'Show all ' + t.children.length + ' entries', $('mg-conf-table').parentNode); }
  // Written opinions by year
  const y0 = 2022; const y1 = +today.slice(0, 4);
  const years = d3.range(y0, y1 + 1).map((y) => { const v = ops.filter((o) => o.date.slice(0, 4) === String(y)); return { y, orders: v.filter((o) => !o.rr).length, rr: v.filter((o) => o.rr).length, part: y === y1 ? 'to date' : '' }; })
    .filter((r) => !j.former || r.orders + r.rr);
  $('mg-years-legend').replaceChildren(legendItem('var(--judge)', 'Orders'), legendItem('var(--judge-2)', 'Reports and recommendations'));
  const yo = d3.sum(years, (y) => y.orders); const yr = d3.sum(years, (y) => y.rr);
  if (yo + yr) setHead('h-mg-years', `Judge ${j.short} has signed ${fmt.int(yo + yr)} written opinions since Jan. 1, 2022: ${fmt.int(yr)} reports and recommendations and ${fmt.int(yo)} orders.`);
  const textN = ops.filter((o) => o.src === 'opinion_text').length;
  $('mg-years-note').textContent = `Opinions Judge ${j.short} signed, since Jan. 1, 2022.` + (X.lastReport ? ` Through ${fmtDate(X.lastReport)} the signer is the one PACER's Written Opinions Report names` + (textN ? `; ${fmt.int(textN)} later or unlisted ${textN === 1 ? 'opinion was' : 'opinions were'} read from the signature block.` : '.') : '')
    + (years.some((r) => r.part) ? ' * Year to date.' : '');
  const orders = ops.filter((o) => !o.rr); const named = orders.filter((o) => o.mcat);
  if (mgF.code !== j.code) mgF = { code: j.code, cat: '', oc: '', rr: null, year: '' };
  const redraw = () => { drawMgOps(j, ops); const t = $('mg-ops-table'); t.scrollIntoView({ block: 'start', behavior: 'smooth' }); };
  drawMgGrid(j, named, (cat, oc) => { mgF = { ...mgF, cat, oc, rr: null, year: '' }; redraw(); });
  yearColumns($('mg-years'), years.length ? years : [{ y: y1, orders: 0, rr: 0 }], (y) => { mgF = { ...mgF, cat: '', oc: '', rr: null, year: y }; redraw(); });
  const rrs = ops.filter((o) => o.rr); const rcount = d3.rollup(rrs, (v) => v.length, (o) => o.about || '');
  const rrows = RR_ABOUT.map(([k, label]) => ({ label, n: rcount.get(k) || 0, onclick: () => { mgF = { ...mgF, cat: '', oc: '', rr: k, year: '' }; redraw(); } })).filter((r) => r.n);
  $('mg-rr').replaceChildren(el('p', { className: 'cap', textContent: `${plural(rrs.length, 'report and recommendation', 'reports and recommendations')}, by what the clerk's docket text says each addresses. What the district judge did with each is not counted. A row lists the reports.` }),
    rrows.length ? countBars(rrows) : el('p', { className: 'empty', textContent: 'None on file.' }));
  const dj = judgesAlpha().map((d) => ({ label: 'Judge ' + d.name, n: R.judges[d.code] || 0, href: judgeHref(d.code) })).filter((d) => d.n).sort((x, y) => y.n - x.n || x.label.localeCompare(y.label));
  if (R.cases) { const td = dj.slice().sort((a, b) => b.n - a.n)[0]; if (td.n) setHead('h-mg-dj', `${td.label} has the most civil cases referred to Judge ${j.short}: ${fmt.int(td.n)} of ${fmt.int(R.cases)}.`); }
  if (rrows.length) setHead('h-mg-rr', `The largest subject of Judge ${j.short}'s ${fmt.int(rrs.length)} reports and recommendations is ${rrows.slice().sort((a, b) => b.n - a.n)[0].label.replace(/^(?!Social)(.)/, (c) => c.toLowerCase())}: ${fmt.int(rrows.slice().sort((a, b) => b.n - a.n)[0].n)}.`);
  const other = R.judges[''] || 0;
  $('mg-dj-cap').textContent = `The ${plural(R.cases, 'civil case')} on file that name Judge ${j.short} as referred magistrate judge, by the case's district judge, most first.` + (other ? ` ${fmt.int(other)} more are before other judges or have no judge on file.` : '');
  $('mg-dj').replaceChildren(R.cases ? countBars(dj) : el('p', { className: 'empty', textContent: 'None on file.' }));
  drawMgOps(j, ops);
  drawMgAwaiting(j);
  // Active referred cases
  const alim = active.length; const acols = ['Case', 'Name', 'District judge', 'Last docket entry'];
  $('mg-active-cap').textContent = `Civil cases that name Judge ${j.short} as referred magistrate judge and have a docket entry in the last ${ACTIVE_DAYS} days. Referral is on file for ${pctOf(M.referred.named, M.referred.civil)} of civil cases, so the list is not complete.`;
  $('mg-active-table').replaceWith(el('table', { className: 't', id: 'mg-active-table' }, thead(acols), el('tbody', {}, ...(active.length ? active.slice(0, alim).map((c) => el('tr', {},
    el('td', { className: 'txt' }, caseNumLink(c.case, '', 'case')), el('td', { className: 'ev', textContent: c.title || '' }), djCell(c.judge), el('td', { className: 'mono', textContent: fmtMDY(c.last) })))
    : noRows(acols.length, j.former ? 'None.' : 'None on file.')))));
  $('mg-active-count').textContent = '';
  setHead('h-mg-active', `${plural(active.length, 'civil case')} referred to Judge ${j.short} had a docket entry in the last ${ACTIVE_DAYS} days.`);
  noteMark('h-mg-active', $('mg-active-cap').textContent);
  { const t = $('mg-active-table').querySelector('tbody'); capKids(t, 5, 'Show all ' + t.children.length + ' cases', $('mg-active-table').parentNode); }
  $('mg-active-more').hidden = true;
  // Captions move behind the info marks; bar lists stop at five.
  [['mg-rr', 'h-mg-rr']].forEach(([bx, h]) => { const c = $(bx).querySelector('p.cap'); if (c) { noteMark(h, c.textContent); c.remove(); } });
  noteMark('h-mg-dj', $('mg-dj-cap').textContent); noteMark('h-mg-years', $('mg-years-note').textContent);
  [['mg-dj', 'district judges'], ['mg-rr', 'subjects']].forEach(([bx, w]) => { const L = $(bx).querySelector('.sbars, .cbars') || $(bx).firstElementChild; if (L && L.children.length > 5) capKids(L, 5, 'Show all ' + L.children.length + ' ' + w); });
}

export { SIGN_LABEL, countBars, followedText, magHref, magIndex, magJudges, magOf, magRows, renderMagistrate, renderMagistrates, rrLabel, thead };
