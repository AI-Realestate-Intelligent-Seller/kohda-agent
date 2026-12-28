"""An app's own database in its project's chat. The rules need nothing; the rest needs KOHDA_CLOUD_TEST_DATABASE_URL (a
throwaway Postgres: this makes and drops a `shop` schema in it)."""

from __future__ import annotations

import os

import psycopg
import pytest
from fakes import ai, call
from test_panel import ORIGIN, _ready_panel, _token
from test_projects_api import ANN, BEN, _onboard, _team, cloud  # noqa: F401  (the fixture)

from kohda.core import config
from kohda.database import connect
from kohda.database.connect import DbError, parse
from kohda.database.sql import HIDDEN, BadSql, is_secret, mask, statement

URL = os.environ.get("KOHDA_CLOUD_TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif(not URL, reason="KOHDA_CLOUD_TEST_DATABASE_URL is not set")


def test_one_read_or_one_change_at_a_time():
    assert statement("select 1;  ") == ("read", "select 1")
    assert statement("-- why\nWITH a AS (SELECT 1) SELECT * FROM a")[0] == "read"
    assert statement("update t set a = 'x; drop table t' where id = 1")[0] == "write"
    assert statement("select $$ ; $$, \"a;b\"")[0] == "read"
    for bad in ("", "  -- nothing", "select 1; drop table t", "drop table t", "truncate t", "create table t()", "commit",
                "copy t to program 'x'", "do $$ begin end $$", "select E'\\'; drop table t --'; delete from t",
                "select pg_read_file('/etc/passwd')", 'select "pg_read_file"(\'x\')', "select pg_terminate_backend (1)",
                "select * from dblink('host=x', 'select 1') as t(a int)"):
        with pytest.raises(BadSql):
            statement(bad)


def test_secret_columns_are_hidden():
    assert all(is_secret(n) for n in ("password_hash", "apiKey", "resetToken", "encrypted_password", "hash", "client_secret"))
    assert not any(is_secret(n) for n in ("name", "email", "hashtag", "created_at", "status", "assault_count"))
    assert mask({"name": "Ann", "auth": {"accessToken": "abc"}, "tokens": 3}, False) == {"name": "Ann", "auth": {"accessToken": HIDDEN}, "tokens": 3}


def test_connection_strings(monkeypatch):
    monkeypatch.setattr(config.settings(), "env", "production")
    got = parse("postgresql+asyncpg://app:p%40ss@db.example.com:6543/shop?schema=public&sslmode=disable&sslkey=/etc/key&passfile=/x&service=y")
    assert got == {"host": "db.example.com", "port": 6543, "user": "app", "password": "p@ss", "dbname": "shop", "sslmode": "require"}
    assert parse("postgres://a:b@h/d?sslmode=verify-full&sslrootcert=/etc/x")["sslrootcert"] == "system"
    for bad in ("mysql://a:b@h/d", "postgres://a@h/d", "postgres://a:b@h", "postgres://a:b@h1,h2/d", "postgres://a:b#c@h/d",
                "postgres://postgres:[YOUR-PASSWORD]@h/postgres", "host=x user=y"):
        with pytest.raises(DbError):
            parse(bad)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "10.0.0.5", "169.254.169.254", "0.0.0.0", "[::1]", "[::ffff:10.0.0.1]"])
async def test_hosted_kohda_never_connects_to_its_own_network(host, monkeypatch):
    monkeypatch.setattr(config.settings(), "env", "production")
    with pytest.raises(DbError, match="private address"):
        await connect.tables(parse(f"postgres://a:b@{host}/d"))


@pytest.fixture
def shop(monkeypatch):
    monkeypatch.setattr(config.settings(), "env", "development")  # the test database is on this machine
    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("""drop schema if exists shop cascade; create schema shop;
            create type shop.state as enum ('open', 'paid');
            create table shop.users (id int primary key, name text, password_hash text);
            create table shop.orders (id serial primary key, user_id int references shop.users (id) deferrable initially deferred,
                                      state shop.state not null default 'open', total numeric(8, 2));
            insert into shop.users values (1, 'Mia', 'h4sh'), (2, 'Lee', 'h5sh');
            insert into shop.orders (user_id, total) select 1 + n % 2, n from generate_series(1, 300) n;""")
        yield conn
        conn.execute("drop schema if exists shop cascade")


