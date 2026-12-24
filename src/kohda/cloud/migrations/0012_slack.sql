-- Slack (Phase 6). Two parts, one Slack app:
--   1. The bot: a Kohda workspace owner or admin adds it to a Slack workspace ("Add to Slack"). One row per Slack team,
--      tied to that Kohda workspace. The bot token is encrypted with pgcrypto and KOHDA_TOKEN_KEY, like connections.
--   2. A person's own Slack connection (read, search, post after Confirm): a row in cloud.connections, provider 'slack'.
create table if not exists cloud.slack_workspaces (
  team_id text primary key,
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  team_name text not null default '',
  bot_token bytea not null,                  -- pgp_sym_encrypt(token, key)
  bot_user_id text,
  scopes text not null default '',
  installed_by text references cloud.users (id) on delete set null,
  welcomed integer,                          -- how many people got the welcome DM
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists slack_workspaces_workspace_idx on cloud.slack_workspaces (workspace_id);

-- Slack threads the bot talks in: one row each, with the Kohda chat behind it (its history lives in Kohda).
create table if not exists cloud.slack_threads (
  id text primary key,
  team_id text,                              -- null: the workspace connected by hand (KOHDA_SLACK_BOT_TOKEN)
  channel text not null,
  thread_ts text not null,
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  user_id text not null references cloud.users (id) on delete cascade,
  slack_user text not null,
  kohda_thread_id text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (channel, thread_ts)
);

alter table cloud.slack_workspaces enable row level security;
alter table cloud.slack_threads enable row level security;

do $$
declare c text;
begin
  for c in select conname from pg_constraint where conrelid = 'cloud.connections'::regclass and contype = 'c'
           and pg_get_constraintdef(oid) like '%provider%' loop
    execute format('alter table cloud.connections drop constraint %I', c);
  end loop;
end $$;

alter table cloud.connections add constraint connections_provider_check
  check (provider in ('gmail', 'google_calendar', 'google_drive', 'github', 'followupboss', 'lofty', 'dotloop', 'slack'));
