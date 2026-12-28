"""The databases other than PostgreSQL and MySQL: the rules for SQL Server and for documents, SQLite end to end, and Supabase
and Firebase for apps with no server of their own. Only the Supabase test with real data needs KOHDA_CLOUD_TEST_DATABASE_URL."""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import subprocess
import time

import psycopg
import pytest
from fakes import ai, call
from psycopg.rows import dict_row
from test_database import URL, needs_db, shop  # noqa: F401
from test_projects_api import _onboard, _team, cloud  # noqa: F401

from kohda.cloud import connections
from kohda.core import config
from kohda.database import bridge, engines, firebase, supabase
from kohda.database import chat as databases
from kohda.database.connect import DbError
from kohda.database.sql import HIDDEN, BadSql

APP = "pnl_test"
REF = "abcdefghijklmnopqrst"


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")


# ---------------------------------------------------------------- rules


def test_sql_server_takes_one_statement():
    def check(sql, *words):
        return engines.sql_rules._checked(sql, list(words), "mssql")

    assert check("select [set], 'drop; it''s'  from t".replace(";", ","), "select", "with")
    assert check("update t set a = 'delete me' where id = 1", "update")
    for bad in ("select 1 delete from t", "select 1 commit", "select 1 exec('drop table t')", "select 1 into x from t",
                "select 1 -- x", "select 'a' set rowcount 0", "select 1 /* x", "select 'open"):
        with pytest.raises(engines.sql_rules.Refused):
            check(bad, "select", "with")
    for bad in ("update t set a = 1 delete from u", "delete from t commit", "update t set a = 1 output deleted.* where id = 1",
                "update t set a = 1 set rowcount 0"):
        with pytest.raises(engines.sql_rules.Refused):
            check(bad, "insert", "update", "delete")


def _takes(engine: str, write: bool, **request) -> bool:
    try:
        engines.doc_rules._request(json.dumps(request), write, engine)
    except engines.doc_rules.Refused:
        return False
    return True


def test_one_read_or_one_change_of_documents():
    assert _takes("mongodb", False, collection="orders", filter={"total": {"$gt": 5}}, sort={"_id": -1}, limit=5)
    assert _takes("mongodb", False, collection="orders", aggregate=[{"$group": {"_id": "$state", "n": {"$sum": 1}}}])
    assert _takes("mongodb", True, collection="orders", filter={}, set={"state": "paid"}, inc={"n": 1})
    assert _takes("firestore", False, collection="orders", filter=[["state", "==", "open"]], count=True)
    for write, bad in [
        (False, {"collection": "orders", "filter": {"$where": "1"}}),
        (False, {"collection": "orders", "aggregate": [{"$out": "x"}]}),
        (False, {"collection": "orders", "aggregate": [{"$facet": {"a": [{"$merge": {"into": "x"}}]}}]}),
        (False, {"collection": "system.users"}),
        (False, {"collection": "orders", "filter": {}, "delete": True}),
        (False, {"collection": "orders", "drop": True}),
        (True, {"collection": "orders", "delete": True}),  # no filter
        (True, {"collection": "orders", "filter": {}}),
        (True, {"collection": "orders", "filter": {}, "delete": True, "set": {"a": 1}}),
        (True, {"collection": "orders", "filter": {}, "set": {"$x": 1}}),
        (True, {"collection": "orders", "filter": {}, "set": {"_id": 1}}),
    ]:
        assert not _takes("mongodb", write, **bad), bad
    assert not _takes("firestore", False, collection="orders", filter={"state": "open"})
    assert not _takes("firestore", False, collection="orders", aggregate=[])


# ---------------------------------------------------------------- the lock on the documents files


def _bad_requests() -> list:
    good, other = bridge.signed(APP, "tables"), bridge.signed("pnl_other", "tables")
    return [{}, {**good, "signature": other["signature"]}, other, {**good, "payload": good["payload"].replace("tables", "change")},
            bridge.signed(APP, "tables", at=time.time() - 120), "not json", None]


class _Untouched:
    def __getattr__(self, name):
        raise AssertionError("the database must not be opened")


