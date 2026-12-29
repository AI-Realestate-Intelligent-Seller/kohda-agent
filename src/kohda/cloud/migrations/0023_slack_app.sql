-- Slack for an app: the bot, added from the app's own admin page, answers that app's users as in its chat panel.
-- Null: it answers the Kohda workspace's members, as before. Removing the app's project removes its bot too.
alter table cloud.slack_workspaces
  add column if not exists project_id text references cloud.projects (id) on delete cascade;
