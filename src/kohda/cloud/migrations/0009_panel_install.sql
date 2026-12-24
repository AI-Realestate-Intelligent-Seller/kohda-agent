-- "Add the chatbot" with nothing asked: the app checks its own sign-in tokens, and addresses Kohda didn't know wait
-- for the owner to allow them.
alter table cloud.project_panels
  add column if not exists app_path text not null default '',            -- {app_path}/token and {app_path}/verify on the app
  add column if not exists waiting_origins text[] not null default '{}';  -- opened there, not allowed yet
