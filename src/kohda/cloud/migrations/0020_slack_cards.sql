-- Slack's live cards: one message per coding task in a Slack thread, updated while the task moves (slack/cards.py).
-- Kept here so a restart goes on updating them. claimed_by/beat: only one Kohda server updates a card at a time.
create table if not exists cloud.slack_task_cards (
  task_id text not null references cloud.coding_tasks (id) on delete cascade,
  slack_thread_id text not null references cloud.slack_threads (id) on delete cascade,
  project_id text not null,
  ts text not null,                          -- the card's message in Slack
  status text not null,                      -- the task's status the card shows
  note text not null default '',             -- who decided last ("Approved by Ann Lee")
  claimed_by text,
  beat timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (task_id, slack_thread_id)
);
create index if not exists slack_task_cards_updated_idx on cloud.slack_task_cards (updated_at);

alter table cloud.slack_task_cards enable row level security;
