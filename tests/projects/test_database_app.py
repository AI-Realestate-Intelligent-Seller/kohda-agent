"""An app's database through the app's own server: the file Kohda puts in the app, Kohda's side of it, and connecting by
itself after the coding task. The parts with a real database need KOHDA_CLOUD_TEST_DATABASE_URL (a throwaway Postgres)."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time

import psycopg
import pytest
from fakes import ai, call
from test_coding_desk import desk_env  # noqa: F401
from test_database import URL, needs_db, shop  # noqa: F401
from test_projects_api import _onboard, _team, cloud  # noqa: F401

from kohda.core import config
from kohda.database import auto, bridge
from kohda.database.connect import DbError
from kohda.database.sql import HIDDEN, BadSql

APP = "pnl_test"


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")


def _app(app: str = APP):
    """The app's side in Python: kohda_data(body, engine=, transaction=)."""
    space: dict = {}
    exec(compile(bridge.app_file("kohda_data.py", app), "kohda_data.py", "exec"), space)  # noqa: S102
    return space["kohda_data"]


def _transaction(work):
    with psycopg.connect(URL) as conn:  # commits at the end, rolls back when work raises
        def run(sql, want):
            cur = conn.execute(sql)
            return ([c.name for c in cur.description or []], [list(r) for r in cur.fetchall()] if cur.description else [], cur.rowcount)
        work(run)


def _untouched(work):
    raise AssertionError("the database must not be opened")


def _live(monkeypatch, app: str, transaction=_transaction, at: str = "https://shop.example.com/api/kohda-panel/data"):
    """The app is online at `at`; every other address has nothing there."""
    handle = _app(app)
    asked: list[str] = []

    async def post(url, body, seconds):
        asked.append(url)
        if url != at:
            raise bridge.NotThere("nothing there.")
        status, answer = await asyncio.to_thread(lambda: handle(json.dumps(body), engine="postgresql", transaction=transaction))
        return status, json.loads(json.dumps(answer))

    monkeypatch.setattr(bridge, "_post", post)
    return asked


def _bad_requests() -> list[dict]:
    good = bridge.signed(APP, "tables")
    other = bridge.signed("pnl_other", "tables")
    changed = {**good, "payload": good["payload"].replace("tables", "change")}
    return [{}, {"payload": 1, "signature": "x"}, {**good, "signature": other["signature"]}, other, changed,
            bridge.signed(APP, "tables", at=time.time() - 120), bridge.signed(APP, "tables", at=time.time() + 120)]


def test_only_kohda_gets_in():
    handle = _app()
    for body in [*_bad_requests(), "not json", None]:
        status, answer = handle(body, engine="postgresql", transaction=_untouched)
        assert status == 401 and answer["code"] == "signature", body
    once = bridge.signed(APP, "nothing")
    assert handle(once, engine="mysql", transaction=lambda work: work(lambda sql, want: ([], [], 0)))[0] == 400
    assert handle(once, engine="mysql", transaction=_untouched)[0] == 401  # used


@pytest.mark.skipif(not shutil.which("node"), reason="node isn't installed")
def test_only_kohda_gets_in_javascript(tmp_path):
    (tmp_path / "kohda-data.mjs").write_text(bridge.app_file("kohda-data.js", APP))
    once = bridge.signed(APP, "nothing")
    script = """import { kohdaData } from "./kohda-data.mjs";
const out = [];
for (const b of JSON.parse(process.argv[2])) {
  let opened = false;
  const r = await kohdaData(b, { engine: "mysql", transaction: async (work) => { opened = true; await work(async () => ({ rows: [], count: 0 })); } });
  out.push([r.status, r.body.code, opened]);
}
console.log(JSON.stringify(out));"""
    (tmp_path / "t.mjs").write_text(script)
    bodies = [*_bad_requests(), "not json", None, once, once]
    ran = subprocess.run(["node", "t.mjs", json.dumps(bodies)], cwd=tmp_path, capture_output=True, text=True, timeout=20)  # noqa: S603,S607
    out = json.loads(ran.stdout or ran.stderr)
    assert out[:-2] == [[401, "signature", False]] * (len(bodies) - 2)
    assert out[-2:] == [[400, "refused", True], [401, "signature", False]]


async def test_an_unlocked_or_unsafe_route_is_never_used(monkeypatch):
    async def open_door(url, body, seconds):
        return 200, {"ok": True, "engine": "postgresql", "database": "d", "columns": []}

    monkeypatch.setattr(bridge, "_post", open_door)
    with pytest.raises(DbError, match="doesn't check who is asking"):
        await bridge.connect("https://shop.example.com/x", APP)

    def swallows(work):  # never tells the database to undo
        try:
            work(lambda sql, want: ([], [["d"] + [None] * 9], 0))
        except Exception:  # noqa: S110
            pass

    _live(monkeypatch, APP, swallows)
    with pytest.raises(DbError, match="roll its transaction back"):
        await bridge.connect("https://shop.example.com/api/kohda-panel/data", APP)


