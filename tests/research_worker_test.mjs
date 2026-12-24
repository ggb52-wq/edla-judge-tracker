// Offline test of the research routes in cloudflare/ask-worker.js, with Groq replaced by canned replies.
// Run: node tests/research_worker_test.mjs
import assert from 'node:assert/strict';
import worker, { cleanPattern, cleanPlan, cleanRank, riskyPattern } from '../cloudflare/ask-worker.js';

// Patterns: exponential ones refused, bounded proximity kept, inline flags and slashes read, lookbehind refused.
assert.equal(riskyPattern('(\\w+\\s*)+x'), true);
assert.equal(riskyPattern('(?:a+)+'), true);
assert.equal(riskyPattern('([^"]+)*'), true);
assert.equal(riskyPattern('\\bcapital contributions?\\b(?:\\W+\\w+){0,20}?\\W+loans?\\b'), false);
assert.equal(riskyPattern('(?:\\w+\\W+){0,8}?x'), false);
assert.deepEqual(cleanPattern('(?i)\\bnotwithstanding\\s*,', true), { src: '\\bnotwithstanding\\s*,', flags: 'i' });
assert.deepEqual(cleanPattern('/Notwithstanding,/', true), { src: 'Notwithstanding,', flags: '' });
assert.equal(cleanPattern('(?<=\\.)\\s+Notwithstanding', true), null, 'lookbehind is refused');
assert.equal(cleanPattern('a*', false), null, 'a pattern that matches the empty string is refused');
assert.equal(cleanPattern('([a-z', false), null, 'a pattern that does not compile is refused');

const raw = {
  reading: 'Passages\nwhere the court rejects a reading.', judge: 'Africk<script>', years: [2026, 2024], want: 'rejected', criteria: 'x'.repeat(900), extra: 'dropped',
  searches: [
    { label: 'Renders meaningless', regex: '(?i)render\\w*(?:\\W+\\w+){0,8}?\\W+meaningless', all: ['Contract', 'the court!'], any: ['meaningless', 'superfluous', 'x'], near: 'contract|agreement', near_chars: 99999, weight: 9 },
    { label: 'Exponential', regex: '(\\w+\\s*)+meaningless', any: ['meaningless'] },
    { label: 'Broken', regex: '([a-z' },
  ],
};
const plan = cleanPlan(raw);
assert.equal(plan.searches.length, 1, 'only the safe search is kept');
const s0 = plan.searches[0];
assert.equal(s0.flags, 'i'); assert.equal(s0.near_chars, 1500); assert.equal(s0.weight, 2);
assert.deepEqual(s0.all, ['contract', 'the court']); assert.deepEqual(s0.any, ['meaningless', 'superfluous']);
assert.equal(plan.judge, 'Africkscript'); assert.deepEqual(plan.years, [2024, 2026]); assert.equal(plan.want, 'rejected');
assert.ok(plan.criteria.length <= 700); assert.ok(!('extra' in plan)); assert.equal(plan.reading, 'Passages where the court rejects a reading.');
assert.equal(cleanPlan({ searches: [{ regex: '([a-z' }] }), null, 'a plan without a usable search is refused');

const ranked = cleanRank({ results: [
  { id: 0, score: 7, stance: 'rejected', why: 'The court refuses the reading because it would render Term 3 meaningless. Ultimately this is key.' },
  { id: 1, score: '1', stance: 'weird', why: '**Bold** text' },
  { id: 0, score: 0 }, { id: 9, score: 3 }] }, new Set([0, 1]));
assert.equal(ranked.length, 2, 'duplicates and unknown ids are dropped');
assert.equal(ranked[0].score, 3); assert.equal(ranked[0].why, 'The court refuses the reading because it would render Term 3 meaningless.', 'a sentence with a barred word is dropped');
assert.equal(ranked[1].stance, 'other'); assert.equal(ranked[1].why, 'Bold text');

