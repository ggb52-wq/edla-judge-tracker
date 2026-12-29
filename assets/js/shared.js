const fmt = { int: d3.format(','), d1: d3.format('.1f'), d2: d3.format('.2f'), pct0: d3.format('.0%') };
fmt.med = (v) => (Number.isInteger(v) ? fmt.int(v) : fmt.d1(v));  // medians of counts can land on a half
const utc = (s) => new Date(s + 'T00:00:00Z');
const iso = (d) => d.toISOString().slice(0, 10);
const MON = ['Jan.', 'Feb.', 'March', 'April', 'May', 'June', 'July', 'Aug.', 'Sept.', 'Oct.', 'Nov.', 'Dec.'];
const fmtShort = (s) => (/^\d{4}-\d{2}-\d{2}/.test(s || '') ? MON[+s.slice(5, 7) - 1] + ' ' + +s.slice(8, 10) : '');
const fmtDate = (s) => (/^\d{4}-\d{2}-\d{2}/.test(s || '') ? fmtShort(s) + ', ' + s.slice(0, 4) : '');
const fmtMDY = (s) => s.slice(5, 7) + '/' + s.slice(8, 10) + '/' + s.slice(2, 4);
const isDate = (s) => /^\d{4}-\d{2}-\d{2}$/.test(s || '');  // a bare YYYY-MM-DD date
const fmtMonth = (m) => d3.utcFormat('%B %Y')(utc(m + '-01'));
const addDays = (s, n) => { const d = utc(s); d.setUTCDate(d.getUTCDate() + n); return iso(d); };
const daysBetween = (a, b) => Math.round((utc(b) - utc(a)) / 864e5);
const later = (a, b) => (a > b ? a : b);
const median = (v) => { const s = v.slice().sort((a, b) => a - b); const m = s.length / 2; return s.length ? (s.length % 2 ? s[Math.floor(m)] : (s[m - 1] + s[m]) / 2) : 0; };
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const $ = (id) => document.getElementById(id);
const el = (tag, props, ...kids) => { const n = document.createElement(tag); Object.assign(n, props || {}); n.append(...kids.flat().filter((k) => k != null && k !== false)); return n; };
// Where the browser blocks storage, settings and the watchlist last until the tab closes instead of not at all.
const mem = new Map();
// store.watch(f) calls f(key) after each write, which is how a signed-in reader's saved cases reach the account (account.js).
const storeWatchers = new Set();
const store = { get: (k) => { try { return localStorage.getItem(k); } catch (e) { return mem.has(k) ? mem.get(k) : null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { mem.set(k, v); } storeWatchers.forEach((f) => { try { f(k); } catch (e) { /* a watcher's error does not stop the write */ } }); },
  watch: (f) => { storeWatchers.add(f); return () => storeWatchers.delete(f); } };
// Headings state a finding as a sentence computed from the data; the label already in the page is the fallback.
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
const sinceWhen = (from) => (state.period ? 'in the last ' + state.period + ' days' : 'since ' + fmtDate(from));
function setHead(id, text) { const n = $(id); if (!n || !text) return; n.classList.add('finding'); const t = n.firstChild; if (t && t.nodeType === 3) t.nodeValue = text; else n.prepend(text); }
const DAYS_LONG = ['Sundays', 'Mondays', 'Tuesdays', 'Wednesdays', 'Thursdays', 'Fridays', 'Saturdays'];
const joinAnd = (a) => (a.length > 2 ? a.slice(0, -1).join(', ') + ', and ' + a[a.length - 1] : a.length === 2 ? a[0] + ' and ' + a[1] : a[0] || '');
const ord = (n) => { const v = n % 100; return n + (['th', 'st', 'nd', 'rd'][(v - 20) % 10] || ['th', 'st', 'nd', 'rd'][v] || 'th'); };
const hourClock = (h) => (h % 12 || 12) + ':00 ' + (h < 12 ? 'a.m.' : 'p.m.');
const plural = (n, one, many) => fmt.int(n) + ' ' + (n === 1 ? one : (many || one + 's'));

// Each written opinion falls in exactly one ruling type, checked in this order.
const CATS = [['r12', 'Rule 12'], ['r56', 'Rule 56'], ['trial', 'Trial and post-trial'], ['rr', 'Magistrate R&Rs'], ['other', 'Other opinions']];
const category = (o) => (Number(o.rr) ? 'rr' : Number(o.r12) ? 'r12' : Number(o.r56) ? 'r56' : Number(o.merits) ? 'trial' : 'other');
const zeroCats = () => Object.fromEntries(CATS.map(([k]) => [k, 0]));
const catLabel = Object.fromEntries(CATS);
const meritsOf = (c) => c.r12 + c.r56 + c.trial;

// A motion ruling names a motion ("Order on Motion to Dismiss"); clerk events such as "Terminate Motions" do not count.
const isMotion = (o) => !Number(o.rr) && /\bmotion\s+(to|for|in)\b/i.test(o.event || '');
// Motion categories, from the Rule 12 / Rule 56 flags first and then the motion's name in the docket event.
const MCATS = [['r12', 'Rule 12'], ['r56', 'Rule 56'], ['discovery', 'Discovery'], ['daubert', 'Daubert / expert'], ['limine', 'In limine'],
  ['injunction', 'Injunction / TRO'], ['remand', 'Remand'], ['arbitration', 'Arbitration'], ['reconsideration', 'Reconsideration'], ['stay', 'Stay'], ['default', 'Default judgment'],
  ['fees', 'Attorney fees'], ['othermotion', 'Other motions']];
const mcatLabel = Object.fromEntries(MCATS);
// A motion to compel arbitration, an appraisal, mediation, or a settlement is not a discovery motion, and a motion to
// quash service or a jury demand is not one either (until Nov. 12, 2026 "compel" and "quash" alone made a ruling a
// discovery ruling, which put 99 arbitration rulings there).
const ARBITRATION_RE = /arbitrat|a rbitration/i;
const DISCOVERY_RE = /compel(?!\s+(?:appraisal|mediation|settlement|enforcement|compliance with (?:the )?settlement))|protective order|quash(?!\s+(?:service|jury|summons|(?:the\s+)?indictment))|discovery|deposition|subpoena|interrogator|\bproduc(?:e|tion)\b|requests? for admission|medical examination/i;
const MCAT_RULES = [['remand', /remand/i], ['limine', /in limine/i], ['daubert', /daubert|exclude|expert/i], ['arbitration', ARBITRATION_RE],
  ['discovery', DISCOVERY_RE],
  ['injunction', /restraining order|injunction|\btro\b/i], ['reconsideration', /reconsider/i], ['stay', /motion to stay\b/i],
  ['default', /default/i], ['fees', /attorney'?s? fees|\bfees\b/i]];
const motionCategory = (o) => {
  if (!isMotion(o)) return '';
  if (Number(o.r12)) return 'r12';
  if (Number(o.r56)) return 'r56';
  const hit = MCAT_RULES.find(([, re]) => re.test(o.event || ''));
  return hit ? hit[0] : 'othermotion';
};
const MCAT_LONG = { r12: 'Rule 12 (dismissal, pleadings)', r56: 'Rule 56 (summary judgment)' };

// Outcomes of motion rulings. "unclear" means the order text was read and no outcome was found.
const OUTCOMES = { granted: 'Granted', granted_leave: 'Granted, leave to amend', partial: 'Granted in part', denied: 'Denied', denied_wop: 'Denied without prejudice',
  mixed: 'Mixed', moot: 'Moot', other: 'Other', unclear: 'Not determined' };
const KNOWN = ['granted', 'granted_leave', 'partial', 'denied', 'denied_wop', 'mixed', 'moot', 'other'];
// Outcome families: rates and bars group "granted, leave to amend" with granted and "denied without prejudice" with denied.
const FAMILY = { granted_leave: 'granted', denied_wop: 'denied' };
const family = (v) => FAMILY[v] || v;
const ocMatch = (o, f) => (f === 'known' ? KNOWN.includes(o.oc) : f === 'none' ? isMotion(o) && !KNOWN.includes(o.oc)
  : f === 'rest' ? ['mixed', 'moot', 'other'].includes(o.oc) : (f === 'granted' || f === 'denied') ? family(o.oc) === f : o.oc === f);
const OC_SEGS = [['granted', 'Granted'], ['partial', 'Granted in part'], ['denied', 'Denied'], ['rest', 'Mixed, moot, or other']];
const ocVar = (k) => '--o-' + (k === 'rest' ? 'other' : k);
const ocColor = (v) => css(ocVar(['granted', 'partial', 'denied'].includes(family(v)) ? family(v) : 'rest'));
const OC_SRC = { manual: 'entered by hand', docket_text: 'read from the docket text', opinion_text: 'read from the order', govinfo_text: 'read from the order (GovInfo copy)' };
const FEW = 5;
const GROUPS = { r12: 'Rule 12', r56: 'Rule 56', all: 'All motions' };
const inGroup = (o, g) => isMotion(o) && (g === 'all' || Number(o[g]) === 1);
const TYPE_OPTS = [['', 'All rulings'], ['merits', 'Dispositive rulings'], ['r12', 'Rule 12'], ['r56', 'Rule 56'], ['trial', 'Trial and post-trial'], ['rr', 'Magistrate R&Rs'], ['other', 'Other opinions'],
  ['|', 'Motion category'], ['motion', 'Any motion ruling'], ...MCATS.slice(2)];
const typeLabel = Object.fromEntries(TYPE_OPTS);

// Links go to the opinion's PDF (GovInfo or CourtListener), else its CourtListener docket entry, else a CourtListener search.
const CL = 'https://www.courtlistener.com/';
const CL_PDF = 'https://storage.courtlistener.com/recap/';
const GOV_PDF = 'https://www.govinfo.gov/content/pkg/USCOURTS-laed-';
const REPO = 'https://github.com/ggb52-wq/edla-judge-tracker';
const linkKind = (o) => (typeof o.pdf === 'string' && (o.pdf.startsWith(CL_PDF) || o.pdf.startsWith(GOV_PDF)) ? 'pdf'
  : typeof o.url === 'string' && o.url.startsWith(CL + 'docket/') ? 'page' : 'search');
const opinionLink = (o, kind) => (kind === 'pdf' ? o.pdf : kind === 'page' ? o.url
  : CL + '?type=r&court=laed&docket_number=' + encodeURIComponent(o.case));
const recordLink = (o) => REPO + '/issues/new?template=outcome.yml&title=' + encodeURIComponent('Outcome: ' + o.case + ' doc ' + o.doc)
  + '&case=' + encodeURIComponent(o.case) + '&doc=' + encodeURIComponent(o.doc);

const PAGES = ['today', 'library', 'kit', 'judges', 'judge', 'compare', 'cases', 'case', 'notices', 'activity', 'calendar', 'opinions', 'motions', 'trials', 'counsel', 'magistrates', 'magistrate', 'log', 'standard', 'citations', 'splits'];
// The menu: Today, Judges, Counsel, My cases, Motions, and Library, which holds the reference pages.
const NAV = { today: 'today', judges: 'judges', judge: 'judges', compare: 'judges', cases: 'cases', case: 'cases', counsel: 'counsel', motions: 'motions', library: 'library', kit: 'library', notices: 'library', activity: 'library', calendar: 'library', opinions: 'library', trials: 'library', magistrates: 'library', magistrate: 'library', log: 'library', standard: 'library', citations: 'judges', splits: 'library' };
const VIEWS = [['orders', 'Civil orders'], ['opinions', 'Written opinions'], ['outcomes', 'Motion rulings'], ['ranked', 'Judges in order'], ['pending', 'Pending cases'], ['appeals', 'Fifth Circuit'], ['weekdays', 'Orders by weekday'], ['hours', 'Orders by hour']];
// Addresses from the earlier, tabbed layout still open the matching page.
// The Requirements and Trade secrets pages were removed Nov. 6, 2026; their addresses open Home.
// The Court page's tables moved to the bottom of Home on Nov. 10, 2026: #court/outcomes opens Home at that table.
const LEGACY = { overview: ['judges'], rules: ['judges'], tradesecrets: ['judges'], court: ['judges', 'orders'], orders: ['judges', 'orders'], outcomes: ['judges', 'outcomes'], finder: ['opinions'] };
const emptyFinder = () => ({ q: '', judge: '', type: '', oc: '', pdf: false, month: '', year: '', text: '', by: '', ask: '' });
// #standard?judge=LMA&motion=r12b6&side=oppose&cite=ecf&own=0&x=prose,notice: the legal-standard draft (assets/js/standard.js).
// The defaults (the moving party's brief, R. Doc. cites, the judge's own rulings cited) stay out of the address.
const STD_CITES = ['rdoc', 'ecf', 'slip', 'wl'];
const stdEmpty = () => ({ judge: '', motion: '', side: 'move', cite: 'rdoc', own: true, x: [] });
function stdFromParams(p, code) {
  const motion = p.get('motion') || ''; const cite = p.get('cite') || '';
  return { judge: code ? code(p.get('judge') || '') : p.get('judge') || '', motion: /^[a-z0-9]{1,16}$/.test(motion) ? motion : '', side: p.get('side') === 'oppose' ? 'oppose' : 'move',
    cite: STD_CITES.includes(cite) ? cite : 'rdoc', own: p.get('own') !== '0', x: [...new Set((p.get('x') || '').split(',').filter((k) => /^[a-z0-9_-]{1,24}$/.test(k)))].slice(0, 12) };
}
function stdToParams(s, p) {
  if (s.judge) p.set('judge', s.judge); if (s.motion) p.set('motion', s.motion); if (s.side === 'oppose') p.set('side', 'oppose');
  if (s.cite && s.cite !== 'rdoc') p.set('cite', s.cite); if (s.own === false) p.set('own', '0'); if (s.x && s.x.length) p.set('x', s.x.join(','));
  return p;
}
// #citations?tab=read&judge=SSV&group=m&by=all&measure=fk&year=2025: citations and readability (assets/js/writing.js).
const CIT_MEASURES = ['fre', 'fk', 'smog', 'fog'];
const citEmpty = () => ({ tab: 'cited', judge: '', group: 'd', by: 'others', measure: 'fre', year: '' });
function citFromParams(p) {
  const e = citEmpty(); const j = p.get('judge') || ''; const y = p.get('year') || '';
  return { tab: p.get('tab') === 'read' ? 'read' : 'cited', judge: /^[A-Za-z' .-]{1,24}$/.test(j) ? j : '', group: ['m', 'f'].includes(p.get('group')) ? p.get('group') : e.group,
    by: p.get('by') === 'all' ? 'all' : 'others', measure: CIT_MEASURES.includes(p.get('measure')) ? p.get('measure') : 'fre', year: /^\d{4}$/.test(y) ? y : '' };
}
function citToParams(c, p) {
  if (c.tab === 'read') p.set('tab', 'read'); if (c.judge) p.set('judge', c.judge); if (c.group && c.group !== 'd') p.set('group', c.group);
  if (c.tab !== 'read') { if (c.by === 'all') p.set('by', 'all'); }
  else { if (c.measure && c.measure !== 'fre') p.set('measure', c.measure); if (c.year) p.set('year', c.year); }
  return p;
}
// #splits?judge=BSL&area=Insurance&motion=r56&status=conflict&q=LIGA&id=liga-substitution: questions on which the
// court's judges have disagreed (assets/js/splits.js, data/splits.json).
const SP_STATUS = { conflict: 'Direct conflict', approach: 'Difference in approach', resolved: 'Resolved' };
const spEmpty = () => ({ judge: '', area: '', motion: '', status: '', q: '', id: '' });
function spFromParams(p) {
  const j = p.get('judge') || ''; const st = p.get('status') || ''; const id = p.get('id') || '';
  return { judge: /^[A-Z]{2,5}$/.test(j) ? j : '', area: (p.get('area') || '').slice(0, 60), motion: /^[a-z0-9]{2,20}$/.test(p.get('motion') || '') ? p.get('motion') : '',
    status: Object.hasOwn(SP_STATUS, st) ? st : '', q: (p.get('q') || '').slice(0, 120), id: /^[a-z0-9-]{1,80}$/.test(id) ? id : '' };
}
function spToParams(c, p) {
  ['judge', 'area', 'motion', 'status', 'q', 'id'].forEach((k) => { if (c[k]) p.set(k, c[k]); });
  return p;
}
const state = { page: 'today', judge: '', cmp: [], vs: [], view: 'orders', period: '', f: emptyFinder(), limit: 100,
  mt: { view: 'past', q: '', judge: '', limit: 100 }, mo: { type: 'r12', who: '', sub: '', grp: '', span: '', rank: '', by: '', oc: '', sort: '', limit: 15 }, jf: { q: '', type: '', judge: '' }, ocGroup: 'r12', hoursJudge: '', rankBy: '', sorts: {},
  rtab: '', jtab: '', act: { q: '', judge: '', kind: '', days: '7', limit: 300, date: '' }, cal: { date: '', judge: '', view: '', cats: [] }, tr: { q: '', judge: '', view: 'closed' }, cn: { q: '', side: '', judge: '', year: '', nos: '', party: '', view: '', atty: '', firm: '', limit: 100, dlimit: 100 }, mag: '', mtab: '', mgLimit: 25, mgAll: false, std: stdEmpty(), cit: citEmpty(), sp: spEmpty(), editor: false, data: null, stats: null, cases: [], pages: {} };
const editorParam = new URLSearchParams(location.search).get('editor');
if (editorParam === '1' || editorParam === '0') store.set('edla-editor', editorParam);
state.editor = store.get('edla-editor') === '1';

// ------------------------------------------------------------ calculations
// Estimated submission date (Local Rule 7.2): a motion noticed for submission is filed at least 15 days before the date
// it is noticed for, so the estimate is the first of the judge's civil submission dates 15 or more days after filing.
// Only motions argued on a submission date: consent, ex parte, scheduling, and counsel motions get no estimate.
// Dates come from the court's posted lists (data/submission_dates.json `dates`) and, before Nov. 6, 2026, from each
// section's interval stepped back (`inferred`).
const NOTICED_RE = /^(?:dismiss(?!\s+(?:party|case)\b)|(?:partial )?summary judgment|judgment on the pleadings|compel|protective order|quash|strike|in limine|exclude|sanctions|stay|reconsideration|remand|vacate|set aside|reopen|transfer|consolidate|intervene|attorney fees|default judgment|new trial|certify class|sever|bifurcate|recuse|substitute party)\b/i;
const SUBMIT_LEAD_DAYS = 15;
function subCalendars(D) {
  return Object.fromEntries(Object.entries((D.submission_dates || {}).judges || {}).map(([code, r]) => {
    const inferred = new Set(r.inferred || []);
    return [code, { all: [...new Set([...(r.dates || []), ...inferred])].sort(), inferred }];
  }));
}
const isNoticed = (event) => splitEvents(event).some((e) => NOTICED_RE.test(e.replace(/^.*?\bmotion\s+(?:to|for)\s+/i, '')));
function estSubmit(m, cals) {
  const c = m.judge && cals[m.judge];
  if (!c || !c.all.length || !isNoticed(m.event)) return null;
  const target = addDays(m.date, SUBMIT_LEAD_DAYS);
  if (target < c.all[0]) return null;   // earlier dates not known
  const date = c.all.find((d) => d >= target);
  return date ? { date, inferred: c.inferred.has(date) } : null;
}

function compute(D, period) {
  const H = new Set(D.calendar.filter((r) => r.kind === 'holiday').map((r) => r.date));
  const pick = (k) => (D.calendar.find((r) => r.kind === k) || {}).date;
  const through = pick('through');
  // Written opinions arrive a day or more after orders, so they are counted only through their own date (never past the orders').
  const opThrough = [through, pick('opinions_through')].filter(Boolean).sort()[0];
  const floor = period ? addDays(through, 1 - Number(period)) : '';
  // The morning order search moves `through` to today before the day's orders are entered, so the day of the latest
  // check is left out of orders per working day (numerator and working days) until a check runs on a later day.
  // Totals and lists keep the day's orders. Until Dec. 18, 2026 the day counted at once and each rate dipped each morning.
  const checkDay = String((D.status || {}).checked || '').slice(0, 10);
  const rateThrough = /^\d{4}-\d\d-\d\d$/.test(checkDay) && through >= checkDay ? addDays(checkDay, -1) : through;
  const opFloor = period ? addDays(opThrough, 1 - Number(period)) : '';
  const workdays = (a, b) => { const out = []; for (let d = utc(a); d <= utc(b); d.setUTCDate(d.getUTCDate() + 1)) { const w = d.getUTCDay(); if (w > 0 && w < 6 && !H.has(iso(d))) out.push(iso(d)); } return out; };
  const OC = new Map((D.outcomes || []).map((r) => [r.case + '|' + r.doc, r]));
  // Orders a magistrate judge signed (data/magistrates.json). The opinion stays in the district judge's opinion counts,
  // as before; the district judge's motion outcomes, times to ruling, and motion-type counts leave it out.
  const MJ = new Map((((D.magistrates || {}).opinions) || []).filter((r) => !Number(r.rr)).map((r) => [r.case + '|' + r.doc, r.mj]));
  const names = Object.fromEntries(D.judges.map((j) => [j.code, j.name]));
  const bench = Object.fromEntries(D.judges.map((j) => [j.code, j.bench_start]));

  const opStart = later(pick('opinions_start'), opFloor);
  // Days between Written Opinions Report periods that no report covers: their opinions are missing, so they are not working days for opinion rates.
  const gapDays = new Set(); D.calendar.filter((r) => r.kind === 'opinions_gap').forEach((r) => { for (let d = r.date; d <= r.to; d = addDays(d, 1)) gapDays.add(d); });
  const orStart = later(pick('orders_start'), floor);
  // Days the checks did not read the docket (data/calendar.json "feed_gap") whose orders CourtListener's record has
  // not yet supplied. Their orders are incomplete, so they are not working days for order rates, and their orders stay
  // out of the per-day counts until `orders` (the last day whose orders are in) reaches them. A gap marked `filled`
  // counts in full. `read`, written by the first reader (Dec. 14 to 16, 2026), marked days from which no entry had been
  // recovered, and is not used.
  const feedGaps = D.calendar.filter((r) => r.kind === 'feed_gap');
  const feedGap = new Set(); feedGaps.filter((r) => !r.filled).forEach((r) => { for (let d = r.orders ? addDays(r.orders, 1) : r.date; d <= r.to; d = addDays(d, 1)) feedGap.add(d); });
  // Dates on which an order set a hearing, by case, for "was a hearing set before the ruling".
  const hearingDays = {};
  D.orders.forEach((o) => { if (/hearing/i.test(o.event || '') && /set/i.test(o.event || '')) (hearingDays[o.case] = hearingDays[o.case] || []).push(o.date); });
  const tally = (G) => {
    const K = G.filter((o) => KNOWN.includes(o.oc)); const n = (v) => K.filter((o) => family(o.oc) === v).length; const exact = (v) => K.filter((o) => o.oc === v).length;
    const days = G.map((o) => o.days).filter((d) => d != null && d >= 0).sort((a, b) => a - b);
    const pages = G.map((o) => o.pages).filter((p) => p != null);
    const asked = G.filter((o) => o.hearing != null);
    return { n: G.length, known: K.length, granted: n('granted'), partial: n('partial'), denied: n('denied'),
      rest: K.length - n('granted') - n('partial') - n('denied'), grantedLeave: exact('granted_leave'), deniedWop: exact('denied_wop'), moot: exact('moot'),
      nDays: days.length, medDays: days.length ? median(days) : null, p25: days.length >= 4 ? d3.quantileSorted(days, 0.25) : null, p75: days.length >= 4 ? d3.quantileSorted(days, 0.75) : null,
      nPages: pages.length, medPages: pages.length ? median(pages) : null,
      nHearing: asked.length, hearings: asked.filter((o) => o.hearing).length };
  };
  const enrich = (o) => {
    const r = OC.get(o.case + '|' + o.doc) || {};
    const filed = /^\d{4}-\d{2}-\d{2}$/.test(r.motion_filed || '') ? r.motion_filed : '';
    // A hearing question is asked only when the whole filing-to-ruling span falls inside the orders window.
    const askHearing = !!filed && filed >= orStart && o.date >= orStart;
    // `ocBy`: each motion's own outcome when the ruling decides two or more (outcomes.json `motions`).
    return { ...o, cat: category(o), mcat: motionCategory(o), mj: MJ.get(o.case + '|' + o.doc) || '', oc: r.outcome || '', ocSrc: r.src || '', motionDoc: r.motion_doc || '',
      ocBy: r.motions ? Object.fromEntries(r.motions) : null,
      filed, days: filed ? daysBetween(filed, o.date) : null, pages: Number(o.pages) > 0 ? Number(o.pages) : null,
      hearing: askHearing ? (hearingDays[o.case] || []).some((d) => d >= filed && d <= o.date) : null };
  };
  const opRows = [];
  const opinions = D.judges.map((j) => {
    const s = later(j.bench_start, opStart);
    const R = D.opinions.filter((o) => o.judge === j.code && o.date >= s && o.date <= opThrough).map(enrich);
    opRows.push(...R);
    const mix = zeroCats(); R.forEach((o) => { mix[o.cat] += 1; });
    const ch = R.filter((o) => !Number(o.rr));
    const mer = ch.filter((o) => Number(o.merits));
    const ds = [...new Set(R.map((o) => o.date))].sort();
    const wd = workdays(s, opThrough).filter((d) => !gapDays.has(d)).length;
    const row = { name: j.name, code: j.code, start: s, working_days: wd, total: R.length, rr: R.length - ch.length, district: ch.length,
      cases: new Set(R.map((o) => o.case)).size, days_with: ds.length, per_week: wd ? ch.length / (wd / 5) : 0, merits: mer.length,
      merits_month: wd ? mer.length / (wd / 21) : 0, r12: mer.filter((o) => Number(o.r12)).length, r56: mer.filter((o) => Number(o.r56)).length, mix,
      last: ds.length ? ds[ds.length - 1] : '', pdf: R.filter((o) => linkKind(o) === 'pdf').length };
    const own = R.filter((o) => !o.mj);  // rulings the district judge signed
    Object.keys(GROUPS).forEach((g) => { const t = tally(own.filter((o) => inGroup(o, g))); Object.keys(t).forEach((k) => { row[g + '_' + k] = t[k]; }); });
    row.cats = Object.fromEntries(MCATS.map(([k]) => [k, tally(own.filter((o) => o.mcat === k))]));
    row.motions = tally(own.filter((o) => isMotion(o)));
    row.mj_motions = R.filter((o) => o.mj && isMotion(o)).length;
    const allPages = R.map((o) => o.pages).filter((p) => p != null);
    row.med_pages = allPages.length ? median(allPages) : 0; row.n_pages = allPages.length;
    // Written opinions against all orders in the same window: how much of this judge's output is flagged as a written opinion.
    const W = R.filter((o) => o.date >= later(orStart, s));
    row.written_window = W.length; row.written_motions = W.filter((o) => isMotion(o)).length;
    return row;
  });
  // Outcomes pooled across every judge, for the "all judges" comparison bars.
  const pool = (get) => { const T = opinions.map(get); const out = {}; ['n', 'known', 'granted', 'partial', 'denied', 'rest', 'nDays'].forEach((k) => { out[k] = d3.sum(T, (t) => t[k]); }); return out; };
  const pooled = { motions: pool((r) => r.motions), ...Object.fromEntries(MCATS.map(([k]) => [k, pool((r) => r.cats[k])])) };
  Object.keys(GROUPS).forEach((g) => { pooled['g_' + g] = pool((r) => ({ n: r[g + '_n'], known: r[g + '_known'], granted: r[g + '_granted'], partial: r[g + '_partial'], denied: r[g + '_denied'], rest: r[g + '_rest'], nDays: 0 })); });

  const months = [];
  for (let d = utc(opStart.slice(0, 7) + '-01'); iso(d) <= opThrough; d.setUTCMonth(d.getUTCMonth() + 1)) months.push(iso(d).slice(0, 7));
  const monthly = months.map((month) => ({ month, dt: utc(month + '-01'), all: zeroCats(), by: {}, gap: [...gapDays].filter((d) => d.startsWith(month) && isWorkday(d, H)).length }));
  const mIndex = Object.fromEntries(months.map((m, i) => [m, monthly[i]]));
  opRows.forEach((o) => {
    const row = mIndex[o.date.slice(0, 7)]; if (!row) return;
    row.all[o.cat] += 1; (row.by[o.judge] = row.by[o.judge] || zeroCats())[o.cat] += 1;
  });

  const allDays = workdays(orStart, rateThrough).filter((d) => !feedGap.has(d));
  const last10 = allDays.slice(-10)[0] || orStart;
  const hours = { all: new Array(24).fill(0), by: {} };
  const dowAll = [0, 0, 0, 0, 0, 0, 0];
  const orders = D.judges.map((j, i) => {
    const s = later(j.bench_start, orStart);
    const R = D.orders.filter((o) => o.judge === j.code && o.date >= s && o.date <= through && !feedGap.has(o.date));
    const timed = R.filter((o) => /^\d\d:\d\d/.test(o.time || ''));
    const hj = new Array(24).fill(0);
    timed.forEach((o) => { const h = +o.time.slice(0, 2); if (h < 24) { hj[h] += 1; hours.all[h] += 1; } });
    hours.by[j.code] = hj;
    const Rr = rateThrough < through ? R.filter((o) => o.date <= rateThrough) : R;   // the orders of complete days
    const wd = workdays(s, rateThrough).filter((d) => !feedGap.has(d)).length;
    const cases = new Set(R.map((o) => o.case)).size;
    const dow = [0, 0, 0, 0, 0, 0, 0];
    R.forEach((o) => { const w = utc(o.date).getUTCDay(); dow[w] += 1; dowAll[w] += 1; });
    const share = (k) => (R.length ? dow[k] / R.length : 0);
    const textOrders = R.filter((o) => /\btext order\b/i.test(o.event || '')).length;
    const motionOrders = R.filter((o) => /\bmotion\s+(to|for|in)\b/i.test(o.event || '')).length;
    const op = opinions[i];
    return { name: j.name, code: j.code, start: s, working_days: wd, orders: R.length, rate_orders: Rr.length, per_day: wd ? Rr.length / wd : 0, cases,
      per_case: cases ? R.length / cases : 0,
      last10: Rr.filter((o) => o.date >= last10).length, mon: share(1), tue: share(2), wed: share(3), thu: share(4), fri: share(5),
      text_orders: textOrders, motion_orders: motionOrders,
      written_share: R.length ? op.written_window / R.length : 0, written_motion_share: motionOrders ? Math.min(1, op.written_motions / motionOrders) : 0 };
  });
  const dowTotal = d3.sum(dowAll);
  const dowCourt = Object.fromEntries([['mon', 1], ['tue', 2], ['wed', 3], ['thu', 4], ['fri', 5]].map(([k, w]) => [k, dowTotal ? dowAll[w] / dowTotal : 0]));

  const monday = (s) => { const d = utc(s); d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7)); return iso(d); };
  const wdays = {};
  allDays.forEach((d) => { const m = monday(d); wdays[m] = (wdays[m] || 0) + 1; });
  const counts = {};
  D.orders.forEach((o) => { if (o.date >= orStart && o.date <= rateThrough && !feedGap.has(o.date) && names[o.judge] && o.date >= bench[o.judge]) { const k = monday(o.date) + '|' + o.judge; counts[k] = (counts[k] || 0) + 1; } });
  const weekly = Object.keys(wdays).sort().map((week) => {
    const row = { week, dt: utc(week) };
    D.judges.forEach((j) => { row[j.code] = (counts[week + '|' + j.code] || 0) / wdays[week]; });
    row.median = median(D.judges.map((j) => row[j.code]));
    row.all = d3.sum(D.judges, (j) => row[j.code]);
    return row;
  });
  orders.forEach((r) => { r.spark = weekly.map((w) => w[r.code]); });

  const newestFirst = (a, b) => (b.date + b.case + b.doc.padStart(6, '0')).localeCompare(a.date + a.case + a.doc.padStart(6, '0'));
  const recent = opRows.slice().sort(newestFirst);
  // Every opinion on file, whatever its date or judge, for case pages and the docket lists.
  const allOpinions = D.opinions.map(enrich).sort(newestFirst);

  // Submitted motions: each motion from the feed, with the order or opinion on file that rules on it (matchRulings()).
  const opDate = new Map(D.opinions.map((o) => [o.case + '|' + o.doc, o]));
  const cited = new Map(); const r12Cited = new Set();
  (D.outcomes || []).forEach((r) => {
    const o = opDate.get(r.case + '|' + r.doc); if (!o) return;
    const at = { doc: r.doc, date: o.date || '' };
    (r.motions || []).forEach(([d]) => { if (d && !cited.has(r.case + '|' + d)) cited.set(r.case + '|' + d, at); });
    if (r.motion_doc) { cited.set(r.case + '|' + r.motion_doc, at); if (Number(o.r12)) r12Cited.add(r.case + '|' + r.motion_doc); }
  });
  const rulingOf = matchRulings(D.motions || [], [...D.orders.map((o) => ({ ...o, kind: 'order' })), ...D.opinions.map((o) => ({ ...o, kind: 'opinion' }))], cited);
  // Every motion on file (the case pages use them all); the Motions page and judge pages use those in the period.
  const cals = subCalendars(D);
  const allMotions = (D.motions || []).map((m0) => {
    // `submit` is the docket text's date when read, else the estimate; `subEst` marks an estimate.
    const est = m0.submit ? null : estSubmit(m0, cals);
    const m = { ...m0, submit: m0.submit || (est ? est.date : ''), subEst: !!est, subInferred: !!(est && est.inferred) };
    const keys = reliefKeys(m.event);
    const ruling = rulingOf.get(m.case + '|' + m.doc) || null; const ruled = ruling ? ruling.date || m.date : '';
    const kind = dismissKind(m, motionKind(m.event), ruled, through, r12Cited);
    const past = !!m.submit && m.submit < through && !ruled;
    return { ...m, core: keys[0] || '', kind, ruled, ruling, past, daysPast: past ? daysBetween(m.submit, through) : null, daysToRule: ruled ? daysBetween(m.date, ruled) : null };
  });
  const motions = allMotions.filter((m) => (!m.judge || names[m.judge]) && m.date <= through && (!floor || m.date >= floor))
    .sort((a, b) => (b.daysPast || -1) - (a.daysPast || -1) || b.date.localeCompare(a.date));
  const motionsSince = (D.motions || []).reduce((s, m) => (s && s < m.date ? s : m.date), '');
  const byJudge = [...D.judges.map((j) => ({ name: j.name, code: j.code })), { name: 'Judge not yet known', code: '' }].map((j) => {
    const M = motions.filter((m) => (m.judge || '') === j.code);
    const P = M.filter((m) => m.past);
    return { ...j, seen: M.length, dated: M.filter((m) => m.submit).length, awaiting: M.filter((m) => !m.ruled).length, past: P.length,
      med_past: P.length ? median(P.map((m) => m.daysPast)) : 0, ruled: M.filter((m) => m.ruled).length };
  }).filter((j) => j.code || j.seen);
  const sum = (rows, k) => d3.sum(rows, (r) => r[k]);
  const medOf = (vals, min = 1) => { const v = vals.filter((x) => x != null); return v.length >= min ? median(v) : null; };
  return {
    through, rateThrough, opThrough, names, tally, opinions, orders, weekly, recent, allOpinions, monthly, gapDays, feedGap, feedGaps, hours, pooled, dowCourt, since: { orders: orStart, opinions: opStart }, workingDays: allDays.length,
    motions, allMotions, motionsSince, motionsByJudge: byJudge,
    totals: {
      orders: sum(orders, 'orders'), perDay: allDays.length ? sum(orders, 'rate_orders') / allDays.length : 0,
      opinions: sum(opinions, 'total'), merits: sum(opinions, 'merits'), motions: sum(opinions, 'all_n'), known: sum(opinions, 'all_known'),
      pdf: sum(opinions, 'pdf'),
      medPerDay: median(orders.map((r) => r.per_day)), medMerits: median(opinions.map((r) => r.merits_month)),
      medPerWeek: median(opinions.map((r) => r.per_week)), medOrders: median(orders.map((r) => r.orders)), medTotal: median(opinions.map((r) => r.total)),
      medDays: medOf(opinions.map((r) => (r.motions.nDays >= FEW ? r.motions.medDays : null)), 3),
      medWrittenShare: median(orders.map((r) => r.written_share)),
      medPages: medOf(opinions.map((r) => (r.n_pages >= FEW ? r.med_pages : null)), 3),
    },
  };
}

// Every case seen in the data, for looking up a case number: its name, its judge, and its latest docket date.
function buildCases(D) {
  const names = Object.fromEntries(D.judges.map((j) => [j.code, j.name]));
  const m = new Map();
  const add = (r, kind) => {
    if (!r.case) return;
    let c = m.get(r.case); if (!c) { c = { case: r.case, title: '', judge: '', last: '', opinions: 0, orders: 0 }; m.set(r.case, c); }
    if (r.title && !c.title) c.title = r.title;
    if (names[r.judge] && (r.date >= c.last || !c.judge)) c.judge = r.judge;
    if (r.date > c.last) c.last = r.date;
    if (kind === 'op') c.opinions += 1; else if (kind === 'or') c.orders += 1;
  };
  D.orders.forEach((r) => add(r, 'or')); D.opinions.forEach((r) => add(r, 'op')); (D.motions || []).forEach((r) => add(r, 'mo'));
  return [...m.values()].map((c) => { const p = c.case.match(/:(\d{2})-[a-z]+-0*(\d+)/i); return { ...c, yy: p ? p[1] : '', num: p ? p[2] : '', lt: (c.case + ' ' + c.title).toLowerCase() }; });
}

// ------------------------------------------------------------ addresses
// #judges · #judge/BSL · #compare/BSL,EEF · #opinions?judge=BSL&type=r12&oc=granted&q=... · #motions · #court/outcomes · #log
// Any of them can carry period=30 or period=90. #overview?judge=BSL and #judge=Africk from the earlier layout still work.
const judgeCode = (v) => { if (!state.data || !v) return ''; const s = String(v).toLowerCase().replace(/[-_]/g, ' '); const j = state.data.judges.find((x) => x.code.toLowerCase() === s || x.name.toLowerCase() === s); return j ? j.code : ''; };
function readHash() {
  let raw = location.hash.slice(1);
  if (raw && !raw.includes('?') && raw.includes('=')) raw = '?' + raw;
  const [path, query] = raw.split('?');
  const p = new URLSearchParams(query || '');
  let decoded = path || ''; try { decoded = decodeURIComponent(decoded); } catch (e) { /* a stray % in a typed address: read it as is */ }
  let parts = decoded.split('/').filter(Boolean);
  if (Object.hasOwn(LEGACY, parts[0] || '')) parts = parts[0] === 'court' && parts[1] ? ['judges', parts[1]] : LEGACY[parts[0]].concat(parts.slice(1));
  let page = PAGES.includes(parts[0]) ? parts[0] : parts.length || p.has('judge') ? 'judges' : 'today';  // an empty address opens Today
  if (page === 'judges' && p.get('judge')) { page = 'judge'; parts = ['judge', p.get('judge')]; }
  if (p.has('vs')) state.vs = p.get('vs').split(',').map(judgeCode).filter(Boolean).slice(0, 3);
  if (p.has('period')) state.period = ['30', '90'].includes(p.get('period')) ? p.get('period') : '';
  state.page = page;
  if (page === 'judge') { state.judge = judgeCode(parts[1] || p.get('judge')); if (p.has('tab')) state.rtab = p.get('tab'); state.jtab = p.get('view') || (p.has('tab') ? 'requirements' : ''); }
  if (page === 'case') { const id = normCase(parts[1]); if (id) state.caseId = id; else page = state.page = 'cases'; }
  if (page === 'cases' && p.get('w') && state.data) {
    const n = importWatch(p.get('w').split(','));
    state.importNote = n ? 'Added ' + plural(n, 'case') + ' to your list.' : 'Those cases are already on your list.';
  }
  const day = p.get('date') || p.get('week') || '';  // a real date ("2026-13-01" would stop the calendar from drawing); "week" is the address before Nov. 15, 2026
  if (page === 'calendar') state.cal = { date: /^\d{4}-\d{2}-\d{2}$/.test(day) && !isNaN(utc(day)) && iso(utc(day)) === day ? day : '', judge: judgeCode(p.get('judge')),
    view: ['week', 'list'].includes(p.get('view')) ? p.get('view') : '', cats: (p.get('show') || '').split(',').filter((c) => ['trial', 'hearing', 'conf', 'sub', 'other'].includes(c)) };
  if (page === 'activity') state.act = { q: p.get('q') || '', judge: judgeCode(p.get('judge')), kind: ACT_KINDS.some(([k]) => k === p.get('kind')) ? p.get('kind') : '',
    days: ['1', '3', '7', '14'].includes(p.get('days')) ? p.get('days') : '7', limit: 300, date: isDate(p.get('date')) ? p.get('date') : '' };
  if (page === 'compare') state.cmp = [...new Set((parts[1] || '').split(',').map(judgeCode).filter(Boolean))].slice(0, 4);
  if (page === 'judges' && VIEWS.some(([k]) => k === parts[1])) { state.view = parts[1]; state.homeJump = true; }   // an address that names a table opens Home at the tables
  if (page === 'judges' && parts[1] === 'ranked') state.rankBy = JRANKS.some(([k]) => k === p.get('by')) ? p.get('by') : '';
  if (page === 'opinions') {
    const f = emptyFinder(); f.q = p.get('q') || ''; f.judge = judgeCode(p.get('judge')); f.type = Object.hasOwn(typeLabel, p.get('type') || '') && p.get('type') !== '|' ? p.get('type') : '';
    f.oc = p.get('oc') || ''; f.pdf = p.get('pdf') === '1'; f.month = /^\d{4}-\d{2}$/.test(p.get('month') || '') ? p.get('month') : ''; f.year = /^\d{4}$/.test(p.get('year') || '') ? p.get('year') : ''; f.text = (p.get('text') || '').slice(0, 200); f.ask = (p.get('ask') || '').slice(0, 600);
    f.by = ['dj', 'mj'].includes(p.get('by')) ? p.get('by') : '';
    state.f = f;
  }
  if (page === 'trials') state.tr = { q: p.get('q') || '', judge: judgeCode(p.get('judge')), view: ['feed', 'decisions'].includes(p.get('view')) ? p.get('view') : 'closed' };
  // #counsel?q=&side=p|d|o|u&judge=&year=<YYYY>|tracked&nos=&party=&view=attorneys|firms|cases&atty=<person key>&firm=<norm>&vs=<the other's key>
  if (page === 'counsel') {
    const side = p.get('side') || ''; const year = p.get('year') || ''; const nos = p.get('nos') || '';
    state.cn = { q: (p.get('q') || '').slice(0, 120), side: (Object.hasOwn(CN_SIDE_CODE, side) ? CN_SIDE_CODE[side] : '') || (['p', 'd', 'o', 'u'].includes(side) ? side : ''), judge: judgeCode(p.get('judge')),
      year: /^\d{4}$/.test(year) || year === 'tracked' ? year : '', nos: CASE_GROUPS.some(([k]) => k === nos) ? nos : '', view: ['attorneys', 'firms', 'cases'].includes(p.get('view')) ? p.get('view') : '',
      atty: (p.get('atty') || '').slice(0, 160), firm: p.get('atty') ? '' : (p.get('firm') || '').slice(0, 200), party: (p.get('party') || '').slice(0, 160), vs: (p.get('vs') || '').slice(0, 200), limit: 100, dlimit: 100 };
  }
  if (page === 'magistrate') { const m = magCode(parts[1]); if (m !== state.mag) { state.mag = m; state.mtab = ''; state.mgLimit = 25; state.mgAll = false; } }
  if (page === 'standard') state.std = stdFromParams(p, judgeCode);
  if (page === 'citations') state.cit = citFromParams(p);
  if (page === 'splits') state.sp = spFromParams(p);
  // #motions/r56?judge=BSL&motion=partial&cases=insurance&decided=2025 is one kind of motion; #motions/pending is the
  // list of motions awaiting a ruling (the page's earlier form, which an address with view= still opens).
  if (page === 'motions') {
    const t = parts[1] || '';
    if (t === 'pending' || (!t && p.has('view'))) { state.mo = { ...state.mo, type: 'pending' }; state.mt.judge = judgeCode(p.get('judge')); state.mt.view = ['past', 'pending', 'all'].includes(p.get('view')) ? p.get('view') : 'past'; if (p.has('kind')) { const k = p.get('kind'); state.mtKind = k === 'procedural' || MCATS.some(([c]) => c === k) ? k : ''; } }
    else state.mo = { type: mcatLabel[t] ? t : 'r12', who: whoCode(p.get('judge')), sub: p.get('motion') || '', grp: p.get('cases') || '', span: p.get('decided') || '', rank: p.get('rank') || '', by: p.get('by') || '', oc: p.get('oc') || '', sort: p.get('sort') || '', limit: 15 };
  }
}
// Who decided: a district judge, a magistrate judge, or all of either ("dj", "mj").
const whoCode = (v) => (v === 'dj' || v === 'mj' ? v : judgeCode(v) || (state.data ? magCode(v) : ''));
function hashFor(page, o = {}) {
  const p = new URLSearchParams(); let path = page;
  if (page === 'judge') { path += '/' + o.judge; if (o.jtab) p.set('view', o.jtab); if (o.tab) p.set('tab', o.tab); }
  if (page === 'case') path += '/' + o.caseId;
  if (page === 'magistrate') path += '/' + o.mag;
  if (page === 'calendar' && o.cal) { const c = o.cal; if (c.date) p.set('date', c.date); if (c.judge) p.set('judge', c.judge); if (c.view) p.set('view', c.view);
    if (c.cats && c.cats.length && c.cats.join() !== 'trial,hearing,conf,sub') p.set('show', c.cats.join(',')); }
  if (page === 'activity' && o.act) { const a = o.act; if (a.q) p.set('q', a.q); if (a.judge) p.set('judge', a.judge); if (a.kind) p.set('kind', a.kind); if (a.date) p.set('date', a.date); else if (a.days && a.days !== '7') p.set('days', a.days); }
  if (page === 'compare' && o.cmp && o.cmp.length) path += '/' + o.cmp.join(',');
  if (page === 'judges' && o.view) path += '/' + o.view;
  if (page === 'judges' && o.view === 'ranked' && o.rankBy) p.set('by', o.rankBy);
  if (page === 'opinions' && o.f) { const f = o.f; if (f.q) p.set('q', f.q); if (f.judge) p.set('judge', f.judge); if (f.type) p.set('type', f.type); if (f.oc) p.set('oc', f.oc); if (f.pdf) p.set('pdf', '1'); if (f.month) p.set('month', f.month); if (f.year) p.set('year', f.year); if (f.text) p.set('text', f.text); if (f.by) p.set('by', f.by); if (f.ask) p.set('ask', f.ask); }
  if (page === 'counsel' && o.cn) { const c = o.cn; if (c.q) p.set('q', c.q); if (c.side) p.set('side', c.side); if (c.judge) p.set('judge', c.judge); if (c.year) p.set('year', c.year); if (c.nos) p.set('nos', c.nos); if (c.party) p.set('party', c.party);
    if (c.view && !c.atty && !c.firm) p.set('view', c.view); if (c.atty) p.set('atty', c.atty); else if (c.firm) p.set('firm', c.firm); if ((c.atty || c.firm) && c.vs) p.set('vs', c.vs); }
  if (page === 'standard' && o.std) stdToParams(o.std, p);
  if (page === 'citations' && o.cit) citToParams(o.cit, p);
  if (page === 'splits' && o.sp) spToParams(o.sp, p);
  if (page === 'trials' && o.tr) { if (o.tr.q) p.set('q', o.tr.q); if (o.tr.judge) p.set('judge', o.tr.judge); if (o.tr.view && o.tr.view !== 'closed') p.set('view', o.tr.view); }
  if (page === 'motions') {
    const m = o.mo || { type: 'r12' }; path += '/' + (m.type || 'r12');
    if (m.type === 'pending') { const t = o.mt || {}; if (t.judge) p.set('judge', t.judge); if (t.view && t.view !== 'past') p.set('view', t.view); const k = o.mt === state.mt ? state.mtKind : t.kind; if (k) p.set('kind', k); }
    else { if (m.who) p.set('judge', m.who); if (m.sub) p.set('motion', m.sub); if (m.grp) p.set('cases', m.grp); if (m.span) p.set('decided', m.span); if (m.rank) p.set('rank', m.rank); if (m.by) p.set('by', m.by); if (m.oc) p.set('oc', m.oc); if (m.sort) p.set('sort', m.sort); }
  }
  if (state.period) p.set('period', state.period);
  return '#' + path + (p.toString() ? '?' + p : '');
}
const currentHash = () => hashFor(state.page, { caseId: state.caseId, mag: state.mag, judge: state.judge, cmp: state.cmp, view: state.view === 'orders' ? '' : state.view, rankBy: state.rankBy, f: state.f, mt: state.mt, mo: state.mo, act: state.act, cal: state.cal, tr: state.tr, cn: state.cn, std: state.std, cit: state.cit, sp: state.sp,
  jtab: state.page === 'judge' ? state.jtab : '', tab: state.page === 'judge' && state.jtab === 'requirements' && (state.pages[state.judge] || { sections: [] }).sections.some((x) => slug(x.title) === state.rtab) ? state.rtab : '' });
const slug = (t) => String(t).toLowerCase().replace(/&/g, 'and').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const judgeHref = (code) => hashFor('judge', { judge: code });
const findHref = (preset) => hashFor('opinions', { f: { ...emptyFinder(), ...preset } });
function writeHash() { const h = currentHash(); if (location.hash !== h) history.replaceState(null, '', h); }
const judgesAlpha = () => state.data.judges.slice().sort((a, b) => a.name.localeCompare(b.name));

// ------------------------------------------------------------ tooltip: one floating box for charts and [data-tip] elements
const tipEl = $('tip'); let tipFrom = '';

function tipShow(lines, x, y, from) {
  tipEl.replaceChildren(...lines.map((l, i) => {
    if (l && typeof l === 'object') { const k = el('i'); k.style.background = l.color; return el('div', { className: 'row' }, k, el('b', { textContent: l.value }), el('span', { textContent: l.label })); }
    return el('div', { className: i === 0 ? 'tk' : /^(Click|Open)/.test(l) ? 'th' : '', textContent: l });
  }));
  tipEl.hidden = false; tipFrom = from || 'chart';
  const r = tipEl.getBoundingClientRect();
  let L = x + 14; let T = y + 16;
  if (L + r.width > innerWidth - 8) L = Math.max(8, x - r.width - 14);
  if (T + r.height > innerHeight - 8) T = Math.max(8, y - r.height - 12);
  tipEl.style.left = L + 'px'; tipEl.style.top = T + 'px';
}
function tipHide() { tipEl.hidden = true; tipFrom = ''; }
document.addEventListener('pointermove', (e) => {
  const t = e.target.closest && e.target.closest('[data-tip]');
  if (t) tipShow(t.dataset.tip.split('\n'), e.clientX, e.clientY, 'attr'); else if (tipFrom === 'attr') tipHide();
});
document.addEventListener('focusin', (e) => { const t = e.target.closest && e.target.closest('[data-tip]'); if (t) { const r = t.getBoundingClientRect(); tipShow(t.dataset.tip.split('\n'), r.left, r.bottom, 'attr'); } });
document.addEventListener('focusout', () => { if (tipFrom === 'attr') tipHide(); });
document.addEventListener('scroll', tipHide, { passive: true });

// ------------------------------------------------------------ small components
const pctOf = (n, d) => (d ? fmt.pct0(n / d) : '—');
// Readable label ink for a fill color.
// Label ink on a filled shape: white or near-black, whichever reads at the higher WCAG contrast ratio.
const inkOn = (c) => { const r = d3.rgb(c); const lin = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const L = 0.2126 * lin(r.r) + 0.7152 * lin(r.g) + 0.0722 * lin(r.b); return (L + 0.05) / 0.0546 > 1.05 / (L + 0.05) ? '#0a0d12' : '#ffffff'; };

// A 100% bar of coded outcomes. opts: { href(k) for links, labels: true to print shares inside wide segments, thin, few }
function ocBar(t, opts = {}) {
  if (!t || !t.known) return el('div', { className: 'ocbar empty' + (opts.thin ? ' thin' : ''), textContent: opts.thin ? '' : (t && t.n ? 'outcomes not yet read' : 'no rulings') });
  const few = !opts.thin && t.known < FEW;
  const bar = el('div', { className: 'ocbar' + (opts.thin ? ' thin' : '') + (few ? ' few' : '') });
  const who = opts.who ? opts.who + ': ' : '';
  OC_SEGS.forEach(([k, label]) => {
    const v = t[k]; if (!v) return;
    const share = v / t.known;
    const detail = k === 'granted' && t.grantedLeave ? `, ${fmt.int(t.grantedLeave)} with leave to amend` : k === 'denied' && t.deniedWop ? `, ${fmt.int(t.deniedWop)} without prejudice` : k === 'rest' && t.moot ? `, ${fmt.int(t.moot)} moot` : '';
    const tip = [who + label + ' ' + fmt.pct0(share), `${fmt.int(v)} of ${plural(t.known, 'ruling')} with a known outcome${detail}`].concat(few ? ['Fewer than ' + FEW + ' rulings with a known outcome'] : [], opts.href ? ['Click to list these opinions'] : []).join('\n');
    const seg = opts.href ? el('a', { href: opts.href(k) }) : el('span');
    seg.className = 'seg-' + k; seg.style.width = `calc(${share * 100}% - ${2 * (1 - share)}px)`; seg.dataset.tip = tip;
    if (opts.labels && !few && share >= (opts.min || 0.17)) { seg.textContent = fmt.pct0(share); seg.style.color = inkOn(css(ocVar(k))); }
    if (opts.href) seg.setAttribute('aria-label', label + ' ' + fmt.pct0(share) + ', ' + fmt.int(v) + ' of ' + fmt.int(t.known));
    bar.append(seg);
  });
  return bar;
}
// Where one judge's figure falls among all judges: a tick per judge, the median, and this judge as a dot.
function strip(values, mine, format, label, who = ['This judge', 'median judge', 'judges']) {
  const v = values.filter((x) => x != null && Number.isFinite(x));
  if (v.length < 3 || mine == null) return null;
  const hi = d3.max(v) || 1; const pos = (x) => (x / hi) * 100;
  const med = median(v);
  const box = el('div', { className: 'strip' });
  box.dataset.tip = [label, who[0] + ' ' + format(mine) + ' · ' + who[1] + ' ' + format(med), 'All ' + v.length + ' ' + who[2] + ': ' + format(d3.min(v)) + ' to ' + format(hi)].join('\n');
  box.append(el('span', { className: 'base' }), ...v.map((x) => { const i = el('i'); i.style.left = pos(x) + '%'; return i; }));
  const m = el('b'); m.style.left = pos(med) + '%'; const me = el('em'); me.style.left = pos(mine) + '%';
  box.append(m, me);
  return box;
}
// A judge's place among the judges on one figure (added Dec. 14, 2026): 1 is the highest figure, or the lowest when
// asc is set (days to ruling). Judges with the same figure share a place. Fewer than three figures give no place.
function placeOf(values, mine, asc) {
  const v = values.filter((x) => x != null && Number.isFinite(x));
  if (v.length < 3 || mine == null || !Number.isFinite(mine)) return null;
  return { rank: 1 + v.filter((x) => (asc ? x < mine : x > mine)).length, n: v.length, tied: v.filter((x) => x === mine).length > 1 };
}
// "3rd highest of 16 judges"; the first and the last place read "Highest" and "Lowest". words: [first, last].
function placeText(values, mine, words = ['highest', 'lowest'], asc = false, lead = '') {
  const pl = placeOf(values, mine, asc); if (!pl) return '';
  const last = !pl.tied && pl.rank === pl.n; const first = pl.rank === 1;
  const t = (pl.tied ? 'tied for ' : '') + (last ? words[1] : first ? words[0] : ord(pl.rank) + ' ' + words[0]) + ' of ' + pl.n + ' judges';
  return lead ? lead + t : cap(t);
}
// A headline figure: label, value, a line of context, and optionally the position strip.
function kpi({ label, value, unit, sub, na, stripEl, href, tip, place }) {
  const node = el(href ? 'a' : 'div', { className: 'kpi' + (na ? ' na' : '') });
  if (href) node.href = href;
  if (tip) node.title = tip;
  node.append(el('span', { className: 'l', textContent: label }), el('span', { className: 'v' }, value, unit ? el('small', { textContent: unit }) : null));
  if (sub) node.append(el('span', { className: 's' }, sub));
  if (place) node.append(el('span', { className: 's pl', textContent: place }));
  if (stripEl) node.append(stripEl);
  return node;
}
const fact = (k, v, sub) => el('div', { className: 'fact' }, el('span', { textContent: k }), el('b', { textContent: v }), el('small', { textContent: sub }));
function outcomePill(o) {
  if (!o.oc) return isMotion(o) ? el('span', { className: 'pill none', textContent: 'Outcome not read', title: 'The site has not read an outcome for this ruling yet' }) : null;
  const i = el('i'); i.style.background = o.oc === 'unclear' ? 'transparent' : ocColor(o.oc);
  if (o.oc === 'unclear') i.style.boxShadow = 'inset 0 0 0 1px ' + css('--ink-3');
  return el('span', { className: 'pill', title: 'Outcome ' + (OC_SRC[o.ocSrc] || 'on file') }, i, OUTCOMES[o.oc] || o.oc, o.ocSrc === 'manual' ? el('small', { textContent: 'hand' }) : null);
}
const numLink = (text, href, title) => el('a', { className: 'n', href, textContent: text, title: title || 'List these opinions' });
const legendItem = (color, label, kind) => { const i = el('i', { className: kind || '' }); i.style.background = color; return el('span', {}, i, label); };
function fillTypeSelect(sel) {
  if (sel.options.length) return;
  let group = null;
  TYPE_OPTS.forEach(([k, label]) => { if (k === '|') { group = el('optgroup', { label }); sel.append(group); } else (group || sel).append(new Option(label, k)); });
}

// Filters used by the opinion search and the judge page's list. type: a ruling type, "merits", "motion", or a motion category.
const typeMatch = (o, type) => !type || (type === 'merits' ? Number(o.merits) && !Number(o.rr) : type === 'motion' ? isMotion(o) : mcatLabel[type] ? o.mcat === type : o.cat === type);
const textMatch = (o, q) => !q || (o.case + ' ' + o.title + ' ' + o.event).toLowerCase().includes(q);

// ------------------------------------------------------------ charts
function frame(box, H, label) {
  const W = Math.max(220, Math.floor(box.clientWidth || 300));
  const svg = d3.create('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('width', W).attr('height', H).attr('role', 'img').attr('aria-label', label);
  box.replaceChildren(svg.node());
  return { svg, W };
}
// Chart colors are CSS variables set as styles, so a theme switch or the print sheet restyles a drawn chart.
const axisStyle = (g) => g.attr('font-size', null).attr('font-family', null)
  .call((a) => a.select('.domain').remove()).call((a) => a.selectAll('line').attr('stroke', null).style('stroke', 'var(--line)'));
const emptyChart = (box, H, text) => { const { svg, W } = frame(box, H, text); svg.append('text').attr('class', 'empty').attr('x', W / 2).attr('y', H / 2).attr('text-anchor', 'middle').text(text); };

// Lines over weeks; a crosshair snaps to the nearest week and lists every series.
function lineChart(box, { rows, series, fmtY, H = 168, label, href, yMax }) {
  if (rows.length < 2) { emptyChart(box, H, 'Not enough weeks in this period'); return; }
  const m = { t: 8, r: 12, b: 22, l: 30 };
  const { svg, W } = frame(box, H, label);
  const x = d3.scaleUtc(d3.extent(rows, (r) => r.dt), [m.l, W - m.r]);
  const y = d3.scaleLinear([0, (yMax || d3.max(rows, (r) => d3.max(series, (s) => s.get(r))) || 1) * 1.08], [H - m.b, m.t]).nice(4);
  // One label per drawn week, thinned to fit: d3's own time ticks fall back to every week and collide at phone width.
  const step = Math.ceil(rows.length / Math.max(2, Math.floor((W - m.l - m.r) / 62)));
  svg.append('g').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).tickValues(rows.filter((_, i) => (rows.length - 1 - i) % step === 0).map((r) => r.dt)).tickFormat(d3.utcFormat('%b %-d')).tickSize(0).tickPadding(8)).call(axisStyle);
  svg.append('g').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(4).tickSize(-(W - m.l - m.r)).tickPadding(6).tickFormat(d3.format('~g'))).call(axisStyle);
  const last = rows[rows.length - 1];
  series.slice().reverse().forEach((s) => {
    svg.append('path').datum(rows).attr('fill', 'none').style('stroke', s.color).attr('stroke-width', 2).attr('stroke-linejoin', 'round').attr('stroke-linecap', 'round')
      .attr('d', d3.line().x((r) => x(r.dt)).y((r) => y(s.get(r))));
    svg.append('circle').attr('cx', x(last.dt)).attr('cy', y(s.get(last))).attr('r', 4).style('fill', s.color).style('stroke', 'var(--panel)').attr('stroke-width', 2);
  });
  const rule = svg.append('line').attr('y1', m.t).attr('y2', H - m.b).style('stroke', 'var(--ink-3)').attr('stroke-width', 1).attr('opacity', 0);
  const hit = svg.append('rect').attr('x', m.l).attr('y', 0).attr('width', W - m.l - m.r).attr('height', H - m.b).attr('fill', 'transparent')
    .on('pointermove', (e) => {
      const t = x.invert(d3.pointer(e)[0]);
      const r = rows.reduce((best, q) => (Math.abs(q.dt - t) < Math.abs(best.dt - t) ? q : best), rows[0]);
      rule.attr('x1', x(r.dt)).attr('x2', x(r.dt)).attr('opacity', 1);
      tipShow(['Week of ' + d3.utcFormat('%b %-d')(r.dt), ...series.map((s) => ({ color: s.color, value: fmtY(s.get(r)), label: s.label }))].concat(href ? ['Click to open the court view'] : []), e.clientX, e.clientY);
    })
    .on('pointerleave', () => { rule.attr('opacity', 0); tipHide(); });
  if (href) hit.style('cursor', 'pointer').on('click', () => { location.hash = href; });
}

