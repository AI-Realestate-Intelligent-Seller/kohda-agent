"""An app's database through the app's own server: no connection string, and any host. The app holds one file from
app_files/ and a route that runs it with the app's own connection. Kohda signs each request with a key only it has
(Ed25519, one per app); the app holds the public half, so nothing has to be set up there.

The app checks the signature, the time and the rules itself, and does everything in one transaction. Kohda checks the
rules again, hides secret columns again, and never follows a redirect."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from kohda.core.config import settings
from kohda.database.connect import (
    MAX_ROWS,
    SAMPLE,
    DbError,
    Result,
    Table,
    _addresses,
    _local,
    rows_text,
)
from kohda.database.engines import DOCS, FILES, LABELS
from kohda.database.sql import BadSql, is_secret, mask, statement

MAX_ANSWER = 6_000_000


class NotThere(DbError):
    """The app didn't answer as Kohda's route does: not live yet, another address, or something in front of it."""


def _key(app: str) -> Ed25519PrivateKey:
    root = settings().token_key
    if not root:
        raise DbError("KOHDA_TOKEN_KEY isn't set on this Kohda, so it can't sign requests to the app.")
    return Ed25519PrivateKey.from_private_bytes(hmac.new(root.encode(), f"kohda-data:{app}".encode(), hashlib.sha256).digest())


def app_file(name: str, app: str, kind: str = "sql") -> str:
    public = _key(app).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return FILES[(name, kind)].replace("__KOHDA_APP__", app).replace("__KOHDA_KEY__", base64.b64encode(public).decode())


def signed(app: str, op: str, *, at: float | None = None, **more: Any) -> dict[str, str]:
    payload = json.dumps({"app": app, "at": int(at if at is not None else time.time()), "id": secrets.token_urlsafe(18), "op": op, **more})
    return {"payload": payload, "signature": base64.b64encode(_key(app).sign(payload.encode())).decode()}


async def _post(url: str, body: dict[str, str], seconds: float) -> tuple[int, dict]:
    """The app's (status, answer). Connects to the address that was checked, so the name can't change in between."""
    u = urlsplit(url)
    host = u.hostname or ""
    if u.scheme != "https" and not (_local() and u.scheme == "http"):
        raise NotThere("The app's address must start with https://")
    port = u.port or (443 if u.scheme == "https" else 80)
    ip = (await _addresses(host, port))[0]
    target = httpx.URL(url).copy_with(host=ip)
    sent = False
    try:
        async with (httpx.AsyncClient(timeout=httpx.Timeout(seconds, connect=6), follow_redirects=False, trust_env=False) as client,
                    client.stream("POST", target, json=body, extensions={"sni_hostname": host}, headers={
                        "Host": u.netloc.rpartition("@")[2], "Accept": "application/json", "User-Agent": "Kohda-Data"}) as res):
            sent = True
            raw = b""
            async for part in res.aiter_bytes():
                raw += part
                if len(raw) > MAX_ANSWER:
                    raise DbError("The app's answer is too big. Ask for fewer columns or rows.", cut_off=True)
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        raise NotThere(f"{host} didn't answer.") from e
    except httpx.HTTPError as e:
        raise DbError("The app took too long to answer." if isinstance(e, httpx.TimeoutException) and not sent
                      else "The connection to the app dropped.", cut_off=True) from e
    try:
        answer = json.loads(raw)
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or not isinstance(answer.get("ok"), bool):
        why = (f"{host} sends visitors to another address" if 300 <= res.status_code < 400 else
               f"{host} is there, but Kohda's data route isn't live on it yet" if res.status_code in (404, 405) else
               f"{host} asks for a sign-in before Kohda's data route" if res.status_code in (401, 403) else
               f"{host} answered with an error (HTTP {res.status_code})")
        # 5xx from the host in front of the app: a change may have gone through before it gave up
        raise NotThere(why + ".", cut_off=res.status_code >= 500)
    return res.status_code, answer


async def _ask(params: dict[str, Any], op: str, seconds: float = 30.0, **more: Any) -> dict:
    _, answer = await _post(params["url"], signed(params["app"], op, **more), seconds)
    if answer["ok"]:
        return answer
    code, said = answer.get("code"), str(answer.get("message") or "")[:600]
    if code == "refused":
        raise BadSql(said)
    if code == "database":
        raise DbError(f"The database refused: {said}")
    if code == "signature":
        raise DbError(f"The app didn't accept Kohda's signature: {said} An owner can press Connect automatically again.")
    raise DbError(f"The app couldn't do it: {said}", cut_off=code in ("unsure", "error", "not_undone"))


async def connect(url: str, app: str) -> tuple[dict[str, Any], int]:
    """Try the app's route. First that it is locked: a wrong signature and an old request must both be refused. Then a
    real read, which also proves the route rolls back. Gives (what to connect with, how many tables)."""
    wrong = signed(app, "tables")
    wrong["signature"] = base64.b64encode(secrets.token_bytes(64)).decode()
    for body in (wrong, signed(app, "tables", at=time.time() - 3600)):
        _, answer = await _post(url, body, 8)
        if answer["ok"] or answer.get("code") != "signature":
            raise DbError("The app's data route doesn't check who is asking, so Kohda won't use it. Set it up again.")
    params: dict[str, Any] = {"via": "app", "url": url, "app": app}
    got = await _ask(params, "tables", 20)
    engine = got.get("engine")
    if engine not in LABELS:
        raise DbError(f"The app uses a database Kohda can't use yet. It can use {', '.join(LABELS.values())}.")
    u = urlsplit(url)
    params |= {"engine": engine, "host": u.hostname, "port": u.port or 443, "dbname": str(got.get("database") or "database")[:100], "user": ""}
    return params, len(read_tables(got.get("columns") or []))


def read_tables(rows_: list, name: str | None = None) -> list[Table]:
    """[[schema, table, rows, column, type, nullable, default, key, references, allowed values]] → tables (all, or the named one)."""
    out: dict[tuple[str, str], Table] = {}
    for schema, table, rows, column, kind, nullable, default, key, target, values in rows_:
        t = out.setdefault((schema, table), Table(schema or "public", str(table), int(float(rows if rows is not None else -1))))
        t.columns.append({"name": str(column), "type": str(kind), "nullable": bool(nullable), "default": default and str(default),
                          "key": bool(key), "references": target, "values": [str(v) for v in values] if isinstance(values, list) else None})
    want = (name or "").lower()
    return [t for t in out.values() if not want or want in (t.name.lower(), t.full.lower(), f"{t.schema}.{t.name}".lower())]


async def tables(params: dict[str, Any], name: str | None = None) -> list[Table]:
    return read_tables((await _ask(params, "tables")).get("columns") or [], name)


def writes(text: str) -> bool:
    """Whether a documents request is a change. Its details are checked by the app (app_files/docs)."""
    try:
        r = json.loads(text)
    except (ValueError, RecursionError):
        raise BadSql("The request isn't JSON.") from None
    if not isinstance(r, dict) or not isinstance(r.get("collection"), str):
        raise BadSql('The request is a JSON object with a "collection".')
    return any(k in r for k in ("set", "unset", "inc", "push", "pull", "delete", "insert"))


def clean(engine: str, sql: str, kind: str) -> str:
    if engine in DOCS:
        if writes(sql) != (kind == "write"):
            raise BadSql("db_query only reads. For a change: db_preview, then db_change." if kind == "read" else "That is a read, not a change.")
        return sql
    got, sql = statement(sql)
    if got != kind:
        raise BadSql("db_query only reads. For a change: db_preview, then db_change." if kind == "read" else
                     "A change is one INSERT, UPDATE or DELETE.")
    sql = re.sub(r"^(\s*(--[^\n]*(\n|$)|/\*.*?\*/))+", "", sql, flags=re.DOTALL).strip()  # the app wants the first word first
    if ";" in sql:
        raise BadSql("No ; may be in the statement, not even inside text (write it as chr(59), or char(59) on MySQL, SQLite and SQL Server).")
    return sql


def _result(got: dict, most: int) -> Result:
    columns = [str(c) for c in got.get("columns") or []]
    rows = [[mask(v, i < len(columns) and is_secret(columns[i])) for i, v in enumerate(r)] for r in (got.get("rows") or [])[:most]]
    return hide(Result(columns, rows, int(got.get("count") or 0), bool(got.get("more"))), bool(got.get("hidden")))


def hide(r: Result, hidden: bool) -> Result:
    """Says why the text is missing, for the model."""
    if hidden and r.rows:
        r.columns = [*r.columns, "(text is hidden: the request names a secret-looking field; leave it out)"]
    return r


async def query(params: dict[str, Any], sql: str) -> Result:
    return _result(await _ask(params, "query", sql=clean(params["engine"], sql, "read")), MAX_ROWS)


async def preview(params: dict[str, Any], sql: str) -> Result:
    return _result(await _ask(params, "preview", sql=clean(params["engine"], sql, "write")), SAMPLE)


async def execute(params: dict[str, Any], sql: str, expected: int) -> int:
    got = await _ask(params, "change", sql=clean(params["engine"], sql, "write"), rows=expected)
    count = int(got.get("count") or 0)
    if got.get("changed") is not True:
        raise DbError(f"It would now change {rows_text(count)}, not the {expected} on the Confirm card. Nothing was changed: "
                      "preview it again.")
    return count
