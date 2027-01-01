"""PostgresCloudRepo against a real database. Skipped unless KOHDA_CLOUD_TEST_DATABASE_URL names a throwaway Postgres
(its `cloud` schema is dropped and made again), e.g. docker run --rm -e POSTGRES_PASSWORD=test -p 55439:5432 postgres:17-alpine"""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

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
        await conn.execute("delete from cloud.schema_migrations where version = '0004_connections'")
        assert "pending (0004_connections)" in await PostgresCloudRepo(pool).ready()
        await conn.execute("drop schema cloud cascade")
        assert await migrate.migrate(conn) == sorted(f.stem for f in Path(migrate.__file__).with_name("migrations").glob("*.sql"))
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
    new = await repo.member_by_email("New@example.test", "New")
    assert (await repo.member_by_email("new@example.test", "Other")).id == new.id and new.name == "New"
    assert (await repo.sign_in(Profile(provider="google", subject="new-1", email="new@example.test", name="New"))).id == new.id
    await repo.save_app_settings(ws.id, "prj_1", {"voice": False})
    await repo.save_app_settings(ws.id, "prj_2", {"voice": True})
    await repo.save_app_settings(ws.id, "prj_1", {"voice": True})
    await repo.save_workspace_settings(ws.id, {"voice": True})
    assert await repo.workspace_settings(ws.id) == {"voice": True, "messagesPerDay": None, "apps": {"prj_1": {"voice": True}, "prj_2": {"voice": True}}}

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

    from kohda.cloud.models import Tokens

    await repo.save_connection(ws.id, ann.id, "google_calendar", "ann@gmail.test", "calendar", Tokens("acc-1", "ref-1", None), "k1")
    async with repo.pool.connection() as conn:
        raw = await (await conn.execute("select access_token, refresh_token from cloud.connections")).fetchone()
    assert b"acc-1" not in bytes(raw["access_token"]) and b"ref-1" not in bytes(raw["refresh_token"])  # encrypted at rest
    assert await repo.connection_tokens(ws.id, ann.id, "google_calendar", "k1") == Tokens("acc-1", "ref-1", None)
    # Reconnecting without a new refresh token keeps the old one; a new access token replaces the old.
    await repo.save_connection(ws.id, ann.id, "google_calendar", "ann@gmail.test", "calendar", Tokens("acc-2", None, None), "k1")
    later = now() + timedelta(hours=1)
    await repo.update_access(ws.id, ann.id, "google_calendar", "ann@gmail.test", "acc-3", later, "k1")
    got = await repo.connection_tokens(ws.id, ann.id, "google_calendar", "k1")
    assert got.access == "acc-3" and got.refresh == "ref-1" and got.expires_at == later
    assert [c.account for c in await repo.connections(ws.id, ann.id)] == ["ann@gmail.test"]
    assert await repo.connections(ws.id, ben.id) == []  # per person
    assert await repo.delete_connection(ws.id, ann.id, "google_calendar") and not await repo.delete_connection(ws.id, ann.id, "google_calendar")



