// Splits (Dec. 29, 2026): #splits, questions on which judges of this court have taken different positions in written
// opinions. Data: data/splits.json, written by hand from opinions read in full (every quotation is checked against
// opinions_text/ by tests/test_splits.py). Candidates for new entries: data/split_candidates.json
// (scripts/split_candidates.py), never shown here. Definition: methodology.html#splits. Magistrate judges: holdings
// only, no rates.
import { $, MCATS, SP_STATUS, cssIn, el, fmt, fmtDate, hashFor, judgeHref, linkKind, magData, plural, spEmpty, state, writeHash } from './shared.js';
import { infoPop } from './components.js';
import { caseHref } from './cases.js';

cssIn(el('link', { rel: 'stylesheet', href: new URL('../splits.css' + new URL(import.meta.url).search, import.meta.url).href }));

let SP = null; let wait = null;
function spLoad() {
  if (!wait) wait = fetch('data/splits.json', { cache: 'no-cache' }).then((r) => (r.ok ? r.json() : [])).catch(() => []).then((d) => { SP = Array.isArray(d) ? d : []; return SP; });
  return wait;
}

const ORDER = ['Direct conflict', 'Difference in approach', 'Resolved'];
const STATUS_KEY = Object.fromEntries(Object.entries(SP_STATUS).map(([k, v]) => [v, k]));
const FORMER = { MVL: 'Lemmon', MLCF: 'Feldman' };
const MORE = () => el('p', {}, el('a', { href: 'methodology.html#splits', textContent: 'How entries are found and verified' }));
const mcat = Object.fromEntries(MCATS.map(([k, l]) => [k, l]));

// A signer: a district judge on the site, a magistrate judge on the roster, or a former district judge.
function who(code) {
  const j = state.data.judges.find((x) => x.code === code);
  if (j) return { code, name: j.name, title: 'Judge', short: j.name, href: judgeHref(code), mj: false };
  const m = magData().judges.find((x) => x.code === code);
  if (m) return { code, name: m.short, title: 'Magistrate Judge', short: m.short, href: hashFor('magistrate', { mag: code }), mj: true };
  return { code, name: FORMER[code] || code, title: 'Judge', short: FORMER[code] || code, href: '', mj: false };
}
let opMap = null;
const opRow = (o) => { if (!opMap) { opMap = new Map(); state.data.opinions.forEach((r) => opMap.set(r.case + '|' + r.doc, r)); } return opMap.get(o.case + '|' + o.doc) || null; };
const shortNo = (c) => { const m = /^\d:(\d\d)-cv-0*(\d+)$/.exec(c); return m ? m[1] + '-' + m[2] : c; };
// The docket title as a case name: "Givens et al v. Southern Fidelity" -> "Givens v. Southern Fidelity".
const caseName = (t) => String(t || '').replace(/\s+et al\b\.?/gi, '').replace(/\s+v\.?\s+/i, ' v. ').replace(/\s{2,}/g, ' ').trim();
const cite = (o) => { const r = opRow(o); const w = who(o.signer);
  return `${caseName(r && r.title) || o.case}, No. ${shortNo(o.case)}, R. Doc. ${o.doc} (E.D. La. ${fmtDate(o.date)}) (${w.name}, ${w.mj ? 'M.J.' : 'J.'})`; };
const all = (e) => e.positions.flatMap((p) => p.opinions).concat((e.resolution && e.resolution.opinions) || []);
const signers = (e) => [...new Set(all(e).map((o) => o.signer))];

function filtered() {
  const c = state.sp; const q = c.q.trim().toLowerCase();
  return SP.filter((e) => (!c.judge || signers(e).includes(c.judge)) && (!c.area || e.area === c.area) && (!c.motion || e.motions.includes(c.motion))
    && (!c.status || e.status === SP_STATUS[c.status])
    && (!q || [e.issue, e.summary, e.area, ...e.positions.map((p) => p.label), ...all(e).map((o) => o.quote + ' ' + o.note + ' ' + o.case + ' ' + caseName((opRow(o) || {}).title) + ' ' + who(o.signer).name),
      ...e.controlling.map((x) => x.cite), ...e.outside.map((x) => x.cite)].join(' ').toLowerCase().includes(q)))
    .sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || b.status_date.localeCompare(a.status_date));
}

