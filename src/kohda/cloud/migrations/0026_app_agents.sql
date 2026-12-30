-- AI agents made inside an app's chat panel: that app's own (docs/standalone-agents.md). null = the workspace's, as before.
alter table cloud.agents add column if not exists project_id text references cloud.projects (id) on delete cascade;
create index if not exists agents_project_idx on cloud.agents (project_id) where deleted_at is null;