// Stacked columns by month. keys: [{k, label, color}]; get(row, k) gives a count; href(row, k) opens those opinions.
function monthColumns(box, { rows, keys, get, H = 168, label, href, yMax, unit = 'opinion' }) {
  if (!rows.length) { emptyChart(box, H, 'No months in this period'); return; }
  const m = { t: 8, r: 4, b: 22, l: 30 };
  const { svg, W } = frame(box, H, label);
  const x = d3.scaleBand(rows.map((r) => r.month), [m.l, W - m.r]).paddingInner(0.3).paddingOuter(0.1);
  const total = (r) => d3.sum(keys, (k) => get(r, k.k));
  const y = d3.scaleLinear([0, yMax || d3.max(rows, total) || 1], [H - m.b, m.t]).nice(4);
  const every = Math.ceil(rows.length / Math.max(2, Math.floor(W / 46)));
  svg.append('g').attr('transform', `translate(0,${H - m.b})`)
    .call(d3.axisBottom(x).tickValues(rows.map((r) => r.month).filter((_, i) => i % every === 0)).tickSize(0).tickPadding(8).tickFormat((k) => d3.utcFormat(k.endsWith('-01') ? '%b ’%y' : '%b')(utc(k + '-01')))).call(axisStyle);
  svg.append('g').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(Math.min(4, y.domain()[1])).tickSize(-(W - m.l - m.r)).tickPadding(6).tickFormat(d3.format('~s'))).call(axisStyle);
  const bw = Math.min(24, x.bandwidth());
  rows.forEach((r) => {
    const x0 = x(r.month) + (x.bandwidth() - bw) / 2; let acc = 0;
    keys.forEach((k, i) => {
      const v = get(r, k.k); if (!v) return;
      const top = y(acc + v); const h = y(acc) - top - (acc > 0 ? 2 : 0);
      if (h > 0) svg.append('rect').attr('x', x0).attr('y', top).attr('width', bw).attr('height', h).attr('rx', i === keys.length - 1 || acc + v === total(r) ? 2 : 0).style('fill', k.color);
      acc += v;
    });
    const hitRect = svg.append('rect').attr('x', x(r.month) - x.step() * x.paddingInner() / 2).attr('width', x.step()).attr('y', m.t).attr('height', H - m.t - m.b).attr('fill', 'transparent')
      .on('pointermove', (e) => tipShow([fmtMonth(r.month) + ': ' + plural(total(r), unit), ...keys.map((k) => ({ color: k.color, value: fmt.int(get(r, k.k)), label: k.label }))].concat(r.gap ? [plural(r.gap, 'working day') + ' not covered by a Written Opinions Report on file'] : [], href ? ['Click to list these opinions'] : []), e.clientX, e.clientY))
      .on('pointerleave', tipHide);
    if (href) hitRect.style('cursor', 'pointer').on('click', () => { location.hash = href(r); });
  });
}

