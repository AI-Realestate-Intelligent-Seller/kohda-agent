"""PostgresVisitorRepo against a real database. Skipped unless KOHDA_CLOUD_TEST_DATABASE_URL names a throwaway Postgres
(its `cloud` schema is dropped and made again)."""

from __future__ import annotations

import asyncio
import os

import pytest

from kohda.cloud import migrate
from kohda.cloud.models import Profile
from kohda.cloud.repository import PostgresCloudRepo
from kohda.projects.repository import PostgresProjectRepo
from kohda.visitors.repository import PostgresVisitorRepo

URL = os.environ.get("KOHDA_CLOUD_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="KOHDA_CLOUD_TEST_DATABASE_URL is not set")


async def test_sites_chats_counts_and_messages():
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    pool = AsyncConnectionPool(URL, open=False, max_size=4, kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row})
    await pool.open()
    try:
        async with pool.connection() as conn:
            await conn.execute("drop schema if exists cloud cascade")
            await migrate.migrate(conn)
        cloud, repo = PostgresCloudRepo(pool), PostgresVisitorRepo(pool)
        ann = await cloud.sign_in(Profile(provider="google", subject="g1", email="ann@example.test", name="Ann"))
        ws = await cloud.create_workspace(ann.id, "One")
        p = await PostgresProjectRepo(pool).create_project(ws.id, ann.id, "shop", "acme/shop", 1, True, "main")

        assert await repo.site(p.id) is None
        site = await repo.create(p.id)
        assert (await repo.create(p.id)).public_id == site.public_id and (site.per_visitor, site.per_day, site.enabled) == (15, 300, False)
        site.enabled, site.origins, site.inquiry = True, ["https://shop.test"], {"url": "https://x.test", "body": {"a": "{email}"}}
        await repo.save(site)
        await repo.save_pages(p.id, [{"url": "u", "title": "t", "text": "x"}], "")
        await repo.save_pages(p.id, None, "didn't answer")  # what was read before stays
        for o in ("https://shop.test", "https://copy.test", "https://copy.test"):
            await repo.wait(p.id, o)
        got = await repo.by_public_id(site.public_id)
        assert got and got.pages[0]["text"] == "x" and got.pages_error == "didn't answer" and got.inquiry == site.inquiry
        assert got.waiting_origins == ["https://copy.test"]

        assert sorted(await asyncio.gather(*(repo.take(p.id, "v1", 3) for _ in range(8)))) == [False] * 5 + [True] * 3
        assert await repo.used(p.id, "v1") == 3 and await repo.used(p.id, "v2") == 0

        chat = await repo.new_chat(p.id, "v1")
        chat.messages, chat.draft = [{"role": "visitor", "text": "hi"}], {"name": "", "email": "", "message": "x"}
        await repo.save_chat(chat)
        assert await repo.chat(p.id, chat.id, "v1") == chat and await repo.chat(p.id, chat.id, "v2") is None
        assert sorted(await asyncio.gather(repo.take_draft(chat), repo.take_draft(chat))) == [False, True]  # pressed twice

        # a coding task's preview: its files, its link, and nothing left once it's deleted
        from datetime import timedelta

        from kohda.cloud.models import now
        from kohda.coding.previews import PostgresPreviewRepo
        from kohda.coding.repository import PostgresCodingRepo

        task = await PostgresCodingRepo(pool).add(ws.id, p.id, ann.id, "Hero", "Bigger", "main")
        assert not (await PostgresCodingRepo(pool).by_id(task.id)).ends_project  # type: ignore[union-attr]
        task.ends_project = True  # projects/removal.py
        await PostgresCodingRepo(pool).save(task)
        assert (await PostgresCodingRepo(pool).by_id(task.id)).ends_project  # type: ignore[union-attr]
        previews = PostgresPreviewRepo(pool)
        for text in ("old", "new"):  # the second replaces the first
            await previews.save(task.id, [{"path": "/", "text": text}], {"page-0.html": ("text/html", text.encode()), "a.png": ("image/png", b"\x00\xff")})
        await previews.set_link(task.id, "tok", now() + timedelta(hours=1))
        found = await previews.by_token("tok")
        assert found and found.pages == [{"path": "/", "text": "new"}] and await previews.file(task.id, "a.png") == ("image/png", b"\x00\xff")
        await previews.set_link(task.id, "tok", now() - timedelta(seconds=1))
        assert await previews.by_token("tok") is None and await previews.get(task.id)
        await previews.delete(task.id)
        assert await previews.get(task.id) is None and await previews.file(task.id, "a.png") is None

        m = await repo.add_message(p.id, "Dana", "dana@fox.test", "Hello there")
        m.error = "no"
        await repo.save_message(m)
        assert [x.error for x in await repo.messages(p.id)] == ["no"] and (await repo.message(p.id, m.id)) == m
        await repo.delete_message(p.id, m.id)
        assert await repo.messages(p.id) == []
    finally:
        await pool.close()
