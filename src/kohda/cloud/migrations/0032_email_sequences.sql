-- Follow-up emails: a few emails to one person, approved once on a Confirm card, sent from the sender's own Gmail on
-- their days (sequences/service.py). They stop by themselves when the person replies or unsubscribes.

create table if not exists cloud.email_sequences (
  id text primary key,
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  user_id text not null references cloud.users (id) on delete cascade,
  action_id text not null unique,            -- the Confirm card: one approval never starts two
  sender_name text not null default '',
  account text not null default '',          -- the Gmail account they go out from
  to_email text not null,                    -- lower case
  subject text not null,
  emails jsonb not null,                     -- [{day, body}], as approved
  sent jsonb not null default '[]',          -- [{id, thread, at}], one for each email that went out
  status text not null default 'active',     -- active, done, replied, unsubscribed, bounced, stopped, failed
  note text not null default '',             -- why it is held up or ended
  token text not null unique,                -- in its unsubscribe link
  due_at timestamptz not null,               -- when the next email goes
  hold_until timestamptz,                    -- a server is working on it, or it is tried again then
  sending_at timestamptz,                    -- a send began and its result isn't known yet
  created_at timestamptz not null default now()
);
-- One person gets one sequence at a time from the same sender.
create unique index if not exists email_sequences_one_idx on cloud.email_sequences (workspace_id, user_id, to_email) where status = 'active';
create index if not exists email_sequences_due_idx on cloud.email_sequences (due_at) where status = 'active';

-- Who asked for no more of these emails: it holds for everyone in the workspace.
create table if not exists cloud.email_unsubscribes (
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  email text not null,                       -- lower case
  created_at timestamptz not null default now(),
  primary key (workspace_id, email)
);

alter table cloud.email_sequences enable row level security;
alter table cloud.email_unsubscribes enable row level security;
