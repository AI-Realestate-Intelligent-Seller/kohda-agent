-- Connected apps, one row per app (after 0004): Gmail, Google Calendar and Google Drive are connected separately, and
-- Follow Up Boss, Lofty (their API key kept in access_token) and dotloop join GitHub.
-- An existing 'google' connection asked for all three Google apps at once, so it becomes one row for each (the same
-- encrypted tokens); nobody has to reconnect.
do $$
declare c text;
begin
  for c in select conname from pg_constraint where conrelid = 'cloud.connections'::regclass and contype = 'c'
           and pg_get_constraintdef(oid) like '%provider%' loop
    execute format('alter table cloud.connections drop constraint %I', c);
  end loop;
end $$;

insert into cloud.connections (id, workspace_id, user_id, provider, account, scopes, access_token, refresh_token,
                               expires_at, created_at, updated_at)
select c.id || '_' || app.short, c.workspace_id, c.user_id, app.name, c.account, c.scopes, c.access_token, c.refresh_token,
       c.expires_at, c.created_at, now()
from cloud.connections c
cross join (values ('gmail', 'gm'), ('google_calendar', 'cal'), ('google_drive', 'drv')) as app (name, short)
where c.provider = 'google'
on conflict (workspace_id, user_id, provider) do nothing;

delete from cloud.connections where provider = 'google';

alter table cloud.connections add constraint connections_provider_check
  check (provider in ('gmail', 'google_calendar', 'google_drive', 'github', 'followupboss', 'lofty', 'dotloop'));