async def test_email_accounts_codes_and_welcome(repo):
    soon = now() + timedelta(minutes=15)
    assert await repo.add_code("cod_1", "zoe@example.test", "sign_up", "h", {"name": "Zoe Khan"}, soon)
    assert await repo.try_code("cod_1", "reset") is None
    assert (await repo.try_code("cod_1", "sign_up"))["data"] == {"name": "Zoe Khan"}
    assert await repo.use_code("cod_1") and not await repo.use_code("cod_1")
    assert await repo.try_code("cod_1", "sign_up") is None
    for i in range(2, 6):
        assert await repo.add_code(f"cod_{i}", "ZOE@example.test", "reset", "h", {}, soon)
    assert not await repo.add_code("cod_6", "zoe@example.test", "reset", "h", {}, soon)  # five an hour
    for _ in range(5):
        assert await repo.try_code("cod_2", "reset")
    assert await repo.try_code("cod_2", "reset") is None

    google = await repo.sign_in(Profile(provider="google", subject="gz", email="Zoe@example.test", name="Zoe"))
    zoe = await repo.password_account("zoe@example.test", "Zoe Khan", "hash-a", "v1")
    assert zoe.id == google.id and zoe.name == "Zoe" and zoe.terms_accepted and not zoe.onboarded
    assert (await repo.password_of("ZOE@example.test"))[1] == "hash-a"
    await repo.add_session(zoe.id, "s1", soon, None)
    await repo.set_password(zoe.id, "hash-b")
    assert await repo.session_user("s1") is None
    await repo.add_sign_in_failure("Zoe@example.test")
    assert await repo.sign_in_failures("zoe@example.test") == 1
    await repo.clear_sign_in_failures("zoe@example.test")
    assert await repo.sign_in_failures("zoe@example.test") == 0

    ws = await repo.finish_onboarding(zoe.id, {"industry": "Legal"}, "Zoe's", {"teamSize": "1"}, "v1")
    assert await repo.finish_onboarding(zoe.id, {}, "Twice", {}, "v1") is None
    assert [(w.id, w.team_size) for w in await repo.workspaces(zoe.id)] == [(ws, "1")]
    await repo.add_session(zoe.id, "s2", soon, None)
    me = await repo.session_user("s2")
    assert me.onboarded and me.about == {"industry": "Legal"}


async def test_several_accounts_of_one_app(repo):
    """Google's apps hold several accounts with one default; the others keep one. Same rules in memory."""
    import asyncio

    from kohda.cloud.models import Tokens
    from kohda.cloud.repository import MemoryCloudRepo

    for r in (repo, MemoryCloudRepo()):
        ann = await r.sign_in(Profile(provider="google", subject="g16", email="ann16@example.test", name="Ann"))
        ws = await r.create_workspace(ann.id, "Mine")
        me = (ws.id, ann.id)

        async def shown(app="gmail", r=r, me=me):
            return [(c.account, c.default) for c in await r.connections(*me) if c.provider == app]

        await r.save_connection(*me, "gmail", "work@x.test", "", Tokens("w1", "wr", None), "k1")
        await r.save_connection(*me, "gmail", "home@x.test", "", Tokens("h1", None, None), "k1")
        assert await shown() == [("work@x.test", True), ("home@x.test", False)]
        assert (await r.connection_tokens(*me, "gmail", "k1")).account == "work@x.test"  # none named: the default
        assert await r.connection_tokens(*me, "gmail", "k1", "home@x.test") == Tokens("h1", None, None)  # never work's refresh token
        assert await r.connection_tokens(*me, "gmail", "k1", "who@x.test") is None
        await r.update_access(*me, "gmail", "home@x.test", "h2", None, "k1")
        assert (await r.connection_tokens(*me, "gmail", "k1")).access == "w1"  # only that account's
        assert await r.default_connection(*me, "gmail", "home@x.test") and not await r.default_connection(*me, "gmail", "who@x.test")
        await r.save_connection(*me, "gmail", "work@x.test", "", Tokens("w2", None, None), "k1")  # again: renewed, not added
        assert await shown() == [("home@x.test", True), ("work@x.test", False)]
        assert await r.connection_tokens(*me, "gmail", "k1", "work@x.test") == Tokens("w2", "wr", None)
        assert not await r.delete_connection(*me, "gmail", "who@x.test")
        assert await r.delete_connection(*me, "gmail", "home@x.test") and await shown() == [("work@x.test", True)]
        await r.save_connection(*me, "github", "ann", "", Tokens("g1", "gr", None), "k1")
        await r.save_connection(*me, "github", "ann-2", "", Tokens("g2", None, None), "k1")  # the others: one, replaced
        assert await shown("github") == [("ann-2", True)]
        assert await r.connection_tokens(*me, "github", "k1") == Tokens("g2", None, None)
        await asyncio.gather(*(r.save_connection(*me, "google_drive", f"{n}@x.test", "", Tokens("d", "r", None), "k1") for n in range(4)))
        assert sorted(d for _, d in await shown("google_drive")) == [False, False, False, True]  # at once: still one default
        assert await r.delete_connection(*me, "google_drive") and await shown("google_drive") == []


