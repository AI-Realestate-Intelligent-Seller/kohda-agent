-- Microsoft apps as connected apps (Outlook Mail, Outlook Calendar, OneDrive), each on its own and, like Google's, with
-- several accounts per person. And a mark for a connection whose access stopped working (it couldn't be refreshed), so
-- Settings can say "Needs reconnecting".
do $$
declare c text;
begin
  for c in select conname from pg_constraint where conrelid = 'cloud.connections'::regclass and contype = 'c'
           and pg_get_constraintdef(oid) like '%provider%' loop
    execute format('alter table cloud.connections drop constraint %I', c);
  end loop;
end $$;

alter table cloud.connections add constraint connections_provider_check
  check (provider in ('gmail', 'google_calendar', 'google_drive', 'github', 'followupboss', 'lofty', 'dotloop', 'slack',
                      'supabase', 'firebase', 'outlook_mail', 'outlook_calendar', 'onedrive'));

-- One connection per app, except the apps that can hold several accounts (models.MULTI).
drop index if exists cloud.connections_single_key;
create unique index if not exists connections_single_key on cloud.connections (workspace_id, user_id, provider)
  where provider not in ('gmail', 'google_calendar', 'google_drive', 'outlook_mail', 'outlook_calendar', 'onedrive');

alter table cloud.connections add column if not exists needs_reconnect boolean not null default false;
