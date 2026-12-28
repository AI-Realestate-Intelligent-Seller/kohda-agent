-- Supabase and Firebase as connected apps: an app with no server of its own reaches its data through its owner's sign-in.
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
                      'supabase', 'firebase'));