// Columns side by side for each category (weekday or hour). series: [{label, color, values}] aligned with cats.
function groupedColumns(box, { cats, catLabel: lab, series, fmtY, H = 168, label, tipTitle }) {
  const m = { t: 8, r: 4, b: 22, l: 34 };
  const { svg, W } = frame(box, H, label);
  const x = d3.scaleBand(cats, [m.l, W - m.r]).paddingInner(0.28).paddingOuter(0.1);
  const xi = d3.scaleBand(series.map((s) => s.label), [0, x.bandwidth()]).padding(0.12);
  const y = d3.scaleLinear([0, d3.max(series, (s) => d3.max(s.values)) || 1], [H - m.b, m.t]).nice(4);
  const every = Math.ceil(cats.length / Math.max(2, Math.floor(W / 44)));
  svg.append('g').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).tickValues(cats.filter((_, i) => i % every === 0)).tickFormat(lab).tickSize(0).tickPadding(8)).call(axisStyle);
  svg.append('g').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(4).tickSize(-(W - m.l - m.r)).tickPadding(6).tickFormat(fmtY)).call(axisStyle);
  const bw = Math.min(24, xi.bandwidth());
  cats.forEach((c, ci) => {
    series.forEach((s) => {
      const v = s.values[ci]; const h = y(0) - y(v); if (h <= 0) return;
      const x0 = x(c) + xi(s.label) + (xi.bandwidth() - bw) / 2;
      svg.append('path').style('fill', s.color).attr('d', `M${x0},${y(0)}V${y(v) + Math.min(2, h)}q0,-2 2,-2H${x0 + bw - 2}q2,0 2,2V${y(0)}Z`);
    });
    svg.append('rect').attr('x', x(c) - x.step() * x.paddingInner() / 2).attr('width', x.step()).attr('y', m.t).attr('height', H - m.t - m.b).attr('fill', 'transparent')
      .on('pointermove', (e) => tipShow([tipTitle(c), ...series.map((s) => ({ color: s.color, value: fmtY(s.values[ci]) + (s.counts ? ' (' + fmt.int(s.counts[ci]) + ')' : ''), label: s.label }))], e.clientX, e.clientY))
      .on('pointerleave', tipHide);
  });
}

