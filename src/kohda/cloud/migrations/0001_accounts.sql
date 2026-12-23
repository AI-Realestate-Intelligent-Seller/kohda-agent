-- Standalone Kohda: accounts, sign-in sessions and workspaces. Additive; `uv run kohda-cloud migrate` applies it.
create schema if not exists cloud;

create table if not exists cloud.users (
  id text primary key,
  email text not null,
  name text not null,
  avatar_url text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  last_sign_in_at timestamptz
);
create unique index if not exists users_email_key on cloud.users (lower(email));

-- One row per way a person signs in (Google, GitHub; 'dev' = local development only, see routes/auth.py). People are matched by verified email across providers.
create table if not exists cloud.identities (
  provider text not null check (provider in ('google', 'github', 'dev')),
  subject text not null,
  user_id text not null references cloud.users (id) on delete cascade,
  email text not null,
  created_at timestamptz not null default now(),
  primary key (provider, subject)
);
create index if not exists identities_user_idx on cloud.identities (user_id);

-- Only a hash of each session token is kept; the token itself lives in the person's cookie.
create table if not exists cloud.sessions (
  id text primary key,
  token_hash text not null unique,
  user_id text not null references cloud.users (id) on delete cascade,
  user_agent text,
  created_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now(),
  expires_at timestamptz not null
);
create index if not exists sessions_user_idx on cloud.sessions (user_id);

create table if not exists cloud.workspaces (
  id text primary key,
  name text not null,
  created_by text references cloud.users (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists cloud.workspace_members (
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  user_id text not null references cloud.users (id) on delete cascade,
  role text not null check (role in ('owner', 'admin', 'member')),
  created_at timestamptz not null default now(),
  primary key (workspace_id, user_id)
);
create index if not exists workspace_members_user_idx on cloud.workspace_members (user_id);

-- Kohda connects as the database owner (RLS doesn't apply to it); RLS with no policies keeps Supabase's public API out.
alter table cloud.users enable row level security;
alter table cloud.identities enable row level security;
alter table cloud.sessions enable row level security;
alter table cloud.workspaces enable row level security;
alter table cloud.workspace_members enable row level security;
