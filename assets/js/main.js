import { cmdOpen, fitShell, initShell, renderKit, renderLibrary } from './shell.js';
import { renderToday } from './today.js';
import { $, FEW, LEGACY, NAV, OC_SEGS, PAGES, RAW, TABLES, addDays, buildCases, compute, emptyFinder, findHref, fmtDate, hashFor, judgeHref, legendItem, ocVar, readHash, state, store, todayIso, watchList, wireTable, writeHash } from './shared.js';
import { drawCourt, drawHours, drawJudgeOrder, drawLive, findJudges, fitNav, renderJudges, renderLog, renderNotices, spotlight } from './home.js';
import { drawFeed, renderJudge } from './judge.js';
import { renderCompare } from './compare.js';
import { renderOpinions } from './opinions.js';
import { remo, renderMotions } from './motions.js';
import { drawTrialLists, renderTrials } from './trials.js';
import { renderActivity, resetActCache } from './activity.js';
import { renderCalendar, resetCalCache } from './calendar.js';
import { caseData, caseHref, drawLookup, markSeen, renderCase, renderCases, toggleWatch } from './cases.js';
import { downloadCsv } from './csv.js';
import { magHref, magOf, renderMagistrate, renderMagistrates } from './magistrates.js';
import { CNS, counselStale, drawCnDetail, drawCnList, drawCnSugg, renderCounsel } from './counsel.js';
import { askWire, omnibox, omnis } from './command.js';
// ------------------------------------------------------------ render
const RENDER = { today: renderToday, library: renderLibrary, kit: renderKit, judges: renderJudges, judge: renderJudge, compare: renderCompare, cases: renderCases, case: renderCase, notices: renderNotices, activity: renderActivity, calendar: renderCalendar, opinions: renderOpinions, motions: renderMotions, trials: renderTrials, counsel: renderCounsel, magistrates: renderMagistrates, magistrate: renderMagistrate, log: renderLog };
function render() {
  const S = state.stats;
  if (state.page === 'judge' && !S.names[state.judge]) state.page = 'judges';
  if (state.page === 'magistrate' && !magOf(state.mag)) state.page = 'magistrates';
  document.body.dataset.page = state.page;
  if (state.page !== 'case' || (state.caseSeen && state.caseSeen.id !== state.caseId)) { state.caseSeen = null; state.caseAll = false; state.caseAllDecided = false; }
  PAGES.forEach((p) => { const s = $('page-' + p); if (s) s.hidden = p !== state.page; });
  document.querySelectorAll('[data-nav]').forEach((a) => {
    const k = a.dataset.nav; a.href = k === 'judges' ? '#judges' : hashFor(k, { f: emptyFinder(), mo: { type: 'r12' } });
    if (NAV[state.page] === k) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  document.querySelectorAll('.period button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.period === state.period)));
  document.querySelectorAll('[data-since]').forEach((n) => { n.textContent = 'Since ' + fmtDate(S.since[n.dataset.since]); });
  drawLive();
  RENDER[state.page]();
  writeHash();
}
let lastPeriod = null; let lastPage = '';

function update() {
  if (!state.data) return;
  if (state.period !== lastPeriod) { state.stats = compute(state.data, state.period); lastPeriod = state.period; }
  const pageKey = state.page + '/' + state.judge + '/' + (state.page === 'case' ? state.caseId : state.page === 'magistrate' ? state.mag : state.page === 'motions' ? (state.mo.type === 'pending' ? 'pending' : 'type') : state.page === 'counsel' ? state.cn.atty + '|' + state.cn.firm : '');
  render();
  if (pageKey !== lastPage) { if (lastPage) window.scrollTo({ top: 0 }); lastPage = pageKey; }
  if (state.homeJump) { state.homeJump = false; if (state.page === 'judges') $('home-court').scrollIntoView(); }
}

async function load() {
  const names = ['opinions', 'orders', 'judges', 'calendar', 'runs', 'outcomes', 'motions', 'judge_pages', 'feed', 'hearings', 'status', 'dockets', 'notices', 'submission_dates', 'appeals', 'case_activity', 'trade_secrets', 'trials', 'magistrates', 'magistrate_pages', 'idb_trials', 'trial_judges', 'cjra', 'ao_trials'];
  const OPTIONAL = { cjra: {}, ao_trials: {}, trial_judges: { judges: {} }, idb_trials: { rows: [] }, magistrates: {}, magistrate_pages: { judges: [] }, trials: { trials: [], decisions: [] }, outcomes: [], motions: [], feed: [], hearings: [], dockets: [], judge_pages: { judges: [] }, status: {}, notices: {}, submission_dates: {}, appeals: {}, case_activity: {}, trade_secrets: { cases: [] } };
  $('status').textContent = 'Loading the docket data…';
  try {
    const files = await Promise.all(names.map((n) => fetch('data/' + n + '.json', { cache: 'no-cache' })
      .then((r) => { if (!r.ok) { if (n in OPTIONAL) return OPTIONAL[n]; throw new Error(n + ' ' + r.status); } return r.json(); })));
    state.data = Object.fromEntries(names.map((n, i) => [n, files[i]]));
    state.cases = buildCases(state.data);
    state.pages = Object.fromEntries(((state.data.judge_pages || {}).judges || []).map((r) => [r.code, r]));
  } catch (e) {
    const s = $('status'); s.textContent = 'The data files did not load. Reload the page to try again.'; s.className = 'status err';
    return;
  }
  $('status').textContent = '';
  refreshData();  // started first, so a drawing error below does not stop the page from staying current
  readHash();  // again, now that judge names can be resolved
  update();
}

// ------------------------------------------------------------ wiring
document.querySelectorAll('[data-legend="outcomes"]').forEach((n) => n.replaceChildren(...OC_SEGS.map(([k, l]) => legendItem(`var(${ocVar(k)})`, l)), legendItem('transparent', 'Fewer than ' + FEW + ' rulings', 'few'), legendItem('var(--o-granted)', 'All judges', 'thin')));
document.querySelectorAll('[data-legend="types"]').forEach((n) => n.replaceChildren(legendItem('var(--judge)', 'Dispositive rulings'), legendItem('var(--court)', 'Other opinions and R&Rs')));
omnibox($('omni-top'));
askWire();
initShell();
$('jfind').addEventListener('input', findJudges);
$('jfind').addEventListener('keydown', (e) => {
  if (e.key === 'Escape') { e.target.value = ''; findJudges(); }
  if (e.key === 'Enter') { const c = $('cards').querySelector('.jcard:not(.miss)'); if (c) location.hash = c.getAttribute('href'); }
});
$('cards').addEventListener('pointerover', (e) => { const c = e.target.closest('.jcard'); if (c && e.pointerType === 'mouse') spotlight(c); });
$('cards').addEventListener('pointerleave', () => spotlight(null));
$('cards').addEventListener('focusin', (e) => spotlight(e.target.closest('.jcard')));
$('cards').addEventListener('focusout', (e) => { if (!$('cards').contains(e.relatedTarget)) spotlight(null); });
Object.keys(TABLES).forEach(wireTable);
document.querySelectorAll('.period button').forEach((b) => b.addEventListener('click', () => { state.period = b.dataset.period; update(); }));
$('theme').addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
  document.documentElement.dataset.theme = next; store.set('edla-theme', next); if (state.stats) render();
});
$('j-pick').addEventListener('change', (e) => { location.hash = judgeHref(e.target.value); });
$('j-print').addEventListener('click', () => window.print());
$('j-copy').addEventListener('click', (e) => {
  const b = e.currentTarget; const done = () => { b.textContent = 'Link copied'; b.classList.add('done'); setTimeout(() => { b.textContent = 'Copy link'; b.classList.remove('done'); }, 1600); };
  if (navigator.clipboard) navigator.clipboard.writeText(location.href).then(done, () => window.prompt('Copy this link:', location.href)); else window.prompt('Copy this link:', location.href);
});
$('j-op-q').addEventListener('input', (e) => { state.jf.q = e.target.value; drawFeed(); });
$('j-op-type').addEventListener('change', (e) => { state.jf.type = e.target.value; drawFeed(); });
$('cmp-add').addEventListener('change', (e) => { if (e.target.value) location.hash = hashFor('compare', { cmp: [...state.cmp, e.target.value] }); });
const refind = (patch) => { Object.assign(state.f, patch); state.limit = 100; if (state.stats) { renderOpinions(); writeHash(); } };
$('op-q').addEventListener('input', (e) => refind({ q: e.target.value }));
// The text box searches on a pause in typing, on Enter, and on its button; the line under it answers at once.
let ftTimer; const ftGo = () => { clearTimeout(ftTimer); refind({ text: $('op-text').value.trim() }); };

$('op-text').addEventListener('input', (e) => { clearTimeout(ftTimer); const v = e.target.value.trim();
  if (v && v !== state.f.text) { $('op-ft-status').hidden = false; $('op-ft-status').textContent = 'Searching the text of the opinions…'; }
  ftTimer = setTimeout(ftGo, 350); });
$('op-text').addEventListener('keydown', (e) => { if (e.key === 'Enter') ftGo(); });
$('op-text-go').addEventListener('click', ftGo);
$('op-judge').addEventListener('change', (e) => refind({ judge: e.target.value }));
$('op-type').addEventListener('change', (e) => refind({ type: e.target.value }));
$('op-outcome').addEventListener('change', (e) => refind({ oc: e.target.value }));
$('op-pdf').addEventListener('change', (e) => refind({ pdf: e.target.checked }));
$('op-more').addEventListener('click', () => { state.limit += 200; renderOpinions(); });
const retrials = (patch) => { Object.assign(state.tr, patch); if (state.stats) { if ('judge' in patch) renderTrials(); else drawTrialLists(); writeHash(); } };
$('tr-csv').addEventListener('click', () => downloadCsv(state.tr.view === 'closed' ? 'trh' : 'tr'));
$('tr-judge').addEventListener('change', (e) => retrials({ judge: e.target.value }));
$('tr-q').addEventListener('input', (e) => retrials({ q: e.target.value }));
const recn = (patch) => { Object.assign(state.cn, patch, { limit: 100, dlimit: 100 }); if (state.stats) { renderCounsel(); writeHash(); } };
$('cn-q').addEventListener('input', (e) => recn({ q: e.target.value, ...(state.cn.atty || state.cn.firm ? { atty: '', firm: '' } : {}) }));
$('cn-q').addEventListener('focus', () => { if (state.stats && CNS) drawCnSugg(); });
$('cn-q').addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== $('cn-q') && !$('cn-sugg').contains(document.activeElement)) $('cn-sugg').hidden = true; }, 150));
$('cn-q').addEventListener('keydown', (e) => {
  const first = $('cn-sugg').querySelector('a');
  if (e.key === 'Escape') $('cn-sugg').hidden = true;
  else if (e.key === 'ArrowDown' && first && !$('cn-sugg').hidden) { e.preventDefault(); first.focus(); }
  else if (e.key === 'Enter' && first && !$('cn-sugg').hidden) { e.preventDefault(); location.hash = first.getAttribute('href'); $('cn-sugg').hidden = true; } });
