-- An app's people who connected their own Slack: which Slack account is whose, in a Slack workspace the app's admins added
-- the bot to. The bot knows them by it, also when their Slack email isn't the one they have in the app.
create table if not exists cloud.slack_people (
  team_id text not null references cloud.slack_workspaces (team_id) on delete cascade,
  slack_user text not null,
  user_id text not null references cloud.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (team_id, slack_user)
);
create index if not exists slack_people_user_idx on cloud.slack_people (user_id);

alter table cloud.slack_people enable row level security;