async def test_microsoft_apps_several_accounts_and_reconnecting(repo):
    """0021: Microsoft's apps hold several accounts like Google's, and a connection that stopped working is marked until
    it gets new access. Same rules in memory."""
    import psycopg
    import pytest as pt

    from kohda.cloud.models import Tokens
    from kohda.cloud.repository import MemoryCloudRepo

    in_postgres: tuple[str, str] = ("", "")
    for r in (repo, MemoryCloudRepo()):
        ann = await r.sign_in(Profile(provider="google", subject="g21", email="ann21@example.test", name="Ann"))
        ws = await r.create_workspace(ann.id, "Mine")
        me = (ws.id, ann.id)
        in_postgres = me if r is repo else in_postgres
        for app in ("outlook_mail", "outlook_calendar", "onedrive"):
            await r.save_connection(*me, app, "ann@outlook.test", "", Tokens("a1", "r1", None), "k1")
            await r.save_connection(*me, app, "ann@contoso.test", "", Tokens("a2", "r2", None), "k1")
        shown = [(c.provider, c.account, c.default, c.reconnect) for c in await r.connections(*me)]
        assert shown == [(app, account, account == "ann@outlook.test", False) for app in ("onedrive", "outlook_calendar", "outlook_mail")
                         for account in ("ann@outlook.test", "ann@contoso.test")]
        await r.mark_reconnect(*me, "outlook_mail", "ann@contoso.test")
        assert [(c.account, c.reconnect) for c in await r.connections(*me) if c.provider == "outlook_mail"] == [
            ("ann@outlook.test", False), ("ann@contoso.test", True)]
        await r.update_access(*me, "outlook_mail", "ann@contoso.test", "a3", None, "k1")
        assert not any(c.reconnect for c in await r.connections(*me))
        await r.mark_reconnect(*me, "onedrive", "ann@outlook.test")
        await r.save_connection(*me, "onedrive", "ann@outlook.test", "", Tokens("a4", "r4", None), "k1")
        assert not any(c.reconnect for c in await r.connections(*me))
        assert await r.connection_tokens(*me, "onedrive", "k1", "ann@outlook.test") == Tokens("a4", "r4", None)
        await r.save_connection(*me, "lob", "Test key only, ending 1", "", Tokens("test_1", None, None), "k1")  # 0025
        await r.save_connection(*me, "lob", "Live key ending 2", "", Tokens("test_1", "live_2", None), "k1")  # replaces it
        assert await r.connection_tokens(*me, "lob", "k1") == Tokens("test_1", "live_2", None)
        assert [c.account for c in await r.connections(*me) if c.provider == "lob"] == ["Live key ending 2"]
    async with repo.pool.connection() as conn:
        with pt.raises(psycopg.errors.CheckViolation):
            await conn.execute("insert into cloud.connections (id, workspace_id, user_id, provider, access_token)"
                               " values ('con_x', %s, %s, 'microsoft_teams', 'x')", in_postgres)


async def test_0005_splits_an_existing_google_connection(repo):
    """A database that applied 0004 (one 'google' row for all three Google apps) moves to one row per app, keeping
    the same encrypted tokens, so nobody reconnects."""
    import psycopg
    import pytest as pt

    from kohda.cloud.models import Tokens

    ann = await repo.sign_in(Profile(provider="google", subject="g9", email="ann9@example.test", name="Ann"))
    ws = await repo.create_workspace(ann.id, "Mine")
    async with repo.pool.connection() as conn:  # back to how 0004 left it
        await conn.execute("delete from cloud.schema_migrations where version in ('0005_connection_apps', '0016_several_accounts')")
        for index in ('account', 'default', 'single'):
            await conn.execute(f"drop index cloud.connections_{index}_key")
        await conn.execute("alter table cloud.connections drop column is_default")
        await conn.execute("alter table cloud.connections add unique (workspace_id, user_id, provider)")
        await conn.execute("alter table cloud.connections drop constraint connections_provider_check")
        await conn.execute("alter table cloud.connections add constraint connections_provider_check"
                           " check (provider in ('google', 'github'))")
        await conn.execute("insert into cloud.connections (id, workspace_id, user_id, provider, account, scopes, access_token,"
                           " refresh_token) values ('con_old', %s, %s, 'google', 'ann@gmail.test', 'all three',"
                           " extensions.pgp_sym_encrypt('acc-g', 'k1'), extensions.pgp_sym_encrypt('ref-g', 'k1'))",
                           (ws.id, ann.id))
        assert await migrate.migrate(conn) == ["0005_connection_apps", "0016_several_accounts"]
        with pt.raises(psycopg.errors.CheckViolation):
            await conn.execute("insert into cloud.connections (id, workspace_id, user_id, provider, access_token)"
                               " values ('con_x', %s, %s, 'google', 'x')", (ws.id, ann.id))
    assert [c.provider for c in await repo.connections(ws.id, ann.id)] == ["gmail", "google_calendar", "google_drive"]
    assert all(c.default for c in await repo.connections(ws.id, ann.id))  # 0016: each app's only account is its default
    for app in ("gmail", "google_calendar", "google_drive"):
        assert await repo.connection_tokens(ws.id, ann.id, app, "k1") == Tokens("acc-g", "ref-g", None)
    await repo.save_connection(ws.id, ann.id, "followupboss", "ann@fub.test", "", Tokens("fub-key", None, None), "k1")


