-- Signing up with an email and password, the terms, and the welcome questions.
alter table cloud.users add column if not exists password_hash text;               -- scrypt (cloud/passwords.py)
alter table cloud.users add column if not exists terms_accepted_at timestamptz;
alter table cloud.users add column if not exists terms_version text;
alter table cloud.users add column if not exists about jsonb not null default '{}'::jsonb;  -- their welcome answers
alter table cloud.users add column if not exists onboarded_at timestamptz;
-- People already here skip the welcome questions.
update cloud.users set onboarded_at = now() where onboarded_at is null;

alter table cloud.workspaces add column if not exists about jsonb not null default '{}'::jsonb;  -- {teamSize, industry}

-- Codes emailed to prove an address: signing up (data = the name and password hash until it's proven) or a new password.
create table if not exists cloud.email_codes (
  id text primary key,
  email text not null,
  purpose text not null check (purpose in ('sign_up', 'reset')),
  code_hash text not null,
  data jsonb not null default '{}'::jsonb,
  attempts int not null default 0,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  used_at timestamptz
);
create index if not exists email_codes_email_idx on cloud.email_codes (lower(email), created_at);

-- Wrong passwords, to slow down guessing.
create table if not exists cloud.sign_in_failures (
  email text not null,
  at timestamptz not null default now()
);
create index if not exists sign_in_failures_idx on cloud.sign_in_failures (email, at);

alter table cloud.email_codes enable row level security;
alter table cloud.sign_in_failures enable row level security;
