"""Approve puts a task's migrations live: tried before the merge, run after it, and never one that removes something."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

from kohda.cloud import migrate
from kohda.coding import github, migrations
from kohda.coding.models import Task
from kohda.core.errors import KohdaError

F = migrations.FOLDER
ADDS = "-- drop table x\nalter table cloud.t add column if not exists a int; create table cloud.n (id int references cloud.t (id) on delete cascade);"


@pytest.mark.parametrize("sql", [
    ADDS, "alter table cloud.t drop constraint c; drop index if exists cloud.i; alter table cloud.t alter column a drop not null;",
    "alter type cloud.kind add value 'x';", "insert into cloud.t (a) values ('rename to; commit; truncate');",
    "do $$ begin execute format('alter table cloud.t drop constraint %I', 'c'); end $$;"])
def test_additions_may_run(sql):
    assert migrations.problem(sql) is None


def test_kohdas_own_migrations_so_far():
    refused = [f.stem for f in migrate.pending_files() if f.stem <= "0031" and migrations.problem(f.read_text(encoding="utf-8"))]
    assert refused == ["0005_connection_apps"]  # it deleted rows


@pytest.mark.parametrize("sql", [
    "drop table cloud.t;", "alter table cloud.t drop a;", "alter table cloud.t add b int, drop column a;", "truncate cloud.t;",
    "delete from cloud.t;", "alter table cloud.t rename to u;", "alter table cloud.t alter a type text;", "drop schema cloud cascade;",
    "alter table cloud.t alter column a set not null;", "alter table cloud.t disable row level security;", "select 1; commit; select 2",
    "begin; select 1; end;", "do $$ begin execute 'drop table cloud.t'; end $$;", "do $$ begin delete from cloud.t; end $$;"])
def test_anything_that_removes_or_ends_the_trial_is_refused(sql):
    assert migrations.problem(sql)


class Pool:
    """Remembers what would have been run and whether it was kept."""

    def __init__(self, done=(), fails: str = ""):
        self.done, self.fails, self.trials, self.kept = set(done), fails, 0, []

    @asynccontextmanager
    async def connection(self):
        pool, ran = self, []

        class Conn:
            async def execute(self, sql, args=None):
                if pool.fails and pool.fails in sql:
                    raise RuntimeError('relation "cloud.t" does not exist\nLINE 1')
                ran.append(args[0] if args else sql)
                rows = [{"version": v, "t": "x"} for v in sorted(pool.done)] or [{"t": None}]

                async def one():
                    return rows[0]

                async def every():
                    return rows
                return SimpleNamespace(fetchone=one, fetchall=every)

            @asynccontextmanager
            async def transaction(self, force_rollback=False):
                yield
                if force_rollback:
                    pool.trials += 1
                else:
                    pool.kept += [x for x in ran if x.startswith("00")]
        yield Conn()


@pytest.fixture
def own(monkeypatch):
    """A finished task on Kohda's own code whose branch has these files."""
    s = migrations.settings()
    project = SimpleNamespace(name="Kohda (its own code)", repo_full_name=s.self_repo)
    branch = {f"{F}/0001_a.sql": "select 1", f"{F}/0002_b.sql": ADDS, f"{F}/README.md": ""}

    async def folder(caller, repo, path, ref):
        assert (repo, path, ref) == (s.self_repo, F, "sha1")
        return list(branch)

    async def file(caller, repo, path, ref):
        return branch[path]

    monkeypatch.setattr(github, "folder", folder)
    monkeypatch.setattr(github, "file", file)
    task = Task(id="cod_1", workspace_id="w", project_id="p", number=1, title="T", details="", branch="b", base_branch=s.self_branch,
                created_by="u", created_at=None, updated_at=None, status="ready", head_sha="sha1", files=[{"path": f"{F}/0002_b.sql", "status": "added"}])
    yield task, project, branch
    migrations.use(None)