function respl(patch) { Object.assign(state.sp, patch); renderSplits(); writeHash(); }

function filters() {
  const c = state.sp;
  const sel = (key, label, opts) => {
    const s = el('select', { 'aria-label': label }, el('option', { value: '', textContent: label }), ...opts.map(([v, t]) => el('option', { value: v, textContent: t })));
    s.value = c[key] || ''; s.onchange = () => respl({ [key]: s.value, id: '' }); return s;
  };
  const codes = [...new Set(SP.flatMap(signers))].map(who).sort((a, b) => Number(a.mj) - Number(b.mj) || a.name.localeCompare(b.name));
  const areas = [...new Set(SP.map((e) => e.area))].sort();
  const motions = [...new Set(SP.flatMap((e) => e.motions))].filter((m) => mcat[m]).sort((a, b) => mcat[a].localeCompare(mcat[b]));
  const q = el('input', { type: 'search', placeholder: 'Search questions, quotations, cases', value: c.q, 'aria-label': 'Search' });
  let t = null; q.oninput = () => { clearTimeout(t); t = setTimeout(() => { state.sp.q = q.value; state.sp.id = ''; drawList(); writeHash(); }, 200); };
  return el('div', { className: 'sp-ctl' }, q,
    sel('judge', 'Any judge', codes.map((w) => [w.code, (w.mj ? 'Magistrate Judge ' : '') + w.name])),
    sel('area', 'Any area', areas.map((a) => [a, a])),
    sel('motion', 'Any motion', motions.map((m) => [m, mcat[m]])),
    sel('status', 'Any status', Object.entries(SP_STATUS)));
}

// One row a question, one column a judge: the letter of the position the judge's opinion takes.
function matrix(L) {
  const codes = [...new Set(L.flatMap(signers))].map(who).sort((a, b) => Number(a.mj) - Number(b.mj) || a.name.localeCompare(b.name));
  if (!L.length || !codes.length) return null;
  const head = el('tr', {}, el('th', { scope: 'col', textContent: 'Question' }), ...codes.map((w) => el('th', { scope: 'col', className: 'sp-mx-j' + (w.code === state.sp.judge ? ' me' : '') }, el('span', { textContent: (w.mj ? 'MJ ' : '') + w.short }))));
  const rows = L.map((e) => {
    const at = {}; e.positions.forEach((p, i) => p.opinions.forEach((o) => { (at[o.signer] = at[o.signer] || new Set()).add(String.fromCharCode(65 + i)); }));
    const go = el('a', { href: '#sp-' + e.id, textContent: e.issue, className: 'sp-mx-q' });
    go.onclick = (ev) => { ev.preventDefault(); const t = $('sp-' + e.id); if (t) t.scrollIntoView({ behavior: 'smooth', block: 'start' }); };
    return el('tr', {}, el('th', { scope: 'row' }, el('span', { className: 'sp-dot ' + STATUS_KEY[e.status], title: e.status }), go),
      ...codes.map((w) => { const v = at[w.code] ? [...at[w.code]].sort().join('') : '';
        return el('td', { className: v ? 'p' + (v.length > 1 ? 'x' : v) : '', title: v ? `${w.title} ${w.name}: position ${v.split('').join(' and ')}` : '' }, v); }));
  });
  return el('div', { className: 'sp-mx-wrap' }, el('table', { className: 'sp-mx' }, el('thead', {}, head), el('tbody', {}, ...rows)));
}