function sparkline(values, w = 84, h = 18) {
  const svg = d3.create('svg').attr('width', w).attr('height', h).attr('aria-hidden', 'true').style('display', 'block').style('margin-left', 'auto');
  if (values.length < 2) return svg.node();
  const x = d3.scaleLinear([0, values.length - 1], [2, w - 4]);
  const y = d3.scaleLinear([0, d3.max(values) || 1], [h - 3, 3]);
  svg.append('path').attr('fill', 'none').style('stroke', 'var(--judge)').attr('stroke-width', 1.5).attr('stroke-linejoin', 'round').attr('d', d3.line().x((_, i) => x(i)).y((v) => y(v))(values));
  svg.append('circle').attr('cx', x(values.length - 1)).attr('cy', y(values[values.length - 1])).attr('r', 2.5).style('fill', 'var(--judge)');
  return svg.node();
}

// Stacked columns by day. rows: [{ date, v: { key: count } }]; keys: [{ k, label, color }], drawn bottom to top with a
// 2px gap. onPick(date) makes a column a control.
function dayColumns(box, { rows, keys, H = 160, label, unit = 'entry', units }) {
  const total = (r) => d3.sum(keys, (k) => r.v[k.k] || 0);
  if (!rows.length || !d3.sum(rows, total)) { emptyChart(box, H, 'Nothing in this range'); return; }
  const m = { t: 16, r: 4, b: 22, l: 30 }; const { svg, W } = frame(box, H, label);
  const x = d3.scaleBand(rows.map((r) => r.date), [m.l, W - m.r]).paddingInner(0.26).paddingOuter(0.1);
  const y = d3.scaleLinear([0, d3.max(rows, total) || 1], [H - m.b, m.t]).nice(4);
  const every = Math.ceil(rows.length / Math.max(2, Math.floor((W - m.l - m.r) / 54)));
  svg.append('g').attr('transform', `translate(0,${H - m.b})`).call(d3.axisBottom(x).tickValues(rows.filter((_, i) => (rows.length - 1 - i) % every === 0).map((r) => r.date))
    .tickFormat((d) => d3.utcFormat(rows.length <= 7 ? '%a %-m/%-d' : '%b %-d')(utc(d))).tickSize(0).tickPadding(8)).call(axisStyle);
  svg.append('g').attr('transform', `translate(${m.l},0)`).call(d3.axisLeft(y).ticks(Math.min(4, y.domain()[1])).tickSize(-(W - m.l - m.r)).tickPadding(6).tickFormat(d3.format('~s'))).call(axisStyle);
  const bw = Math.min(34, x.bandwidth());
  rows.forEach((r) => {
    const x0 = x(r.date) + (x.bandwidth() - bw) / 2; let acc = 0; const sum = total(r);
    keys.forEach((k) => {
      const v = r.v[k.k] || 0; if (!v) return;
      const top = y(acc + v); const h = y(acc) - top - (acc > 0 ? 2 : 0); const last = acc + v === sum; const rr = last ? Math.min(3, Math.max(0, h)) : 0;
      if (h > 0) svg.append('path').style('fill', k.color).attr('d', `M${x0},${top + h}V${top + rr}q0,${-rr} ${rr},${-rr}H${x0 + bw - rr}q${rr},0 ${rr},${rr}V${top + h}Z`);
      acc += v;
    });
    if (sum && rows.length <= 16) svg.append('text').attr('class', 'lbl').attr('x', x0 + bw / 2).attr('y', y(sum) - 4).attr('text-anchor', 'middle').text(fmt.int(sum));
    svg.append('rect').attr('x', x(r.date) - x.step() * x.paddingInner() / 2).attr('width', x.step()).attr('y', 0).attr('height', H - m.b).attr('fill', 'transparent')
      .on('pointermove', (e) => tipShow([d3.utcFormat('%A, %b %-d')(utc(r.date)) + ': ' + plural(sum, unit, units), ...keys.map((k) => ({ color: k.color, value: fmt.int(r.v[k.k] || 0), label: k.label }))], e.clientX, e.clientY))
      .on('pointerleave', tipHide);
  });
}
// Horizontal bars split into segments, one row per item, on one scale. rows: [{ label, v: { key: count }, href, tip }].
function segBars(rows, segs) {
  const total = (r) => d3.sum(segs, ([k]) => r.v[k] || 0); const max = d3.max(rows, total) || 1;
  return el('div', { className: 'sbars' }, ...rows.map((r) => {
    const track = el('span', { className: 'hb-track' }, ...segs.filter(([k]) => r.v[k]).map(([k, , color]) => { const i = el('i'); i.style.width = (r.v[k] / max) * 100 + '%'; i.style.background = color; return i; }));
    const row = el(r.href ? 'a' : 'div', { className: 'hb-row' }, el('span', { className: 'sb-l', textContent: r.label }), track, el('span', { className: 'sb-v', textContent: fmt.int(total(r)) }));
    if (r.href) row.href = r.href;
    row.dataset.tip = [r.label + ': ' + fmt.int(total(r)), ...segs.map(([k, l]) => l + ' ' + fmt.int(r.v[k] || 0))].concat(r.tip || []).join('\n');
    return row;
  }));
}
// Civil cases with a docket entry in the last 60 days, by judge (data/case_activity.json), as on the home cards.
function activeByJudge() {
  const A = state.data.case_activity || {}; const floor = addDays(todayIso(), -(ACTIVE_DAYS - 1));
  const caseJudge = new Map(state.cases.map((c) => [c.case, c.judge]));
  return d3.rollup((A.cases || []).filter((r) => r[2] >= floor), (v) => v.length, (r) => r[1] || caseJudge.get(r[0]) || '');
}
// Opinion length bins, shared by the judge page and the comparison.
const PAGE_BINS = [['1', 1, 1], ['2', 2, 2], ['3–4', 3, 4], ['5–7', 5, 7], ['8–11', 8, 11], ['12–19', 12, 19], ['20–29', 20, 29], ['30+', 30, Infinity]];
const pageCount = (rows) => { const c = PAGE_BINS.map(() => 0); rows.forEach((o) => { if (o.pages) c[PAGE_BINS.findIndex(([, a, b]) => o.pages >= a && o.pages <= b)] += 1; }); return c; };