@needs_db
async def test_reads_previews_and_changes(shop):
    params = parse(URL)
    [orders] = await connect.tables(params, "shop.orders")
    by = {c["name"]: c for c in orders.columns}
    assert by["id"]["key"] and by["user_id"]["references"] == "shop.users.id" and by["state"]["values"] == ["open", "paid"]
    assert {t.full for t in await connect.tables(params)} >= {"shop.users", "shop.orders"}

    r = await connect.query(params, "select id, state, total from shop.orders where total % 2 = 0 or true order by id desc;")
    assert r.count == 200 and r.truncated and r.rows[0][0] == 300 and r.rows[0][1] == "open"
    r = await connect.query(params, "select name, password_hash, password_hash as x, upper(password_hash) as y from shop.users order by id -- all")
    assert r.rows[0] == ["Mia", HIDDEN, HIDDEN, HIDDEN]
    assert "Seq Scan" in (await connect.query(params, "explain select * from shop.users")).rows[0][0]
    for bad in ("with gone as (delete from shop.orders returning id) select * from gone", "select nextval('shop.orders_id_seq')",
                "select 1) x; commit; delete from shop.orders; --", "explain analyze delete from shop.orders", "select * from shop.nope"):
        with pytest.raises((DbError, BadSql)):
            await connect.query(params, bad)

    change = "update shop.orders set state = 'paid' where user_id = 1 returning id, state"
    seen = await connect.preview(params, change)
    assert seen.count == 150 and len(seen.rows) == 20 and seen.rows[0][1] == "paid"
    count = lambda: shop.execute("select count(*) from shop.orders where state = 'paid'").fetchone()[0]  # noqa: E731
    assert count() == 0
    with pytest.raises(DbError, match="Nothing was changed"):
        await connect.execute(params, change, 149)
    assert count() == 0
    with pytest.raises(DbError, match="foreign key"):  # would only fail at commit: the preview says so
        await connect.preview(params, "insert into shop.orders (user_id) values (99)")
    assert await connect.execute(params, change, 150) == 150 and count() == 150