$('cn-sugg').addEventListener('keydown', (e) => { const a = document.activeElement; if (e.key === 'ArrowDown' && a.nextElementSibling) { e.preventDefault(); a.nextElementSibling.focus(); }
  if (e.key === 'ArrowUp') { e.preventDefault(); (a.previousElementSibling || $('cn-q')).focus(); } if (e.key === 'Escape') { $('cn-sugg').hidden = true; $('cn-q').focus(); } });
$('cn-sugg').addEventListener('click', () => { $('cn-sugg').hidden = true; });
$('cn-side').addEventListener('change', (e) => recn({ side: e.target.value }));
$('cn-judge').addEventListener('change', (e) => recn({ judge: e.target.value }));
$('cn-year').addEventListener('change', (e) => recn({ year: e.target.value }));
$('cn-more').addEventListener('click', () => { state.cn.limit += 200; drawCnList(); });
$('cn-d-more').addEventListener('click', () => { state.cn.dlimit += 200; drawCnDetail(); });
const remotion = (patch) => { Object.assign(state.mt, patch, { limit: 100 }); if (state.stats) { renderMotions(); writeHash(); } };
$('mo-who').addEventListener('change', (e) => remo({ who: e.target.value }));
$('mo-sub').addEventListener('change', (e) => remo({ sub: e.target.value }));
$('mo-grp').addEventListener('change', (e) => remo({ grp: e.target.value }));
$('mo-span').addEventListener('change', (e) => remo({ span: e.target.value }));
$('mo-rank').addEventListener('change', (e) => remo({ rank: e.target.value === 'granted' ? '' : e.target.value }));
$('mo-oc').addEventListener('change', (e) => remo({ oc: e.target.value }));
$('mo-sort').addEventListener('change', (e) => remo({ sort: e.target.value === 'new' ? '' : e.target.value }));
$('mo-read-more').addEventListener('click', () => remo({ limit: state.mo.limit + 50 }));
const moText = () => { const q = $('mo-text').value.trim(); if (q) location.hash = findHref({ ...JSON.parse($('mo-text').dataset.preset || '{}'), text: q }); };
$('mo-text').addEventListener('keydown', (e) => { if (e.key === 'Enter') moText(); });
$('mo-text-go').addEventListener('click', moText);
$('mt-view').addEventListener('change', (e) => remotion({ view: e.target.value }));
$('mt-judge').addEventListener('change', (e) => remotion({ judge: e.target.value }));
$('mt-q').addEventListener('input', (e) => remotion({ q: e.target.value }));
$('mt-more').addEventListener('click', () => { state.mt.limit += 200; renderMotions(); });
document.querySelectorAll('#oc-seg button').forEach((b) => b.addEventListener('click', () => { state.ocGroup = b.dataset.g; drawCourt(); }));
const recal = (patch) => { Object.assign(state.cal, patch); if (state.stats) { renderCalendar(); writeHash(); } };
$('cal-judge').addEventListener('change', (e) => recal({ judge: e.target.value }));
document.querySelectorAll('#cal-view button').forEach((b) => b.addEventListener('click', () => recal({ view: b.dataset.v === 'month' ? '' : b.dataset.v })));
// A day on the grid: a click or Enter picks it; the arrow keys move a day or a week, across months.
$('cal-grid').addEventListener('click', (e) => { const c = e.target.closest('.cday'); if (c) recal({ date: c.dataset.date === todayIso() ? '' : c.dataset.date }); });
$('cal-grid').addEventListener('keydown', (e) => {
  const c = e.target.closest('.cday'); const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key];
  if (!c || !step) return;
  e.preventDefault(); const d = addDays(c.dataset.date, step); recal({ date: d === todayIso() ? '' : d });
});
const react = (patch) => { Object.assign(state.act, patch, { limit: 300 }); if (state.stats) { renderActivity(); writeHash(); } };
$('act-q').addEventListener('input', (e) => react({ q: e.target.value }));
$('act-judge').addEventListener('change', (e) => react({ judge: e.target.value }));
$('act-days').addEventListener('change', (e) => react({ days: e.target.value }));
$('act-more').addEventListener('click', () => { state.act.limit += 500; renderActivity(); });
const LIVE_FILES = ['opinions', 'orders', 'calendar', 'outcomes', 'motions', 'feed', 'hearings', 'dockets', 'notices', 'submission_dates', 'appeals', 'case_activity', 'trade_secrets', 'trials', 'magistrates'];
// v, the check time, makes each read after a new check a fresh address, so no cached copy from before it is served.
const getJson = (base, n, v) => fetch(base + n + '.json' + (v ? '?v=' + encodeURIComponent(v) : ''), { cache: 'no-cache' })
  .then((r) => (r.ok ? r.json() : null)).catch(() => null);
