# FinSight — AI Credit Underwriter & Research Copilot

Reads a company's latest SEC 10-K (audited XBRL financials, filing RAG, live news) and drafts a credit underwriting memo; a chat copilot answers follow-ups grounded in the filing. Users: equity researchers and report writers.

**Details** (agent internals, API shapes, auth, frontend, evals) are in `docs/dev-notes.md`: read the matching section before changing that area.

## Layout (one repo: GitHub `finsight-core`)
- Root: Python backend, FastAPI (`api.py`) + LangGraph, on **Render free tier (512 MB RAM)**.
- `finsight-web/`: Next.js 15 (App Router, TS, Tailwind v4, Recharts), **static export** (`output: "export"`) on Vercel Hobby, Root Directory `finsight-web`. No Node server at runtime; the browser calls Render directly. Excluded from the backend image via `.dockerignore`.

## Run
```bash
uvicorn api:app --reload --port 8000   # backend, repo root, .venv
npm run dev                            # frontend, finsight-web/, http://localhost:3000
npm run build                          # must succeed: produces out/
```

## Env vars
- Backend: `.env` at repo root (never commit; same keys in the Render dashboard): `GROQ_API_KEY`, `PINECONE_API_KEY`, `PINECONE_INDEX_NAME` (default `finsight-enterprise`), `DEFAULT_MODEL` (default `openai/gpt-oss-120b` on Groq), `EDGAR_IDENTITY` (SEC needs "Name email"; read via `settings.edgar_identity` so `.env` loads first), `ALLOWED_ORIGINS` (comma-separated exact origins, no trailing slash; default `http://localhost:3000`).
- Frontend: `NEXT_PUBLIC_API_BASE_URL` (e.g. `https://<service>.onrender.com/api/v1`), inlined at **build** time: set it in the Vercel dashboard (then redeploy) or `finsight-web/.env.local`. Next.js doesn't read the backend `.env`.
- LLM calls all go through `config/llm.py:chat`: on a 429, or a 413 when one request exceeds a model's tokens-per-minute limit, it silently falls back to `qwen/qwen3.8-27b` then `openai/gpt-oss-20b`; gpt-oss gets `reasoning_effort="low"` unless the caller passes one.

