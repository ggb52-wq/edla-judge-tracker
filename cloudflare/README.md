# The site's Worker: "Ask" and accounts

The site's **Ask** panel sends a reader's question to a small Cloudflare Worker (`ask-worker.js`). The Worker
asks an open-source model on Groq's free tier to turn the question into a query: the kind of motion, the judge, the
type of case, the period. The site then computes every figure from its own data and writes every sentence. The
model never states a number and never describes a judge.

The Worker holds the Groq key, so the key never appears in the web page. Both services are free at this site's
traffic; neither account needs a credit card.

## Setup (about ten minutes, once)

### 1. Groq key
1. Open https://console.groq.com and sign up (email or Google).
2. Choose **API Keys**, then **Create API Key**. Name the key `edla-ask`.
3. Copy the key. Groq shows the key once. Keep the key out of email, chat, and the repository.

### 2. Cloudflare Worker
1. Open https://dash.cloudflare.com and sign up.
2. Open **Workers & Pages** (on some accounts under **Compute** or **Build**), choose **Create application**, then
   **Start with Hello World!** (or **Create Worker**).
3. Name the Worker `edla-ask` and choose **Deploy**. A new account is asked to pick a `workers.dev` subdomain first.
4. Choose **Edit code**. Delete the starter code, paste the whole of `cloudflare/ask-worker.js`, and choose **Deploy**.
5. Back on the Worker's page, choose **Settings**, then **Variables and Secrets**, then **Add**. In the "Add
   environment variable" box: leave **Production** checked, Key `GROQ_API_KEY`, Value the Groq key from step 1, check
   **Secret**, then **Add variable and deploy**.
6. Copy the Worker's address from its page. The address looks like `https://edla-ask.<your-name>.workers.dev`.

### 3. Connect the site
`ASK_URL` in `assets/app.js` holds the Worker's address (set Nov. 12, 2026 to
`https://edla-ask.grantbutler52.workers.dev/`). A new Worker at a new address needs that line changed, the `?v=`
stamp bumped, and a push. The address is not a secret.

### Updating the Worker
After a change to `ask-worker.js`, open the Worker, choose **Edit code**, paste the whole file again, and choose
**Deploy**. The secret stays in place.

## Accounts and saved cases (added Dec. 19, 2026)

The same Worker signs readers in and keeps each reader's saved cases, followed judges, attorneys, and firms, and the
judge and side picked on case pages, so they appear on every device. The Worker stores them in Cloudflare KV (free:
100,000 reads and 1,000 writes a day). Until the steps below are done, the site hides the sign-in button and keeps
saved cases in the browser, as before.

1. In the Cloudflare dashboard open **Storage & Databases** (on some accounts under **Workers & Pages**), then
   **KV**, then **Create a namespace** (or **Create**). Name it `edla-accounts` and choose **Add** (or **Create**).
2. Open the `edla-ask` Worker, choose **Settings**, then **Bindings**, then **Add binding**, then **KV namespace**.
   Variable name `ACCOUNTS`; KV namespace `edla-accounts`. Choose **Add binding** (or **Deploy**).
3. Choose **Edit code**, paste the whole of `cloudflare/ask-worker.js` again, and choose **Deploy**.
4. Open the site and reload. A person button appears in the header beside the light and dark switch.

What the Worker keeps, by key: `user:<email>` (the password as PBKDF2-SHA-256 with a random salt, never the password),
`data:<email>` (the saved list), `sess:<hash of token>` (one per signed-in browser, expires after 180 days), and
`fail:<email>` (wrong passwords; eight lock sign-in for 15 minutes). No email is sent. To let a reader who forgot a
password start over, delete that reader's `user:<email>` key under the namespace's **KV Pairs**; the saved list stays
under `data:<email>` and returns when the reader signs up again with the same address. Test offline:
`node tests/account_worker_test.mjs`.

## Research questions (added Dec. 23, 2026)
The Opinions page's "Research question" box uses two more routes on the same Worker: `POST /research/plan` (a model
turns the question into text searches) and `POST /research/rank` (a model rates the passages the site found). They
need no new setting: paste the whole of `ask-worker.js` again and choose **Deploy**. Until then the page says the
research service has not been updated. Plans go to `openai/gpt-oss-120b` first and ratings to `openai/gpt-oss-20b`
and `qwen/qwen3.8-27b`, because Groq's free tier gives each model its own allowance (about 8,000 tokens a minute,
200,000 and 100 requests a day). Test offline: `node tests/research_worker_test.mjs`.

## Optional settings (Worker > Settings > Variables and Secrets, type Text)
- `MODELS`: Groq model names to try in order, separated by commas. Default:
  `openai/gpt-oss-120b,llama-3.3-70b-versatile,openai/gpt-oss-20b,llama-3.1-8b-instant`. Groq retires models from
  time to time; the Worker moves to the next name when one fails.
- `PLAN_MODELS`, `RANK_MODELS`: the models for research plans and ratings, in order.
- `ORIGINS`: the sites allowed to call the Worker. Default: `https://ggb52-wq.github.io`, plus
  `http://localhost:8000` for local testing.

## Limits
Groq's free tier caps requests per minute and per day for the whole account; the panel says so when the cap is
reached. The Worker refuses calls from other websites. The Worker passes on only the reader's question and the
date; the site sends nothing else.
