-- Projects made of more than one repository (a frontend and its backend), and the chat panel's hosted sign-in check.

-- The project's other repositories, read with the main one: [{"repo": "owner/name", "branch": "main", "private": true}]
alter table cloud.projects add column if not exists linked jsonb not null default '[]';

-- A coding task's work in those repositories: [{"repo", "baseBranch", "headSha", "prNumber", "prUrl", "mergedSha", "files"}]
alter table cloud.coding_tasks add column if not exists extra jsonb not null default '[]';

-- The app signs people in with a hosted service (Clerk, Auth0, Supabase, Firebase): Kohda checks its tokens with the
-- service's public keys. auth_issuer is the one sign-in service trusted for this panel.
alter table cloud.project_panels
  add column if not exists auth_provider text not null default '',
  add column if not exists auth_issuer text not null default '';
