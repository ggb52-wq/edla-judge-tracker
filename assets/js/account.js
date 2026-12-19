// Sign-in and saved cases on every device. A reader who signs in keeps the four stores below in an account on the
// site's Cloudflare Worker (cloudflare/ask-worker.js, section "Accounts"); everyone else keeps them in this browser as
// before. The browser stays the working copy: every page reads localStorage, and this module copies changes to and
// from the account. Each sync merges three versions of each store (what the account held at the last sync, what this
// browser holds now, and what the account holds now), so a case added on one device and a case removed on another
// both survive. The session token lives in "edla-session" and never in the address.
import { $, el, store } from './shared.js';
import { askUrl } from './command.js';

const KEYS = { watch: 'edla-watch', follow: 'edla-follow', caseJudge: 'edla-case-judge', caseSide: 'edla-case-side' };
const SYNCED = new Set(Object.values(KEYS));
const SESSION = 'edla-session';
const BASE = 'edla-sync-base';
const PULL_EVERY = 60 * 1000;     // a tab coming back into view pulls at most once a minute

const parse = (s, empty) => { try { const v = JSON.parse(s || 'null'); return v && typeof v === 'object' ? v : empty; } catch (e) { return empty; } };
const session = () => { const s = parse(store.get(SESSION), null); return s && s.token && s.email ? s : null; };
const signedIn = () => !!session();
const apiBase = () => askUrl().replace(/\/+$/, '');

let onChange = () => {};
let ready = false;          // the Worker answers the account routes
let syncing = null; let again = false; let timer = 0; let lastPull = 0;
let lastSync = ''; let syncError = '';
let applying = false;       // writes made by a sync do not start another sync

async function api(method, path, body) {
  const s = session();
  const headers = { 'Content-Type': 'application/json' };
  if (s) headers.Authorization = 'Bearer ' + s.token;
  const r = await fetch(apiBase() + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), cache: 'no-store' });
  let data = null; try { data = await r.json(); } catch (e) { /* an empty or non-JSON answer */ }
  return { status: r.status, body: data || {} };
}

