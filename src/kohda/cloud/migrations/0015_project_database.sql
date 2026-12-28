-- The app's own Postgres database, connected directly to its project by a workspace owner or admin.

create table if not exists cloud.project_databases (
  project_id text primary key references cloud.projects (id) on delete cascade,
  secret bytea not null,                       -- how to connect, password included; pgcrypto, KOHDA_TOKEN_KEY
  host text not null,                          -- shown in the settings and on Confirm cards; the password never is
  port int not null,
  dbname text not null,
  username text not null,
  allow_changes boolean not null default true, -- off: Kohda only reads
  connected_by text references cloud.users (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Every change Kohda made there, after Confirm. Kept when the database is disconnected.
create table if not exists cloud.project_database_changes (
  id bigint generated always as identity primary key,
  project_id text not null references cloud.projects (id) on delete cascade,
  user_id text references cloud.users (id) on delete set null,
  user_name text not null default '',
  summary text not null default '',
  sql text not null,
  row_count int not null,
  created_at timestamptz not null default now()
);
create index if not exists project_database_changes_idx on cloud.project_database_changes (project_id, created_at desc);

alter table cloud.project_databases enable row level security;
alter table cloud.project_database_changes enable row level security;
