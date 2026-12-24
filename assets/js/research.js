import { $, el, fmt, fmtDate, judgeHref, linkKind, opinionLink, plural, state, todayIso } from './shared.js';
import { askJudge, askUrl } from './command.js';
import { finderRows, ftIndexed, ftLoadManifest, ftLookup, opSet } from './opinions.js';
import { caseHref } from './cases.js';
import { magJudges } from './magistrates.js';
// ------------------------------------------------------------ research questions on the Opinions page (Dec. 23, 2026)
// The reader types a legal research question in plain English. The Worker (cloudflare/ask-worker.js, /research/plan)
// has a model design the searches an experienced researcher would run: regular expressions for phrases, proximity,
// inflections, punctuation, and sentence structure, the words an opinion must hold (read from the site's word index,
// data/search/, so only likely opinions are fetched), and a pattern that must appear nearby. The browser runs those
// searches over the opinions' own text in a background worker (research-worker.js), keeps the passages, and sends
// the strongest ones to /research/rank, where a model rates each passage, states whether the court adopted, rejected,
// or only recounted the point, and writes one sentence on why the passage answers the question. Every passage shown
// is the opinion's own text, set as text nodes. Definitions: methodology.html#research.
const ROUND = 500;          // opinions read per round
const RATE_BATCH = 10;      // passages per rating call
const RATE_ROUND = 2;       // rating calls per round, sent in parallel to different models
const STALL_MS = 5000;      // a search that runs this long on one opinion is stopped
const CACHE_KEY = 'edla-research';
const RS = { q: '', token: 0, phase: 'idle', plan: null, model: '', err: '', wait: 0, universe: [], order: [], cand: 0, read: 0, readTo: 0, scanning: false, hits: new Map(), docs: new Map(),
  rates: new Map(), rateModel: '', rating: 0, rateErr: '', searchN: [], skipped: 0, filtersKey: '', judge: null, open: new Set() };
const textFile = (o) => 'opinions_text/' + o.case.replace(':', '_') + '_' + o.doc + '.txt';
const keyOf = (o) => o.case + '|' + o.doc;
const hitId = (key, h) => key + '@' + h.pos;
const cache = { read() { try { return JSON.parse(localStorage.getItem(CACHE_KEY) || '{}') || {}; } catch (e) { return {}; } },
  write(c) { try { const ks = Object.keys(c); if (ks.length > 12) ks.sort((a, b) => (c[a].at || '').localeCompare(c[b].at || '')).slice(0, ks.length - 12).forEach((k) => delete c[k]); localStorage.setItem(CACHE_KEY, JSON.stringify(c)); } catch (e) { /* storage full or off */ } } };
const cached = (q) => cache.read()[q.toLowerCase()] || null;
function remember(q, patch) { const c = cache.read(); const k = q.toLowerCase(); c[k] = { ...(c[k] || {}), ...patch, at: new Date().toISOString() }; cache.write(c); }
const service = (route) => { const base = askUrl(); return base ? new URL(route, base).href : ''; };
async function post(route, body, ms) {
  const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), ms);
  try {
    const r = await fetch(service(route), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: ctl.signal });
    const b = await r.json().catch(() => ({}));
    return { status: r.status, body: b };
  } catch (e) { return { status: 0, body: {} }; } finally { clearTimeout(t); }
}