// Stamps carry a UTC offset ("2026-11-01T01:10-06:00"), so they are compared as instants, not as text.
const when = (s) => Date.parse(s || '') || 0;
const latestRun = (runs) => (runs || []).reduce((a, r) => Math.max(a, when(r.at)), 0);
let refreshing = false;
async function refreshData() {
  if (!state.data || refreshing || document.visibilityState !== 'visible') return;
  refreshing = true;
  try {
    let base = RAW || 'data/';
    let st = await getJson(base, 'status');
    if (!st && RAW) { base = 'data/'; st = await getJson(base, 'status'); }
    if (!st || !st.checked || when(st.checked) <= when((state.data.status || {}).checked)) return;
    const runs = await getJson(base, 'runs', st.checked);
    const fresh = runs && latestRun(runs) > latestRun(state.data.runs);
    if (fresh) {
      const files = await Promise.all(LIVE_FILES.map((n) => getJson(base, n, st.checked)));
      if (files.some((f, i) => !f && !['dockets', 'notices', 'submission_dates', 'appeals', 'case_activity', 'trade_secrets', 'trials', 'magistrates'].includes(LIVE_FILES[i]))) return;  // a partial read could mix two updates; try again next time
      LIVE_FILES.forEach((n, i) => { if (files[i]) state.data[n] = files[i]; });
      state.data.runs = runs;
      state.cases = buildCases(state.data);
      resetActCache(); resetCalCache(); lastPeriod = null;
      counselStale();  // the counsel files are read again the next time a page needs them
    }
    state.data.status = st;
    if (fresh) update();  // new data: recount and redraw the page in place
    else { drawLive(); if (['judges', 'activity', 'log', 'cases', 'notices'].includes(state.page)) RENDER[state.page](); }  // the check time only
  } finally { refreshing = false; }
}
setInterval(refreshData, 5 * 60 * 1000);
setInterval(() => { if (state.stats && document.visibilityState === 'visible') drawLive(); }, 60 * 1000);
document.addEventListener('visibilitychange', refreshData);
$('cl-q').addEventListener('input', () => { state.lookActive = 0; drawLookup(); });
$('cl-q').addEventListener('keydown', (e) => {
  const L = state.lookList || [];
  if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && L.length) { e.preventDefault(); state.lookActive = (state.lookActive + (e.key === 'ArrowDown' ? 1 : -1) + L.length) % L.length; drawLookup(); }
  else if (e.key === 'Enter') { e.preventDefault(); const c = L[state.lookActive || 0]; if (c) location.hash = caseHref(c.case); }
  else if (e.key === 'Escape') { e.target.value = ''; drawLookup(); }
});
$('cw-table').addEventListener('click', (e) => { const tr = e.target.closest('tbody tr.go'); if (tr && !e.target.closest('a,button')) location.hash = tr.dataset.href; });
$('cw-share').addEventListener('click', (e) => {
  const url = location.origin + location.pathname + '#cases?w=' + watchList().map((x) => x.case).join(',');
  const b = e.currentTarget; const done = () => { b.textContent = 'Link copied'; setTimeout(() => { b.textContent = 'Share list'; }, 1600); };
  if (navigator.clipboard) navigator.clipboard.writeText(url).then(done, () => window.prompt('Copy this link:', url)); else window.prompt('Copy this link:', url);
});
$('cw-seen').addEventListener('click', () => { watchList().forEach((w) => markSeen(w.case, caseData(w.case).latest)); renderCases(); });
$('c-watch').addEventListener('click', () => { toggleWatch(state.caseId); state.caseSeen = null; renderCase(); });
$('c-copy').addEventListener('click', (e) => {
  const b = e.currentTarget; const done = () => { b.textContent = 'Link copied'; b.classList.add('done'); setTimeout(() => { b.textContent = 'Copy link'; b.classList.remove('done'); }, 1600); };
  if (navigator.clipboard) navigator.clipboard.writeText(location.href).then(done, () => window.prompt('Copy this link:', location.href)); else window.prompt('Copy this link:', location.href);
});
$('c-print').addEventListener('click', () => window.print());
$('c-more').addEventListener('click', () => { state.caseAll = true; renderCase(); });
$('mg-pick').addEventListener('change', (e) => { location.hash = magHref(e.target.value); });
$('mg-ops-more').addEventListener('click', () => { state.mgLimit += 100; renderMagistrate(); });
$('mg-active-more').addEventListener('click', () => { state.mgAll = true; renderMagistrate(); });
const mspot = (card) => { const g = $('mcards'); g.querySelectorAll('.jcard.lit').forEach((c) => { if (c !== card) c.classList.remove('lit'); }); if (card) card.classList.add('lit'); g.classList.toggle('spot', !!card); };
$('mcards').addEventListener('pointerover', (e) => { const c = e.target.closest('.jcard'); if (c && e.pointerType === 'mouse') mspot(c); });
$('mcards').addEventListener('pointerleave', () => mspot(null));
$('mcards').addEventListener('focusin', (e) => mspot(e.target.closest('.jcard')));
$('mcards').addEventListener('focusout', (e) => { if (!$('mcards').contains(e.relatedTarget)) mspot(null); });
$('hours-judge').addEventListener('change', (e) => { state.hoursJudge = e.target.value; drawHours(); });
$('jr-by').addEventListener('change', (e) => { state.rankBy = e.target.value === 'perday' ? '' : e.target.value; drawJudgeOrder(); writeHash(); });
document.querySelectorAll('[data-csv]').forEach((b) => b.addEventListener('click', () => downloadCsv(b.dataset.csv)));
$('court-csv').addEventListener('click', () => downloadCsv('court'));
document.addEventListener('keydown', (e) => {
  const typing = /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement.tagName);
  if (e.key === '/' && !typing && !e.metaKey && !e.ctrlKey) {
    const o = omnis.find((x) => x.root.offsetParent !== null && getComputedStyle(x.root).visibility !== 'hidden');
    e.preventDefault(); if (o && o.root.id !== 'omni-top') o.input.focus(); else cmdOpen();
  } else if ((e.key === '[' || e.key === ']') && !typing && !e.metaKey && !e.ctrlKey && !e.altKey && state.page === 'judge') {
    location.hash = $(e.key === '[' ? 'j-prev' : 'j-next').getAttribute('href');
  } else if (e.key === 'Escape' && typing) document.activeElement.blur();
});
window.addEventListener('hashchange', () => {
  // A link within the page ("Skip to content", a case page's figures) names an element, not a page: go to it and keep the address.
  const id = location.hash.slice(1);
  const target = /^[\w-]+$/.test(id) && !PAGES.includes(id) && !Object.hasOwn(LEGACY, id) ? document.getElementById(id) : null;
  if (target) { writeHash(); target.scrollIntoView(); if (target.hasAttribute('tabindex')) target.focus({ preventScroll: true }); return; }
  readHash(); update();
});
let rt; window.addEventListener('resize', () => { fitShell(); clearTimeout(rt); rt = setTimeout(() => state.stats && render(), 150); });

if (document.fonts && document.fonts.ready) document.fonts.ready.then(fitShell);  // the tabs' width changes once IBM Plex Sans loads
readHash();
fitShell();
load();

export { recal, render };