@pytest.mark.anyio
async def test_tried_then_run_once_merged(own):
    task, project, _ = own
    migrations.use(pool := Pool({"0001_a"}))
    todo = await migrations.waiting(task, project, None)
    assert [n for n, _ in todo] == ["0002_b"] and pool.trials == 1 and pool.kept == []
    assert migrations.note(task, project) == "Approve also updates Kohda's database (0002_b)."
    task.status = "merged"
    task.note("", await migrations.put_live(task, todo))
    assert pool.kept == ["0002_b"] and migrations.note(task, project) == "Kohda's database is updated: 0002_b"


@pytest.mark.anyio
async def test_a_bad_migration_stops_approve(own):
    task, project, branch = own
    migrations.use(Pool({"0001_a"}, fails="add column"))
    with pytest.raises(KohdaError, match='Nothing was merged. The database refused .*relation "cloud.t" does not exist.'):
        await migrations.waiting(task, project, None)
    branch[f"{F}/0002_b.sql"] = "drop table cloud.t"
    migrations.use(pool := Pool({"0001_a"}))
    with pytest.raises(KohdaError, match="Nothing was merged. Approve can't run"):
        await migrations.waiting(task, project, None)
    task.files = [{"path": f"{F}/0001_a.sql", "status": "changed"}]
    with pytest.raises(KohdaError, match="already run"):
        await migrations.waiting(task, project, None)
    assert pool.trials == 0 and pool.kept == []


@pytest.mark.anyio
async def test_a_failure_after_the_merge_says_what_to_do(own):
    task, _, _ = own
    migrations.use(Pool({"0001_a"}, fails="add column"))
    assert "Run `uv run kohda-cloud migrate`" in await migrations.put_live(task, [("0002_b", ADDS)])


@pytest.mark.anyio
async def test_other_apps_are_only_told(own):
    task, _, _ = own
    migrations.use(pool := Pool())
    theirs = SimpleNamespace(name="todo", repo_full_name="acme/todo")
    assert await migrations.waiting(task, theirs, None) == [] and pool.trials == 0
    assert "run them yourself" in migrations.note(task, theirs)
    task.files = [{"path": "src/app.py", "status": "added"}]
    assert migrations.note(task, theirs) == ""
    task.files, task.base_branch = [{"path": f"{F}/0002_b.sql", "status": "added"}], "dev"  # not the code that runs
    own_project = own[1]
    assert await migrations.waiting(task, own_project, None) == []


@pytest.mark.skipif(not os.environ.get("KOHDA_CLOUD_TEST_DATABASE_URL"), reason="needs an isolated Postgres")
@pytest.mark.anyio
async def test_on_a_real_postgres(own):
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    task, project, branch = own
    name = f"zz_{uuid4().hex[:8]}"
    async with AsyncConnectionPool(os.environ["KOHDA_CLOUD_TEST_DATABASE_URL"], open=False, min_size=1, max_size=2, kwargs={
            "autocommit": True, "prepare_threshold": None, "row_factory": dict_row, "options": "-c search_path=kohda,public"}) as pool:
        async with pool.connection() as conn:
            await migrate.migrate(conn)

        async def there():
            async with pool.connection() as conn:
                row = await (await conn.execute("select to_regclass(%s) as t, exists (select 1 from cloud.schema_migrations where version = %s) as v",
                                                (f"cloud.{name}", f"9999_{name}"))).fetchone()
                return bool(row["t"]), row["v"]

        branch.clear()
        branch[f"{F}/9999_{name}.sql"] = f"create table cloud.{name} (id int);\ninsert into cloud.{name} values (1);"
        task.files = [{"path": f"{F}/9999_{name}.sql", "status": "added"}]
        migrations.use(pool)
        todo = await migrations.waiting(task, project, None)
        assert todo and await there() == (False, False)  # the trial left nothing behind
        assert (await migrations.put_live(task, todo)).startswith(migrations.DONE) and await there() == (True, True)
        assert await migrations.waiting(task, project, None) == []  # nothing left
        async with pool.connection() as conn:
            await conn.execute(f"drop table cloud.{name}")
            await conn.execute("delete from cloud.schema_migrations where version = %s", (f"9999_{name}",))