def test_only_kohda_reads_documents():
    space: dict = {}
    exec(compile(bridge.app_file("kohda_data.py", APP, "docs"), "kohda_data.py", "exec"), space)  # noqa: S102
    for body in _bad_requests():
        for app in ({"engine": "mongodb", "client": _Untouched(), "db": _Untouched(), "ObjectId": str},
                    {"engine": "firestore", "db": _Untouched(), "firestore": _Untouched()}):
            status, answer = space["kohda_data"](body, **app)
            assert status == 401 and answer["code"] == "signature", body


@pytest.mark.skipif(not shutil.which("node"), reason="node isn't installed")
def test_only_kohda_reads_documents_javascript(tmp_path):
    (tmp_path / "kohda-data.mjs").write_text(bridge.app_file("kohda-data.js", APP, "docs"))
    (tmp_path / "t.mjs").write_text("""import { kohdaData } from "./kohda-data.mjs";
let opened = false;
const no = new Proxy({}, { get: () => { opened = true; throw new Error("opened"); } });
const out = [];
for (const b of JSON.parse(process.argv[2])) {
  const r = await kohdaData(b, { engine: "mongodb", client: no, db: no, ObjectId: String });
  out.push([r.status, r.body.code]);
}
console.log(JSON.stringify([out, opened]));""")
    bodies = _bad_requests()
    ran = subprocess.run(["node", "t.mjs", json.dumps(bodies)], cwd=tmp_path, capture_output=True, text=True, timeout=20)  # noqa: S603,S607
    assert ran.stdout, ran.stderr
    assert json.loads(ran.stdout) == [[[401, "signature"]] * len(bodies), False]


# ---------------------------------------------------------------- SQLite


async def test_sqlite_through_the_app(tmp_path, monkeypatch):
    path = tmp_path / "app.db"
    db = sqlite3.connect(path, isolation_level=None)
    db.executescript("""create table users (id integer primary key, name text, password_hash text);
        create table orders (id integer primary key, user_id int not null references users (id), state text default 'open');
        insert into users values (1, 'Mia', 'h4sh'), (2, 'Lee', 'h5sh');
        with recursive n(i) as (select 1 union all select i + 1 from n where i < 300)
        insert into orders (user_id) select 1 + i % 2 from n;""")
    space: dict = {}
    exec(compile(bridge.app_file("kohda_data.py", APP), "kohda_data.py", "exec"), space)  # noqa: S102

    def transaction(work, begin=True):
        c = sqlite3.connect(path, isolation_level=None, timeout=5)
        c.execute("pragma foreign_keys = on")

        def run(sql, want):
            cur = c.execute(sql)
            return [d[0] for d in cur.description or []], [list(r) for r in cur.fetchall()], cur.rowcount
        try:
            if begin:
                c.execute("begin")
            work(run)
            if c.in_transaction:
                c.execute("commit")
        except BaseException:
            if c.in_transaction:
                c.execute("rollback")
            raise
        finally:
            c.close()

    async def post(url, body, seconds):
        way = (lambda work: transaction(work, False)) if url.endswith("loose") else transaction
        return await asyncio.to_thread(lambda: space["kohda_data"](json.dumps(body), engine="sqlite", transaction=way))

    monkeypatch.setattr(bridge, "_post", post)
    with pytest.raises(DbError, match="one transaction"):
        await bridge.connect("https://shop.example.com/loose", APP)
    params, count = await bridge.connect("https://shop.example.com/data", APP)
    assert params["engine"] == "sqlite" and count == 2
    [orders] = await bridge.tables(params, "orders")
    by = {c["name"]: c for c in orders.columns}
    assert by["id"]["key"] and by["user_id"]["references"] == "users.id" and not by["user_id"]["nullable"]
    r = await bridge.query(params, "select id from orders order by id desc")
    assert r.count == 200 and r.truncated and r.rows[0] == [300]
    assert (await bridge.query(params, "select * from users order by id")).rows[0] == [1, "Mia", HIDDEN]
    for bad in ("select 1; drop table orders", "drop table orders", "with x as (select 1) delete from orders",
                "select load_extension('x')", "pragma writable_schema = 1", "attach 'x' as y"):
        with pytest.raises((DbError, BadSql)):
            await bridge.query(params, bad)
    change = "update orders set state = 'paid' where user_id = 1"
    paid = lambda: db.execute("select count(*) from orders where state = 'paid'").fetchone()[0]
    assert (await bridge.preview(params, change)).count == 150 and paid() == 0
    with pytest.raises(DbError, match="Nothing was changed"):
        await bridge.execute(params, change, 149)
    with pytest.raises(DbError, match="FOREIGN KEY"):
        await bridge.preview(params, "insert into orders (user_id) values (99)")
    assert paid() == 0 and await bridge.execute(params, change, 150) == 150 and paid() == 150


