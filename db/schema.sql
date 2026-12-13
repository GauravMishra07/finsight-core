-- db/schema.sql: users and sessions. Idempotent: `python -m scripts.migrate` runs it on every deploy-time call.
-- Every hot query is a point lookup on a unique index (email, google_sub, token_hash), so cost stays O(log n)
-- at 500k users; see docs/scale-proof.md for the measured numbers.
create extension if not exists citext;

create table if not exists users (
  id            bigint generated always as identity primary key,
  email         citext not null unique,            -- case-insensitive unique index = the login lookup
  password_hash text,                              -- argon2id; null for Google-only accounts
  google_sub    text unique,                       -- Google's stable account id
  token_version integer not null default 0,        -- bumped by logout-all / password reset: kills live access tokens
  created_at    timestamptz not null default now(),
  last_login_at timestamptz
);

create table if not exists refresh_tokens (
  id                bigint generated always as identity primary key,
  user_id           bigint not null references users(id) on delete cascade,
  token_hash        bytea  not null unique,        -- sha256 of the cookie value; the raw token is never stored
  family            uuid   not null,               -- one login = one family; every rotation stays in it
  remember          boolean not null,
  expires_at        timestamptz not null,          -- sliding idle expiry, extended by each rotation
  family_expires_at timestamptz not null,          -- absolute cap for the whole login
  revoked_at        timestamptz,
  replaced_by       bigint references refresh_tokens(id) on delete set null,
  created_at        timestamptz not null default now(),
  user_agent        text,
  ip                inet
);
create index if not exists refresh_tokens_user_idx on refresh_tokens (user_id);
create index if not exists refresh_tokens_family_idx on refresh_tokens (family);

create table if not exists password_resets (
  token_hash bytea primary key,                    -- sha256 of the emailed token
  user_id    bigint not null references users(id) on delete cascade,
  expires_at timestamptz not null,
  used_at    timestamptz
);
create index if not exists password_resets_user_idx on password_resets (user_id);
