-- Inviting people into a workspace by email, and each workspace's own Kohda settings.

-- What the workspace's owner and admins chose (cloud/settings.py WorkspaceSettings). Empty = the defaults:
-- every option on, no message limits.
alter table cloud.workspaces add column if not exists settings jsonb not null default '{}'::jsonb;

create table if not exists cloud.invites (
  id text primary key,
  workspace_id text not null references cloud.workspaces (id) on delete cascade,
  email text not null,
  role text not null check (role in ('admin', 'member')),
  token_hash text not null unique,         -- sha256 of the link's token; the token itself is only in the email
  invited_by text references cloud.users (id) on delete set null,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  accepted_at timestamptz,
  accepted_by text references cloud.users (id) on delete set null
);
-- One open invite per person per workspace (inviting again replaces it).
create unique index if not exists invites_open_idx on cloud.invites (workspace_id, lower(email)) where accepted_at is null;

alter table cloud.invites enable row level security;
