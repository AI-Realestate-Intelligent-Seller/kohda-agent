-- Projects (Phase 3): a GitHub repo and branch onboarded into a workspace. Kohda downloads it, learns the app (a
-- profile the owner reviews) and keeps a copy of its text files plus a keyword index, so everyone in the workspace can
-- ask about the code. Nothing here holds a token: runs read GitHub with the starting person's connection.
create schema if not exists extensions;
create extension if not exists pg_trgm with schema extensions;

create table if not exists cloud.projects (
  id text primary key,
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  name text not null,
  repo_full_name text not null,             -- owner/name, as GitHub spells it
  repo_id bigint,
  private boolean not null default true,
  branch text not null,
  latest_profile_id text,
  approved_profile_id text,
  created_by text references cloud.users (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create unique index if not exists projects_repo_branch_key on cloud.projects (workspace_id, lower(repo_full_name), branch);

create table if not exists cloud.project_runs (
  id text primary key,
  project_id text not null references cloud.projects (id) on delete cascade,
  started_by text references cloud.users (id) on delete set null,
  branch text not null,
  commit_sha text,
  status text not null default 'queued'
    check (status in ('queued', 'running', 'needs_review', 'failed', 'cancelled', 'interrupted')),
  steps jsonb not null default '[]',        -- [{name, state, detail, startedAt, finishedAt}]
  stats jsonb not null default '{}',        -- files kept and skipped, what was left out of the index
  cost_usd numeric(10, 4) not null default 0,
  input_tokens bigint not null default 0,
  output_tokens bigint not null default 0,
  model_calls int not null default 0,
  error text,                               -- a sentence for the person
  heartbeat_at timestamptz not null default now(),  -- the Kohda running it writes this while it works
  created_at timestamptz not null default now(),
  finished_at timestamptz
);
create index if not exists project_runs_project_idx on cloud.project_runs (project_id, created_at desc);
create index if not exists project_runs_active_idx on cloud.project_runs (status) where status in ('queued', 'running');

create table if not exists cloud.project_profiles (
  id text primary key,
  project_id text not null references cloud.projects (id) on delete cascade,
  run_id text references cloud.project_runs (id) on delete set null,
  commit_sha text,
  profile jsonb not null,                   -- what onboarding wrote (versioned shape: profile.version)
  edits jsonb not null default '{}',        -- the owner's changes on top of it
  edited_by text references cloud.users (id) on delete set null,
  edited_at timestamptz,
  approved_by text references cloud.users (id) on delete set null,
  approved_at timestamptz,
  created_at timestamptz not null default now()
);
create index if not exists project_profiles_project_idx on cloud.project_profiles (project_id, created_at desc);

-- The repo's text files at the onboarded commit (secrets never stored; credential-looking lines removed).
create table if not exists cloud.project_files (
  project_id text not null references cloud.projects (id) on delete cascade,
  path text not null,
  language text not null default '',
  size int not null,
  lines int not null,
  content text not null,
  primary key (project_id, path)
);

-- The keyword index: one row per piece of a file (its lines), searchable by words and by name.
create table if not exists cloud.project_chunks (
  id bigserial primary key,
  project_id text not null references cloud.projects (id) on delete cascade,
  path text not null,
  start_line int not null,
  end_line int not null,
  kind text not null check (kind in ('code', 'doc', 'config')),
  symbol text not null default '',
  search tsvector not null
);
create index if not exists project_chunks_project_idx on cloud.project_chunks (project_id, path);
create index if not exists project_chunks_search_idx on cloud.project_chunks using gin (search);
create index if not exists project_chunks_symbol_trgm on cloud.project_chunks using gin (lower(symbol) extensions.gin_trgm_ops);

-- A chat about a project: the thread stays tied to it.
create table if not exists cloud.project_threads (
  thread_id text primary key,
  project_id text not null references cloud.projects (id) on delete cascade,
  created_at timestamptz not null default now()
);
create index if not exists project_threads_project_idx on cloud.project_threads (project_id);

alter table cloud.projects enable row level security;
alter table cloud.project_runs enable row level security;
alter table cloud.project_profiles enable row level security;
alter table cloud.project_files enable row level security;
alter table cloud.project_chunks enable row level security;
alter table cloud.project_threads enable row level security;
