-- "Remove the chatbot from my code first": a coding task that, once it is merged, deletes its project from Kohda.
alter table cloud.coding_tasks add column if not exists ends_project boolean not null default false;
