"""Connecting an app's database without asking for anything: a coding task adds Kohda's data route to the app (with "Add
the chatbot", or on its own), and once that is live Kohda finds it, checks it is locked, and connects.

building (the task) → waiting (merged, not live yet) → connected. off: the owner disconnected it, or it can't be done."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import timedelta
from typing import Any

from kohda.cloud.models import now
from kohda.core.config import settings
from kohda.database import bridge
from kohda.database import chat as databases
from kohda.database.connect import DbError
from kohda.database.engines import FILES
from kohda.database.repository import DataLink

log = logging.getLogger(__name__)
TITLE = "Connect Kohda to the app's data"
PATH = "/api/kohda-panel/data"
RUNNING = ("planning", "plan_ready", "building", "ready")
AGAIN = timedelta(seconds=20)  # between two tries by themselves
_MARK = re.compile(r"\[\[kohda-data:([\w-]+)\]\]")
_ROUTE = re.compile(r"Kohda data:\s*`?(/[\w./-]+|none)", re.IGNORECASE)
_WHY = re.compile(r"Kohda data:\s*`?none`?\s*[(:,-]?\s*([^\n)]{3,200})", re.IGNORECASE)
_ADDRESS = re.compile(r"(?:App|API) address:\s*`?(https?://[^\s)>\]`'\"]+)", re.IGNORECASE)
_DEPLOY = re.compile(r"-[a-z0-9]{9}-[\w-]+\.vercel\.app$")  # one deploy's own address: often behind Vercel's sign-in

ADAPTERS = """Examples of `transaction`, to adapt to the connection the app ALREADY has (never open a second pool or read a new setting):

pg:        async (work) => { const c = await pool.connect(); try { await c.query("begin");
             await work(async (sql) => { const r = await c.query({ text: sql, rowMode: "array" });
               return { rows: r.rows, columns: (r.fields || []).map((f) => f.name), count: r.rowCount }; });
             await c.query("commit"); } catch (e) { await c.query("rollback").catch(() => {}); throw e; } finally { c.release(); } }
postgres.js: (work) => sql.begin((tx) => work(async (text) => { const r = await tx.unsafe(text); return { rows: [...r], columns: (r.columns || []).map((c) => c.name), count: r.count }; }))
Prisma:    (work) => prisma.$transaction((tx) => work(async (sql, want) => want === "rows" ? { rows: await tx.$queryRawUnsafe(sql) }
             : { rows: [], count: await tx.$executeRawUnsafe(sql) }), { timeout: 25000, maxWait: 8000 })
Drizzle:   db.transaction with tx.execute(sql.raw(text)), then map the driver's own result as above. Knex/TypeORM/Sequelize: their
           transaction and raw query the same way. A driver with no interactive transactions (neon-http, a REST client) can't be
           used: use the same package's pooled or websocket client with the app's existing database address.
mysql2:    like pg with pool.getConnection(), c.beginTransaction(), c.commit(), c.rollback(), and c.query({ sql, rowsAsArray: true }) →
             [r, f]: { rows: Array.isArray(r) ? r : [], columns: (f || []).map((x) => x.name), count: r.affectedRows }
SQLAlchemy: def transaction(work):
                with engine.begin() as conn:
                    def run(sql, want):
                        r = conn.execution_options(no_parameters=True).exec_driver_sql(sql)
                        return (list(r.keys()), [list(x) for x in r.fetchall()], r.rowcount) if r.returns_rows else ([], [], r.rowcount)
                    work(run)
            An async engine: async with engine.begin() as conn: await conn.run_sync(...) with the same body, and call kohda_data from there.
Django:    with transaction.atomic(), connection.cursor() as cur: run does cur.execute(sql) (no params) and reads cur.description,
           cur.fetchall() when there is a description, cur.rowcount.
