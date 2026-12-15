"""Shared setup for the RAG tests: an isolated Postgres with pgvector (RAG_TEST_DATABASE_URL), minimal copies of the Hub
tables RAG reads, and a deterministic embedder. Never points at the real database."""

from __future__ import annotations

import os

import pytest

TEST_DB = os.environ.get("RAG_TEST_DATABASE_URL", "")

HUB_TABLES = """
create table if not exists public.users (id text primary key, email text not null, role text not null, broker_id text, broker_status text);
create table if not exists public.listings (id text primary key, address text not null, mls_number text, agent_email text not null,
  agent_name text not null default 'Agent', price_cents bigint, status text not null default 'Active', updated_at timestamptz not null default now());
create table if not exists public.cma_reports (id text primary key, listing_id text not null references public.listings(id) on delete cascade,
  version int not null, status text not null, published_at timestamptz, updated_at timestamptz not null default now(), analysis jsonb,
  content jsonb not null default '{}', override jsonb, asking_price_cents bigint);
create table if not exists public.listing_events (id text primary key, listing_id text not null references public.listings(id) on delete cascade,
  kind text not null, status text not null, title text not null, body text, interest text, price_opinion text, rating text, "when" text,
  agent_only text, source text not null default 'agent', created_at timestamptz not null default now(), updated_at timestamptz not null default now());
create table if not exists public.listing_plans (id text primary key, listing_id text not null references public.listings(id) on delete cascade,
  status text not null, plan jsonb, notes text, neighborhood text, finished_at timestamptz, updated_at timestamptz not null default now());
create table if not exists public.email_templates (id text primary key, title text not null, segment text not null, subject text not null,
  body text not null, status text not null, updated_at timestamptz not null default now());
"""


def needs_db():
    return pytest.mark.skipif(not TEST_DB, reason="set RAG_TEST_DATABASE_URL to an isolated Postgres with pgvector")
