-- An app user's email is verified when the app's own server or its sign-in service vouched for it (not the page).
-- A verified email that belongs to a workspace owner or admin lets them ask for code changes from the app's chat.
alter table cloud.users add column if not exists email_verified boolean not null default false;