// ------------------------------------------------------------ sortable judge tables (court page, motions by judge)
// cols: { k, label, title, f, num, bar, sum, href(row) for a link on the value, render(row) for a custom cell, gstart }
const TABLES = {};
function drawTable(id) {
  const cfg = TABLES[id]; const all = cfg.rows();
  const s = state.sorts[id] || (state.sorts[id] = { ...cfg.sort });
  const cols = cfg.cols.filter((c) => !(c.hide && c.hide(all)));
  const val = (r, c) => (c.sortVal ? c.sortVal(r) : r[c.k]);
  let sortCol = cols.find((c) => c.k === s.k);
  if (!sortCol) { Object.assign(s, cfg.sort); sortCol = cols.find((c) => c.k === s.k) || cols[0]; }  // the sorted column is gone (another motion type)
  const rows = all.slice().sort((a, b) => { const x = val(a, sortCol); const y = val(b, sortCol); return (typeof x === 'number' ? x - y : String(x).localeCompare(String(y))) * s.dir || a.name.localeCompare(b.name); });
  const shown = cfg.limit ? rows.slice(0, cfg.limit()) : rows;  // a long list (the Counsel page) draws its first rows; "Show more" raises the limit
  const max = Object.fromEntries(cols.filter((c) => c.bar).map((c) => [c.k, d3.max(all, (r) => r[c.k]) || 1]));
  const head = el('thead');
  if (cols.some((c) => c.group)) {
    const tr = el('tr', { className: 'group' }); let i = 0;
    while (i < cols.length) { const g = cols[i].group || ''; let n = 0; while (i + n < cols.length && (cols[i + n].group || '') === g) n += 1; tr.append(el('th', { colSpan: n, textContent: g, className: g ? 'gstart' : '' })); i += n; }
    head.append(tr);
  }
  head.append(el('tr', {}, ...cols.map((c) => {
    const th = el('th', { className: (c.gstart ? 'gstart ' : '') + (c.r || c.num || (c.f && !c.render) ? 'r' : '') }); if (c.title) th.title = c.title;
    if (c.nosort) { th.append(el('span', { textContent: c.label })); return th; }
    th.dataset.k = c.k; th.setAttribute('aria-sort', c.k === s.k ? (s.dir > 0 ? 'ascending' : 'descending') : 'none');
    th.append(el('button', { type: 'button', textContent: c.label }));
    return th;
  })));
  const body = el('tbody', {}, ...shown.map((r) => {
    const tr = el('tr'); if (r.code) { tr.className = 'go'; tr.dataset.href = r.href || judgeHref(r.code); }
    cols.forEach((c, ci) => {
      const td = el('td', { className: (c.gstart ? 'gstart ' : '') + (c.num ? 'num' : c.cls || '') });
      if (ci === 0) td.append(r.code ? el('a', { className: 'judge', href: r.href || judgeHref(r.code), textContent: r.name }) : el('span', { className: 'dim', textContent: r.name }));
      else if (c.render) td.append(c.render(r));
      else {
        const text = c.f ? c.f(r[c.k]) : String(r[c.k]);
        const node = c.href && r[c.k] > 0 ? numLink(text, c.href(r)) : document.createTextNode(text);
        if (c.bar) { const tr2 = el('span', { className: 'tr' }, el('i')); tr2.firstChild.style.width = Math.max(0, Math.min(100, (r[c.k] / max[c.k]) * 100)) + '%'; td.append(el('span', { className: 'nb' }, node, tr2)); } else td.append(node);
      }
      tr.append(td);
    });
    return tr;
  }));
  const foot = el('tfoot');
  (cfg.foot || []).forEach(([label, f]) => foot.append(el('tr', {}, ...cols.map((c, i) => { const td = el('td', { className: (c.gstart ? 'gstart ' : '') + (c.num ? 'num' : '') }); const v = i === 0 ? label : f(c, all); if (v instanceof Node) td.append(v); else td.textContent = v == null ? '' : v; return td; }))));
  $(id).replaceChildren(head, body, foot);
}
function wireTable(id) {
  $(id).addEventListener('click', (e) => {
    const b = e.target.closest('th button');
    if (b) { const k = b.parentElement.dataset.k; const s = state.sorts[id]; s.dir = s.k === k ? -s.dir : (k === 'name' ? 1 : -1); s.k = k; drawTable(id); return; }
    const tr = e.target.closest('tbody tr.go');
    if (tr && !e.target.closest('a,button')) location.hash = tr.dataset.href;
  });
}
const sumFoot = ['All judges', (c, all) => (c.sum ? c.f(d3.sum(all, (r) => r[c.k])) : '')];
const medFoot = ['Median judge', (c, all) => (c.med === false || !c.f || c.render ? '' : c.f(median(all.map((r) => r[c.k]))))];

