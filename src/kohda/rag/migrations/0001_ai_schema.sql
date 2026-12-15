-- Kohda RAG: the `ai` schema (knowledge, chunks, permissions, memories, logs, jobs). Additive only: nothing outside
-- {schema} changes except three new counters on kohda.usage. Applied by `uv run kohda-rag migrate` (never at startup).
-- {schema}: RAG_DATABASE_SCHEMA. {vs}: the schema pgvector is installed in (public on Supabase today).
-- {dims}: RAG_EMBEDDING_DIMENSIONS. Rollback: 0001_ai_schema.down.sql.

create schema if not exists {schema};

create table if not exists {schema}.knowledge_bases (
  id text primary key,
  organization_id text not null,
  name text not null,
  slug text not null,
  description text not null default '',
  category text not null default 'application',      -- application | listings | cma | marketing | crm | technical | uploads
  is_active boolean not null default true,
  -- Who may search it beyond each document's own visibility: {"roles": ["admin"]} limits it; {} = anyone in the org.
  configuration jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (organization_id, slug)
);

create table if not exists {schema}.sources (
  id text primary key,
  knowledge_base_id text not null references {schema}.knowledge_bases(id) on delete cascade,
  organization_id text not null,
  source_type text not null,          -- skills | docs | code | hub_cma | hub_listing_events | hub_listing_plans | hub_email_templates | upload
  name text not null,
  source_reference text not null default '',
  configuration jsonb not null default '{}'::jsonb,
  sync_frequency text not null default 'scheduled',   -- scheduled | manual
  is_active boolean not null default true,
  last_synced_at timestamptz,
  last_successful_sync_at timestamptz,
  status text not null default 'idle',                -- idle | syncing | ok | failed | disabled
  last_error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (organization_id, knowledge_base_id, source_type, source_reference)
);

create table if not exists {schema}.documents (
  id text primary key,
  organization_id text not null,
  source_id text not null references {schema}.sources(id) on delete cascade,
  title text not null,
  document_type text not null,        -- markdown | skill | code | cma_report | listing_feedback | marketing_plan | email_template | pdf | text
  source_identifier text not null,    -- stable identity inside the source (a path, a record id): re-ingesting updates, never duplicates
  source_url text,                    -- a Hub page (/listings/...) or a repository path; never invented
  entity_type text,                   -- listing | cma_report | email_template | ...
  entity_id text,
  content text not null default '',   -- the extracted text of the active version
  content_hash text not null default '',
  version int not null default 0,     -- the newest version written
  active_version int,                 -- the version searches use (null = nothing indexed yet)
  metadata jsonb not null default '{}'::jsonb,
  visibility text not null default 'org',   -- org | staff | admin | restricted (see document_permissions) | technical
  status text not null default 'pending',   -- pending | indexed | failed | deleted
  last_error text,
  index_config text not null default '',    -- model, dimensions, chunk settings the active version was made with
  indexed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  deleted_at timestamptz,
  unique (organization_id, source_id, source_identifier)
);
create index if not exists documents_org_status_idx on {schema}.documents (organization_id, status) where deleted_at is null;
create index if not exists documents_entity_idx on {schema}.documents (organization_id, entity_type, entity_id);

create table if not exists {schema}.document_chunks (
  id text primary key,
  organization_id text not null,
  document_id text not null references {schema}.documents(id) on delete cascade,
  document_version int not null,
  chunk_index int not null,
  content text not null,                 -- the source's own words (evidence)
  contextual_content text not null,      -- content with a generated header: title, section, entity, version (what is embedded)
  embedding {vs}.vector({dims}),         -- null when it couldn't be embedded (keyword search still finds it)
  embedding_model text,
  embedding_dimensions int,
  search_vector tsvector generated always as (to_tsvector('english', contextual_content)) stored,
  token_count int not null,
  content_hash text not null,            -- of contextual_content: equal text is never embedded twice
  section_title text,
  page_number int,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  unique (document_id, document_version, chunk_index)
);
create index if not exists chunks_doc_version_idx on {schema}.document_chunks (document_id, document_version);
create index if not exists chunks_org_idx on {schema}.document_chunks (organization_id);
create index if not exists chunks_hash_idx on {schema}.document_chunks (content_hash, embedding_model);
create index if not exists chunks_search_idx on {schema}.document_chunks using gin (search_vector);
create index if not exists chunks_embedding_idx on {schema}.document_chunks using hnsw (embedding {vs}.vector_cosine_ops);

-- Extra access rules for documents with visibility 'restricted': any matching row lets the person in.
create table if not exists {schema}.document_permissions (
  id bigint generated always as identity primary key,
  organization_id text not null,
  document_id text not null references {schema}.documents(id) on delete cascade,
  principal_type text not null,          -- user (Hub user id) | email | role | listing (whoever may see that listing)
  principal_id text not null,
  created_at timestamptz not null default now(),
  unique (document_id, principal_type, principal_id)
);
create index if not exists permissions_principal_idx on {schema}.document_permissions (organization_id, principal_type, principal_id);