# ---------------------------------------------------------------- Supabase


@needs_db
async def test_supabase(shop, monkeypatch):  # noqa: F811
    """Its Management API, played by the test database: one call is one statement, read_only as a read-only transaction."""
    asked: list[dict] = []

    async def api(who, method, path, body=None):
        assert who.id == "cloud:owner" and path == f"/projects/{REF}/database/query"
        asked.append(body)
        try:
            with psycopg.connect(URL, row_factory=dict_row) as conn:
                conn.read_only = body["read_only"]
                cur = conn.execute(body["query"])
                return json.loads(json.dumps(cur.fetchall() if cur.description else [], default=str))
        except psycopg.Error as e:
            raise DbError(f"The database refused: {e}") from None

    monkeypatch.setattr(supabase, "call", api)
    with pytest.raises(DbError):
        await supabase.connect("cloud:owner", "../../organizations", "x")
    params, count = await supabase.connect("cloud:owner", REF, "Shop")
    assert count >= 2 and asked[-1]["read_only"]
    [orders] = await supabase.tables(params, "shop.orders")
    by = {c["name"]: c for c in orders.columns}
    assert by["id"]["key"] and by["user_id"]["references"] == "shop.users.id" and by["state"]["values"] == ["open", "paid"]
    r = await supabase.query(params, "-- newest\nselect id from shop.orders order by id desc;")
    assert r.count == 200 and r.truncated and r.rows[0] == [300]
    assert (await supabase.query(params, "select * from shop.users order by id")).rows[0] == [1, "Mia", HIDDEN]
    assert (await supabase.query(params, "select password_hash as x from shop.users")).rows[0] == [HIDDEN]
    for bad in ("with gone as (delete from shop.orders returning id) select * from gone", "select 1; delete from shop.orders",
                "select 1) x; delete from shop.orders; select * from (select 1", "drop table shop.orders"):
        with pytest.raises((DbError, BadSql)):
            await supabase.query(params, bad)
    change = "update shop.orders set state = 'paid' where user_id = 1 -- Mia"
    paid = lambda: shop.execute("select count(*) from shop.orders where state = 'paid'").fetchone()[0]
    assert (await supabase.preview(params, change)).count == 150 and paid() == 0
    with pytest.raises(DbError, match="150 rows, not the 149"):
        await supabase.execute(params, change, 149)
    with pytest.raises(DbError, match="foreign key"):  # a deferred one too
        await supabase.preview(params, "insert into shop.orders (user_id) values (99)")
    assert paid() == 0 and await supabase.execute(params, change, 150) == 150 and paid() == 150
    assert (await supabase.preview(params, "delete from shop.orders where id = -1")).count == 0


# ---------------------------------------------------------------- Firebase, and connecting with a sign-in


class _Google:
    """Two open orders. Remembers what was committed or undone."""

    def __init__(self):
        self.done: list[tuple[str, dict]] = []
        self.projects = [{"projectId": "shop-1", "displayName": "Shop"}, {"projectId": "blog-1"}]

    async def __call__(self, who, method, url, body=None):
        if "firebase.googleapis.com" in url:
            return {"results": self.projects}
        assert url.startswith("https://firestore.googleapis.com/v1/projects/shop-1/databases/(default)/documents")
        do = url.rpartition(":")[2]
        name = "projects/shop-1/databases/(default)/documents/orders/"
        if do == "listCollectionIds":
            return {"collectionIds": ["orders"]} if url.endswith("documents:listCollectionIds") else {}
        if do == "runQuery":
            return [{"document": {"name": name + i, "fields": {"state": {"stringValue": "open"}, "apiKey": {"stringValue": "zzz"}}}}
                    for i in ("a", "b")][: body["structuredQuery"].get("limit", 9)]
        if do == "runAggregationQuery":
            return [{"result": {"aggregateFields": {"n": {"integerValue": "2"}}}}]
        if do == "beginTransaction":
            return {"transaction": "t1"}
        self.done.append((do, body))
        return {}