@needs_db
def test_the_owner_uses_the_database_from_the_chat(shop, cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    pid, panel, secret = _ready_panel(client, model, ws)
    base = f"/workspaces/{ws}/projects/{pid}/database"
    first = client.get(base).json()
    assert {s["name"] for s in first.pop("services")} == {"supabase", "firebase"}
    assert first == {"database": None, "changes": [], "auto": None, "canAuto": True}
    wrong = client.put(base, json={"secret": URL.replace("postgres:", "postgres:wrong", 1) if "postgres:" in URL.split("//")[1] else "postgres://x:y@localhost:1/z"})
    assert wrong.status_code == 400 and client.get(base).json()["database"] is None
    saved = client.put(base, json={"secret": URL})
    assert saved.status_code == 200 and saved.json()["tables"] >= 2
    password = parse(URL)["password"]
    assert "secret" not in saved.json()["database"] and (len(password) < 4 or password not in saved.text)

    headers = {"X-Kohda-Workspace": ws}
    model.replies += [ai(call("db_query", {"sql": "select count(*) from shop.orders"}, "q1")), ai(text="300 orders.")]
    seen = len(model.seen)
    chat = client.post("/ask", json={"text": "How many orders?", "projectId": pid}, headers=headers).json()
    assert {"db_tables", "db_query", "db_preview", "db_change"} <= set(model.bound[-1])
    assert "live PostgreSQL database" in model.seen[seen][0].content and "[300]" in str(model.seen[seen + 1][-1].content)
    assert chat["messages"][-1]["steps"] == ["Looked in the database"]

    sql = "delete from shop.orders where user_id = 2"
    model.replies += [ai(call("db_change", {"sql": sql, "rows": 150, "summary": "Delete Lee's 150 orders"}, "c1")), ai(text="Done.")]
    chat = client.post("/ask", json={"text": "Delete Lee's orders", "threadId": chat["id"]}, headers=headers).json()
    assert ["Sql", sql] in chat["pending"][0]["fields"] and ["Rows", "150"] in chat["pending"][0]["fields"]
    left = lambda: shop.execute("select count(*) from shop.orders").fetchone()[0]  # noqa: E731
    assert left() == 300
    client.post(f"/threads/{chat['id']}/confirm", headers=headers, json={})
    assert left() == 150
    [logged] = client.get(base).json()["changes"]
    assert logged["rows"] == 150 and logged["sql"] == sql and logged["summary"] == "Delete Lee's 150 orders"

    client.patch(base, json={"allowChanges": False})
    model.replies.append(ai(text="I can only read it."))
    client.post("/ask", json={"text": "Delete the rest", "projectId": pid}, headers=headers)
    assert "db_query" in model.bound[-1] and "db_change" not in model.bound[-1]

    # inside the app: its owner gets it, its other users never; nobody reaches the settings from there
    def session(**claims) -> dict:
        s = client.post(f"/panel/{panel['publicId']}/session", json={"token": _token(secret, panel["publicId"], **claims), "origin": ORIGIN}).json()
        return {"Authorization": f"Bearer {s['session']}", "X-Kohda-Workspace": ws}

    owner, sam = session(sub="u-ann", email=ANN.email), session()
    sign_in(client, BEN)  # a member of the workspace
    assert client.get(base).status_code == 403 and client.put(base, json={"secret": URL}).status_code == 403
    model.replies += [ai(text="Ask an owner.")]
    client.post("/ask", json={"text": "How many orders?", "projectId": pid}, headers=headers)
    assert "db_query" not in model.bound[-1] and "project_search" in model.bound[-1]
    client.post("/auth/sign-out")
    model.replies += [ai(call("db_query", {"sql": "select count(*) from shop.orders"}, "q2")), ai(text="150."), ai(text="Hi")]
    client.post("/ask", json={"text": "How many orders?"}, headers=owner)
    assert "db_query" in model.bound[-1] and "[150]" in str(model.seen[-1][-1].content), model.seen[-1][-1].content
    client.post("/ask", json={"text": "How many orders?"}, headers=sam)
    assert "db_query" not in model.bound[-1]
    assert client.get(base, headers=owner).status_code == 404

    sign_in(client, ANN)
    assert client.delete(base).json()["database"] is None


@needs_db
async def test_kept_encrypted():
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    from kohda.cloud import migrate
    from kohda.cloud.models import Profile as SignIn
    from kohda.cloud.repository import PostgresCloudRepo
    from kohda.database.repository import PostgresDatabaseRepo
    from kohda.projects.repository import PostgresProjectRepo

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(config.settings(), "token_key", "test-token-key")
        async with AsyncConnectionPool(URL, open=False, max_size=4, kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row}) as pool:
            async with pool.connection() as conn:
                await conn.execute("drop schema if exists cloud cascade")
                await migrate.migrate(conn)
            cloud_repo = PostgresCloudRepo(pool)
            ann = await cloud_repo.sign_in(SignIn(provider="google", subject="g1", email="ann@example.test", name="Ann"))
            ws = await cloud_repo.create_workspace(ann.id, "One")
            p = await PostgresProjectRepo(pool).create_project(ws.id, ann.id, "todo", "acme/todo", 1, True, "main")
            repo = PostgresDatabaseRepo(pool)
            params = {"host": "h", "port": 5432, "user": "u", "password": "hunter2-very-secret", "dbname": "d", "sslmode": "require"}
            await repo.save(p.id, params, True, ann.id)
            await repo.save(p.id, params, False, ann.id)
            assert await repo.secret(p.id) == params and (await repo.get(p.id)).allow_changes is False
            async with pool.connection() as conn:
                [row] = await (await conn.execute("select * from cloud.project_databases")).fetchall()
            assert b"hunter2" not in bytes(row["secret"]) and "hunter2" not in str({**row, "secret": ""})
            await repo.add_change(p.id, ann.id, "Ann", "One row", "delete from x", 1)
            await repo.delete(p.id)
            assert await repo.get(p.id) is None and (await repo.changes(p.id, 5))[0].row_count == 1
