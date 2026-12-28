-- Several Google accounts per person (after 0004/0005). Gmail, Google Calendar and Google Drive can each hold more than
-- one account, and one of them is that app's default. The other apps keep one connection each.
alter table cloud.connections add column if not exists is_default boolean not null default false;

-- "One row per app" goes; what replaces it is below.
do $$
declare c text;
begin
  for c in select conname from pg_constraint where conrelid = 'cloud.connections'::regclass and contype = 'u'
           and pg_get_constraintdef(oid) = 'UNIQUE (workspace_id, user_id, provider)' loop
    execute format('alter table cloud.connections drop constraint %I', c);
  end loop;
end $$;

-- Until now there was one connection per app, so each one is its app's default.
update cloud.connections c set is_default = true
where not exists (select 1 from cloud.connections d where d.workspace_id = c.workspace_id and d.user_id = c.user_id
                  and d.provider = c.provider and d.id <> c.id and (d.is_default or d.id < c.id));

create unique index if not exists connections_account_key on cloud.connections (workspace_id, user_id, provider, account);
create unique index if not exists connections_default_key on cloud.connections (workspace_id, user_id, provider)
  where is_default;
create unique index if not exists connections_single_key on cloud.connections (workspace_id, user_id, provider)
  where provider not in ('gmail', 'google_calendar', 'google_drive');
