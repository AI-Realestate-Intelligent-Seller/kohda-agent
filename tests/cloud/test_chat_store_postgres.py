"""The chat list's bookmarks, archive and share links in a real Postgres. Skipped unless KOHDA_CLOUD_TEST_DATABASE_URL
names a throwaway one (its `kohda` schema is dropped and made again)."""

from __future__ import annotations

import os

import pytest
from fakes import AGENT

from kohda.storage.store import PostgresStore, now

URL = os.environ.get("KOHDA_CLOUD_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="KOHDA_CLOUD_TEST_DATABASE_URL is not set")


async def test_bookmarks_archive_and_shares():
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    pool = AsyncConnectionPool(URL, open=False, max_size=4, kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row})
    await pool.open()
    try:
        async with pool.connection() as conn:
            await conn.execute("drop schema if exists kohda cascade")
            # a database from before these options
            await conn.execute("create schema kohda; create table kohda.threads (id text primary key, user_id text not null, user_name text not null,"
                               " user_email text not null, title text not null, created_at timestamptz not null default now(),"
                               " updated_at timestamptz not null default now()); insert into kohda.threads values ('old', 'u1', 'n', 'e', 'Old')")
        store = PostgresStore(pool)
        await store.setup()
        await store.setup()
        ids = [await store.create_thread(AGENT, f"Chat {i}") for i in range(33)]
        await store.update_thread("old", bookmarked_at=now(), marks=[{"id": "q1", "text": "x", "at": "2026"}])
        await store.update_thread(ids[-1], archived_at=now())
        listed = await store.list_threads("u1")
        assert len(listed) == 31 and "old" in {t["id"] for t in listed} and ids[-1] not in {t["id"] for t in listed}
        assert listed == sorted(listed, key=lambda t: t["updated_at"], reverse=True)
        assert [t["id"] for t in await store.list_threads("u1", archived=True)] == [ids[-1]]
        assert [t["marks"][0]["id"] for t in await store.marked_threads("u1")] == ["q1"]
        share = {"id": "s1", "thread_id": "old", "user_id": "u1", "project_id": "", "who": "workspace", "title": "Old", "messages": [{"a": 1}]}
        await store.save_share(share)
        await store.save_share({**share, "id": "s2", "who": "anyone"})  # updated: the same link
        assert (await store.share("s1"))["who"] == "anyone" and await store.share("s2") is None
        await store.delete_thread("old")
        assert await store.share("s1") is None
    finally:
        await pool.close()
