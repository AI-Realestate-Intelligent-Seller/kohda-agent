"""PostgresCloudRepo against a real database. Skipped unless KOHDA_CLOUD_TEST_DATABASE_URL names a throwaway Postgres
(its `cloud` schema is dropped and made again), e.g. docker run --rm -e POSTGRES_PASSWORD=test -p 55439:5432 postgres:17-alpine"""

from __future__ import annotations

import os
from datetime import timedelta

import pytest

from kohda.cloud import migrate
from kohda.cloud.models import Profile, now
from kohda.cloud.repository import PostgresCloudRepo

URL = os.environ.get("KOHDA_CLOUD_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="KOHDA_CLOUD_TEST_DATABASE_URL is not set")


@pytest.fixture
async def repo():
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    pool = AsyncConnectionPool(URL, open=False, max_size=4, kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row})
    await pool.open()
    async with pool.connection() as conn:
        await conn.execute("drop schema if exists cloud cascade")
        await conn.execute("drop schema if exists cloud cascade")
        assert await PostgresCloudRepo(pool).ready() == "The cloud tables are missing: run `uv run kohda-cloud migrate`."
        await migrate.migrate(conn)
        await conn.execute("delete from cloud.schema_migrations where version = '0003_invites_settings'")
        assert "pending (0003_invites_settings)" in await PostgresCloudRepo(pool).ready()
        await conn.execute("drop schema cloud cascade")
        assert await migrate.migrate(conn) == ["0001_accounts", "0002_uploads", "0003_invites_settings"]
        assert await migrate.migrate(conn) == []
    yield PostgresCloudRepo(pool)
    await pool.close()


async def test_people_sessions_and_workspaces(repo):
    assert await repo.ready() is None
    ann = await repo.sign_in(Profile(provider="google", subject="g1", email="Ann@Example.test", name="Ann"))
    again = await repo.sign_in(Profile(provider="github", subject="h1", email="ann@example.test", name="Ann Lee", avatar_url="https://a/x.png"))
    assert again.id == ann.id and again.name == "Ann Lee" and again.avatar_url == "https://a/x.png"
    await repo.add_session(ann.id, "hash-1", now() + timedelta(days=1), "pytest")
    await repo.add_session(ann.id, "hash-old", now() - timedelta(seconds=1), None)
    assert (await repo.session_user("hash-1")).id == ann.id
    assert await repo.session_user("hash-old") is None
    await repo.end_session("hash-1")
    assert await repo.session_user("hash-1") is None

    ws = await repo.create_workspace(ann.id, "Todo app")
    await repo.rename_workspace(ws.id, "Todo")
    assert [(w.name, w.role) for w in await repo.workspaces(ann.id)] == [("Todo", "owner")]
    ben = await repo.sign_in(Profile(provider="google", subject="g2", email="ben@example.test", name="Ben"))
    assert await repo.workspace(ws.id, ben.id) is None
    assert [m.user.email for m in await repo.members(ws.id)] == ["Ann@Example.test"]

    up = await repo.add_upload(ws.id, ann.id, "upload", "a.txt", "text/plain", b"hello")
    assert (await repo.upload_data(up.id, ws.id, ann.id))[1] == b"hello"
    assert await repo.upload_data(up.id, ws.id, ben.id) is None
    assert [u.id for u in await repo.uploads(ws.id, ann.id, "upload", 10)] == [up.id]
    assert await repo.uploads(ws.id, ann.id, "kohda", 10) == []
    assert await repo.uploads_size(ws.id) == 5

    assert await repo.workspace_settings(ws.id) == {}
    await repo.save_workspace_settings(ws.id, {"voice": False, "messagesPerDay": None})
    assert await repo.workspace_settings(ws.id) == {"voice": False, "messagesPerDay": None}

    first = await repo.add_invite(ws.id, "ben@example.test", "member", "inv-1", ann.id, now() + timedelta(days=7))
    again = await repo.add_invite(ws.id, "BEN@example.test", "admin", "inv-2", ann.id, now() + timedelta(days=7))
    assert [(i.id, i.role, i.invited_by, i.workspace_name) for i in await repo.invites(ws.id)] == [(again.id, "admin", "Ann Lee", "Todo")]
    assert await repo.invite_by_token("inv-1") is None and first.id != again.id  # a new invite replaces the open one
    await repo.accept_invite(await repo.invite_by_token("inv-2"), ben.id)
    assert (await repo.workspace(ws.id, ben.id)).role == "admin"
    assert (await repo.invite_by_token("inv-2")).accepted_at is not None and await repo.invites(ws.id) == []
    await repo.set_role(ws.id, ben.id, "member")
    assert (await repo.workspace(ws.id, ben.id)).role == "member"
    await repo.remove_member(ws.id, ben.id)
    assert await repo.workspace(ws.id, ben.id) is None
    gone = await repo.add_invite(ws.id, "cy@example.test", "member", "inv-3", ann.id, now() + timedelta(days=7))
    assert await repo.revoke_invite(ws.id, gone.id) and not await repo.revoke_invite(ws.id, gone.id)