// ---- the plan: the searches, checked again here (the same rules as the Worker's cleanPattern)
// A word boundary beside punctuation fails before a space; the same function is in cloudflare/ask-worker.js.
const fixBoundaries = (src) => src.replace(/((?:\\[.?!)\]])|[,;:"“”’'])\\b/g, '$1').replace(/\\b([,;:"“”’']|\\[.?!(\[])/g, '$1');
function safeRe(src, flags) { if (typeof src !== 'string' || !src || src.length > 400) return null; try { const re = new RegExp(src, flags); return re.test('') ? null : re; } catch (e) { return null; } }
function checkPlan(p) {
  if (!p || !Array.isArray(p.searches)) return null;
  const searches = p.searches.filter((s) => s && typeof s.regex === 'string').map((s) => ({ ...s, regex: fixBoundaries(s.regex), near: s.near ? fixBoundaries(String(s.near)) : null }))
    .filter((s) => safeRe(s.regex, s.flags || '') && (!s.near || safeRe(s.near, s.near_flags || '')))
    .map((s) => ({ label: String(s.label || ''), regex: s.regex, flags: /^i?$/.test(s.flags || '') ? s.flags || '' : '', near: s.near || null, near_flags: s.near_flags === 'i' ? 'i' : '', near_chars: Math.max(100, Math.min(1500, +s.near_chars || 400)),
      all: (s.all || []).map(String), any: (s.any || []).map(String), weight: [1, 2, 3].includes(+s.weight) ? +s.weight : 2 }));
  return searches.length ? { ...p, searches } : null;
}
const judgeNames = () => state.data.judges.map((j) => j.name).concat(magJudges().map((j) => j.short));
// Method notes and worked examples sent with each question (assets/research_guide.txt), so the searches can be tuned
// without a new Worker. A plan made under another version of the notes is made again.
let guideP = null;
const guideText = () => guideP || (guideP = fetch(new URL('../research_guide.txt', import.meta.url).href, { cache: 'no-cache' })
  .then((r) => (r.ok ? r.text() : '')).catch(() => ''));
const sig = (t) => { let h = 5381; for (let i = 0; i < t.length; i++) h = ((h * 33) ^ t.charCodeAt(i)) >>> 0; return t.length + '.' + h.toString(36); };
async function getPlan(q) {
  const guide = await guideText(); const g = sig(guide);
  const c = cached(q); if (c && c.plan && c.g === g) return { plan: checkPlan(c.plan), model: c.model };
  const r = await post('research/plan', { question: q, today: todayIso(), judges: judgeNames(), guide }, 90000);
  if (r.status === 200 && r.body.plan) { const plan = checkPlan(r.body.plan); if (plan) { remember(q, { plan, g, model: r.body.model, rates: {} }); return { plan, model: String(r.body.model || '') }; } }
  if (r.status === 200 && r.body.query) throw new Error('The research service on the Worker has not been updated yet. Paste the new cloudflare/ask-worker.js into the Worker and deploy it.');
  if (r.status === 429) { const e = new Error('The free research allowance is used up for the moment. Try again in a minute.'); e.retry = true; throw e; }
  const e = new Error(r.status ? 'The research service could not turn the question into searches. Rephrase the question, or try again.' : 'The research service did not answer. Try again.'); e.retry = true; throw e;
}

// The reviewer reads two sentences on each side of a match. A court rejects or adopts a reading by explaining why it fails
// or holds ("has an insurmountable defect", "would render the term meaningless") more often than by naming the act.
const RATE_NOTE = ' Judge what the court itself does in the passage: a court rejects a reading when it explains why the reading fails, and adopts a point when it applies it, with or without the words "reject" or "adopt". A party\'s argument the court has not answered is recounted.';
const rateCriteria = (p) => String(p.criteria || p.reading || '').slice(0, 690 - RATE_NOTE.length) + RATE_NOTE;

// ---- which opinions to read: every filter on the page, the plan's judge and years, then the word index
function universeFor(F, plan) {
  let rows = finderRows({ ...F, text: '', ask: '' });
  const J = plan.judge ? askJudge(plan.judge) : { code: '' };
  RS.judge = null;
  if (J.code && !F.judge && !F.by && J.code !== 'dj' && J.code !== 'mj') {
    const district = state.stats.names[J.code];
    rows = rows.filter((o) => (district ? o.judge === J.code && !o.mj : o.mj === J.code));
    RS.judge = { code: J.code, name: district ? 'Judge ' + district : 'Magistrate Judge ' + plan.judge };
  }
  if (plan.years && !F.year) rows = rows.filter((o) => { const y = +o.date.slice(0, 4); return y >= plan.years[0] && y <= plan.years[1]; });
  return rows;
}
// The opinions a search can match: every word in "all", and at least one entry of "any" (an entry of several words
// needs all of them). null when the search names no word the index holds: then any opinion can match.
async function searchSet(m, s) {
  const words = (w) => String(w).toLowerCase().split(/\s+/).map((x) => x.replace(/[^a-z0-9*]/g, '')).filter(Boolean)
    .map((x) => (/\*$/.test(x) ? (x.length >= 4 ? { t: x.slice(0, -1), prefix: true } : null) : ftIndexed(x) ? { t: x } : null));
  const lookAll = async (ws) => { if (ws.some((w) => !w)) return null; const sets = await Promise.all(ws.map((w) => ftLookup(m, w.t, w.prefix))); sets.sort((a, b) => a.size - b.size); return new Set([...sets[0]].filter((k) => sets.every((x) => x.has(k)))); };
  const allW = s.all.flatMap((w) => words(w)).filter(Boolean);
  let set = allW.length ? await lookAll(allW) : null;
  const anyGroups = s.any.map(words).filter((g) => g.length && g.every(Boolean));
  if (anyGroups.length) { const u = new Set(); (await Promise.all(anyGroups.map(lookAll))).forEach((x) => x && x.forEach((k) => u.add(k))); set = set ? new Set([...set].filter((k) => u.has(k))) : u; }
  return set;
}
async function orderOpinions(plan, rows) {
  const m = await ftLoadManifest();
  const sets = await Promise.all(plan.searches.map((s) => searchSet(m, s)));
  RS.searchN = sets.map((x) => (x ? rows.filter((o) => x.has(keyOf(o))).length : null));
  const open = sets.some((x) => !x);
  const score = (o) => sets.reduce((t, x, i) => t + (x && x.has(keyOf(o)) ? plan.searches[i].weight : 0), 0);
  const scored = rows.map((o) => [o, score(o)]).filter(([, s]) => s > 0 || open);
  scored.sort((a, b) => b[1] - a[1] || b[0].date.localeCompare(a[0].date));
  return scored.map(([o]) => o);
}

// ---- reading the text
let worker = null;
function scanRound(token) {
  const docs = RS.order.slice(RS.read, RS.readTo); if (!docs.length) return;
  RS.scanning = true; let at = 0; let stall = null; let current = null;
  const byKey = new Map(docs.map((o) => [keyOf(o), o]));
  const finish = () => { clearTimeout(stall); if (worker) { worker.terminate(); worker = null; } RS.scanning = false; };
  const start = (list) => {
    worker = new Worker(new URL('./research-worker.js' + new URL(import.meta.url).search, import.meta.url));
    worker.onmessage = (e) => {
      if (token !== RS.token) { finish(); return; }
      const d = e.data;
      if (d.type === 'start') { current = d.key; clearTimeout(stall); stall = setTimeout(() => onStall(list), STALL_MS); return; }
      if (d.type === 'doc') {
        clearTimeout(stall); current = null; at += 1; RS.read += 1;
        if (d.hits.length) { RS.hits.set(d.key, d.hits); RS.docs.set(d.key, byKey.get(d.key)); }
        if (at % 25 === 0) draw();
        return;
      }
      if (d.type === 'done') { finish(); draw(); rateRound(token); }
    };
    worker.onerror = () => { finish(); RS.read = RS.readTo; draw(); rateRound(token); };
    worker.postMessage({ base: new URL('./', location.href).href, docs: list.map((o) => ({ key: keyOf(o), file: textFile(o) })), searches: RS.plan.searches });
  };
  // A search that will not finish on one opinion: that opinion is skipped and the rest are read by a new worker.
  const onStall = (list) => {
    if (worker) { worker.terminate(); worker = null; }
    RS.skipped += 1; RS.read += 1; at += 1;
    const rest = list.slice(list.findIndex((o) => keyOf(o) === current) + 1).filter((o) => !RS.hits.has(keyOf(o)));
    if (RS.skipped >= 3 || !rest.length) { RS.read = RS.readTo; RS.scanning = false; draw(); rateRound(token); return; }
    start(rest);
  };
  start(docs);
}

// ---- rating: each opinion's strongest passage, strongest opinions first
const docScore = (key) => { const hs = RS.hits.get(key); const w = new Set(hs.flatMap((h) => [h.s, ...h.also])); return [...w].reduce((t, i) => t + RS.plan.searches[i].weight, 0) + Math.min(hs.length, 4) * 0.25; };
const bestHit = (key) => RS.hits.get(key).slice().sort((a, b) => RS.plan.searches[b.s].weight - RS.plan.searches[a.s].weight || (b.also.length - a.also.length) || a.pos - b.pos)[0];
const forModel = (h) => { const t = h.text; const a = h.pa; const b = h.pb; return (t.slice(a, h.at) + '⟦' + t.slice(h.at, h.at + h.len) + '⟧' + t.slice(h.at + h.len, b)).slice(0, 880); };
async function rateRound(token) {
  if (RS.rating || token !== RS.token) return;
  const keys = [...RS.hits.keys()].filter((k) => !RS.rates.has(hitId(k, bestHit(k)))).sort((a, b) => docScore(b) - docScore(a) || RS.docs.get(b).date.localeCompare(RS.docs.get(a).date));
  const take = keys.slice(0, RATE_BATCH * RATE_ROUND); if (!take.length) { draw(); return; }
  const batches = []; for (let i = 0; i < take.length; i += RATE_BATCH) batches.push(take.slice(i, i + RATE_BATCH));
  RS.rating = take.length; RS.rateErr = ''; draw();
  const results = await Promise.all(batches.map((ks, lane) => {
    const items = ks.map((k, i) => ({ id: i, text: forModel(bestHit(k)) }));
    return post('research/rank', { question: RS.q, criteria: rateCriteria(RS.plan), want: RS.plan.want, items, lane }, 90000).then((r) => ({ r, ks }));
  }));
  if (token !== RS.token) return;
  const saved = {};
  let wait = 0;
  results.forEach(({ r, ks }) => {
    if (r.status === 200 && Array.isArray(r.body.results)) {
      RS.rateModel = String(r.body.model || RS.rateModel);
      r.body.results.forEach((x) => { const k = ks[x.id]; if (!k) return; const v = { score: x.score, stance: x.stance, why: x.why }; const id = hitId(k, bestHit(k)); RS.rates.set(id, v); saved[id] = v; });
    } else if (r.status === 429) { wait = Math.max(wait, +r.body.wait || 30); RS.rateErr = 'The free rating allowance is at its limit for the minute.'; }
    else RS.rateErr = r.status === 200 && r.body.query ? 'The rating service on the Worker has not been updated yet.' : 'The rating service did not answer for some passages.';
  });
  const c = cached(RS.q); if (c) remember(RS.q, { rates: { ...(c.rates || {}), ...saved }, rateModel: RS.rateModel });
  RS.rating = 0; draw();
  if (wait && !RS.waited) { RS.waited = true; RS.rateErr += ' Trying again in ' + plural(Math.min(wait, 60), 'second') + '.'; draw(); setTimeout(() => { RS.waited = false; if (token === RS.token) rateRound(token); }, Math.min(wait, 60) * 1000); }
}

// ---- starting a question
async function run(q, F) {
  const token = RS.token += 1; if (worker) { worker.terminate(); worker = null; }
  Object.assign(RS, { q, phase: 'plan', plan: null, err: '', order: [], read: 0, readTo: 0, scanning: false, hits: new Map(), docs: new Map(), rates: new Map(), rating: 0, rateErr: '', searchN: [], skipped: 0, judge: null, open: new Set(), filtersKey: fKey(F) });
  draw();
  try {
    const { plan, model } = await getPlan(q); if (token !== RS.token) return;
    if (!plan) throw new Error('The research service could not turn the question into searches. Rephrase the question.');
    RS.plan = plan; RS.model = model; RS.phase = 'index'; draw();
    const c = cached(q); if (c && c.rates) Object.entries(c.rates).forEach(([k, v]) => RS.rates.set(k, v));
    RS.order = await orderOpinions(plan, universeFor(F, plan)); if (token !== RS.token) return;
    RS.phase = 'read'; RS.readTo = RS.order.length <= ROUND * 1.25 ? RS.order.length : ROUND;
    scanRound(token); draw();
  } catch (e) { if (token !== RS.token) return; RS.phase = 'error'; RS.err = e.message || 'The research question could not be run.'; RS.retry = !!e.retry; draw(); }
}
const fKey = (F) => JSON.stringify({ ...F, text: '', q: F.q });

// ---- drawing
const STANCE = { adopted: 'The court adopted the point', rejected: 'The court rejected the point', recounted: 'Recounted, not decided' };
const SCORE = ['Not responsive', 'Touches the topic', 'Answers in part', 'Answers the question'];
function marked(text, a, b, at, len) {
  return [text.slice(a, at), el('mark', { textContent: text.slice(at, at + len) }), text.slice(at + len, b)];
}
function passage(h, key) {
  const id = hitId(key, h); const wide = RS.open.has(id);
  const body = wide ? [h.pa > 0 ? '… ' : '', h.text.slice(0, h.pa), el('span', { className: 'rs-core' }, ...marked(h.text, h.pa, h.pb, h.at, h.len)), h.text.slice(h.pb), ' …']
    : ['… ', ...marked(h.text, h.pa, h.pb, h.at, h.len), ' …'];
  const tog = el('button', { type: 'button', className: 'linklike rs-ctx', textContent: wide ? 'Less context' : 'More context', onclick: () => { if (wide) RS.open.delete(id); else RS.open.add(id); draw(); } });
  const found = [h.s, ...h.also].map((i) => RS.plan.searches[i].label);
  return el('div', { className: 'rs-pass' }, el('blockquote', { className: 'rs-q' + (wide ? ' wide' : '') }, ...body), el('p', { className: 'rs-found' }, 'Found by: ' + found.join('; ') + ' · ', tog));
}
function card(key) {
  const S = state.stats; const o = RS.docs.get(key); const hs = RS.hits.get(key); const best = bestHit(key); const r = RS.rates.get(hitId(key, best));
  const href = opinionLink(o, linkKind(o));
  const others = hs.filter((h) => h !== best); const more = RS.open.has(key + '#more');
  return el('article', { className: 'rs-card' + (r ? ' s' + r.score : '') },
    el('header', { className: 'rs-h' },
      el('a', { className: 'rs-t', href, target: '_blank', rel: 'noopener noreferrer', textContent: o.title || o.case }),
      el('p', { className: 'rs-meta' }, fmtDate(o.date), ' · ', S.names[o.judge] ? el('a', { href: judgeHref(o.judge), textContent: 'Judge ' + S.names[o.judge] }) : o.judge || 'Judge not on file',
        ' · ', el('a', { href: caseHref(o.case), textContent: o.case }), ' · doc ' + o.doc + ' · ', o.event || 'Order', ' · ', el('a', { href, target: '_blank', rel: 'noopener noreferrer', textContent: linkKind(o) === 'pdf' ? 'PDF ↗' : 'Open ↗' }))),
    r ? el('div', { className: 'rs-verdict' }, el('span', { className: 'rs-score s' + r.score, textContent: SCORE[r.score] }), STANCE[r.stance] ? el('span', { className: 'rs-stance ' + r.stance, textContent: STANCE[r.stance] }) : '',
      r.why ? el('p', { className: 'rs-why' }, el('span', { className: 'rs-why-l', textContent: 'Model’s reading: ' }), r.why) : '') : el('div', { className: 'rs-verdict' }, el('span', { className: 'rs-score', textContent: RS.rating ? 'Rating…' : 'Not yet rated' })),
    passage(best, key),
    others.length ? el('div', { className: 'rs-more' }, el('button', { type: 'button', className: 'linklike', textContent: more ? 'Hide the other passages' : plural(others.length, 'more passage') + ' in this opinion', onclick: () => { if (more) RS.open.delete(key + '#more'); else RS.open.add(key + '#more'); draw(); } }),
      ...(more ? others.map((h) => passage(h, key)) : [])) : '');
}
function list(keys, limit, label) {
  const lim = RS.open.has('lim:' + label) ? keys.length : limit;
  return [...keys.slice(0, lim).map(card), keys.length > lim ? el('button', { type: 'button', className: 'op-chip rs-show', textContent: 'Show all ' + fmt.int(keys.length), onclick: () => { RS.open.add('lim:' + label); draw(); } }) : ''];
}
function draw() {
  if (state.page !== 'opinions' || state.f.ask !== RS.q) return;
  const find = $('op-find'); const res = $('op-res'); const status = $('op-ft-status'); if (!find || !res) return;
  status.hidden = true;
  if (RS.phase === 'plan') { find.replaceChildren(head('Designing the searches for the question…')); res.replaceChildren(); return; }
  if (RS.phase === 'error') {
    find.replaceChildren(head(RS.err), RS.retry ? el('button', { type: 'button', className: 'op-chip', textContent: 'Try again', onclick: () => { const c = cache.read(); delete c[RS.q.toLowerCase()]; cache.write(c); run(RS.q, state.f); } }) : '',
      el('button', { type: 'button', className: 'op-chip', textContent: 'Search these words instead', onclick: () => opSet({ ask: '', text: RS.q.replace(/^(?:find|show|list)\s+(?:me\s+)?(?:cases|opinions|rulings)\s+(?:where|in which|that)\s+/i, '').slice(0, 200) }) }));
    res.replaceChildren(); return;
  }
  const P = RS.plan; const keys = [...RS.hits.keys()];
  const rated = keys.filter((k) => RS.rates.has(hitId(k, bestHit(k))));
  const rate = (k) => RS.rates.get(hitId(k, bestHit(k)));
  const want = P.want;
  const sorter = (a, b) => rate(b).score - rate(a).score || (want !== 'any' ? (rate(b).stance === want) - (rate(a).stance === want) : 0) || docScore(b) - docScore(a) || RS.docs.get(b).date.localeCompare(RS.docs.get(a).date);
  const good = rated.filter((k) => rate(k).score >= 2).sort(sorter);
  const touch = rated.filter((k) => rate(k).score === 1).sort(sorter);
  const none = rated.filter((k) => rate(k).score === 0);
  const waiting = keys.filter((k) => !RS.rates.has(hitId(k, bestHit(k)))).sort((a, b) => docScore(b) - docScore(a) || RS.docs.get(b).date.localeCompare(RS.docs.get(a).date));
  const busy = RS.phase !== 'read' || RS.scanning || RS.rating;
  let h;
  if (RS.phase === 'index') h = 'Finding the opinions that hold the search words…';
  else if (!keys.length) h = busy ? `Reading the opinions… ${fmt.int(RS.read)} of ${fmt.int(RS.readTo)} read.` : `The ${plural(RS.read, 'opinion')} read do not hold a passage that the searches match.`;
  else if (!rated.length) h = `${plural(keys.length, 'opinion')} of the ${fmt.int(RS.read)} read ${keys.length === 1 ? 'holds' : 'hold'} a passage the searches match${busy ? '; rating them' : ''}.`;
  else {
    const st = want !== 'any' ? good.filter((k) => rate(k).stance === want).length : 0;
    h = `${plural(good.length, 'opinion')} of the ${fmt.int(rated.length)} rated ${good.length === 1 ? 'holds' : 'hold'} a passage that answers the question` + (want !== 'any' && good.length ? `; in ${fmt.int(st)}, the court ${want} the point.` : '.');
  }
  const prog = [];
  if (RS.phase === 'read') {
    prog.push(`Read ${fmt.int(RS.read)} of ${plural(RS.order.length, 'opinion')} holding the search words`);
    if (RS.skipped) prog.push(plural(RS.skipped, 'opinion') + ' skipped because a search ran too long');
    if (RS.rating) prog.push('rating ' + plural(RS.rating, 'passage'));
    if (RS.rateErr) prog.push(RS.rateErr);
  }
  const acts = [];
  if (RS.phase === 'read' && !RS.scanning && RS.readTo < RS.order.length) acts.push(el('button', { type: 'button', className: 'op-chip', textContent: 'Read the next ' + fmt.int(RS.order.length - RS.readTo <= ROUND * 1.25 ? RS.order.length - RS.readTo : ROUND), onclick: () => { RS.readTo = RS.order.length - RS.readTo <= ROUND * 1.25 ? RS.order.length : RS.readTo + ROUND; scanRound(RS.token); draw(); } }));
  if (RS.phase === 'read' && !RS.scanning && !RS.rating && waiting.length) acts.push(el('button', { type: 'button', className: 'op-chip', textContent: 'Rate the next ' + fmt.int(Math.min(RATE_BATCH * RATE_ROUND, waiting.length)), onclick: () => rateRound(RS.token) }));
  const chips = [RS.judge ? RS.judge.name + ' (from the question)' : '', P.years && !state.f.year ? (P.years[0] === P.years[1] ? String(P.years[0]) : P.years.join('–')) + ' (from the question)' : '', want !== 'any' ? 'Looking for rulings where the court ' + want + ' the point' : ''].filter(Boolean);
  const plan = el('details', { className: 'rs-plan' }, el('summary', { textContent: 'How the question was searched: ' + plural(P.searches.length, 'search', 'searches') }),
    el('ol', {}, ...P.searches.map((s, i) => el('li', {}, el('b', { textContent: s.label }), ' ', el('span', { className: 'dim', textContent: RS.searchN[i] == null ? '(every opinion under the filters)' : '(' + plural(RS.searchN[i], 'opinion') + ' hold the words)' }),
      el('div', { className: 'rs-code' }, el('code', { textContent: '/' + s.regex + '/' + s.flags }), s.near ? el('code', { textContent: 'within ' + s.near_chars + ' characters of /' + s.near + '/' + s.near_flags }) : '',
        s.all.length || s.any.length ? el('span', { textContent: [s.all.length ? 'all of: ' + s.all.join(', ') : '', s.any.length ? 'any of: ' + s.any.join(', ') : ''].filter(Boolean).join(' · ') } ) : '')))),
    el('p', { className: 'op-note' }, 'Searches designed by ' + (RS.model || 'an open-source model') + '; passages rated by ' + (RS.rateModel || 'an open-source model') + '. The passages are the opinions’ own words; the ratings and the one-sentence readings are the model’s and can be wrong. ', el('a', { href: 'methodology.html#research', textContent: 'How research questions work' })));
  find.replaceChildren(head(h), P.reading ? el('p', { className: 'rs-reading' }, el('span', { className: 'rs-why-l', textContent: 'Read as: ' }), P.reading) : '',
    chips.length ? el('div', { className: 'ask-chips' }, ...chips.map((c) => el('span', { className: 'fchip', textContent: c }))) : '',
    prog.length ? el('p', { className: 'op-status', role: 'status', textContent: prog.join(' · ') + '.' }) : '', acts.length ? el('div', { className: 'rs-acts' }, ...acts) : '', plan);
  const sec = (title, nodes, cls = '') => (nodes.length ? el('section', { className: 'rs-sec ' + cls }, el('h2', { textContent: title }), ...nodes) : '');
  res.replaceChildren(...[
    sec('Passages that answer the question', good.length ? list(good, 25, 'good') : []),
    sec('Passages the searches matched, not yet rated', waiting.length ? list(waiting, 10, 'wait') : []),
    touch.length ? el('details', { className: 'rs-sec' }, el('summary', { textContent: plural(touch.length, 'passage') + (touch.length === 1 ? ' that touches' : ' that touch') + ' the topic only' }), ...list(touch, 25, 'touch')) : '',
    none.length ? el('details', { className: 'rs-sec' }, el('summary', { textContent: plural(none.length, 'passage') + ' rated not responsive' }), ...list(none.sort(sorter), 25, 'none')) : ''].filter(Boolean));
}
const head = (t) => el('header', { className: 'fd' }, el('div', { className: 'fd-eyebrow' }, el('span', { textContent: 'Research question' })), el('h2', { className: 'fd-finding', textContent: t }));

// Called by renderOpinions() while the address carries ask=.
function renderResearch(F) {
  if (!askUrl()) { RS.q = F.ask; RS.phase = 'error'; RS.err = 'The research service is not set up on this copy of the site.'; draw(); return; }
  if (RS.q !== F.ask || RS.filtersKey !== fKey(F)) { run(F.ask, F); return; }
  draw();
}
export { renderResearch };
