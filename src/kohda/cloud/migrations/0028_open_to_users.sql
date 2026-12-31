-- Who may use Kohda inside an onboarded app: everyone who can sign in to it, or only the workspace's own members who
-- also have an account there (the person who onboarded it is one of them). The owner's switch; off for new projects.
alter table cloud.project_panels add column if not exists open_to_users boolean not null default false;

-- Apps whose people already chat with Kohda stay as they are.
update cloud.project_panels p set open_to_users = true
  where p.enabled or exists (select 1 from cloud.panel_usage u where u.project_id = p.project_id);
