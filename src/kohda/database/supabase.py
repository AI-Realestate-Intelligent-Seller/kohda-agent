"""An app whose data is in Supabase and that has no server of its own: through Supabase's Management API, as the owner who
signed in to Supabase (cloud/connections.py). One statement per question. A read runs as Supabase's read-only user. A
change runs in a DO block that raises an error unless it touches exactly the confirmed number of rows; a preview always
raises. An error undoes the whole statement, so nothing depends on how the API handles transactions."""

from __future__ import annotations

import re
import secrets
from typing import Any

import httpx

from kohda.cloud import connections
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError
from kohda.database.bridge import clean, hide, read_tables
from kohda.database.connect import MAX_ROWS, DbError, Result, Table, rows_text
from kohda.database.engines import sql_rules

API = "https://api.supabase.com/v1"
_COUNT = re.compile(r"kohda:(\d+)")
_INSIDE = ("storage", "realtime", "vault", "extensions", "graphql", "graphql_public", "pgsodium", "net", "cron", "supabase_functions",
           "supabase_migrations", "pgbouncer", "_realtime", "_analytics")


def as_owner(params: dict[str, Any]) -> Caller:
    return Caller(id=params["owner"], name="", email="", role="member", headers={}, channel="web")


async def call(who: Caller, method: str, path: str, body: dict | None = None) -> Any:
    for attempt in (1, 2):
        try:
            token = await connections.access_token(who, "supabase", force_refresh=attempt == 2)
        except KohdaError as e:
            raise DbError(f"{e.message} An owner can do that on the project's page, under Database.") from None
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8)) as http:
                res = await http.request(method, API + path, json=body, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as e:
            raise DbError("Supabase didn't answer.", cut_off=not isinstance(e, httpx.ConnectError | httpx.ConnectTimeout)) from None
        if res.status_code != 401 or attempt == 2:
            break
    try:
        got = res.json()
    except ValueError:
        got = None
    if res.status_code < 300:
        return got
    said = str(got.get("message") if isinstance(got, dict) else "")[:600]
    if res.status_code == 401:
        raise DbError("Supabase no longer accepts this connection. An owner can connect Supabase again under Database.")
    if res.status_code == 403:
        raise DbError("The Supabase account that is connected may not use this project's database.")
    if res.status_code == 429:
        raise DbError("Supabase says too many requests. Wait a minute.")
    raise DbError(f"The database refused: {said}" if said else f"Supabase answered with an error (HTTP {res.status_code}).",
                  cut_off=not said)


async def projects(who: Caller) -> list[dict[str, str]]:
    found = await call(who, "GET", "/projects") or []
    return [{"id": str(p.get("ref") or p.get("id")), "name": str(p.get("name") or "")} for p in found]


async def _run(params: dict[str, Any], sql: str, read: bool) -> list[dict]:
    got = await call(as_owner(params), "POST", f"/projects/{params['ref']}/database/query",
                     {"query": sql, "read_only": read, "disable_statement_timeout": False})
    return got if isinstance(got, list) else []


async def connect(owner: str, ref: str, name: str) -> tuple[dict[str, Any], int]:
    if not re.fullmatch(r"[a-z]{20}", ref):
        raise DbError("That isn't a Supabase project.")
    params = {"via": "supabase", "owner": owner, "ref": ref, "engine": "postgresql", "host": f"{ref}.supabase.co", "port": 443,
              "dbname": name or "postgres", "user": ""}
    return params, len(await tables(params))


async def tables(params: dict[str, Any], name: str | None = None) -> list[Table]:
    rows = await _run(params, sql_rules.TABLES["postgresql"], True)
    columns = ("s", "t", "n", "c", "k", "nullable", "def", "pk", "ref", "vals")
    return read_tables([[sql_rules._plain(r.get(c), False) for c in columns] for r in rows if r.get("s") not in _INSIDE], name)


async def query(params: dict[str, Any], sql: str) -> Result:
    sql = clean("postgresql", sql, "read")
    whole = re.match(r"\s*(explain|show)\b", sql, re.IGNORECASE)
    rows = await _run(params, sql if whole else f"select * from (\n{sql}\n) as kohda_q limit {MAX_ROWS + 1}", True)
    columns = list(rows[0]) if rows else []
    got = sql_rules._table(columns, [[r.get(c) for c in columns] for r in rows], MAX_ROWS, sql)
    return hide(Result(got["columns"], got["rows"], len(got["rows"]), len(rows) > MAX_ROWS), got["hidden"])


async def _counted(params: dict[str, Any], sql: str, expected: int) -> int:
    """How many rows it touches. Kept only when that is `expected`."""
    tag = f"k{secrets.token_hex(8)}"
    block = (f"do ${tag}$ declare n bigint; begin perform set_config('lock_timeout', '5s', true); execute ${tag}q${sql}\n${tag}q$; "
             "get diagnostics n = row_count; execute 'set constraints all immediate'; "
             f"if n <> {int(expected)} then raise exception 'kohda:%', n; end if; end ${tag}$")
    try:
        await _run(params, block, False)
    except DbError as e:
        found = _COUNT.search(str(e))
        if not found:
            raise
        return int(found[1])
    return expected


async def preview(params: dict[str, Any], sql: str) -> Result:
    return Result([], [], await _counted(params, clean("postgresql", sql, "write"), -1))


async def execute(params: dict[str, Any], sql: str, expected: int) -> int:
    count = await _counted(params, clean("postgresql", sql, "write"), expected)
    if count != expected:
        raise DbError(f"It would now change {rows_text(count)}, not the {expected} on the Confirm card. Nothing was changed: "
                      "preview it again.")
    return count
