"""Talking to an app's Postgres: where Kohda may connect, and one short transaction per question.

- Hosted Kohda connects to public addresses only (never its own network), always over TLS.
- Reads run in a READ ONLY transaction that is always rolled back. A preview runs the change and rolls it back. A change
  commits only when it touches exactly the number of rows the person confirmed.
- Every statement goes by the extended protocol, which takes one statement: nothing can ride along behind a ;
- 15 seconds per statement, 5 to wait for a lock, 200 rows."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import psycopg

from kohda.core.config import settings
from kohda.database.sql import BadSql, code, is_secret, mask, statement

MAX_ROWS = 200
SAMPLE = 20
WHOLE = 30.0  # seconds for one question, connecting included
_busy = asyncio.Semaphore(8)
_OPTIONS = re.compile(r"(endpoint|project)=[\w.-]+")  # how Neon names its endpoint for old clients
STRICT = ("require", "verify-ca", "verify-full")


class DbError(Exception):
    """A sentence for the person or for Kohda. Never holds the password. `cut_off`: the answer never came, so a change
    may or may not have been made."""

    def __init__(self, message: str, *, cut_off: bool = False):
        super().__init__(message)
        self.cut_off = cut_off


@dataclass
class Result:
    columns: list[str]
    rows: list[list[Any]]
    count: int
    truncated: bool = False


@dataclass
class Table:
    schema: str
    name: str
    rows: int  # the planner's estimate; -1 when it has none
    columns: list[dict] = field(default_factory=list)  # [{name, type, nullable, default, key, references, values}]

    @property
    def full(self) -> str:
        return self.name if self.schema == "public" else f"{self.schema}.{self.name}"


def _local() -> bool:
    return settings().env == "development"


def parse(secret_url: str) -> dict[str, Any]:
    """A postgres:// address, as the host's dashboard shows it → what to connect with. Only what's needed is kept."""
    text = secret_url.strip().strip("\"'")
    if not re.match(r"postgres(ql)?(\+\w+)?://", text, re.IGNORECASE):
        raise DbError("Paste the database's connection string. It starts with postgresql://")
    if re.search(r"\[?YOUR[-_ ]PASSWORD\]?", text, re.IGNORECASE):
        raise DbError("Put the real password in place of [YOUR-PASSWORD].")
    try:
        u = urlsplit(text)
        port = u.port or 5432
        host = u.hostname or ""
    except ValueError:
        raise DbError("That address can't be read. If the password has characters like # / ? or @, write them as %23 %2F "
                      "%3F %40.") from None
    query = {k: v[-1] for k, v in parse_qs(u.query).items()}
    out: dict[str, Any] = {"host": host, "port": port, "user": unquote(u.username or ""), "password": unquote(u.password or ""),
                           "dbname": unquote(u.path.lstrip("/"))}
    if u.fragment or not host or "," in u.netloc or "%" in host:
        raise DbError("That address can't be read. If the password has characters like # / ? or @, write them as %23 %2F "
                      "%3F %40.")
    for key, what in (("user", "user name"), ("password", "password"), ("dbname", "database name")):
        if not out[key]:
            raise DbError(f"The connection string has no {what}.")
    mode = query.get("sslmode", "")
    out["sslmode"] = mode if mode in STRICT else "prefer" if _local() else "require"
    if out["sslmode"] != "require" and out["sslmode"] in STRICT:
        out["sslrootcert"] = "system"
    if _OPTIONS.fullmatch(query.get("options", "")):
        out["options"] = query["options"]
    return out


async def _addresses(host: str, port: int) -> list[str]:
    """The host's addresses, checked now and then connected to as they are (a name can't change in between)."""
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise DbError(f"There's no server named {host}. Check the connection string.") from None
    ips = list(dict.fromkeys(str(x[4][0]).split("%")[0] for x in found))
    if not _local():
        for ip in ips:
            a = ipaddress.ip_address(ip)
            a = getattr(a, "ipv4_mapped", None) or a
            if not a.is_global or a.is_multicast:
                raise DbError(f"{host} is a private address: Kohda can only reach databases on the internet.")
    return ips