// ------------------------------------------------------------ page: judges (home)
const ACTIVE_DAYS = 60;  // a case is active when it has a docket entry in this many days (data/case_activity.json)
const ctToday = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Chicago' }).format(new Date());
const isWorkday = (d, H) => { const w = utc(d).getUTCDay(); return w > 0 && w < 6 && !H.has(d); };
// The motion within a kind, read from the docket event: [key, label, the motions as a sentence names them, test].
// A ruling on two motions counts under both; the entry with no test takes a ruling none of the others match.
const MO_SUBS = {
  r12: [['12b6', 'Failure to state a claim', 'motions to dismiss for failure to state a claim', (e) => /failure to state a claim/i.test(e)],
    ['juris', 'Lack of jurisdiction', 'motions to dismiss for lack of jurisdiction', (e) => /lack of jurisdiction/i.test(e)],
    ['12c', 'Judgment on the pleadings', 'motions for judgment on the pleadings', (e) => /judgment on the pleadings/i.test(e)],
    ['plain', 'Dismissal, ground not named in the docket entry', 'motions to dismiss whose docket entry does not name the ground', null]],
  r56: [['full', 'Summary judgment', 'motions for summary judgment', (e) => /summary judgment/i.test(e.replace(/partial summary judgment/gi, ''))],
    ['partial', 'Partial summary judgment', 'motions for partial summary judgment', (e) => /partial summary judgment/i.test(e)],
    ['expert', 'Decided with a motion to exclude an expert', 'summary judgment motions decided with a motion to exclude an expert', (e) => /in limine|exclude|daubert/i.test(e)]],
  discovery: [['compel', 'To compel', 'motions to compel', (e) => /compel/i.test(e)], ['quash', 'To quash', 'motions to quash', (e) => /quash/i.test(e)],
    ['protect', 'For a protective order', 'motions for a protective order', (e) => /protective order/i.test(e)], ['otherdisc', 'Other discovery motions', 'other discovery motions', null]],
};
// Types of case, from the court's case flag for the Deepwater Horizon docket and the nature of suit on the docket.
const CASE_GROUPS = [['dwh', 'Deepwater Horizon oil spill', 'Deepwater Horizon cases'], ['asbestos', 'Asbestos', 'asbestos cases'], ['insurance', 'Insurance', 'insurance cases'],
  ['maritime', 'Maritime', 'maritime cases'], ['employment', 'Employment', 'employment cases'], ['civilrights', 'Civil rights and prisoner', 'civil rights and prisoner cases'],
  ['pi', 'Personal injury', 'personal injury cases'], ['contract', 'Contract and commercial', 'contract and commercial cases'], ['property', 'Property', 'property cases'], ['other', 'Other', 'other cases']];