function opinionCard(o) {
  const r = opRow(o) || {}; const w = who(o.signer);
  const pdf = linkKind(r) === 'pdf' ? el('a', { href: r.pdf, target: '_blank', rel: 'noopener noreferrer', textContent: 'PDF ↗' }) : null;
  return el('li', { className: 'sp-op' },
    el('div', { className: 'sp-op-h' },
      w.href ? el('a', { className: 'sp-who', href: w.href, textContent: w.title + ' ' + w.name }) : el('span', { className: 'sp-who', textContent: w.title + ' ' + w.name }),
      el('span', { className: 'sp-date', textContent: fmtDate(o.date) })),
    el('div', { className: 'sp-cite' }, el('a', { href: caseHref(o.case), textContent: caseName(r.title) || o.case }),
      el('span', { textContent: ` No. ${shortNo(o.case)}, R. Doc. ${o.doc}` }), pdf),
    el('blockquote', { textContent: o.quote }),
    o.note ? el('p', { className: 'sp-note', textContent: o.note }) : null);
}

function copyText(e) {
  const lines = [e.issue, ''];
  e.positions.forEach((p) => { lines.push(p.label + ':'); p.opinions.forEach((o) => lines.push(cite(o))); lines.push(''); });
  if (e.resolution) { lines.push('Resolution: ' + e.resolution.text); (e.resolution.opinions || []).forEach((o) => lines.push(cite(o))); lines.push(''); }
  const out = e.controlling.concat(e.outside);
  if (out.length) { lines.push('Cited in these opinions, not read for this entry:'); out.forEach((x) => lines.push(x.cite)); }
  lines.push('', 'Check subsequent history before citing.');
  return lines.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

function entry(e) {
  const btn = el('button', { type: 'button', className: 'sp-copy', textContent: 'Copy citations' });
  btn.onclick = () => { const t = copyText(e); const done = () => { btn.textContent = 'Copied'; setTimeout(() => { btn.textContent = 'Copy citations'; }, 1600); };
    if (navigator.clipboard) navigator.clipboard.writeText(t).then(done, () => { btn.textContent = 'Copy failed'; }); };
  const link = el('a', { className: 'sp-link', href: hashFor('splits', { sp: { ...spEmpty(), id: e.id } }), textContent: 'Link', title: 'Address of this entry' });
  const auth = (L, head) => (L.length ? el('div', { className: 'sp-auth' }, el('h4', { textContent: head }),
    el('ul', {}, ...L.map((x) => { const [c, d] = x.cited_in.split(' doc '); const r = opRow({ case: c, doc: d }) || {};
      return el('li', {}, el('span', { textContent: x.cite + '. Cited in ' }), el('a', { href: caseHref(c), textContent: caseName(r.title) || c }), el('span', { textContent: `, No. ${shortNo(c)}, R. Doc. ${d}; not read.` })); }))) : null);
  const n = signers(e).length;
  return el('article', { className: 'sp-e' + (state.sp.id === e.id ? ' on' : ''), id: 'sp-' + e.id },
    el('div', { className: 'sp-e-top' },
      el('span', { className: 'sp-st ' + STATUS_KEY[e.status], textContent: e.status }),
      el('span', { className: 'sp-meta', textContent: [e.area, ...e.motions.map((m) => mcat[m]).filter(Boolean)].join(' · ') }),
      el('span', { className: 'sp-meta', textContent: `${plural(n, 'judge')} · latest ${fmtDate(e.status_date)}` }),
      el('span', { className: 'sp-tools' }, link, btn)),
    el('h3', { textContent: e.issue }),
    el('p', { className: 'sp-sum', textContent: e.summary }),
    el('div', { className: 'sp-pos' }, ...e.positions.map((p, i) => el('section', { className: 'sp-col p' + String.fromCharCode(65 + i) },
      el('h4', {}, el('b', { textContent: String.fromCharCode(65 + i) }), el('span', { textContent: p.label })),
      el('ol', { className: 'sp-ops' }, ...p.opinions.map(opinionCard))))),
    e.resolution ? el('div', { className: 'sp-res' }, el('h4', { textContent: 'Resolution' }), el('p', { textContent: e.resolution.text }),
      (e.resolution.opinions || []).length ? el('ol', { className: 'sp-ops' }, ...e.resolution.opinions.map(opinionCard)) : null) : null,
    auth(e.controlling, e.status === 'Resolved' ? 'Resolving or controlling authority' : 'Controlling authority'),
    auth(e.outside, 'Other authorities'),
    el('p', { className: 'sp-ver', textContent: `Verified against the opinions' text ${fmtDate(e.last_verified)}.` }));
}

let listBox = null;
function drawList() {
  if (!listBox) return;
  const L = filtered(); const kids = [];
  const by = (s) => L.filter((e) => e.status === s);
  const counts = ORDER.map((s) => [s, by(s).length]).filter(([, k]) => k);
  kids.push(el('p', { className: 'sp-count', textContent: L.length
    ? `${plural(L.length, 'question')}: ` + counts.map(([s, k]) => `${k} ${k === 1 || s === 'Resolved' ? s.toLowerCase() : s === 'Direct conflict' ? 'direct conflicts' : 'differences in approach'}`).join(', ') + '.'
    : 'No entry matches these filters.' }));
  const mx = matrix(L); if (mx) kids.push(el('section', { className: 'sp-p' }, el('div', { className: 'sp-ph' }, el('h3', { textContent: 'Positions by judge' }),
    infoPop(['Each letter is the position, A, B, or C, that the judge\'s opinion takes in the entry below. Two letters: the judge\'s opinions take more than one position.', MORE()], { label: 'About this chart' })), mx));
  ORDER.forEach((s) => { const g = by(s); if (g.length) kids.push(el('h2', { className: 'sp-g', textContent: s }), ...g.map(entry)); });
  listBox.replaceChildren(...kids);
  if (state.sp.id) { const t = $('sp-' + state.sp.id); if (t) requestAnimationFrame(() => t.scrollIntoView({ block: 'start' })); }
}

function renderSplits() {
  const page = $('page-splits'); if (!page) return;
  if (!SP) {
    page.replaceChildren(el('h1', { className: 'sp-h1', id: 'sp-title', textContent: 'Splits' }), el('p', { className: 'cap', textContent: 'Reading the entries…' }));
    spLoad().then(() => { if (state.page === 'splits') renderSplits(); });
    return;
  }
  const nj = new Set(SP.flatMap(signers)).size; const conflicts = SP.filter((e) => e.status === 'Direct conflict').length;
  const first = SP.flatMap(all).map((o) => o.date).sort()[0] || '';
  listBox = el('div', { className: 'sp-list' });
  page.replaceChildren(
    el('h1', { className: 'sp-h1', id: 'sp-title', textContent: 'Splits' }),
    el('p', { className: 'sp-lede' },
      el('span', { textContent: `Written opinions of ${fmt.int(nj)} judges of this court since ${fmtDate(first)} take different positions on ${plural(SP.length, 'question')}; ${conflicts} of them ${conflicts === 1 ? 'is a direct conflict' : 'are direct conflicts'}.` }),
      infoPop(['Each entry was read in the opinions themselves. The list is not exhaustive. Check subsequent history before citing any opinion.', MORE()], { label: 'About these entries' })),
    filters(), listBox);
  drawList();
}

// For the judge page and the Motions page.
function splitsFor({ judge = '', motion = '' } = {}) { return (SP || []).filter((e) => (!judge || signers(e).includes(judge)) && (!motion || e.motions.includes(motion))); }
function positionOf(e, code) { return e.positions.map((p, i) => (p.opinions.some((o) => o.signer === code) ? String.fromCharCode(65 + i) + '. ' + p.label : '')).filter(Boolean); }

export { renderSplits, spLoad, splitsFor, positionOf };
