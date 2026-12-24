-- The chat panel inside an onboarded app (Phase 5). The app's own users chat with Kohda on the app's pages. Each one
-- gets a Kohda user of kind 'panel', tied to that one project: their own chats, files and connections, never a member
-- of the workspace. The app vouches for who is signed in with a short-lived token signed with the panel's secret.

alter table cloud.users add column if not exists kind text not null default 'member' check (kind in ('member', 'panel'));
alter table cloud.users add column if not exists panel_project_id text references cloud.projects (id) on delete cascade;
alter table cloud.users add column if not exists external_id text;   -- the person's id in the app
alter table cloud.users add column if not exists app_role text;      -- their role in the app, as its last token said

-- A panel user's email is only what the app says: it never matches (or blocks) a Kohda account.
drop index if exists cloud.users_email_key;
create unique index if not exists users_email_key on cloud.users (lower(email)) where kind = 'member';
create unique index if not exists users_panel_key on cloud.users (panel_project_id, external_id) where kind = 'panel';

create table if not exists cloud.project_panels (
  project_id text primary key references cloud.projects (id) on delete cascade,
  public_id text not null unique,           -- in the script tag; not a secret
  secret bytea,                             -- signs the app's user tokens; pgcrypto, KOHDA_TOKEN_KEY
  enabled boolean not null default false,
  origins text[] not null default '{}',     -- the app's addresses the panel may open on
  api_base text not null default '',        -- where the app's API is, from its pages ('' = same address, or /api)
  roles jsonb not null default '[]',        -- the app's roles the owner set up switches for
  role_switches jsonb not null default '{}',  -- {role: {"METHOD /path": true|false}}
  install_task_id text,                     -- the coding task "Add the chatbot" started (merging it switches the panel on)
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Usage counts only (the owner's choice): conversations stay private to each app user.
create table if not exists cloud.panel_usage (
  project_id text not null references cloud.projects (id) on delete cascade,
  day date not null,
  people int not null default 0,
  chats int not null default 0,
  messages int not null default 0,
  actions int not null default 0,
  primary key (project_id, day)
);
create table if not exists cloud.panel_seen (       -- who used the panel which day (for the people count)
  project_id text not null references cloud.projects (id) on delete cascade,
  day date not null,
  user_id text not null references cloud.users (id) on delete cascade,
  primary key (project_id, day, user_id)
);

alter table cloud.project_panels enable row level security;
alter table cloud.panel_usage enable row level security;
alter table cloud.panel_seen enable row level security;
