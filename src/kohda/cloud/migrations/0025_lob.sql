-- Lob as a connected app: a person's own test and live keys (the live one is kept where OAuth's refresh token goes).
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
                      'supabase', 'firebase', 'outlook_mail', 'outlook_calendar', 'onedrive', 'lob'));
