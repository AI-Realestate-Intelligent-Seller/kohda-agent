-- The preview of a coding task's work: its pages drawn on the AI's machine, shown by Kohda on a short link that needs no
-- sign-in. A link works for an hour. All of it is deleted once the task is approved, rejected or changed.

create table if not exists cloud.coding_previews (
  task_id text primary key references cloud.coding_tasks (id) on delete cascade,
  pages jsonb not null,                       -- [{path, title, text, chat: {kind, id, offset}}]; the HTML is a file, page-<n>.html
  created_at timestamptz not null default now(),
  token text unique,                          -- in the link; long and random
  expires_at timestamptz
);

create table if not exists cloud.coding_preview_files (
  task_id text not null references cloud.coding_previews (task_id) on delete cascade,
  name text not null,
  type text not null,
  content bytea not null,
  primary key (task_id, name)
);

alter table cloud.coding_previews enable row level security;
alter table cloud.coding_preview_files enable row level security;