async def test_hosted_kohda_only_calls_public_https_addresses(monkeypatch):
    monkeypatch.setattr(config.settings(), "env", "production")
    for url in ("http://example.com/x", "https://127.0.0.1/x", "https://localhost/x", "https://169.254.169.254/x"):
        with pytest.raises(DbError):
            await bridge._post(url, {}, 2)


@needs_db
async def test_reads_previews_and_changes(shop, monkeypatch):  # noqa: F811
    _live(monkeypatch, APP)
    params, count = await bridge.connect("https://shop.example.com/api/kohda-panel/data", APP)
    assert params["engine"] == "postgresql" and count >= 2 and "password" not in params
    [orders] = await bridge.tables(params, "shop.orders")
    by = {c["name"]: c for c in orders.columns}
    assert by["id"]["key"] and by["user_id"]["references"] == "shop.users.id" and by["state"]["values"] == ["open", "paid"]
    r = await bridge.query(params, "-- newest\nselect id, state, total from shop.orders where 'a%' like 'a%' order by id desc;")
    assert r.count == 200 and r.truncated and r.rows[0][:2] == [300, "open"]
    assert (await bridge.query(params, "select * from shop.users order by id")).rows[0] == [1, "Mia", HIDDEN]
    assert (await bridge.query(params, "select password_hash as x from shop.users")).rows[0][0] == HIDDEN
    assert (await bridge.query(params, """select '{"apiKey": "zzz", "a": 1}'::text as j""")).rows == [[{"apiKey": HIDDEN, "a": 1}]]
    for bad in ("with gone as (delete from shop.orders returning id) select * from gone", "select nextval('shop.orders_id_seq')",
                "select 1; delete from shop.orders", "select ';'", "drop table shop.orders", "select pg_read_file('x')",
                "select set_config('transaction_read_only', 'off', true)"):
        with pytest.raises((DbError, BadSql)):
            await bridge.query(params, bad)

    change = "update shop.orders set state = 'paid' where user_id = 1 returning id, state"
    paid = lambda: shop.execute("select count(*) from shop.orders where state = 'paid'").fetchone()[0]  # noqa: E731
    seen = await bridge.preview(params, change)
    assert seen.count == 150 and len(seen.rows) == 20 and paid() == 0
    with pytest.raises(DbError, match="Nothing was changed"):
        await bridge.execute(params, change, 149)
    with pytest.raises(DbError, match="foreign key"):
        await bridge.preview(params, "insert into shop.orders (user_id) values (99)")
    assert paid() == 0 and await bridge.execute(params, change, 150) == 150 and paid() == 150

    def each_alone(work):  # a route that commits every statement
        with psycopg.connect(URL, autocommit=True) as conn:
            work(lambda sql, want: ([], [], conn.execute(sql).rowcount))

    _live(monkeypatch, APP, each_alone)
    with pytest.raises(DbError, match="one transaction"):
        await bridge.preview(params, "delete from shop.orders")
    assert shop.execute("select count(*) from shop.orders").fetchone()[0] == 300


def _merge(client, model, fake, base: str, task_id: str, summary: str) -> None:
    from kohda.coding import service as desk

    url = f"{base}/coding/{task_id}"
    fake.files[desk.repo().tasks[task_id].plan_file] = "What you'll get"  # type: ignore[attr-defined]
    fake.idle()
    client.get(url)
    client.post(f"{url}/build")
    fake.changes = (task_id, {"summary": summary, "base": "abc", "files": [{"path": "a.ts", "status": "changed", "content": "eA=="}]})
    fake.idle()
    assert client.get(url).json()["status"] == "ready"
    assert client.post(f"{url}/approve").json()["status"] == "merged"