// The district judges in order on one measure, for Home's "Judges in order" view (#judges/ranked?by=days). Each
// measure is a figure another page already shows; this view puts the 16 in order on it. `asc` puts the lowest figure
// first (days to ruling). `few` marks a figure resting on fewer than FEW rulings: listed below the rest, in outline,
// and given no place. Equal figures share a place.
const JRANKS = [['perday', 'Civil orders per working day'], ['orders', 'Civil orders'], ['perweek', 'Written opinions per week'], ['merits', 'Dispositive rulings per month'],
  ['written', 'Share of orders marked as written opinions'], ['granted', 'Motions granted in full'], ['denied', 'Motions denied'], ['days', 'Median days from filing to ruling'], ['pages', 'Median opinion length'],
  ['pending', 'Pending civil cases'], ['active', 'Active cases'], ['awaiting', 'Motions awaiting a ruling'], ['cjra', 'Motions pending more than six months, as reported'], ['trials', 'Trials in cases closed since 2020']];
const ACT_KINDS = [['opinion', 'Opinions'], ['order', 'Orders'], ['motion', 'Motions'], ['newcase', 'New cases'], ['hearing', 'Hearings'], ['filing', 'Other filings']];
const splitEvents = (t) => (t || '').split(/\s+AND\s+|\s+\/\s+/).map((x) => x.trim()).filter(Boolean);
// The feed often names a motion by its relief alone ("[Continue]" for a motion to continue, "[Reconsideration]").
const RELIEF_RE = /^(?:proceed in forma pauperis|continue|expedite|reconsideration|extension of (?:time|deadlines)|leave to (?:file|amend|appeal|proceed)|dismiss|(?:partial )?summary judgment|judgment on the pleadings|compel|protective order|remand|stay|withdraw as attorney|enroll as counsel|substitute attorney|appear pro hac vice|default judgment|entry of default|quash|strike|in limine|exclude|intervene|amend|seal|attorney fees|sanctions|new trial|transfer|consolidate|miscellaneous relief|preliminary injunction|temporary restraining order|reopen|set aside|recuse|sever|bifurcate|certify class|vacate|substitute party|appoint counsel)\b/i;
// The relief a motion asks for, as words an order on it repeats: "Compel" and "Motion to Compel" give ["compel"];
// "Extension of Deadlines AND Continue" gives ["extension of deadlines", "continue"].
const reliefKey = (e) => {
  const x = e.replace(/^.*?\bmotion\s+(?:to|for|in)\s+/i, '');
  const m = x.match(RELIEF_RE);
  return (m ? m[0] : x.split(/\s+/).slice(0, 3).join(' ')).toLowerCase().trim();
};
const reliefKeys = (t) => splitEvents(t).map(reliefKey).filter(Boolean);
// "Dismiss Party" and "Dismiss Case" are the feed's names for dropping a party or the whole case, nearly always by
// consent and decided by a short order the same week. They are procedural here, not Rule 12 motions, so they do not
// pull the Rule 12 time-to-ruling figures toward zero (the submission-date estimate already leaves them out).
const DROP_RE = /(?:^|\bmotion\s+to\s+)dismiss\s+(?:party|case)\b/i;
// A motion's kind, for comparing how long rulings take: the opinion categories (Rule 12, Rule 56, discovery, ...),
// plus scheduling and procedural motions, which are usually decided by short order.
const KIND_OF_RELIEF = { compel: 'discovery', quash: 'discovery', 'protective order': 'discovery', remand: 'remand', reconsideration: 'reconsideration',
  stay: 'stay', 'default judgment': 'default', 'entry of default': 'default', 'attorney fees': 'fees', 'in limine': 'limine', exclude: 'daubert',
  'preliminary injunction': 'injunction', 'temporary restraining order': 'injunction', 'summary judgment': 'r56', 'partial summary judgment': 'r56',
  dismiss: 'r12', 'judgment on the pleadings': 'r12' };
const PROCEDURAL_RE = /^(?:continue|expedite|extension of|leave to|withdraw as attorney|enroll as counsel|substitute attorney|appear pro hac vice|seal|substitute party|proceed in forma pauperis|appoint counsel|amend|consolidate|sever|bifurcate|transfer|reopen|intervene)/;
function motionKind(t) {
  const evs = splitEvents(t); const keys = reliefKeys(t);
  if (ARBITRATION_RE.test(t || '')) return 'arbitration';
  if (/compel\s+(?:appraisal|mediation|settlement)/i.test(t || '')) return 'othermotion';
  for (const e of evs) if (!DROP_RE.test(e) && KIND_OF_RELIEF[reliefKey(e)]) return KIND_OF_RELIEF[reliefKey(e)];
  if (evs.length && evs.every((e) => DROP_RE.test(e))) return 'procedural';
  if (/summary judgment/i.test(t || '')) return 'r56';
  if (/\bdismiss|judgment on the pleadings|more definite statement/i.test(t || '')) return 'r12';
  const hit = MCAT_RULES.find(([, re]) => re.test(t || '')); if (hit) return hit[0];
  return keys.some((k) => PROCEDURAL_RE.test(k)) ? 'procedural' : 'othermotion';
}

// The order or opinion that rules on each feed motion, one motion for each part of the ruling's event. A ruling's
// event names each motion it terminates ("Order on Motion to Continue AND Order on Motion to Continue"; the Written
// Opinions Report joins them with ", Order on"). The motions an outcome on file names by docket number (`cited`,
// "case|doc" to the opinion's {doc, date}) take their ruling first. Then, ruling by ruling in the order they were
// entered, each part goes to a motion filed before the ruling, with a lower docket number, that does not have a
// ruling yet: one of the same name first ("Dismiss Party" and "Order on Motion to Dismiss Party"), then one asking the
// same relief ("Compel" and "Order on Motion to Compel Discovery Responses"); among several, the one filed most
// recently, because an older motion whose own order is not on file would otherwise take the order a newer motion drew
// (2:26-cv-02482: four motions to appear pro hac vice filed Nov. 19, 2026 and the order granting them). An event cut
// short in storage (160 characters) ends in part of a name ("Order on Motion to Appear Pro H"), which matches the
// motion names it begins.
// Until Dec. 23, 2026 every motion took the first later ruling naming its relief, so one order counted as the ruling
// on two to six motions in 167 rulings (480 motions). Returns a Map of "case|doc" to the ruling.
const RULING_PARTS_RE = /\s+AND\s+|\s+\/\s+|,\s+(?=Order on\b)/;
const reliefText = (e) => e.toLowerCase().replace(/^.*?\bmotion\s+(?:to|for|in)\s+/, '').trim();
function matchRulings(motions, rulings, cited) {
  const byCase = new Map();
  rulings.forEach((r) => {
    if (!/\bmotion\b/i.test(r.event || '')) return;
    const list = byCase.get(r.case) || byCase.set(r.case, []).get(r.case);
    const all = (r.event || '').split(RULING_PARTS_RE).map((x) => x.trim().toLowerCase());
    const cut = (r.event || '').length >= 160;
    const slots = all.map((text, i) => ({ text, free: true, tail: cut && i === all.length - 1 })).filter((y) => /\bmotion\b/.test(y.text));
    // An order on file both from the feed and as a written opinion is one ruling, with the longer list of parts.
    const x = list.find((y) => y.doc === r.doc);
    if (x) { if (slots.length > x.slots.length) x.slots = slots; return; }
    list.push({ date: r.date, doc: r.doc, event: (r.event || '').toLowerCase(), raw: r.event || '', kind: r.kind, slots });
  });
  byCase.forEach((list) => list.sort((a, b) => a.date.localeCompare(b.date) || +a.doc - +b.doc));
  // The feed adds the rule to a motion's name ("Dismiss/Failure to State a Claim/FRCP12(b)(6)"); the order's event does not.
  const norm = (t) => t.replace(/\/frcp\s*[\w()]+$/i, '').trim();
  const begins = (slot, p) => { const t = reliefText(slot.text); return t.length >= 3 && norm(p).startsWith(t); };
  const exact = (slot, p) => (slot.tail ? begins(slot, p) : norm(reliefText(slot.text)) === norm(p));
  // A motion to dismiss a party or the case is not decided by an order on a motion to dismiss on a Rule 12 ground, or
  // the reverse (2:26-cv-01259: "Dismiss/Failure to State a Claim" had taken "Order on Motion to Dismiss Party").
  const ground = (t) => /^dismiss\s*\//.test(t);
  const relief = (slot, p) => {
    const k = reliefKey(p); if (!k || !(slot.text.includes(k) || (slot.tail && begins(slot, k)))) return false;
    const t = reliefText(slot.text); return !((DROP_RE.test(p) && ground(t)) || (ground(p) && DROP_RE.test(t)));
  };
  const out = new Map(); const byMotionCase = new Map();
  motions.forEach((m) => (byMotionCase.get(m.case) || byMotionCase.set(m.case, []).get(m.case)).push({ m, parts: splitEvents(m.event).map((e) => reliefText(e)) }));
  byMotionCase.forEach((list) => list.sort((a, b) => b.m.date.localeCompare(a.m.date) || +b.m.doc - +a.m.doc));   // newest first
  // Each part of the ruling that one motion's parts name, used up.
  const take = (x, parts, same) => parts.forEach((p) => { const s = x.slots.find((y) => y.free && same(y, p)); if (s) s.free = false; });
  motions.forEach((m) => {
    const c = cited.get(m.case + '|' + m.doc); if (!c) return;
    const x = (byCase.get(m.case) || []).find((y) => y.doc === c.doc);
    if (x) take(x, splitEvents(m.event).map((e) => reliefText(e)), relief);
    out.set(m.case + '|' + m.doc, x || { date: c.date, doc: c.doc, event: '', raw: '', kind: 'opinion' });
  });
  [exact, relief].forEach((same) => byCase.forEach((list, cs) => {
    const ms = byMotionCase.get(cs); if (!ms) return;
    list.forEach((x) => {
      // Docket numbers run in order, so a ruling on a motion has a higher number than the motion itself.
      const open = ({ m }) => !out.has(m.case + '|' + m.doc) && m.date <= x.date && +m.doc < +x.doc;
      x.slots.forEach((s) => {
        if (!s.free) return;
        const hit = ms.find((y) => open(y) && y.parts.some((p) => same(s, p)));
        if (hit) { take(x, hit.parts, same); out.set(hit.m.case + '|' + hit.m.doc, x); }
      });
    });
  }));
  return out;
}
// A bare "Dismiss" (the feed's name for CM/ECF's generic "Motion to Dismiss") is nearly always a dismissal by consent:
// of the 67 decided from Oct. 18 to Dec. 23, 2026, 64 were decided within 14 days (median one day), and a written
// Rule 12 ruling did not decide any of them. It is a Rule 12 motion when a written Rule 12 ruling decides it, or when it goes
// undecided 15 days or more (Local Rule 7.2 sets the first submission date at least 15 days after filing); otherwise it
// is procedural, like "Dismiss Party" and "Dismiss Case". Until Dec. 23, 2026 every bare "Dismiss" counted as Rule 12.
const BARE_DISMISS_RE = /^(?:motion\s+to\s+)?dismiss$/i;
function dismissKind(m, kind, ruled, through, r12Cited) {
  if (kind !== 'r12' || !splitEvents(m.event).every((e) => BARE_DISMISS_RE.test(e) || DROP_RE.test(e))) return kind;
  if (r12Cited.has(m.case + '|' + m.doc)) return 'r12';
  return daysBetween(m.date, ruled || through) < 15 ? 'procedural' : 'r12';
}