SQLite file (better-sqlite3, node:sqlite, Python's sqlite3, Drizzle or Prisma on them): the ONE place to open a second connection, to
           the same file, for this request only, so the app's own work never lands in Kohda's transaction:
             async (work) => { const c = new Database(db.name); try { c.pragma("busy_timeout = 5000"); c.pragma("foreign_keys = ON"); c.exec("begin");
               await work(async (sql) => { const s = c.prepare(sql); if (!s.reader) { s.run(); return { rows: [] }; }
                 return { rows: s.raw().all(), columns: s.columns().map((x) => x.name) }; });
               c.exec("commit"); } catch (e) { if (c.inTransaction) c.exec("rollback"); throw e; } finally { c.close(); } }
             Python: c = sqlite3.connect(path, isolation_level=None, timeout=5); execute("pragma foreign_keys = on"), "begin", then work, "commit" or "rollback", close.
           libSQL / Turso: const t = await client.transaction("write"); run = t.execute(sql) → { rows: r.rows.map((x) => Array.from(x)), columns: r.columns };
             t.commit() / t.rollback() / t.close(). Cloudflare D1 has no such transactions: it can't be used.
mssql:     const t = new sql.Transaction(pool); await t.begin(); run: const r = await new sql.Request(t).query(text); return { rows: r.recordset || [],
             columns: Object.keys((r.recordset && r.recordset.columns) || {}) }; await t.commit(), or on an error t.rollback() (it may be rolled back already).
MongoDB and Firestore need no `transaction`: pass the connected client, as the file's last comment says. Mongoose: client =
           mongoose.connection.getClient(), db = mongoose.connection.db, ObjectId = mongoose.Types.ObjectId. Motor: client.delegate and
           client.delegate[name] are pymongo's own; an AsyncMongoClient: make one MongoClient from the setting the app already reads.
           Firestore: only with firebase-admin (or google-cloud-firestore) on the server."""


def section(app: str) -> str:
    """What the coding task is told. [[kohda-data:…]] becomes the files when the request goes to the AI (expand)."""
    return f"""Kohda's data route: lets the owner ask the assistant about the app's live data, through the app's own database
connection. The person asking doesn't know what a connection string is: never ask for one.

Do this when the app has a server of its own (API routes and server functions count) that talks to PostgreSQL, MySQL,
MariaDB, SQLite, SQL Server, MongoDB or Firestore, whatever library it uses. A server that only reaches Supabase through
supabase-js counts as no server here. Otherwise skip it and say so in the last line: "none: the app uses Supabase from its
pages", "none: the app uses Firebase from its pages", or the reason. With more than one database, take the main one.

a. Add Kohda's file to the server's code, where its other helpers are: kohda-data.js (named .ts in a TypeScript app) or
   kohda_data.py, in the version for the app's kind of database. COPY IT EXACTLY: it is security code. Only its import/export lines may change to the app's module
   system. For Python, add `cryptography` to the requirements if it isn't there. For another language, write the same
   file in it, every check included, with that language's standard Ed25519.
b. Add one route, POST {PATH} (or beside the app's other API routes if that prefix can't work), that passes the JSON body
   and the engine to it, and sends back its status and body as JSON. No sign-in check on this route, since the file checks
   Kohda's signature: exempt it from the app's sign-in middleware (matchers, guards) and CSRF checks, and nothing else.
   On Next.js: export const runtime = "nodejs", dynamic = "force-dynamic", maxDuration = 30.
c. For an SQL database, write its `transaction` with the app's own database client. It must run everything on ONE connection in ONE
   transaction, commit when work returns, and roll back and throw again when work throws.
d. The plan and the summary must say in plain words: "Once this is live, this workspace's owner and admins can ask Kohda
   about the app's data, and change it after they press Confirm. Nobody else can. It can be switched off in Kohda."

{ADAPTERS}

[[kohda-data:{app}]]

End the summary with these lines too:
App address: <the address people open the app at in production, or "unknown">
API address: <only when the server is on another address in production: that address>
Kohda data: <{PATH}, the path you had to use instead, or "none" and why in a few plain words>"""


def expand(details: str) -> str:
    """The request as the AI gets it: the marker becomes the files, with this app's public key in them."""
    what = {"sql": "SQL databases", "docs": "MongoDB and Firestore"}

    def files(m: re.Match) -> str:
        return "\n\n".join(f"----- {name}, for {what[kind]} -----\n{bridge.app_file(name, m[1], kind)}\n----- end of {name} -----"
                           for name, kind in FILES)

    return _MARK.sub(files, details)


def request(app: str) -> str:
    return ("Add Kohda's data route to this app. Nothing else in the app changes, and it needs no new setting or environment "
            "variable. Work everything out from the repo and ask the person nothing. If the app has a Kohda data route from "
            "before, replace it.\n\n" + section(app))


async def begin(project_id: str, task_id: str, user_id: str) -> None:
    """The task that adds the route has started."""
    repo = databases.repo()
    if repo and not await repo.get(project_id):
        await repo.save_link(DataLink(project_id, task_id=task_id, user_id=user_id, state="building"))


async def installed(task: Any) -> bool:
    """A merged task that added the route: from now on Kohda looks for it. True when it did."""
    repo = databases.repo()
    link = await repo.link(task.project_id) if repo else None
    if not repo or not link or link.task_id != task.id:
        return False
    summary = task.summary or ""
    found = _ROUTE.search(summary)
    if found and found[1].lower() == "none":
        why = _WHY.search(summary)
        link.state = "off"
        link.error = "This app's data can't be connected automatically" + (f": {why[1].strip().rstrip('.')}." if why else ".")
    else:
        link.state, link.error = "waiting", ""
        link.path = found[1].rstrip("/") if found else PATH
        link.addresses = [m[1] for m in _ADDRESS.finditer(summary)]
    await repo.save_link(link)
    return link.state == "waiting"


async def _places(link: DataLink) -> list[str]:
    """Where the app may be: what the task found, the chatbot's allowed addresses, and GitHub's latest deploys."""
    from kohda.coding import github
    from kohda.coding import service as desk
    from kohda.panel import service as panels
    from kohda.projects import service as projects

    found = list(link.addresses)
    panel = await panels.repo().panel(link.project_id)
    found += panel.origins if panel else []
    project = await projects.repo().project_by_id(link.project_id)  # type: ignore[union-attr]
    if project and link.user_id:
        for full, _ in project.repos:
            try:
                async with asyncio.timeout(8):
                    found += await github.app_addresses(desk.caller_for(project.workspace_id, link.user_id), full)
            except Exception as e:  # GitHub is only one way to find it
                log.info("no addresses from GitHub for %s: %s", full, type(e).__name__)
    out = list(dict.fromkeys(o for o in (panels.origin_of(a) for a in found) if o))
    return sorted(out, key=lambda o: bool(_DEPLOY.search(o)))[:8]


async def try_connect(project_id: str, *, now_please: bool = False) -> bool:
    """Look for the app's route and connect. By itself at most every 20 seconds, and only while waiting for it."""
    repo = databases.repo()
    link = await repo.link(project_id) if repo else None
    if not repo or not link or not link.path or (await repo.get(project_id) and not now_please):
        return False
    if not now_please and (link.state != "waiting" or (link.tried_at and now() - link.tried_at < AGAIN)):
        return False
    link.tried_at = now()
    await repo.save_link(link)
    from kohda.panel import service as panels

    panel = await panels.repo().panel(project_id)
    places = await _places(link)
    if not panel or not places:
        link.error = "Kohda doesn't know the app's web address yet. Add it below."
        await repo.save_link(link)
        return False

    async def one(place: str) -> tuple[dict, int] | DbError:
        try:
            async with asyncio.timeout(35):
                return await bridge.connect(place + link.path, panel.public_id)
        except DbError as e:
            return e
        except TimeoutError:
            return DbError(f"{place} took too long to answer.")
        except Exception:
            log.exception("couldn't try %s", place)
            return DbError(f"{place} couldn't be tried.")

    answers = await asyncio.gather(*(one(p) for p in places))
    current = await repo.link(project_id)
    if not current or current.updated_at != link.updated_at or current.task_id != link.task_id:
        return False  # disconnected, or set up again, in the meantime
    good = next((a for a in answers if isinstance(a, tuple)), None)
    if good:
        before = await repo.get(project_id)
        await repo.save(project_id, good[0], before.allow_changes if before else True, link.user_id)
        link.state, link.error = "connected", ""
    else:
        # something of Kohda's that answered wrongly says more than an address with nothing there
        errors = [a for a in answers if isinstance(a, DbError)]
        link.error = str(next((e for e in errors if not isinstance(e, bridge.NotThere)), errors[0]))[:500]
    await repo.save_link(link)
    return bool(good)


_looking: dict[str, asyncio.Task] = {}


def look(project_id: str) -> None:
    """try_connect without making the page wait for it."""
    if project_id not in _looking:
        job = _looking[project_id] = asyncio.create_task(try_connect(project_id))

        def done(t: asyncio.Task) -> None:
            _looking.pop(project_id, None)
            if not t.cancelled() and t.exception():
                log.error("couldn't look for the app's data route", exc_info=t.exception())

        job.add_done_callback(done)


def available() -> bool:
    return bool(settings().token_key and databases.repo())