@asynccontextmanager
async def _connection(params: dict[str, Any]) -> AsyncIterator[psycopg.AsyncConnection]:
    ips = await _addresses(params["host"], params["port"])
    many = {**params, "host": ",".join([params["host"]] * len(ips)), "hostaddr": ",".join(ips),
            "port": ",".join([str(params["port"])] * len(ips))}
    try:
        conn = await psycopg.AsyncConnection.connect(**many, connect_timeout=8, application_name="kohda", autocommit=True,
                                                     prepare_threshold=None)
    except psycopg.Error as e:
        said = str(e).lower()
        if "password authentication" in said or "tenant or user not found" in said:
            raise DbError("The database refused the user name or password.") from None
        if "does not exist" in said:
            raise DbError(f"There's no database named {params['dbname']} on that server.") from None
        if "ssl" in said or "certificate" in said:
            raise DbError("A secure (TLS) connection to the database couldn't be made.") from None
        hint = (" On Supabase, use the Session pooler's connection string: the direct one only works over IPv6."
                if params["host"].startswith("db.") and params["host"].endswith(".supabase.co") else
                " If the database only allows some addresses, allow Kohda's.")
        raise DbError(f"The database at {params['host']} didn't answer.{hint}") from None
    try:
        yield conn
    finally:
        await conn.close()


def _said(e: psycopg.Error) -> str:
    d = e.diag
    if not d.message_primary:
        return "The connection to the database dropped."
    return "The database refused: " + " ".join(x for x in (d.message_primary, d.message_detail, d.message_hint) if x)


@asynccontextmanager
async def _work(params: dict[str, Any], *, read_only: bool) -> AsyncIterator[tuple[psycopg.AsyncConnection, psycopg.AsyncTransaction]]:
    try:
        async with _busy, asyncio.timeout(WHOLE), _connection(params) as conn, conn.transaction() as tx:
            if read_only:
                await conn.execute("set transaction read only")
            await conn.execute("set local statement_timeout = '15s'")
            await conn.execute("set local lock_timeout = '5s'")
            yield conn, tx
    except psycopg.Error as e:
        raise DbError(_said(e), cut_off=not e.diag.message_primary) from None
    except TimeoutError:
        raise DbError("The database took too long to answer.", cut_off=True) from None


def _plain(value: Any) -> Any:
    if isinstance(value, bytes | memoryview):
        raw = bytes(value)
        try:
            return raw.decode()  # a type psycopg doesn't know (an enum) comes as its text
        except UnicodeDecodeError:
            return f"({len(raw)} bytes)"
    return value


async def _shown(conn: psycopg.AsyncConnection, cur: psycopg.AsyncCursor, rows: list[tuple], sql: str) -> tuple[list[str], list[list[Any]]]:
    """The rows with secret columns hidden: by the name shown, and by the column it really comes from."""
    names = [c.name for c in cur.description or []]
    result = cur.pgresult
    origin = [(result.ftable(i), result.ftablecol(i)) for i in range(len(names))] if result else []
    real: dict[tuple[int, int], str] = {}
    oids = sorted({t for t, _ in origin if t})
    if oids:
        got = await conn.execute("select attrelid::int8, attnum::int, attname::text from pg_attribute where attrelid = any(%s::oid[])", (oids,))
        real = {(t, n): name for t, n, name in await got.fetchall()}
    about_secrets = any(is_secret(w) for w in re.findall(r"\w+", code(sql, names=True)))
    secret = [is_secret(name) or is_secret(real.get(origin[i], "") if origin else "")
              or bool(about_secrets and origin and not origin[i][0])  # worked out from a secret column
              for i, name in enumerate(names)]
    return names, [[mask(_plain(v), secret[i]) for i, v in enumerate(row)] for row in rows]


async def query(params: dict[str, Any], sql: str) -> Result:
    kind, sql = statement(sql)
    if kind != "read":
        raise BadSql("db_query only reads. For a change: db_preview, then db_change.")
    async with _work(params, read_only=True) as (conn, tx):
        if re.match(r"\s*(explain|show)\b", code(sql), re.IGNORECASE):
            cur = await conn.execute(sql, binary=True)
        else:  # asked for one row more than shown, so the database never sends a whole table
            cur = await conn.execute(f"select * from (\n{sql.replace('%', '%%')}\n) as kohda_q limit %s", (MAX_ROWS + 1,))  # type: ignore[arg-type]
        rows = await cur.fetchall()
        columns, shown = await _shown(conn, cur, rows[:MAX_ROWS], sql)
        out = Result(columns, shown, len(shown), len(rows) > MAX_ROWS)
        raise_rollback(tx)
    return out


