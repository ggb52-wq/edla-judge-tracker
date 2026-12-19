// What the reader follows: cases, judges, attorneys, and firms. Cases keep the existing watchlist (localStorage
// "edla-watch", rows { case, added, seen }), so My cases and shared #cases?w= links keep working; the other kinds live
// in "edla-follow" as { judge: [{ id, added, seen }], attorney: [...], firm: [...] }. Ids: a case number
// ("2:24-cv-01933"), a judge's code ("BSL"), an attorney's person key, a firm's normalized name. seen is the newest
// docket stamp the reader has seen ("2026-12-18T14:05", Central time), which Today uses for "new since your last look".
import { el, nowStamp, readJson, saveWatch, store, todayIso, watchList } from './shared.js';

const KINDS = ['case', 'judge', 'attorney', 'firm'];
const readOthers = () => { const o = readJson('edla-follow', {}); return o && typeof o === 'object' && !Array.isArray(o) ? o : {}; };
const saveOthers = (o) => store.set('edla-follow', JSON.stringify(o));
const listeners = new Set();
const changed = (kind, id) => listeners.forEach((f) => { try { f(kind, id); } catch (e) { /* a listener's error does not stop the others */ } });

function follows(kind) {
  if (kind === 'case') return watchList().map((x) => ({ id: x.case, added: x.added || '', seen: x.seen || '' }));
  if (!KINDS.includes(kind)) return [];
  const rows = readOthers()[kind];
  return Array.isArray(rows) ? rows.filter((r) => r && typeof r.id === 'string' && r.id) : [];
}
const isFollowed = (kind, id) => follows(kind).some((r) => r.id === id);
function toggleFollow(kind, id, seen) {
  if (!KINDS.includes(kind) || !id) return false;
  const on = !isFollowed(kind, id);
  if (kind === 'case') {
    const w = watchList();
    if (on) w.unshift({ case: id, added: todayIso(), seen: seen || nowStamp() }); else w.splice(w.findIndex((x) => x.case === id), 1);
    saveWatch(w);
  } else {
    const o = readOthers(); const rows = follows(kind);
    o[kind] = on ? [{ id, added: todayIso(), seen: seen || nowStamp() }, ...rows] : rows.filter((r) => r.id !== id);
    saveOthers(o);
  }
  changed(kind, id);
  return on;
}
function markFollowSeen(kind, id, stamp) {
  if (!stamp) return;
  if (kind === 'case') { const w = watchList(); const x = w.find((y) => y.case === id); if (x && stamp > (x.seen || '')) { x.seen = stamp; saveWatch(w); } return; }
  const o = readOthers(); const rows = follows(kind); const r = rows.find((y) => y.id === id);
  if (r && stamp > (r.seen || '')) { r.seen = stamp; o[kind] = rows; saveOthers(o); }
}
const onFollowChange = (f) => { listeners.add(f); return () => listeners.delete(f); };

// A star button that follows or unfollows one record. label names the record for screen readers ("Judge Long").
function followStar(kind, id, { label = '', seen } = {}) {
  const b = el('button', { type: 'button', className: 'star' });
  const paint = () => { const on = isFollowed(kind, id); b.setAttribute('aria-pressed', String(on)); b.title = (on ? 'Following' : 'Follow') + (label ? ' ' + label : '');
    b.setAttribute('aria-label', b.title); b.replaceChildren(el('span', { className: 'star-i', textContent: on ? '★' : '☆' }), el('span', { className: 'star-t', textContent: on ? 'Following' : 'Follow' })); };
  b.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); toggleFollow(kind, id, typeof seen === 'function' ? seen() : seen); paint(); });
  onFollowChange((k, i) => { if (k === kind && i === id && b.isConnected) paint(); });
  paint();
  return b;
}

export { followStar, follows, isFollowed, markFollowSeen, onFollowChange, toggleFollow };
