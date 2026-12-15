-- Rollback of 0001_ai_schema.sql. Removes ONLY what 0001 added: the {schema} schema (all indexed knowledge, memories
-- kept there, logs and jobs) and the three RAG counters on kohda.usage. Hub tables and Kohda's chats are untouched.
-- Run with `uv run kohda-rag migrate --down 0001 --yes` after turning RAG_ENABLED off. Export ai.memories first if
-- people's memories should be kept.
drop schema if exists {schema} cascade;
alter table kohda.usage drop column if exists embedding_tokens;
alter table kohda.usage drop column if exists rerank_tokens;
alter table kohda.usage drop column if exists retrievals;