// ------------------------------------------------------------ merging
// Each store becomes a map of id to value, so the three-way merge is the same for all four.
const ROWS = { watch: true, follow: true, caseJudge: false, caseSide: false };
function toMap(name, v) {
  const m = {};
  if (name === 'watch') { (Array.isArray(v) ? v : []).forEach((r) => { if (r && typeof r.case === 'string') m[r.case] = r; }); return m; }
  if (name === 'follow') { Object.entries(v && typeof v === 'object' && !Array.isArray(v) ? v : {}).forEach(([kind, rows]) => (Array.isArray(rows) ? rows : []).forEach((r) => { if (r && typeof r.id === 'string') m[kind + '\u0001' + r.id] = r; })); return m; }
  Object.entries(v && typeof v === 'object' && !Array.isArray(v) ? v : {}).forEach(([k, x]) => { if (typeof x === 'string') m[k] = x; });
  return m;
}
function fromMap(name, m) {
  const newest = (a, b) => String(b.added || '').localeCompare(String(a.added || ''));
  if (name === 'watch') return Object.values(m).sort(newest);
  if (name === 'follow') { const o = {}; Object.entries(m).forEach(([k, r]) => { const kind = k.split('\u0001')[0]; (o[kind] = o[kind] || []).push(r); }); Object.keys(o).forEach((k) => o[k].sort(newest)); return o; }
  return { ...m };
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
// Two copies of one followed row: the earlier date added and the later last look.
function combine(a, b) {
  if (typeof a !== 'object' || typeof b !== 'object') return a;
  const pick = (x, y, later) => (!x ? y : !y ? x : (later ? (x > y ? x : y) : (x < y ? x : y)));
  return { ...b, ...a, added: pick(a.added, b.added, false), seen: pick(a.seen, b.seen, true) };
}
function merge3(name, base, local, remote) {
  const out = { ...remote };
  new Set([...Object.keys(local), ...Object.keys(base)]).forEach((k) => {
    const inL = k in local; const inB = k in base; const inR = k in remote;
    if (inL && !inB) out[k] = inR ? combine(local[k], remote[k]) : local[k];                // added here
    else if (!inL && inB) delete out[k];                                                    // removed here
    else if (inL && inB && !same(local[k], base[k])) {                                      // changed here
      if (inR) out[k] = combine(local[k], remote[k]);
      else if (!ROWS[name]) out[k] = local[k];   // a case pick changed here after another device cleared it: keep it
      // a followed row removed on another device stays removed, though this device marked it seen
    }
  });
  return out;
}
const readLocal = () => Object.fromEntries(Object.entries(KEYS).map(([n, k]) => [n, parse(store.get(k), n === 'watch' ? [] : {})]));
function mergeAll(base, local, remote) {
  const out = {};
  Object.keys(KEYS).forEach((n) => { out[n] = fromMap(n, merge3(n, toMap(n, (base || {})[n]), toMap(n, local[n]), toMap(n, (remote || {})[n]))); });
  return out;
}
function writeLocal(data) {
  applying = true;
  try { Object.entries(KEYS).forEach(([n, k]) => { const v = JSON.stringify(data[n] ?? (n === 'watch' ? [] : {})); if (store.get(k) !== v) store.set(k, v); }); } finally { applying = false; }
}

// ------------------------------------------------------------ syncing
async function syncNow() {
  if (!signedIn() || !ready) return;
  if (syncing) { again = true; return syncing; }
  syncing = (async () => {
    try {
      let remote = await api('GET', '/sync');
      for (let attempt = 0; attempt < 4; attempt++) {
        if (remote.status === 401) { forget('Your sign-in expired. Sign in again.'); return; }
        if (remote.status !== 200) throw new Error('status ' + remote.status);
        const doc = remote.body;
        const s = session(); const B = parse(store.get(BASE), null);
        const base = B && B.email === s.email ? B.data : null;     // a first sync on this browser adds both lists together
        const before = readLocal();
        const merged = mergeAll(base, before, doc.data);
        let version = doc.version;
        if (!same(merged, mergeAll(null, doc.data, {}))) {
          const put = await api('PUT', '/sync', { base: doc.version, data: merged });
          if (put.status === 409) { remote = { status: 200, body: put.body }; continue; }
          if (put.status === 401) { forget('Your sign-in expired. Sign in again.'); return; }
          if (put.status !== 200) throw new Error('status ' + put.status);
          version = put.body.version;
        }
        // The reader changed something meanwhile: merge again from the account's new copy, keeping the old base.
        if (!same(readLocal(), before)) { again = true; return; }
        const changed = !same(mergeAll(null, before, {}), merged); writeLocal(merged); if (changed) onChange();
        store.set(BASE, JSON.stringify({ email: s.email, version, data: merged }));
        lastSync = new Date().toISOString(); syncError = ''; lastPull = Date.now();
        return;
      }
      throw new Error('conflict');
    } catch (e) {
      syncError = 'The account did not answer. Saved cases stay in this browser and sync at the next try.';
    } finally {
      syncing = null; paint();
      if (again) { again = false; schedule(500); }
    }
  })();
  return syncing;
}
function schedule(ms = 1500) { clearTimeout(timer); timer = setTimeout(syncNow, ms); }

function forget(msg) {
  store.set(SESSION, ''); store.set(BASE, '');
  syncError = msg || ''; lastSync = '';
  paint();
}

// ------------------------------------------------------------ the account dialog
const fmtTime = (iso) => new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', hour: 'numeric', minute: '2-digit' }).format(new Date(iso)).replace(' AM', ' a.m.').replace(' PM', ' p.m.');
let dlg = null; let mode = 'signin'; let msg = '';

function field(id, label, type, auto) {
  const input = el('input', { id, type, required: true, autocomplete: auto, spellcheck: false });
  if (type === 'password') input.minLength = 8;
  return el('label', { className: 'acct-f' }, el('span', { textContent: label }), input);
}
function paint() {
  const btn = $('acct'); if (!btn) return;
  btn.hidden = !ready;
  const s = session();
  btn.classList.toggle('on', !!s);
  btn.title = s ? 'Signed in as ' + s.email : 'Sign in to keep your cases on every device';
  btn.setAttribute('aria-label', btn.title);
  if (dlg && dlg.open) drawDialog();
}
function drawDialog() {
  const s = session();
  const close = el('button', { type: 'button', className: 'cmdk-x', textContent: 'Esc', onclick: () => dlg.close() }); close.setAttribute('aria-label', 'Close');
  const note = msg ? el('p', { className: 'acct-msg', role: 'status', textContent: msg }) : null;
  let body;
  if (s) {
    const status = syncError || (syncing ? 'Syncing.' : lastSync ? 'Last synced at ' + fmtTime(lastSync).replace(/\.$/, '') + '.' : 'Syncing.');
    const pw = el('form', { className: 'acct-form', hidden: mode !== 'password' },
      field('acct-cur', 'Current password', 'password', 'current-password'), field('acct-new', 'New password', 'password', 'new-password'),
      el('button', { type: 'submit', className: 'btn acct-go', textContent: 'Change password' }));
    pw.addEventListener('submit', async (e) => {
      e.preventDefault();
      const r = await api('POST', '/account/password', { password: $('acct-cur').value, next: $('acct-new').value }).catch(() => ({ status: 0, body: {} }));
      msg = r.status === 200 ? 'Password changed.' : r.body.error || 'The account did not answer. Try again.'; if (r.status === 200) mode = ''; drawDialog();
    });
    const del = el('button', { type: 'button', className: 'cd-link acct-del', textContent: mode === 'delete' ? 'Press again to delete the account and its saved list' : 'Delete account' });
    del.addEventListener('click', async () => {
      if (mode !== 'delete') { mode = 'delete'; msg = ''; drawDialog(); return; }
      const r = await api('POST', '/account/delete', {}).catch(() => ({ status: 0, body: {} }));
      if (r.status === 200) { forget(); mode = 'signin'; msg = 'The account is deleted. Saved cases stay in this browser.'; } else msg = r.body.error || 'The account did not answer. Try again.';
      drawDialog();
    });
    const out = el('button', { type: 'button', className: 'btn', textContent: 'Sign out' });
    out.addEventListener('click', async () => {
      await syncNow();
      const kept = !syncError;   // the list leaves this browser only once the account holds it
      await api('POST', '/account/logout', {}).catch(() => null);
      forget(); if (kept) { writeLocal({}); onChange(); }
      mode = 'signin'; msg = kept ? 'Signed out. Your saved cases stay in the account and return when you sign in.' : 'Signed out. The account did not answer, so your saved cases stay in this browser.'; drawDialog();
    });
    const pwLink = el('button', { type: 'button', className: 'cd-link', textContent: 'Change password', onclick: () => { mode = mode === 'password' ? '' : 'password'; msg = ''; drawDialog(); } });
    body = [el('p', { className: 'acct-who' }, 'Signed in as ', el('b', { textContent: s.email })),
      el('p', { className: 'acct-sub', textContent: 'Your cases, followed judges, attorneys, and firms, and the judge and side picked on case pages are kept in this account and appear on every device where you sign in. ' + status }),
      el('div', { className: 'acct-row' }, out, pwLink, del), pw];
  } else {
    const signup = mode === 'signup';
    const form = el('form', { className: 'acct-form' },
      field('acct-email', 'Email address', 'email', 'username'),
      field('acct-pw', 'Password' + (signup ? ' (at least 8 characters)' : ''), 'password', signup ? 'new-password' : 'current-password'),
      el('button', { type: 'submit', className: 'btn acct-go', textContent: signup ? 'Create account' : 'Sign in' }));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const go = form.querySelector('.acct-go'); go.disabled = true;
      const r = await api('POST', signup ? '/account/signup' : '/account/login', { email: $('acct-email').value, password: $('acct-pw').value }).catch(() => ({ status: 0, body: {} }));
      go.disabled = false;
      if (r.status === 200 && r.body.token) {
        store.set(SESSION, JSON.stringify({ email: r.body.email, token: r.body.token }));
        msg = ''; mode = ''; syncError = ''; drawDialog(); await syncNow(); paint();
      } else { msg = r.body.error || 'The account did not answer. Try again.'; drawDialog(); }
    });
    const flip = el('button', { type: 'button', className: 'cd-link', textContent: signup ? 'Sign in to an existing account' : 'Create an account', onclick: () => { mode = signup ? 'signin' : 'signup'; msg = ''; drawDialog(); } });
    body = [el('p', { className: 'acct-sub', textContent: 'Sign in to keep your cases, followed judges, attorneys, and firms, and your case picks on every device. Without an account they stay in this browser only.' }),
      form, el('p', { className: 'acct-row' }, flip),
      el('p', { className: 'acct-fine', textContent: 'The site does not send email, so a forgotten password cannot be reset by email.' })];
  }
  dlg.replaceChildren(el('div', { className: 'acct-in' },
    el('div', { className: 'acct-head' }, el('h2', { id: 'acct-h', textContent: s ? 'Your account' : mode === 'signup' ? 'Create an account' : 'Sign in' }), close),
    note, ...body));
}
function openAccount() {
  if (!ready) return;
  if (!dlg) {
    dlg = el('dialog', { className: 'cmdk acct', id: 'acct-dlg' }); dlg.setAttribute('aria-labelledby', 'acct-h');
    dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });
    document.body.append(dlg);
  }
  mode = signedIn() ? '' : (mode === 'signup' ? 'signup' : 'signin'); msg = '';
  drawDialog(); dlg.showModal();
  const first = dlg.querySelector('input'); if (first) first.focus();
}

// ------------------------------------------------------------ start
async function initAccount(changed) {
  onChange = changed || onChange;
  const btn = $('acct'); if (btn) btn.addEventListener('click', openAccount);
  document.addEventListener('edla-account', openAccount);
  store.watch((k) => { if (!applying && SYNCED.has(k) && signedIn()) schedule(); });
  window.addEventListener('storage', (e) => { if (e.key === SESSION) paint(); });
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible' && Date.now() - lastPull > PULL_EVERY) syncNow(); });
  try { const r = await fetch(apiBase() + '/account/status', { cache: 'no-store' }); ready = r.ok; } catch (e) { ready = false; }
  paint();
  if (ready) onChange();   // pages that say where saved cases are kept can now offer sign-in
  if (ready && signedIn()) syncNow();
}

export { initAccount, mergeAll, openAccount, signedIn, syncNow };