// Routes, with Groq faked.
const calls = []; let mode = 'ok';
globalThis.fetch = async (url, init) => {
  const body = JSON.parse(init.body); calls.push({ model: body.model, effort: body.reasoning_effort, user: body.messages[1].content, system: body.messages[0].content, max: body.max_completion_tokens });
  if (mode === 'busy' && body.model !== 'qwen/qwen3.8-27b') return new Response('{}', { status: 429, headers: { 'retry-after': '20' } });
  if (mode === 'allbusy') return new Response('{}', { status: 429, headers: { 'retry-after': '20' } });
  const sys = body.messages[0].content;
  const content = /design the searches/.test(sys) ? JSON.stringify(raw)
    : JSON.stringify({ results: [{ id: 0, score: 3, stance: 'rejected', why: 'The court rejects the reading.' }, { id: 1, score: 0, stance: 'other', why: 'A heading.' }] });
  return new Response(JSON.stringify({ choices: [{ message: { content } }] }), { status: 200 });
};
const env = { GROQ_API_KEY: 'k' };
const req = (path, body, origin = 'https://ggb52-wq.github.io') => new Request('https://w.example' + path, { method: 'POST', headers: { 'Content-Type': 'application/json', Origin: origin }, body: JSON.stringify(body) });
const json = async (r) => ({ status: r.status, body: await r.json() });

let r = await json(await worker.fetch(req('/research/plan', { question: 'Find cases where Africk rejected a reading that rendered a provision meaningless', judges: ['Africk', 'Vance'] }), env));
assert.equal(r.status, 200); assert.equal(r.body.plan.searches.length, 1); assert.equal(r.body.model, 'openai/gpt-oss-120b');
assert.equal(calls[0].effort, 'medium'); assert.match(calls[0].user, /Judges of the court: Africk, Vance\./);
assert.equal(calls[0].max, 5000); assert.doesNotMatch(calls[0].system, /Method notes/);
calls.length = 0;
const guide = 'WORKED EXAMPLE\u0001 ' + 'x'.repeat(12000);
r = await json(await worker.fetch(req('/research/plan', { question: 'q', guide }), env));
assert.equal(r.status, 200); assert.match(calls[0].system, /Method notes and worked examples:\nWORKED EXAMPLE  x/, 'the site\'s notes follow the rules, control characters out');
assert.ok(calls[0].system.length < 5769 + 9100, 'the notes are cut at 9,000 characters');
assert.ok(calls[0].max < 5000 && calls[0].max >= 1500, 'the answer allowance shrinks so prompt and answer fit 8,000 tokens a minute');
calls.length = 0;

r = await json(await worker.fetch(req('/research/rank', { question: 'q', criteria: 'c', want: 'rejected', lane: 1, items: [{ id: 0, text: 'A ⟦renders meaningless⟧ passage.' }, { id: 1, text: 'Heading.' }, { id: 'x', text: 'bad' }] }), env));
assert.equal(r.status, 200); assert.equal(r.body.results.length, 2); assert.equal(calls[0].model, 'qwen/qwen3.8-27b', 'lane 1 starts with the second rating model');
assert.equal(calls[0].effort, 'none'); assert.match(calls[0].user, /The question asks where the court rejected the point/);
calls.length = 0;

mode = 'busy';
r = await json(await worker.fetch(req('/research/rank', { question: 'q', items: [{ id: 0, text: 'p' }, { id: 1, text: 'p' }] }), env));
assert.equal(r.status, 200); assert.deepEqual(calls.map((c) => c.model), ['openai/gpt-oss-20b', 'qwen/qwen3.8-27b'], 'a model at its limit passes to the next');
calls.length = 0;
mode = 'allbusy';
r = await json(await worker.fetch(req('/research/plan', { question: 'q' }), env));
assert.equal(r.status, 429); assert.equal(r.body.wait, 20); assert.equal(calls.length, 3);
mode = 'ok';
assert.equal((await worker.fetch(req('/research/rank', { question: 'q', items: [] }), env)).status, 400);
assert.equal((await worker.fetch(req('/research/plan', { question: ' ' }), env)).status, 400);
assert.equal((await worker.fetch(req('/research/plan', { question: 'q' }, 'https://evil.example'), env)).status, 403);
// A word boundary beside punctuation is dropped, since it fails before a space.
assert.equal(cleanPattern('\\bNotwithstanding,\\b[^"]').src, '\\bNotwithstanding,[^"]');
assert.equal(cleanPattern('\\bword\\b').src, '\\bword\\b');
console.log('research worker: all assertions passed');
