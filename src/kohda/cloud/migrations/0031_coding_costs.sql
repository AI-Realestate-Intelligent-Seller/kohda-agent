-- What each coding task cost and how long it took: one entry per step the AI ran (plan, new plan, build, changes,
-- solving a conflict) with its model, tokens, cost and start and end, the session's running totals last read, and when
-- the task ended (merged, rejected, cancelled or failed). Older tasks have none of it and show "—".
alter table cloud.coding_tasks add column if not exists phases jsonb not null default '[]';
alter table cloud.coding_tasks add column if not exists usage jsonb not null default '{}';
alter table cloud.coding_tasks add column if not exists finished_at timestamptz;
create index if not exists coding_tasks_workspace on cloud.coding_tasks (workspace_id, created_at desc);