// ------------------------------------------------------------ the judges' requirements, copied from the court's website
const LOCAL_RULES = 'https://www.laed.uscourts.gov/localrules/localrules.htm';
const JUDGE_LIST = 'https://www.laed.uscourts.gov/judges-information/district-judges';
const SAFE_URL = /^(https?:\/\/|mailto:)/i;
const sectionOf = (code) => ((state.pages[code] || {}).contact || {}).section || '';
const todayIso = () => ctToday();  // the court's date, not UTC's (which turns over at 6 or 7 PM Central)
// A document or section counts as new for 60 days after the first time the site saw it change, never on the first read.
const isFresh = (d) => { const since = (state.data.judge_pages || {}).since || ''; return !!d && d > since && d >= addDays(todayIso(), -60); };
const words = (q) => q.toLowerCase().split(/[^a-z0-9'’&/-]+/i).filter((w) => w.length >= 2);
// A search word also finds its singular or plural: "copies" finds "copy", "order" finds "orders".
const wordPattern = (w) => { const e = escapeRe(w); return /ies$/.test(w) ? e.slice(0, -3) + '(?:y|ies)' : /y$/.test(w) ? e.slice(0, -1) + '(?:y|ies)' : /[^s]s$/.test(w) && w.length > 3 ? e.slice(0, -1) + 's?' : e + '(?:s|es)?'; };
const escapeRe = (w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const segText = (segs) => segs.map((x) => (Array.isArray(x) ? x[0] : x)).join('');
function marked(text, re) {
  if (!re) return [document.createTextNode(text)];
  const out = []; let last = 0;
  for (const m of text.matchAll(re)) { out.push(document.createTextNode(text.slice(last, m.index)), el('mark', { textContent: m[0] })); last = m.index + m[0].length; }
  out.push(document.createTextNode(text.slice(last)));
  return out;
}
function segNodes(segs, re) {
  return segs.flatMap((x) => {
    if (!Array.isArray(x)) return marked(x, re);
    const [text, url] = x;
    if (!SAFE_URL.test(url)) return marked(text, re);
    const a = el('a', { href: url }, ...marked(text, re));
    if (!/^mailto:/i.test(url)) { a.target = '_blank'; a.rel = 'noopener noreferrer'; }
    return [a];
  });
}
function blockEl(b, re) {
  const n = el('div', { className: (b.k === 'h' ? 'rb-h' : b.k === 'li' ? 'rb-li' : 'rb-p') + (segText(b.s).includes('\n') ? ' pre' : '') }, ...segNodes(b.s, re));
  if (b.k === 'li') n.style.setProperty('--d', Math.min(4, b.d || 0));
  return n;
}
const docKind = (url) => { const m = url.match(/\.([a-z0-9]{2,4})(?:$|[?#])/i); return m ? m[1].toUpperCase() : 'LINK'; };

function drawRules(code, name) {
  const P = state.pages[code];
  $('j-rules-src').href = P ? P.url : JUDGE_LIST;
  if (!P) {
    $('j-contact').replaceChildren(); $('j-rtabs').replaceChildren(); $('j-docs').replaceChildren();
    $('j-rbody').replaceChildren(el('p', { className: 'empty', textContent: 'Not read yet.' }));
    $('j-rules-note').textContent = '';
    return;
  }
  const c = P.contact || {}; const item = (k, v) => el('span', {}, el('b', { textContent: k }), v);
  $('j-contact').replaceChildren(...[
    c.section && item('Section', c.section),
    c.room && item('Chambers', 'Room ' + c.room + ', 500 Poydras St.'),
    c.phone && item('Phone', el('a', { href: 'tel:' + c.phone.replace(/[^\d]/g, ''), textContent: c.phone })),
    c.email && item('Email', el('a', { href: 'mailto:' + c.email, textContent: c.email })),
    c.bio && SAFE_URL.test(c.bio) && item('Biography', el('a', { href: c.bio, target: '_blank', rel: 'noopener noreferrer', textContent: 'Federal Judicial Center ↗' })),
  ].filter(Boolean));
  const secs = P.sections || [];
  if (!secs.some((x) => slug(x.title) === state.rtab)) state.rtab = secs.length ? slug(secs[0].title) : '';
  $('j-rtabs').replaceChildren(...secs.map((x) => {
    const b = el('button', { type: 'button', textContent: x.title }); b.setAttribute('role', 'tab');
    b.setAttribute('aria-selected', String(slug(x.title) === state.rtab));
    if (isFresh(x.changed)) b.append(el('span', { className: 'badge', textContent: 'Updated', title: 'Changed on the court\'s website ' + fmtDate(x.changed) }));
    b.addEventListener('click', () => { state.rtab = slug(x.title); drawRules(code, name); writeHash(); });
    return b;
  }));
  const cur = secs.find((x) => slug(x.title) === state.rtab);
  $('j-rbody').replaceChildren(...(cur ? cur.blocks.map((b) => blockEl(b)) : [el('p', { className: 'rb-p dim' }, 'No posted requirements beyond the ', el('a', { href: LOCAL_RULES, target: '_blank', rel: 'noopener noreferrer', textContent: 'Local Rules' }), '.')]));
  const docs = P.docs || [];
  $('j-docs').replaceChildren(...(docs.length ? [el('span', { className: 'l', textContent: 'Standing orders and forms posted on the judge\'s page' }), ...docs.filter((d) => SAFE_URL.test(d.url)).map((d) => el('a', { className: 'doc', href: d.url, target: '_blank', rel: 'noopener noreferrer', title: d.title + ' (' + d.section + ')' },
    el('span', { className: 'tag', textContent: docKind(d.url) }), el('span', { className: 'dt', textContent: d.title }), isFresh(d.first_seen) ? el('span', { className: 'badge', textContent: 'New', title: 'First seen ' + fmtDate(d.first_seen) }) : null))] : []));
  $('j-rules-note').textContent = `From the court's website, checked ${fmtDate(P.checked)}${P.changed ? '; last changed ' + fmtDate(P.changed) : ''}. The court's page controls.`;
}


// ------------------------------------------------------------ my cases: a page per case, and a watchlist
// A case page gathers what the site has on one civil case: its judge and the judge's posted requirements, its motions
// with how long past rulings on that kind of motion took, its settings on the calendar, the judge's written rulings on
// the same kinds of motion, and every docket entry on file. The watchlist, the last look at each case, and judges
// picked by hand stay in this browser (localStorage); a reader who signs in also keeps them in the account (account.js).
// "2:24-cv-01933", "24-cv-1933", "24-1933", "24cv1933", and "2:24-cv-01933-WBV-DPC" all give "2:24-cv-01933".
function normCase(raw) {
  const s = String(raw || '').trim().toLowerCase().replace(/\s+/g, '');
  const m = s.match(/^(?:(\d):)?(\d{2})[-:]?([a-z]{2})?[-:]?0*(\d{1,5})(?:-[a-z]+)*$/);
  return m ? (m[1] || '2') + ':' + m[2] + '-' + (m[3] || 'cv') + '-' + m[4].padStart(5, '0') : '';
}
const readJson = (k, empty) => { try { const v = JSON.parse(store.get(k) || 'null'); return v && typeof v === 'object' ? v : empty; } catch (e) { return empty; } };
const watchList = () => { const w = readJson('edla-watch', []); return Array.isArray(w) ? w.filter((x) => x && normCase(x.case) === x.case) : []; };
const saveWatch = (w) => store.set('edla-watch', JSON.stringify(w));
// Now, in Central time like the docket's own stamps ("2026-10-21T14:05").
const nowStamp = () => { const p = Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Chicago', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date()).map((x) => [x.type, x.value])); return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`; };
function importWatch(list) {
  const w = watchList(); let added = 0;
  list.map(normCase).filter(Boolean).forEach((id) => { if (!w.some((x) => x.case === id)) { w.push({ case: id, added: todayIso(), seen: nowStamp() }); added += 1; } });
  saveWatch(w);
  return added;
}
const MAG_EMPTY = { judges: [], names: {}, referred: { civil: 0, named: 0, by: {} }, conferences: [], signs: [], opinions: [], feed_since: '' };
const magData = () => ({ ...MAG_EMPTY, ...(state.data.magistrates || {}) });
const magCode = (v) => { if (!state.data || !v) return ''; const s = String(v).toLowerCase().replace(/[-_]/g, ' ');
  const j = magData().judges.find((x) => x.code.toLowerCase() === s || x.short.toLowerCase() === s || x.name.toLowerCase() === s); return j ? j.code : ''; };
const CN_SIDE_CODE = Object.assign(Object.create(null), { plaintiff: 'p', defendant: 'd', other: 'o' });  // no inherited keys ('constructor')
// Keep an open page current. Every five minutes (and when the tab comes back into view) the site reads data/status.json,
// which the updater rewrites on each 15-minute check; when the run log shows new data, it reads the data files again and
// redraws the page. On the published site these come straight from the repository (raw.githubusercontent.com, a few
// minutes behind at most), because GitHub Pages can take 15 minutes or more to publish a data commit; if that address
// fails, the site's own copy is used.
const RAW = /\.github\.io$/.test(location.hostname) ? 'https://raw.githubusercontent.com/ggb52-wq/edla-judge-tracker/main/data/' : '';

// A page's own style sheet goes in before the design system's sheet (assets/system.css, #sys-css), which governs last.
const cssIn = (link) => { const sys = document.getElementById('sys-css'); if (sys) sys.before(link); else document.head.append(link); return link; };
export { $, cssIn, SP_STATUS, spEmpty, STD_CITES, stdEmpty, stdFromParams, stdToParams, ACTIVE_DAYS, ACT_KINDS, CASE_GROUPS, CATS, CL, CL_PDF, CN_SIDE_CODE, DAYS_LONG, FEW, GOV_PDF, GROUPS, JRANKS, JUDGE_LIST, KNOWN, LEGACY, LOCAL_RULES, MCATS, MCAT_LONG, MON, MO_SUBS, NAV, OC_SEGS, OUTCOMES, PAGES, PAGE_BINS, RAW, RELIEF_RE, SAFE_URL, SUBMIT_LEAD_DAYS, TABLES, VIEWS, activeByJudge, addDays, axisStyle, blockEl, buildCases, cap, catLabel, category, compute, css, ctToday, dayColumns, daysBetween, docKind, drawRules, drawTable, el, emptyChart, emptyFinder, fact, family, fillTypeSelect, findHref, fmt, fmtDate, fmtMDY, fmtMonth, fmtShort, frame, groupedColumns, hashFor, hourClock, inkOn, isDate, isFresh, isMotion, isWorkday, iso, joinAnd, judgeHref, judgesAlpha, kpi, later, legendItem, lineChart, linkKind, magData, mcatLabel, medFoot, median, meritsOf, monthColumns, motionCategory, motionKind, normCase, nowStamp, numLink, ocBar, ocColor, ocMatch, ocVar, opinionLink, ord, outcomePill, pageCount, pctOf, placeText, plural, readHash, readJson, recordLink, saveWatch, sectionOf, segBars, segText, setHead, sinceWhen, slug, sparkline, splitEvents, state, store, strip, sumFoot, textMatch, tipHide, tipShow, todayIso, typeMatch, utc, watchList, wireTable, wordPattern, words, writeHash, zeroCats };