async def test_slack_workspaces_and_threads(repo):
    """0012: the bot's workspaces (token encrypted, unreadable with another key), its threads (one row per Slack
    thread), and a person's Slack connection."""
    from kohda.cloud.models import Tokens
    from kohda.slack.store import PostgresSlackRepo, Team, new_thread

    ann = await repo.sign_in(Profile(provider="google", subject="g12", email="ann12@example.test", name="Ann"))
    ws = await repo.create_workspace(ann.id, "Slacky")
    slack = PostgresSlackRepo(repo.pool)
    await slack.save_team(Team("T_ONE", ws.id, "Acme", "U_BOT", "chat:write", ann.id), "xoxb-1", "k1")
    assert await slack.token("T_ONE", "k1") == "xoxb-1"
    assert await slack.token("T_ONE", "other-key") is None
    await slack.save_team(Team("T_ONE", ws.id, "Acme 2", "U_BOT", "chat:write", ann.id), "xoxb-2", "k1")
    [team] = await slack.teams(ws.id)
    assert team.project_id is None
    from kohda.projects.repository import PostgresProjectRepo

    app = await PostgresProjectRepo(repo.pool).app_project(ws.id, ann.id, "Hub", "https://hub.example.com")
    await slack.save_team(Team("T_APP", ws.id, "Theirs", "U_BOT", "chat:write", ann.id, project_id=app.id), "xoxb-3", "k1")
    await slack.link_person("T_APP", "U_1", ann.id, ann.email)
    await slack.link_person("T_APP", "U_2", ann.id, ann.email)  # one account each
    assert await slack.linked_email("T_APP", "U_1") is None and await slack.linked_email("T_APP", "U_2") == ann.email.lower()
    assert await slack.linked_slack_user("T_APP", ann.email.upper()) == "U_2"
    assert (await slack.team("T_APP")).project_id == app.id and await slack.remove_team("T_APP")
    assert await slack.linked_email("T_APP", "U_2") is None
    assert team.team_name == "Acme 2" and await slack.token("T_ONE", "k1") == "xoxb-2"
    await slack.set_welcomed("T_ONE", 3)
    assert (await slack.team("T_ONE")).welcomed == 3
    async with repo.pool.connection() as conn:
        raw = await (await conn.execute("select bot_token::text as t from cloud.slack_workspaces")).fetchone()
    assert "xoxb" not in raw["t"]

    row = await slack.add_thread(new_thread("T_ONE", "D1", "100.1", ws.id, ann.id, "U_ANN"))
    assert row and await slack.add_thread(new_thread("T_ONE", "D1", "100.1", ws.id, ann.id, "U_ANN")) is None
    await slack.set_chat(row.id, "thr_1")
    assert (await slack.thread("D1", "100.1", "U_ANN")).kohda_thread_id == "thr_1" and await slack.thread("D1", "100.1", "U_BEN") is None
    second = new_thread("T_ONE", "D1", "100.1", ws.id, ann.id, "U_BEN")  # someone else in the same thread: their own row
    assert (await slack.add_thread(second)).thread_ts == "100.1" and await slack.add_thread(second) is None
    assert (await slack.thread("D1", "100.1", "U_BEN")).id == second.id == (await slack.thread_by_id(second.id)).id
    assert (await slack.thread_by_id(row.id)).slack_user == "U_ANN"
    await repo.save_connection(ws.id, ann.id, "slack", "ann in Acme", "", Tokens("xoxp-1", None, None), "k1")
    assert (await repo.connection_tokens(ws.id, ann.id, "slack", "k1")).access == "xoxp-1"
    assert await slack.remove_team("T_ONE") and not await slack.remove_team("T_ONE")

    # 0020: a coding task's live card. Only one server holds it; its clock moves with the status, not with each look.
    from dataclasses import replace

    from kohda.coding.repository import PostgresCodingRepo
    from kohda.projects.repository import PostgresProjectRepo
    from kohda.slack.store import Card

    project = await PostgresProjectRepo(repo.pool).create_project(ws.id, ann.id, "todo", "acme/slack-cards", None, True, "main")
    task = await PostgresCodingRepo(repo.pool).add(ws.id, project.id, ann.id, "Reminders", "", "main")
    await slack.save_card(Card(task.id, row.id, project.id, "200.1", "planning"), "srv_a")
    kept = await slack.card(task.id, row.id)
    assert kept.ts == "200.1" and kept.note == "" and kept in await slack.cards(1)
    assert not await slack.claim_card(kept, "srv_b", 180) and await slack.claim_card(kept, "srv_a", 180)
    assert await slack.claim_card(kept, "srv_b", 0) and await slack.claim_card(kept, "srv_a", 180, force=True)
    await slack.release_cards("srv_a")
    assert await slack.claim_card(kept, "srv_b", 180)
    await slack.save_card(replace(kept, ts="200.2", note="hi"), "srv_b")
    same = await slack.card(task.id, row.id)
    assert (same.ts, same.note, same.updated_at) == ("200.2", "hi", kept.updated_at)
    await slack.save_card(replace(kept, status="plan_ready"), "srv_b")
    assert (await slack.card(task.id, row.id)).updated_at > kept.updated_at
    await slack.remove_card(kept)
    assert await slack.card(task.id, row.id) is None and not await slack.claim_card(kept, "srv_b", 0)


