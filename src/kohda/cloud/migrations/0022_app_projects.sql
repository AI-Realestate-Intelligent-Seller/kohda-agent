-- Projects without a repository: an app that describes itself. Its server connects to Kohda and sends an "app pack" (its
-- AGENT.md and skill files); nothing is downloaded or cloned. repo_full_name and branch are '' for these.
alter table cloud.projects
  add column if not exists kind text not null default 'repo' check (kind in ('repo', 'app')),
  add column if not exists app_url text not null default '',    -- where the app's pages are: https://app.example.com
  add column if not exists pack_hash text not null default '',  -- the newest pack it sent
  add column if not exists pack_at timestamptz;

drop index if exists cloud.projects_repo_branch_key;
create unique index if not exists projects_repo_branch_key on cloud.projects (workspace_id, lower(repo_full_name), branch)
  where kind = 'repo';
create unique index if not exists projects_app_key on cloud.projects (workspace_id, app_url) where kind = 'app';

-- An approved connection the app hasn't picked up yet: one use, 10 minutes. Only the code's hash is kept.
create table if not exists cloud.app_connects (
  code_hash text primary key,
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  user_id text not null references cloud.users (id) on delete cascade,
  name text not null,
  app_url text not null,
  challenge text not null,                  -- sha256 of a secret only the app's server knows
  expires_at timestamptz not null
);
alter table cloud.app_connects enable row level security;
