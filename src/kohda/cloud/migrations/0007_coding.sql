-- Coding desk (Phase 4): a change to an onboarded project's code. Anthropic's Managed Agents writes a plan, then
-- builds it in a sealed session; Kohda puts the result on a branch with a pull request (as the person who asked,
-- through their GitHub connection) and merges it when an owner or admin approves. No token is stored here.
create table if not exists cloud.coding_tasks (
  id text primary key,
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  project_id text not null references cloud.projects (id) on delete cascade,
  number int not null,
  created_by text references cloud.users (id) on delete set null,
  title text not null,
  details text not null default '',
  status text not null check (status in ('planning', 'plan_ready', 'building', 'ready', 'merged', 'rejected', 'failed',
                                         'cancelled')),
  base_branch text not null,
  branch text not null,
  session_id text,
  plan_file text,
  plan text,
  summary text,
  files jsonb not null default '[]',        -- [{path, status}] of the last submission
  log jsonb not null default '[]',          -- progress lines [{at, text}]
  events_since text,                        -- the newest session event already read
  output_id text,                           -- the submission already put on the branch
  head_sha text,
  pr_number int,
  pr_url text,
  merged_sha text,
  cost_usd numeric(10, 4) not null default 0,
  error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (project_id, number)
);
create index if not exists coding_tasks_project on cloud.coding_tasks (project_id, created_at desc);
alter table cloud.coding_tasks enable row level security;
