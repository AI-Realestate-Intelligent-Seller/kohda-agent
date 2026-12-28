-- Agents: saved instructions and allowed tools that Kohda works with in a chat (docs/standalone-agents.md).

create table if not exists cloud.agents (
  id text primary key,
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  created_by text references cloud.users (id) on delete set null,
  name text not null,
  use_for text not null,                    -- one line: when to use it (Kohda picks agents by it)
  instructions text not null,
  tools jsonb not null default '[]',        -- what it may use: web, files, images, and connected apps by name
  shared boolean not null default false,    -- false: only its creator sees it
  version int not null default 1,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  deleted_at timestamptz
);
create index if not exists agents_workspace_idx on cloud.agents (workspace_id) where deleted_at is null;

-- A full copy for each save.
create table if not exists cloud.agent_versions (
  agent_id text not null references cloud.agents (id) on delete cascade,
  version int not null,
  name text not null,
  use_for text not null,
  instructions text not null,
  tools jsonb not null,
  saved_by text references cloud.users (id) on delete set null,
  created_at timestamptz not null default now(),
  primary key (agent_id, version)
);

-- A chat with an agent: the thread stays tied to it, also after the agent is deleted.
create table if not exists cloud.agent_threads (
  thread_id text primary key,
  agent_id text not null references cloud.agents (id) on delete cascade,
  created_at timestamptz not null default now()
);
create index if not exists agent_threads_agent_idx on cloud.agent_threads (agent_id);

alter table cloud.agents enable row level security;
alter table cloud.agent_versions enable row level security;
alter table cloud.agent_threads enable row level security;
