-- Visitor mode: a chat for people who aren't signed in, on a project's public website. It is apart from the chat panel:
-- it knows only the website's own public text and the owner's notes, and can only take a message.

create table if not exists cloud.visitor_sites (
  project_id text primary key references cloud.projects (id) on delete cascade,
  public_id text not null unique,             -- in the script tag; not a secret
  enabled boolean not null default false,
  origins text[] not null default '{}',       -- the website's addresses, the main one first
  waiting_origins text[] not null default '{}',
  notes text not null default '',             -- facts and wishes the owner wrote
  contact_url text not null default '',       -- shown when a limit is reached
  per_visitor int not null default 15,        -- questions a day
  per_day int not null default 300,           -- questions a day, the whole site
  inquiry jsonb,                              -- {url, body}: the app's own public inquiry form; null = kept in Kohda only
  pages jsonb not null default '[]',          -- [{url, title, text}]: what the website says
  pages_at timestamptz,
  pages_error text not null default '',
  install_task_id text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists cloud.visitor_chats (  -- deleted after 30 days
  id text primary key,                        -- long and random: whoever has it can read the chat
  project_id text not null references cloud.projects (id) on delete cascade,
  visitor text not null,
  messages jsonb not null default '[]',
  draft jsonb,                                -- the message waiting for the visitor to press Send
  updated_at timestamptz not null default now()
);
create index if not exists visitor_chats_old on cloud.visitor_chats (project_id, updated_at);

create table if not exists cloud.visitor_counts (
  project_id text not null references cloud.projects (id) on delete cascade,
  day date not null default current_date,
  who text not null,                          -- 'site', or a hash of the visitor or their address
  n int not null default 0,
  primary key (project_id, day, who)
);

create table if not exists cloud.visitor_messages (
  id text primary key,
  project_id text not null references cloud.projects (id) on delete cascade,
  name text not null,
  email text not null,
  message text not null,
  delivered boolean not null default false,   -- it reached the app's own inquiries
  error text not null default '',
  created_at timestamptz not null default now()
);
create index if not exists visitor_messages_new on cloud.visitor_messages (project_id, created_at desc);

alter table cloud.visitor_sites enable row level security;
alter table cloud.visitor_chats enable row level security;
alter table cloud.visitor_counts enable row level security;
alter table cloud.visitor_messages enable row level security;