@needs_db
def test_it_connects_by_itself_after_add_the_chatbot(shop, desk_env, monkeypatch):  # noqa: F811
    client, sign_in, model, fake, _gh = desk_env
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    base = f"/workspaces/{ws}/projects/{pid}"
    client.post(f"{base}/profiles/{client.get(f'{base}/profile').json()['latest']['id']}/approve")
    out = client.post(f"{base}/panel/install").json()
    task, public = out["task"], out["panel"]["publicId"]
    sent = fake.sent[-1][1]
    assert "[[kohda-data" not in sent and f'APP = "{public}"' in sent and "__KOHDA_KEY__" not in sent
    assert "test-token-key" not in sent and f"[[kohda-data:{public}]]" in task["details"]
    assert client.get(f"{base}/database").json()["auto"]["state"] == "building"
    assert client.post(f"{base}/database/auto").json()["error"]["code"] == "install_running"

    asked = _live(monkeypatch, public, at="https://nowhere.example.com/x")  # merged, but not live yet
    _merge(client, model, fake, base, task["id"], "Added.\nApp address: https://shop.example.com/home\nPanel path: /api/kohda-panel\n"
           "Kohda data: /api/kohda-panel/data")
    view = client.post(f"{base}/database/auto").json()
    assert view["database"] is None and view["auto"]["state"] == "waiting" and "nothing there" in view["auto"]["error"]
    assert "https://shop.example.com/api/kohda-panel/data" in asked and "https://todo-prod.vercel.app/api/kohda-panel/data" in asked

    _live(monkeypatch, public)  # now it is live: the next question finds it
    monkeypatch.setattr(auto, "AGAIN", auto.timedelta(0))
    model.replies += [ai(call("db_query", {"sql": "select count(*) from shop.orders"}, "q1")), ai(text="300 orders.")]
    seen = len(model.seen)
    chat = client.post("/ask", json={"text": "How many orders?", "projectId": pid}, headers={"X-Kohda-Workspace": ws}).json()
    assert "live PostgreSQL database" in model.seen[seen][0].content and "[300]" in str(model.seen[seen + 1][-1].content)
    sql = "delete from shop.orders where user_id = 2"
    model.replies += [ai(call("db_change", {"sql": sql, "rows": 150, "summary": "Delete Lee's 150 orders"}, "c1")), ai(text="Done.")]
    chat = client.post("/ask", json={"text": "Delete Lee's", "threadId": chat["id"]}, headers={"X-Kohda-Workspace": ws}).json()
    left = lambda: shop.execute("select count(*) from shop.orders").fetchone()[0]  # noqa: E731
    assert len(chat["pending"]) == 1 and left() == 300
    client.post(f"/threads/{chat['id']}/confirm", headers={"X-Kohda-Workspace": ws}, json={})
    assert left() == 150
    db = client.get(f"{base}/database").json()
    assert db["database"]["viaApp"] and db["database"]["host"] == "shop.example.com" and db["changes"][0]["rows"] == 150

    # disconnected: never back by itself, and one click brings it back with no new task
    client.delete(f"{base}/database")
    model.replies.append(ai(text="Not connected."))
    client.post("/ask", json={"text": "How many?", "projectId": pid}, headers={"X-Kohda-Workspace": ws})
    assert "db_query" not in model.bound[-1]
    tasks = len(client.get(f"{base}/coding").json()["tasks"] if isinstance(client.get(f"{base}/coding").json(), dict) else client.get(f"{base}/coding").json())
    assert client.post(f"{base}/database/auto").json()["database"]["viaApp"]
    after = client.get(f"{base}/coding").json()
    assert len(after["tasks"] if isinstance(after, dict) else after) == tasks


def test_without_the_data_or_when_it_cannot_be(desk_env):  # noqa: F811
    client, sign_in, model, fake, _gh = desk_env
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    base = f"/workspaces/{ws}/projects/{pid}"
    client.post(f"{base}/profiles/{client.get(f'{base}/profile').json()['latest']['id']}/approve")
    client.post(f"{base}/panel/install", json={"data": False})
    assert "kohda_data" not in fake.sent[-1][1] and client.get(f"{base}/database").json()["auto"] is None
    view = client.post(f"{base}/database/auto").json()  # on its own
    assert view["auto"]["state"] == "building" and "kohda_data" in fake.sent[-1][1]
    _merge(client, model, fake, base, view["auto"]["task"]["id"], 'Nothing to do.\nKohda data: none (the app keeps its data in Firebase)')
    got = client.get(f"{base}/database").json()["auto"]
    assert got["state"] == "off" and "keeps its data in Firebase" in got["error"]


@needs_db
async def test_kept_in_postgres():
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    from kohda.cloud import migrate
    from kohda.cloud.models import Profile as SignIn
    from kohda.cloud.repository import PostgresCloudRepo
    from kohda.database.repository import DataLink, PostgresDatabaseRepo
    from kohda.projects.repository import PostgresProjectRepo

    async with AsyncConnectionPool(URL, open=False, max_size=4, kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row}) as pool:
        async with pool.connection() as conn:
            await conn.execute("drop schema if exists cloud cascade")
            await migrate.migrate(conn)
        ann = await PostgresCloudRepo(pool).sign_in(SignIn(provider="google", subject="g1", email="ann@example.test", name="Ann"))
        ws = await PostgresCloudRepo(pool).create_workspace(ann.id, "One")
        p = await PostgresProjectRepo(pool).create_project(ws.id, ann.id, "todo", "acme/todo", 1, True, "main")
        repo = PostgresDatabaseRepo(pool)
        assert await repo.link(p.id) is None
        link = DataLink(p.id, task_id="t", user_id=ann.id, path="/x", addresses=["https://a.test"], state="waiting")
        await repo.save_link(link)
        got = await repo.link(p.id)
        assert got == link  # the time too: try_connect compares it
        await repo.save(p.id, {"via": "app", "url": "https://a.test/x", "app": "pnl", "engine": "mysql", "host": "a.test",
                               "port": 443, "dbname": "shop", "user": ""}, True, ann.id)
        db = await repo.get(p.id)
        assert db.via_app and db.engine == "mysql" and (await repo.secret(p.id))["url"] == "https://a.test/x"
