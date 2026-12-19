// Offline test of the sign-in and saved-case routes in cloudflare/ask-worker.js, with KV kept in memory.
// Run: node tests/account_worker_test.mjs
import assert from 'node:assert/strict';
import worker from '../cloudflare/ask-worker.js';

const mem = new Map();
const kv = { get: async (k) => (mem.has(k) ? mem.get(k) : null), put: async (k, v) => { mem.set(k, v); }, delete: async (k) => { mem.delete(k); } };
const env = { GROQ_API_KEY: 'x', ACCOUNTS: kv };
const SITE = 'https://ggb52-wq.github.io';
async function call(method, path, body, { token, origin = SITE, e = env } = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (origin) headers.Origin = origin;
  if (token) headers.Authorization = 'Bearer ' + token;
  const r = await worker.fetch(new Request('https://edla-ask.example.workers.dev' + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) }), e);
  const text = await r.text();
  return { status: r.status, body: text ? JSON.parse(text) : null, cors: r.headers.get('Access-Control-Allow-Origin') };
}

// Without the KV binding the routes answer 503 and the Ask route is untouched.
assert.equal((await call('GET', '/account/status', undefined, { e: { GROQ_API_KEY: 'x' } })).status, 503);
assert.equal((await call('GET', '/account/status')).status, 200);
assert.equal((await call('GET', '/account/status', undefined, { origin: 'https://evil.example' })).status, 403);
const pre = await worker.fetch(new Request('https://x.workers.dev/sync', { method: 'OPTIONS', headers: { Origin: SITE } }), env);
assert.equal(pre.status, 204); assert.match(pre.headers.get('Access-Control-Allow-Headers'), /Authorization/); assert.match(pre.headers.get('Access-Control-Allow-Methods'), /PUT/);

// Sign up, bad input, duplicate.
assert.equal((await call('POST', '/account/signup', { email: 'not an email', password: 'longenough' })).status, 400);
assert.equal((await call('POST', '/account/signup', { email: 'a@b.com', password: 'short' })).status, 400);
const up = await call('POST', '/account/signup', { email: ' Reader@Example.com ', password: 'correct horse' });
assert.equal(up.status, 200); assert.equal(up.body.email, 'reader@example.com'); assert.ok(up.body.token.length >= 40);
assert.equal((await call('POST', '/account/signup', { email: 'reader@example.com', password: 'another one' })).status, 409);
const stored = JSON.parse(mem.get('user:reader@example.com'));
assert.ok(!JSON.stringify(stored).includes('correct horse'), 'the password itself is never stored');
assert.ok(![...mem.keys()].some((k) => k.includes(up.body.token)), 'the session token itself is never a key');

// Sign in, wrong password, lockout.
assert.equal((await call('POST', '/account/login', { email: 'reader@example.com', password: 'wrong password' })).status, 401);
assert.equal((await call('POST', '/account/login', { email: 'nobody@example.com', password: 'wrong password' })).status, 401);
const login = await call('POST', '/account/login', { email: 'READER@example.com', password: 'correct horse' });
assert.equal(login.status, 200); assert.equal(mem.get('fail:reader@example.com'), undefined, 'a good sign-in clears the count');
for (let i = 0; i < 8; i++) await call('POST', '/account/login', { email: 'reader@example.com', password: 'wrong password' });
assert.equal((await call('POST', '/account/login', { email: 'reader@example.com', password: 'correct horse' })).status, 429);
mem.delete('fail:reader@example.com');

// Sync: empty, write, conflict, cleaning.
const t = login.body.token;
assert.equal((await call('GET', '/sync')).status, 401);
assert.equal((await call('GET', '/sync', undefined, { token: 'x'.repeat(40) })).status, 401);
const g0 = await call('GET', '/sync', undefined, { token: t });
assert.deepEqual(g0.body, { version: 0, at: null, data: {} });
const data = { watch: [{ case: '2:24-cv-01933', added: '2026-12-19', seen: '2026-12-19T10:00' }, 'junk'], follow: { judge: [{ id: 'BSL' }] }, caseJudge: {}, caseSide: { '2:24-cv-01933': 'p' }, other: 1 };
const p1 = await call('PUT', '/sync', { base: 0, data }, { token: t });
assert.equal(p1.status, 200); assert.equal(p1.body.version, 1);
const g1 = await call('GET', '/sync', undefined, { token: up.body.token });
assert.equal(g1.body.version, 1); assert.equal(g1.body.data.watch.length, 1); assert.ok(!('other' in g1.body.data));
const stale = await call('PUT', '/sync', { base: 0, data: {} }, { token: t });
assert.equal(stale.status, 409); assert.equal(stale.body.version, 1); assert.equal(stale.body.data.caseSide['2:24-cv-01933'], 'p');
const big = await call('PUT', '/sync', { base: 1, data: { caseSide: { x: 'y'.repeat(300000) } } }, { token: t });
assert.equal(big.status, 413);

// Password change, sign out, delete.
assert.equal((await call('POST', '/account/password', { password: 'wrong password', next: 'new password' }, { token: t })).status, 401);
assert.equal((await call('POST', '/account/password', { password: 'correct horse', next: 'new password' }, { token: t })).status, 200);
assert.equal((await call('POST', '/account/login', { email: 'reader@example.com', password: 'new password' })).status, 200);
assert.equal((await call('POST', '/account/logout', {}, { token: t })).status, 200);
assert.equal((await call('GET', '/account/me', undefined, { token: t })).status, 401, 'a signed-out token no longer works');
const me = await call('GET', '/account/me', undefined, { token: up.body.token });
assert.equal(me.body.email, 'reader@example.com');
assert.equal((await call('POST', '/account/delete', {}, { token: up.body.token })).status, 200);
assert.equal(mem.get('user:reader@example.com'), undefined); assert.equal(mem.get('data:reader@example.com'), undefined);
const other = [...mem.keys()].filter((k) => k.startsWith('sess:'));
assert.ok(other.length >= 1);
assert.equal((await call('GET', '/sync', undefined, { token: login.body.token })).status, 401, 'sessions of a deleted account stop working');
console.log('all account assertions passed');
