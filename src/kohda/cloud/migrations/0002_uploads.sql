-- Files in standalone Kohda: what people attach in a chat, and what Kohda makes for them (sandbox files).
-- Kept in Postgres for now (bytea, 20 MB a file); storage/uploads.py hides where, so moving to object storage later
-- changes one class.
create table if not exists cloud.uploads (
  id text primary key,                         -- "up:<uuid>", the id chats use
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  user_id text not null references cloud.users (id) on delete cascade,
  source text not null check (source in ('upload', 'kohda')),   -- attached by the person, or made by Kohda
  name text not null,
  mime_type text not null,
  size bigint not null,
  data bytea not null,
  created_at timestamptz not null default now()
);
create index if not exists uploads_owner_idx on cloud.uploads (workspace_id, user_id, created_at desc);
alter table cloud.uploads enable row level security;