## Pipeline (`src/agents/graph.py`)
Three LangGraph supersteps, (extractor + filing search ∥ news) → (risk_analyst ∥ macro_reviewer) → underwriter, then a bounded verify loop: underwriter → critic → (underwriter | END). `news` needs only the ticker, so it overlaps the cold ingest. A node starts only when the whole previous step finishes: don't add a node to one branch (the other waits), and keep the underwriter's incoming edge a join (`add_edge([...], ...)`); two plain edges from different steps run it twice. State: `src/agents/state.py` (`AgentState`; `errors` append-only via `operator.add`).
- **extractor**: latest 10-K via `src/mcp/tools/edgar_client.py` (don't bring back edgartools: ~100 MB), Pinecone namespace `{TICKER}__{accession}__{INDEX_VERSION}` (`filing_namespace`; bump the version when text extraction or chunking changes, or indexed filings stay on the old text). Chunk 0 is the cache-hit marker and is written **last**: keep the reversed batch order.
- **risk_analyst**: XBRL → `financial_metrics`, incl. cash, debt, interest, cash flow and liquidity (`_credit_metrics`, not for peers). Total Liabilities is not debt; debt is assembled from several tags (`_debt`), so check a new filer against its 10-K; same for short-term investments (first tag that fits, never a sum) and debt due in 12 months (`_debt_due`). Parallel fetches use `telemetry.pmap`, never a bare ThreadPoolExecutor; every sec.gov request goes through `_get` (`SEC_GAP`, SEC's 10 req/s).
- **citations** (`src/agents/citations.py`): markers in text, `[F#]` 10-K passage, `[N#]` news, `[P#]` peer (placed by the model, dropped by code when the source doesn't fit), `[X#]` SEC metric (added by code only). The critic cites once, after its last check: revisions start from the plain memo. Strip markers (`strip_markers`) before putting report text into another prompt.
- **macro_reviewer**: company overview, macro, `competitors` (first `MAX_PEERS` get metrics), projects.
- **underwriter**: keep the `## Final Underwriting Recommendation` heading; the frontend parses the verdict from it. The title and company name come from code (`company_name` in the state): given only a ticker, the model invents a name. The LLM writes no figures table: code adds it (`grounding.insert_figures`, in the critic's last step). A revision returns only JSON edits (`apply_edits`), a full memo only when a heading or the verdict is missing.
- **critic** (`src/agents/critic.py`, no LLM): `grounding.check_figures` and `unsupported_claims` (outside standards such as "typical covenant threshold", false "turned positive" or "improved each year"), plus one clear verdict (`hedged_verdict`), at most `MAX_REVISIONS` (2). Add every real false positive as a case in `tests/test_grounding.py`.

## API (`api.py`)
- `GET /health` (wake-up ping: keep it free of work), `POST /api/v1/analyze` (sync, 60–150 s), `/analyze/stream` (SSE), `/chat`, `GET /costs`. All but `/health` need a Bearer token (`Depends(current_user)`; tests use `app.dependency_overrides`). 500s carry a generic message; details go to the log only.
- Copilot answers only about the report's company and its peers, else exactly `api.refusal(ticker)`. After its tool rounds it answers with **no tools declared** (gpt-oss ignores `tool_choice="none"`). Each round resends ~3k tokens: mind the 8k TPM free limit.
- Wrap new I/O in `@step("name")` and keep all LLM calls in `config/llm.py:chat`, or telemetry won't measure them. Update `telemetry.PRICES` when Groq changes prices.
- Changing response shapes means updating `finsight-web/lib/finance.ts` (types) and `lib/api.ts`.

## Accounts (`src/auth/`, schema `db/schema.sql`)
- Access token only in JS memory; refresh token in HttpOnly cookie `rt`, reached through the Vercel rewrite in `finsight-web/vercel.json` (first-party cookie). Every auth route requires `X-Requested-With: fetch` (CSRF).
- `localStorage` `finsight:signed-in` holds the last user's {id, email} so pages open before the session check answers: `useUser().user` may be unconfirmed until `ready`. Only the cookie and token grant access; a 401 clears it.
- Argon2id at 19 MiB, at most 2 hashes at once: the 64 MiB default would OOM Render.
- `memo_costs` (`src/usage.py`): one row per finished memo a user ran, for the home page's Monthly cost panel. After changing `db/schema.sql`, run `scripts.migrate` on Neon before deploying.
- Password rules: `NewPassword` in `routes.py` and `PASSWORD_PATTERN` in `lib/auth.ts`; change both.
- Scale-proof scripts and `loadtest/login.js`: never against production.

## Free-tier memory rules (backend OOM is the main production risk)
- No local ML models or torch: embeddings use Pinecone's hosted inference.
- Filing text is capped at `MAX_CHARS` (1.2M: fits the longest 10-Ks seen, big banks and utilities; `_strip_html` keeps one line per paragraph/table row for the chunker) and embedded in batches of 96 (Pinecone's per-request max), 3 in flight via `pmap` (2 was slower on Render), batch 0 last, then `gc.collect()`. Don't load whole filings into lists of objects.
- One uvicorn worker (each extra one duplicates memory). Don't return large blobs from the API.
- Frontend: cache reports in localStorage (last 5, `lib/store.ts`), dedupe in-flight analyze calls (`lib/api.ts`), never auto-trigger a re-run.

## Frontend rules
- Everything is a client component. Static export: no API routes, no server actions, no `next/image` optimisation.
- Navigation must work before hydration (a cold or slow load can take seconds): use `Link` (an `<a>`), not a `<button>` calling `router.push`; forms get a real `action` + input `name` and a non-`disabled` submit button (`aria-disabled` instead; a disabled default button blocks Enter). The home page's preset chips and search follow this.
- Links to `/report?t=...` need `prefetch`, or every click downloads the page again before anything changes on screen. `getSample` fetches only `PRESETS`, once per page load.
- All finance math is in `lib/finance.ts`. Charts use only `var(--s1)`/`var(--s2)`; status colours always come with an icon and a label; no dual-axis charts.
- Run details: every list of parts must add up to its total on screen (`apportion`). Never call LangSmith from the browser.
- `public/landing/` screenshots are real captures of the sample reports: retake them when the report UI changes. Keep `scripts.build_samples` `PRESETS` in sync with `lib/api.ts`.

## Tests
```bash
# backend, repo root (pytest isn't in requirements; or call the test functions directly)
.venv/Scripts/python -m pytest tests/test_history.py
.venv/Scripts/python tests/test_competitors.py         # offline; peer lookup stubbed
.venv/Scripts/python -m tests.test_llm                 # offline; Groq retry/fallback, stubbed client
.venv/Scripts/python -m tests.test_graph               # offline; supersteps overlap, underwriter runs once, critic loop bounded
.venv/Scripts/python -m tests.test_copilot             # offline; tool loop, round cap, safe calculate
.venv/Scripts/python -m tests.test_citations           # offline; source markers, total debt per filer
.venv/Scripts/python -m tests.test_hybrid              # offline; copilot search ranking (BM25 + vector fusion)
.venv/Scripts/python -m tests.test_grounding           # offline; critic figure checks (real false positives)
.venv/Scripts/python -m tests.test_auth_security       # offline
TEST_DATABASE_URL=postgresql://postgres:dev@localhost:5433/finsight TEST_REDIS_URL=redis://localhost:6380/0 \
  .venv/Scripts/python -m tests.test_auth_routes       # throwaway Postgres (docker postgres:17-alpine) + optional Redis
python tests/test_e2e.py                               # live: hits SEC, Pinecone, Groq
# frontend, finsight-web/
node --test lib/finance.test.ts lib/sse.test.ts lib/insights.test.ts lib/citations.test.ts   # Node >= 22.18
npm run lint && npm run build
```

## Evals (`evals/`, excluded from the Render image)
`python -m evals.run_evals --suite memo|chat|retrieval|all [--no-judge] [--no-upload]`; offline checks: `python -m evals.test_metrics`. Deps in `evals/requirements-eval.txt` (never add ragas/openai to `requirements.txt`). See README "Evals".
- Targets, scores and next steps are in `evaluation_progress.md` (local, git-ignored): read it before eval work, update it after. Big Groq runs (the chat suite) only when the user says so: the live app shares the quota.
- `golden.json` is pinned to a filing accession per ticker; refresh the references when the runner warns of a newer 10-K.
- ~10k Groq tokens per memo: mind the free 200k/day.
- `evals/metrics.py:verdict_from_memo` is a port of `lib/finance.ts:verdictFromMemo`; change both together.

## Lessons
- Before suggesting or adding any service, tool, scheduled job or dependency, check how the project already handles that need: grep the code, `docs/` and config, and ask the user about outside dashboards you can't see. Say what exists today first, and suggest something new only for a gap it leaves, so two things never do the same work.
- Keep-awake is already handled: UptimeRobot (monitor `finsight-backend`) pings `/health` every 7 minutes, so Render doesn't sleep. Don't add another pinger (QStash, cron, GitHub Actions); check that monitor first if the server seems asleep.
- Ask before sending any request to the live Render backend, even a health check.