async def test_an_app_owners_code(repo):
    """The emailed code of an app user, and an email that stays proven only while it's the same."""
    from datetime import timedelta

    from kohda.cloud.models import now
    from kohda.panel.repository import PostgresPanelRepo
    from kohda.projects.repository import PostgresProjectRepo

    ann = await repo.sign_in(Profile(provider="google", subject="g21", email="ann21@example.test", name="Ann"))
    ws = await repo.create_workspace(ann.id, "Codes")
    project = await PostgresProjectRepo(repo.pool).create_project(ws.id, ann.id, "shop", "acme/owner-code", None, True, "main")
    panels = PostgresPanelRepo(repo.pool)
    user = await panels.app_user(project.id, "clerk_1", "ann21@example.test", "Ann", "")
    assert not user.email_verified and await repo.panel_code(user.id, "reset") is None
    for i in ("cod_o1", "cod_o2"):
        assert await repo.add_code(i, "ann21@example.test", "reset", "h", {"panelUser": user.id}, now() + timedelta(minutes=5))
    assert await repo.panel_code(user.id, "reset") == "cod_o2" and await repo.panel_code("usr_other", "reset") is None
    await repo.use_code("cod_o2")
    assert await repo.panel_code(user.id, "reset") == "cod_o1"
    await panels.prove_email(user.id, "someone@else.test")
    assert not (await panels.app_user(project.id, "clerk_1", "ann21@example.test", "Ann", "")).email_verified
    await panels.prove_email(user.id, "ann21@example.test")
    assert (await panels.app_user(project.id, "clerk_1", "Ann21@example.test", "Ann", "")).email_verified
    assert not (await panels.app_user(project.id, "clerk_1", "new@example.test", "Ann", "")).email_verified
    assert not (await panels.app_user(project.id, "clerk_1", "ann21@example.test", "Ann", "")).email_verified