def raise_rollback(tx: psycopg.AsyncTransaction) -> None:
    raise psycopg.Rollback(tx)


async def _change(conn: psycopg.AsyncConnection, sql: str) -> tuple[psycopg.AsyncCursor, int]:
    cur = await conn.execute(sql, binary=True)  # type: ignore[arg-type]
    await conn.execute("set constraints all immediate")  # what would only fail at commit fails now
    return cur, cur.rowcount


async def preview(params: dict[str, Any], sql: str) -> Result:
    kind, sql = statement(sql)
    if kind != "write":
        raise BadSql("A change is one INSERT, UPDATE or DELETE. For a read, use db_query.")
    async with _work(params, read_only=False) as (conn, tx):
        cur, count = await _change(conn, sql)
        rows = await cur.fetchmany(SAMPLE) if cur.description else []
        columns, shown = await _shown(conn, cur, rows, sql) if rows else ([], [])
        out = Result(columns, shown, count, count > len(shown))
        raise_rollback(tx)
    return out


async def execute(params: dict[str, Any], sql: str, expected: int) -> int:
    kind, sql = statement(sql)
    if kind != "write":
        raise BadSql("A change is one INSERT, UPDATE or DELETE.")
    count = -1
    async with _work(params, read_only=False) as (conn, tx):
        _, count = await _change(conn, sql)
        if count != expected:
            raise_rollback(tx)
    if count != expected:
        raise DbError(f"It would now change {rows_text(count)}, not the {expected} on the Confirm card. Nothing was changed: "
                      "preview it again.")
    return count


def rows_text(n: int) -> str:
    return f"{n:,} row{'' if n == 1 else 's'}"


_TABLES = """
select n.nspname::text, c.relname::text, c.reltuples::int8, a.attname::text, format_type(a.atttypid, a.atttypmod), not a.attnotnull,
       pg_get_expr(d.adbin, d.adrelid), coalesce(pk.found, false), fk.target,
       (select array_agg(e.enumlabel::text order by e.enumsortorder) from pg_enum e where e.enumtypid = a.atttypid)
from pg_class c
join pg_namespace n on n.oid = c.relnamespace
join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
left join pg_attrdef d on d.adrelid = c.oid and d.adnum = a.attnum
left join lateral (select true as found from pg_constraint k where k.conrelid = c.oid and k.contype = 'p' and a.attnum = any(k.conkey)) pk on true
left join lateral (select k.confrelid::regclass::text || '.' || f.attname as target from pg_constraint k
    join pg_attribute f on f.attrelid = k.confrelid and f.attnum = k.confkey[1]
    where k.conrelid = c.oid and k.contype = 'f' and k.conkey[1] = a.attnum and cardinality(k.conkey) = 1 limit 1) fk on true
where c.relkind in ('r', 'p', 'v', 'm', 'f') and not c.relispartition
  and n.nspname not in ('information_schema', 'pg_catalog') and n.nspname not like 'pg\\_%%'
  and has_schema_privilege(n.oid, 'usage') and has_table_privilege(c.oid, 'select')
  and (%s::text is null or lower(c.relname) = lower(%s) or lower(n.nspname || '.' || c.relname) = lower(%s))
order by (n.nspname <> 'public'), n.nspname, c.relname, a.attnum
limit 20000"""


async def tables(params: dict[str, Any], name: str | None = None) -> list[Table]:
    """The tables this login can read, with their columns, keys and allowed values."""
    out: dict[tuple[str, str], Table] = {}
    async with _work(params, read_only=True) as (conn, tx):
        cur = await conn.execute(_TABLES, (name, name, name))
        for schema, table, rows, column, kind, nullable, default, pk, target, values in await cur.fetchall():
            t = out.setdefault((schema, table), Table(schema, table, rows))
            t.columns.append({"name": column, "type": kind, "nullable": nullable, "default": default, "key": pk,
                              "references": target, "values": values})
        raise_rollback(tx)
    return list(out.values())
