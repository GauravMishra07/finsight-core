# Accounts: production setup (all free tiers)

Do these in order. Nothing here costs money; none of these free tiers expires.

## 1. Postgres: Neon
1. Create a project at neon.tech (Free plan), Postgres 17, region close to Render's (e.g. AWS us-east or Singapore).
2. Copy two connection strings from **Connect**: the **pooled** one (host contains `-pooler`) and the **direct** one.
3. Apply the schema once with the direct string:
   `DATABASE_URL="<direct string>" .venv/Scripts/python -m scripts.migrate`
4. Scale proof on a **branch**, never on `main`: Branches → New branch `scale-test`, take its direct string, then
   ```
   DATABASE_URL="<branch>" python -m scripts.migrate
   DATABASE_URL="<branch>" python -m scripts.seed_users --users 500000 --sessions 100000
   DATABASE_URL="<branch>" python -m scripts.db_proof --label "Neon free, <region>"
   ```
   Commit the regenerated `docs/scale-proof.md`. Delete the branch afterwards (it counts toward the 0.5 GB), or keep it for a live demo.

## 2. Redis: Upstash
Create a Redis database at upstash.com (Free), same region. Copy the `rediss://default:...@...upstash.io:6379` URL.

## 3. Google sign-in
Google Cloud Console → APIs & Services → Credentials → Create OAuth client ID → Web application.
- Authorized JavaScript origins: `https://finsight-core.vercel.app` and `http://localhost:3000`.
- No redirect URI is needed (the button returns an ID token to the page).
- OAuth consent screen: External, app name FinSight, scopes `email`, `profile`, `openid` only.
Copy the client ID (it's public, not a secret).

## 4. Email: Brevo
brevo.com (Free, 300 emails/day) → Senders → add and verify the address you'll send from → SMTP & API → create an API key.

## 5. Render (backend env vars), then redeploy
| key | value |
|---|---|
| `DATABASE_URL` | Neon **pooled** string |
| `REDIS_URL` | Upstash `rediss://` URL |
| `JWT_SECRET` | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `GOOGLE_CLIENT_ID` | from step 3 |
| `BREVO_API_KEY`, `MAIL_FROM` | from step 4 |
| `APP_URL` | `https://finsight-core.vercel.app` |

Without `JWT_SECRET` on Render, protected routes return 500 on purpose: a random per-process secret would log everyone out on every deploy.
To rotate it later: set `JWT_SECRETS=<new>,<old>`, wait 15 minutes, then `JWT_SECRET=<new>` alone.

## 6. Vercel (frontend env vars), then redeploy
`NEXT_PUBLIC_GOOGLE_CLIENT_ID` = the client ID. `finsight-web/vercel.json` already proxies `/api/v1/auth/*` to Render
and sets the security headers; if the Render URL ever changes, update it there and in the CSP `connect-src`.

## 7. Check
- Sign up, reload (still signed in), log out, log in on an iPhone in Safari (proves the cookie is first-party).
- Forgot password → email arrives → link works once.
- Google button signs in.
- `curl -X POST https://finsight-core.onrender.com/api/v1/analyze -H "Content-Type: application/json" -d '{"ticker":"MSFT"}'` → 401.
- securityheaders.com on the Vercel URL → expect A.
- Load test (optional, on a test deploy pointing at the `scale-test` branch): `k6 run -e BASE=<url> loadtest/login.js`.
