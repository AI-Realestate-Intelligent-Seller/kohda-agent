-- Connected accounts (Phase 2): a person's Google or GitHub connection, per workspace. Tokens are encrypted with
-- pgcrypto (pgp_sym_encrypt) using KOHDA_TOKEN_KEY, which lives only in Kohda's settings, never in the database.
create schema if not exists extensions;
create extension if not exists pgcrypto with schema extensions;

create table if not exists cloud.connections (
  id text primary key,
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  user_id text not null references cloud.users (id) on delete cascade,
  provider text not null check (provider in ('google', 'github')),
  account text not null default '',          -- the connected account's email or login, to show
  scopes text not null default '',
  access_token bytea not null,               -- pgp_sym_encrypt(token, key)
  refresh_token bytea,
  expires_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (workspace_id, user_id, provider)
);

alter table cloud.connections enable row level security;