create table if not exists {schema}.memories (
  id text primary key,
  organization_id text not null,
  user_id text not null,
  memory_type text not null default 'note',   -- note | preference | decision | style | workflow
  content text not null,
  content_hash text not null,
  embedding {vs}.vector({dims}),
  embedding_model text,
  importance real not null default 0.5,
  confidence real not null default 1.0,
  entity_type text,
  entity_id text,
  source_message_id text,
  metadata jsonb not null default '{}'::jsonb,
  expires_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  deleted_at timestamptz
);
create index if not exists memories_user_idx on {schema}.memories (organization_id, user_id) where deleted_at is null;
create unique index if not exists memories_hash_idx on {schema}.memories (organization_id, user_id, content_hash) where deleted_at is null;

create table if not exists {schema}.conversation_summaries (
  thread_id text primary key,
  organization_id text not null,
  user_id text not null,
  summary text not null,
  covered_messages int not null,          -- how many messages from the start it replaces
  source_message_ids jsonb not null default '[]'::jsonb,
  model text not null,
  input_tokens int not null default 0,
  output_tokens int not null default 0,
  updated_at timestamptz not null default now()
);

create table if not exists {schema}.retrieval_logs (
  id bigint generated always as identity primary key,
  request_id text not null,
  conversation_id text,
  message_id text,
  organization_id text not null,
  user_id text not null,
  channel text not null default 'web',
  strategy text not null,                -- auto | tool:search_knowledge | playground | technical | memory
  query_hash text not null,              -- the query itself is not kept (it can hold personal details)
  query_chars int not null default 0,
  document_ids jsonb not null default '[]'::jsonb,
  chunk_ids jsonb not null default '[]'::jsonb,
  scores jsonb not null default '[]'::jsonb,   -- [{chunk, vector, keyword, rerank, fused}]
  duration_ms int not null default 0,
  context_tokens int not null default 0,
  embedding_tokens int not null default 0,
  rerank_tokens int not null default 0,
  cache_status text not null default 'miss',
  error text,
  created_at timestamptz not null default now()
);
create index if not exists retrieval_logs_created_idx on {schema}.retrieval_logs (organization_id, created_at desc);

create table if not exists {schema}.sync_jobs (
  id text primary key,
  organization_id text not null,
  source_id text references {schema}.sources(id) on delete cascade,
  document_id text,
  job_type text not null,                -- sync_source | reindex_document | reindex_source | rebuild_embeddings | reconcile | entity
  status text not null default 'pending',  -- pending | running | done | failed | cancelled
  dry_run boolean not null default false,
  attempt_count int not null default 0,
  payload jsonb not null default '{}'::jsonb,
  cursor jsonb,                          -- where a resumable backfill got to
  processed_documents int not null default 0,
  skipped_documents int not null default 0,
  generated_chunks int not null default 0,
  embedding_tokens int not null default 0,
  errors jsonb not null default '[]'::jsonb,
  created_by text,
  run_after timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz,
  created_at timestamptz not null default now()
);
create index if not exists sync_jobs_queue_idx on {schema}.sync_jobs (status, run_after);

create table if not exists {schema}.feedback (
  id bigint generated always as identity primary key,
  organization_id text not null,
  user_id text not null,
  thread_id text,
  message_id text,
  rating int not null check (rating in (-1, 1)),
  comment text,
  created_at timestamptz not null default now()
);

create table if not exists {schema}.schema_migrations (
  version text primary key,
  applied_at timestamptz not null default now()
);

-- Defense in depth: no policies, so Supabase's anon/authenticated roles can never read these tables even if the schema
-- were exposed. Kohda connects as the owner and filters every query by organization and access itself.
alter table {schema}.knowledge_bases enable row level security;
alter table {schema}.sources enable row level security;
alter table {schema}.documents enable row level security;
alter table {schema}.document_chunks enable row level security;
alter table {schema}.document_permissions enable row level security;
alter table {schema}.memories enable row level security;
alter table {schema}.conversation_summaries enable row level security;
alter table {schema}.retrieval_logs enable row level security;
alter table {schema}.sync_jobs enable row level security;
alter table {schema}.feedback enable row level security;
alter table {schema}.schema_migrations enable row level security;

-- Kohda's existing usage table gains RAG counters (cost tracking stays in one place).
alter table kohda.usage add column if not exists embedding_tokens bigint not null default 0;
alter table kohda.usage add column if not exists rerank_tokens bigint not null default 0;
alter table kohda.usage add column if not exists retrievals int not null default 0;