@pytest.fixture
def google(monkeypatch):
    fake = _Google()
    monkeypatch.setattr(firebase, "call", fake)
    return fake


async def test_firestore_changes_only_the_confirmed_number(google):
    params, count = await firebase.connect("cloud:owner", "shop-1", "Shop")
    assert count == 1
    r = await firebase.query(params, '{"collection": "orders"}')
    assert r.count == 2 and "zzz" not in str(r.rows) and HIDDEN in str(r.rows)
    change = json.dumps({"collection": "orders", "filter": [["state", "==", "open"]], "set": {"state": "paid"}})
    assert (await firebase.preview(params, change)).count == 2 and not google.done
    with pytest.raises(DbError, match="Nothing was changed"):
        await firebase.execute(params, change, 1)
    assert [d for d, _ in google.done] == ["rollback"]
    assert await firebase.execute(params, change, 2) == 2
    do, body = google.done[-1]
    assert do == "commit" and body["transaction"] == "t1" and len(body["writes"]) == 2
    assert body["writes"][0]["updateMask"] == {"fieldPaths": ["state"]} and body["writes"][0]["currentDocument"] == {"exists": True}
    for bad in ('{"collection": "orders/a"}', '{"collection": "orders/../x"}', "no", '{"collection": "orders", "delete": true}'):
        with pytest.raises(BadSql):
            await firebase.query(params, bad)


def test_connect_by_signing_in_and_change_documents_from_the_chat(cloud, google, monkeypatch):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    base = f"/workspaces/{ws}/projects/{pid}/database"
    ready: set[str] = set()
    signed_in: dict = {}

    async def connected(who):
        return signed_in

    monkeypatch.setattr(connections, "available", lambda app: app in ready)
    monkeypatch.setattr(connections, "connected", connected)
    assert client.post(f"{base}/hosted", json={"service": "firebase"}).json()["error"]["code"] == "not_available"
    ready.add("firebase")
    assert {s["name"]: s["available"] for s in client.get(base).json()["services"]} == {"supabase": False, "firebase": True}
    first = client.post(f"{base}/hosted", json={"service": "firebase"}).json()
    assert set(first) == {"connect"} and "firebase" in first["connect"]
    signed_in["firebase"] = ("ann@example.test",)
    pick = client.post(f"{base}/hosted", json={"service": "firebase"}).json()  # two projects: never a guess
    assert pick["choices"] == [{"id": "shop-1", "name": "Shop"}, {"id": "blog-1", "name": "blog-1"}]
    pick = client.post(f"{base}/hosted", json={"service": "firebase", "project": "someone-elses"}).json()
    assert "choices" in pick and client.get(base).json()["database"] is None
    done = client.post(f"{base}/hosted", json={"service": "firebase", "project": "shop-1"}).json()
    assert done["database"]["engine"] == "Firestore" and done["tables"] == 1

    headers = {"X-Kohda-Workspace": ws}
    request = {"collection": "orders", "filter": [["state", "==", "open"]], "set": {"state": "paid"}}
    model.replies += [ai(call("db_change", {"request": request, "rows": 2, "summary": "Mark both open orders as paid"}, "c1")),
                      ai(text="Done.")]
    chat = client.post("/ask", json={"text": "Mark them paid", "projectId": pid}, headers=headers).json()
    assert ["Rows", "2"] in chat["pending"][0]["fields"] and "paid" in str(chat["pending"][0]["fields"]) and not google.done
    client.post(f"/threads/{chat['id']}/confirm", headers=headers, json={})
    assert [d for d, _ in google.done] == ["commit"]
    assert client.get(base).json()["changes"][0]["rows"] == 2


def test_a_read_is_not_a_change():
    args = {"request": {"collection": "orders", "filter": {}}, "rows": 2}
    assert "not a read" in (databases.problem(args, "mongodb") or "")
    assert databases.problem({**args, "request": {**args["request"], "delete": True}}, "mongodb") is None
