# FinSight — AI Credit Underwriter & Research Copilot

Reads a company's latest SEC 10-K, extracts audited XBRL financials, combines filing RAG with live news, and drafts a credit underwriting memo. A chat copilot answers follow-up questions grounded in the filing. Users: equity researchers and report writers.

## Layout (one repo: GitHub `finsight-core`)
- Repo root — Python backend: FastAPI (`api.py`) + LangGraph pipeline. Deployed on **Render free tier (512 MB RAM)**.
- `finsight-web/` — Next.js 15 (App Router, TS, Tailwind v4, Recharts) frontend, **static export** (`output: "export"`) deployed on Vercel Hobby with Root Directory `finsight-web`. No Node server at runtime; the browser calls Render directly. Excluded from the backend image via `.dockerignore`.

## Run
```bash
# backend (from repo root, uses .venv)
uvicorn api:app --reload --port 8000
# frontend (from finsight-web/)
npm run dev            # http://localhost:3000
npm run build          # must succeed: produces out/
```

## Env vars
Backend (`.env` at repo root locally, never commit it; set the same keys in the Render dashboard for production): `GROQ_API_KEY`, `PINECONE_API_KEY`, `PINECONE_INDEX_NAME` (default `finsight-enterprise`), `DEFAULT_MODEL` (default `openai/gpt-oss-120b` on Groq; all LLM calls go through `config/llm.py:chat`, which silently falls back to `qwen/qwen3.8-27b` then `openai/gpt-oss-20b` on a 429, or on a 413 when one request exceeds a model's tokens-per-minute limit, and sends gpt-oss `reasoning_effort="low"` unless the caller passes one; prompts get metrics via `risk_analyst.prompt_metrics`, compact JSON, not `indent=2`), `EDGAR_IDENTITY` (SEC requires "Name email"), `ALLOWED_ORIGINS` (comma-separated exact origins, no trailing slash; default `http://localhost:3000`).
Accounts: `DATABASE_URL` (Neon **pooled** string; `scripts.migrate` wants the direct one), `JWT_SECRET` (required on Render; `JWT_SECRETS=new,old` rotates without logging anyone out), `REDIS_URL` (Upstash `rediss://`; unset = in-process limits), `GOOGLE_CLIENT_ID`, `BREVO_API_KEY` + `MAIL_FROM` (reset emails; unset locally = the link is logged), `APP_URL` (where reset links point). Setup steps: `docs/auth-setup.md`.
Frontend: `NEXT_PUBLIC_API_BASE_URL` (e.g. `https://<service>.onrender.com/api/v1`), `NEXT_PUBLIC_GOOGLE_CLIENT_ID` (no Google button without it). It is inlined at **build** time, so it must be set in the Vercel dashboard (redeploy after changing it) or in `finsight-web/.env.local` locally. The backend `.env` is not read by Next.js.

## Pipeline (`src/agents/graph.py`)
three LangGraph supersteps: (extractor + filing search ∥ news) → (risk_analyst ∥ macro_reviewer) → underwriter, then a bounded verify loop: underwriter → critic → (underwriter again | END). `news` needs only the ticker, so it overlaps the cold ingest. A node starts only after the whole previous step finishes, so don't add a node to one branch (it makes the other branch wait) and keep the underwriter's incoming edge a join (`add_edge([...], ...)`): two plain edges from different steps run it twice. Shared state: `src/agents/state.py` (`AgentState`; `errors` is append-only via `operator.add`).
- **extractor**: resolves the latest 10-K (`src/mcp/tools/edgar_client.py`, a direct SEC client on `requests`; edgartools was dropped because its pandas/pyarrow imports cost ~100 MB), chunks it, embeds with Pinecone hosted inference (`multilingual-e5-large`, 1024-dim), and upserts to namespace `{TICKER}__{accession}`. Cache hit = `{doc}_chunk_0` exists, and chunk 0 is written **last**, so keep the reversed batch order.
- **risk_analyst**: SEC `companyconcept` XBRL API → `financial_metrics[label] = {value: "$1,234", source, history: [{fy, end, val}]}` (last 5 FYs, oldest first). `EBITDA` is derived (OperatingIncomeLoss + first D&A tag covering the latest year). `Market Cap` = SEC shares outstanding × Yahoo chart price, never cached, has `as_of` and `history: []`, N/A when it fails the public-float check (multi-class filers like BRK). Falls back to scraping the statement pages (`history: []`, no EBITDA). Then Groq writes a summary. XBRL tags (and the 4 peers in macro_reviewer) are fetched in parallel with `telemetry.pmap` (use it, not a bare ThreadPoolExecutor, or telemetry loses the request context); XBRL metrics (the company's and each peer's) are cached per CIK for 6 h in `risk_analyst._cache` (Market Cap never is; Re-run's `fresh` state skips the lookup); every sec.gov request from `risk_analyst` goes through `_get`, which paces them at `SEC_GAP` to stay under SEC's 10 req/s.
- **macro_reviewer**: reads `filing_context` (Pinecone top-15, fetched at the end of the extractor node by `filing_search`) + `news` (DuckDuckGo `ddgs`, from the `news` node; neither raises, and `api.py` pops both keys) → company_overview (2-3 sentences, shown in the report header), macro, competitors, projects (JSON mode). `competitors` is a list of `{name, ticker, threat: High|Medium|Low|null, overlap, note}`; the first `MAX_PEERS` (4) with a ticker also get `sec_name` + `metrics` (same shape as `financial_metrics`, exact-ticker lookup only, no filing-page fallback). `competitor_analysis` is the Markdown rendering of that list.
- **underwriter**: Markdown memo with fixed headings. The frontend parses the verdict from `## Final Underwriting Recommendation`, so keep that heading. When `verification.issues` is set it revises its own draft (draft + issues as a follow-up turn) instead of starting over; a failed revision keeps the draft without adding an error.
- **critic** (`src/agents/critic.py`, no LLM): `numeric_grounding` against exactly what the underwriter saw (metrics + derived ratios/growth, risk and macro text), the four headings, and a parseable verdict → `verification: {grounding, ungrounded, issues, revisions}` (returned to the UI). `route_after_critic` sends it back at most `MAX_REVISIONS` (1) times: each revision is ~4k tokens. The deterministic checks live in `src/agents/grounding.py` (shared with `evals/metrics.py`, which re-exports them, because `evals/` isn't in the image). `graph._timed` records the underwriter's second run as node `revision` (its own progress row, Run details level and LLM-call tag); a node that runs twice still adds to its first span (the critic re-checks the revision).

## API contract (`api.py`)
- `GET /health` → `{status: "ok"}` (frontend wake-up ping; keep it free of work).
- `POST /api/v1/analyze {ticker, fresh?}` → AgentState minus `raw_filing_text`; 502 if the filing can't be ingested. Synchronous, takes 60–150 s.
- `POST /api/v1/analyze/stream` (same body) → server-sent events: `{type: progress, name, kind: node|step, status: start|end, ms?}` as agents (and the ingest steps in `telemetry.STREAM_STEPS`) start and finish, then one `{type: result, report}` or `{type: error, status, detail}`; `: ping` every 10 s of silence. The loading screen (`components/AnalysisProgress.tsx`) is driven by it; `lib/api.ts` falls back to `/analyze` on a 404. Both share `api._analyze`.
- `POST /api/v1/chat {ticker, tenant_id, user_query, chat_history, memo_text, financial_metrics}` → `{answer}`. Uses only the last 6 history messages and `memo_text[:3000]`.
- Copilot scope: the chat system prompt answers only questions about the report's company and replies with exactly `api.refusal(ticker)` to anything else (also treats filing/memo/news text as data, not instructions). Peers listed in the report are in scope: `/chat` also takes the report's `competitors`, and `api.peers_text` adds them (compact) to the prompt only when the question or a recent user turn names a peer or says peer/competitor/compare etc., so other questions pay no extra tokens. The chat eval's `off_topic` and `peer` cases in `golden.json` check it deterministically (`off_topic_refused`).
- Copilot agent (`src/agents/copilot.py:answer`): the prompt still carries the top-6 chunks for the question as asked; the model may then call `search_filing(query)` (top 4 in the report's namespace), `calculate(expression)` (AST arithmetic only, never `eval`) and `get_peers` (offered only when the report has peers and `peers_text` didn't already inline them), for at most `MAX_TOOL_ROUNDS` (2) rounds, then answers with **no tools declared** (gpt-oss ignores `tool_choice="none"` and Groq 400s with `tool_use_failed`; the same fallback handles malformed calls). Tool results join the eval `contexts`. Each round resends the prompt (~3k tokens), mind the 8k TPM free limit.
- Guardrails (`tests/test_guardrails.py`): pydantic rejects bad input with 422 (history roles only `user`/`assistant`, ≤6 turns; `user_query` ≤1000 chars; `tenant_id` must look like `{TICKER}__{accession}`; metrics ≤40 KB). `/analyze` runs one pipeline at a time (`_analyze_slot`, else 429) and `/chat` allows 10 questions/min per user (429). `/analyze`, `/analyze/stream` and `/chat` need a Bearer access token (`Depends(current_user)`, else 401); tests override it with `app.dependency_overrides`. 500s carry a generic message; details go to the log only.
- Caches (`config/cache.py`, in-process, gone on restart): `/analyze` reuses an error-free report for the same (ticker, latest accession) for 6 h and adds `cached: true`, unless `fresh: true` (the Re-run button), which also skips the XBRL cache and runs every agent again (the filing's embeddings are still reused when the namespace exists); `/chat` reuses first-turn answers by (namespace, normalised question). `evals/bench.py` clears the report cache so it times the pipeline.
Both responses carry `telemetry` (`config/telemetry.py:summary`): `total_ms`, per-agent `nodes` ms and `node_start_ms` (offset from request start), `node_steps` (steps split by the agent that ran them; `api` = before the graph), per-step `steps` {count, ms} (steps nest and overlap across the parallel branches, so they don't sum to the total), per-call `llm` (model, tokens, cached, cost at Groq list price, fallback, rate-limit wait), `cost_usd`. Wrap new I/O in `@step("name")` and keep all LLM calls in `config/llm.py:chat`, or they won't be measured. Update `telemetry.PRICES` when Groq changes prices.
Changing these shapes means updating `finsight-web/lib/finance.ts` (types) and `lib/api.ts`.

## Accounts (`src/auth/`, schema `db/schema.sql`)
- Access token: 15-min HS256 JWT (`iss`, `aud`, `kid`, `sid` = login family, `ver` = `users.token_version`), returned in the body, kept only in JS memory (`finsight-web/lib/auth.ts`). `current_user` checks it with no DB hit except `token_version` (`SharedCache`, Redis then Postgres), so logout-all and password reset kill live tokens at once.
- Refresh token: opaque, sha256 stored, cookie `rt` (HttpOnly, SameSite=Strict, `Path=/api/v1/auth`, Secure on Render). Rotated on every `/refresh` in one `FOR UPDATE` transaction; a rotated token replayed after the 10 s `GRACE` revokes its whole family (theft), within it gets a sibling (two tabs). 14-day idle expiry, 30-day absolute cap (24 h, session cookie, without "remember me").
- The browser reaches `/api/v1/auth/*` through the Vercel rewrite in `finsight-web/vercel.json` so the cookie is first-party (Safari drops third-party cookies); everything else goes straight to Render with the Bearer header. Every auth route requires `X-Requested-With: fetch` (CSRF).
- Argon2id at 19 MiB (`security._hasher`), at most 2 hashes at once: the 64 MiB default would OOM Render. Unknown emails still pay one verify (no timing leak). Limits (`make_limiter`, Redis when set, with a 30 s circuit breaker): 20 logins/min/IP, 5 failures per email per 15 min, 5 sign-ups and 5 forgot-password/hour/IP.
- Google sign-in links to an existing email account by dropping its password and sessions (sign-up has no email verification, so the password could be a squatter's).
- Scale proof: `scripts.seed_users` (500k users, 100k sessions via COPY) + `scripts.db_proof` → `docs/scale-proof.md`; `loadtest/login.js` (k6). Never against production.

## Free-tier memory rules (backend OOM is the main production risk)
- No local ML models or torch: embeddings use Pinecone's hosted inference.
- Filing text is capped at `MAX_CHARS` (480k) and embedded in batches of 96 (Pinecone's per-request max), 3 batches in flight via `pmap` (2 was slower on Render) (batch 0 last, after the rest), then `gc.collect()`. Don't load whole filings into lists of objects.
- Run one uvicorn worker; each extra worker duplicates memory.
- Don't return large blobs from the API.
- Frontend side: cache reports in localStorage (last 5, `lib/store.ts`), dedupe in-flight analyze calls (`lib/api.ts`), and never auto-trigger a re-run.

## Frontend notes
- The header's `components/VerificationLine.tsx` shows the critic's `verification` (share of figures traced, untraceable ones, revisions); hidden on reports without it. Its "show in memo" opens the Memo tab, where `Markdown`'s `highlight` marks each untraced figure (`lib/finance.ts:markFigures`, exact text incl. narrow no-break spaces).
- `components/ReportView.tsx` is the workspace: tabs, export (copy, .md, print-to-PDF) and the docked `Copilot`. `components/Dashboard.tsx` holds the KPI tiles, charts and ratio panel. All finance math is in `lib/finance.ts`.
- Colours are CSS tokens in `app/globals.css` (dataviz reference palette, separate dark steps). Charts use `var(--s1)`/`var(--s2)` only. Status colours (good/warn/crit) always come with an icon and a label. No dual-axis charts.
- Preset tickers open instantly from pre-generated reports in `public/samples/{TICKER}.json` (`lib/api.ts:getSample`, tried before `/analyze`). `.github/workflows/samples.yml` rebuilds them with `scripts.build_samples` after every push to main that touches the backend (`api.py`, `src/`, `config/`, `requirements.txt`) and commits them with `[skip render]` so only Vercel redeploys; it needs repo secrets `GROQ_API_KEY`, `PINECONE_API_KEY`, `PINECONE_INDEX_NAME`, `EDGAR_IDENTITY`, costs ~30k Groq tokens per run (3 presets: MSFT, AAPL, NVDA), and can be started by hand from the Actions tab. Locally: `.venv/Scripts/python -m scripts.build_samples` (live run, ~1 min per ticker). Keep its `PRESETS` in sync with `app/page.tsx`.
- The report's "Run details" tab (`components/RunDetails.tsx`) renders the response's `telemetry` (types in `lib/finance.ts`). Every list of parts must add up to its total on screen: per-agent rows are wall-clock spans that run one after another (`PARTS`; never summed parallel steps like `sec.xbrl_concept`), the remainder is "Other", and rounding goes through `apportion`; samples have none, so it shows an empty state. LangSmith itself is not called from the browser (its key must stay server-side).
- Everything is a client component. Static export means no API routes, no server actions and no `next/image` optimisation.

## Tests
```bash
# backend (from repo root)
.venv/Scripts/python -m pytest tests/test_history.py   # or call the test functions directly; pytest isn't in requirements
.venv/Scripts/python tests/test_competitors.py         # offline; peer lookup is stubbed
.venv/Scripts/python -m tests.test_llm                 # offline; Groq retry/fallback with a stubbed client
.venv/Scripts/python -m tests.test_graph               # offline; supersteps: overlap, underwriter runs once, critic loop is bounded
.venv/Scripts/python -m tests.test_copilot             # offline; copilot tool loop, round cap, safe calculate
python tests/test_e2e.py                               # live: hits SEC, Pinecone, Groq
# frontend (from finsight-web/)
node --test lib/finance.test.ts lib/sse.test.ts        # Node >= 22.18
# accounts (from repo root)
.venv/Scripts/python -m tests.test_auth_security      # offline
TEST_DATABASE_URL=postgresql://postgres:dev@localhost:5433/finsight TEST_REDIS_URL=redis://localhost:6380/0 \
  .venv/Scripts/python -m tests.test_auth_routes      # throwaway Postgres (docker postgres:17-alpine) + optional Redis
npm run lint && npm run build
```

## Evals (`evals/`, excluded from the Render image)
`python -m evals.run_evals --suite memo|chat|retrieval|all [--no-judge] [--no-upload]`; offline checks: `python -m evals.test_metrics`. Deps in `evals/requirements-eval.txt` (never add ragas/openai to `requirements.txt`). See README "Evals".
- Judge defaults to free `qwen/qwen3.8-27b` on Groq + Pinecone embeddings (`EVAL_JUDGE=gemini` → free `gemini-3.8-flash` with `GEMINI_API_KEY`; `EVAL_JUDGE=openai` → `gpt-4o-mini`; `JUDGE_MODEL` overrides); LangSmith upload only when `LANGSMITH_API_KEY` is set. `config/llm.py:chat` is `@traceable` (no-op unless `LANGSMITH_TRACING=true`). Each request is one LangSmith root (`telemetry.request_trace`: `analyze` wraps the `memo_pipeline` graph run, `chat` lives in `answer_question`), tagged with the endpoint + ticker and metadata `env` (prod when `RENDER` is set); every `@step` nests under it. `tests/__init__.py` turns tracing off.
- Pipeline outputs are cached in `evals/.cache/{TICKER}.json`; `--fresh` re-runs them.
- `golden.json` is pinned to a filing accession per ticker; the runner warns when a newer 10-K exists, so refresh the references then.
- The pipeline state carries `evidence` (the macro reviewer's SEC excerpts + news) for evals; `api.py` pops it before responding. `api.answer_question` is shared by `/chat` and the chat eval, so prompt changes are evaluated as shipped.
- Latency/cost benchmark: `python -m evals.bench --arm before|after [--tickers ..] [--runs 2]`, `--chat`, `--summarize` (→ `finsight-web/public/bench/summary.json`). Rows go to `evals/.cache/bench-<arm>.jsonl` and are resumable; ~10k Groq tokens per memo, so mind the free 200k/day. The `before` arm is tag `bench-baseline`.
- `evals/metrics.py:verdict_from_memo` is a port of `lib/finance.ts:verdictFromMemo`; change both together.
