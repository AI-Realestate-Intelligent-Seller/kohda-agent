-- An app's database reached through the app itself: no connection string. The app's own server answers Kohda's signed
-- requests at {address}{path}.

alter table cloud.project_databases add column if not exists engine text not null default 'postgresql';
alter table cloud.project_databases add column if not exists via_app boolean not null default false;

-- Setting that up: the coding task that adds the route, then waiting for the change to be live.
create table if not exists cloud.project_data_links (
  project_id text primary key references cloud.projects (id) on delete cascade,
  task_id text,                               -- the coding task that adds the route
  user_id text references cloud.users (id) on delete set null,  -- whose GitHub finds the app's addresses
  path text not null default '',
  addresses text[] not null default '{}',
  state text not null default 'building',     -- building, waiting (merged, not live yet), connected, off
  error text not null default '',             -- why it isn't connected yet, for the owner
  tried_at timestamptz,
  updated_at timestamptz not null default now()
);
alter table cloud.project_data_links enable row level security;
