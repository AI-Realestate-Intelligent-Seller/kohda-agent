"""Where projects live: Postgres (the `cloud` schema, migration 0006) or memory for tests and quick local runs.

Every read names the workspace or the project it belongs to, so one workspace never sees another's."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from kohda.cloud.models import new_id, now
from kohda.core.trace import traced_methods
from kohda.projects.models import (
    ACTIVE,
    Chunk,
    Edits,
    FileRow,
    Hit,
    Profile,
    Project,
    Run,
    Step,
    StoredProfile,
    fresh_steps,
)


class DuplicateProject(Exception):
    """This repo and branch is already a project in the workspace."""

    def __init__(self, project_id: str):
        super().__init__(project_id)
        self.project_id = project_id


@dataclass(frozen=True)
class AppConnect:
    """An approved connection the app's server hasn't picked up yet (cloud/routes/apps.py)."""

    workspace_id: str
    user_id: str
    name: str
    app_url: str
    challenge: str


class ProjectRepo(Protocol):
    async def create_project(self, workspace_id: str, user_id: str, name: str, repo_full_name: str, repo_id: int | None,
                             private: bool, branch: str) -> Project: ...
    async def app_project(self, workspace_id: str, user_id: str, name: str, app_url: str) -> Project: ...
    async def set_pack(self, project_id: str, pack_hash: str) -> None: ...
    async def add_connect(self, connect: AppConnect, code_hash: str, seconds: int) -> None: ...
    async def take_connect(self, code_hash: str) -> AppConnect | None: ...
    async def project(self, workspace_id: str, project_id: str) -> Project | None: ...
    async def project_by_id(self, project_id: str) -> Project | None: ...
    async def projects(self, workspace_id: str) -> list[Project]: ...
    async def find_project(self, workspace_id: str, repo_full_name: str, branch: str) -> Project | None: ...
    async def set_branch(self, project_id: str, branch: str) -> None: ...
    async def delete_project(self, workspace_id: str, project_id: str) -> bool: ...
    async def set_linked(self, project_id: str, linked: list[dict]) -> None: ...
    async def set_main(self, project_id: str, name: str, main: dict, linked: list[dict]) -> None: ...
    async def set_colours(self, project_id: str, colours: dict) -> None: ...
    async def add_run(self, project_id: str, user_id: str, branch: str) -> Run: ...
    async def run(self, project_id: str, run_id: str) -> Run | None: ...
    async def runs(self, project_id: str, limit: int) -> list[Run]: ...
    async def latest_runs(self, project_ids: list[str]) -> dict[str, Run]: ...
    async def save_run(self, run: Run) -> bool: ...
    async def heartbeat(self, run_id: str) -> None: ...
    async def run_status(self, run_id: str) -> str | None: ...
    async def interrupt_stale(self, seconds: int) -> int: ...
    async def add_profile(self, project_id: str, run_id: str | None, commit_sha: str | None, profile: Profile, edits: Edits) -> StoredProfile: ...
    async def profile(self, project_id: str, profile_id: str) -> StoredProfile | None: ...
    async def save_edits(self, project_id: str, profile_id: str, edits: Edits, user_id: str) -> None: ...
    async def approve(self, project_id: str, profile_id: str, user_id: str) -> None: ...
    async def replace_files(self, project_id: str, files: list[FileRow], chunks: list[Chunk]) -> None: ...
    async def stored_size(self, workspace_id: str, except_project: str | None) -> int: ...
    async def file(self, project_id: str, path: str) -> FileRow | None: ...
    async def paths(self, project_id: str) -> list[tuple[str, int]]: ...
    async def search(self, project_id: str, terms: list[str], limit: int) -> list[Hit]: ...
    async def link_thread(self, thread_id: str, project_id: str) -> None: ...
    async def thread_project(self, thread_id: str) -> str | None: ...


PROJECT_COLUMNS = ("id, workspace_id, name, repo_full_name, repo_id, private, branch, latest_profile_id, approved_profile_id,"
                   " created_by, created_at, updated_at, linked, colours, kind, app_url, pack_hash, pack_at")
RUN_COLUMNS = ("id, project_id, started_by, branch, commit_sha, status, steps, stats, cost_usd, input_tokens, output_tokens,"
               " model_calls, error, created_at, finished_at")
PROFILE_COLUMNS = "id, project_id, run_id, commit_sha, profile, edits, created_at, edited_at, approved_by, approved_at"


def _project(row: dict) -> Project:
    return Project(id=row["id"], workspace_id=row["workspace_id"], name=row["name"], repo_full_name=row["repo_full_name"],
                   repo_id=row["repo_id"], private=row["private"], branch=row["branch"],
                   latest_profile_id=row["latest_profile_id"], approved_profile_id=row["approved_profile_id"],
                   created_by=row["created_by"], created_at=row["created_at"], updated_at=row["updated_at"],
                   linked=list(row.get("linked") or []), colours=row.get("colours"), kind=row["kind"], app_url=row["app_url"],
                   pack_hash=row["pack_hash"], pack_at=row["pack_at"])


def _run(row: dict) -> Run:
    return Run(id=row["id"], project_id=row["project_id"], started_by=row["started_by"], branch=row["branch"],
               status=row["status"], steps=[Step.from_json(s) for s in row["steps"] or []], created_at=row["created_at"],
               commit_sha=row["commit_sha"], stats=row["stats"] or {}, cost_usd=float(row["cost_usd"] or 0),
               input_tokens=int(row["input_tokens"] or 0), output_tokens=int(row["output_tokens"] or 0),
               model_calls=int(row["model_calls"] or 0), error=row["error"], finished_at=row["finished_at"])


def _profile(row: dict) -> StoredProfile:
    return StoredProfile(id=row["id"], project_id=row["project_id"], run_id=row["run_id"], commit_sha=row["commit_sha"],
                         profile=Profile.model_validate(row["profile"]), edits=Edits.model_validate(row["edits"] or {}),
                         created_at=row["created_at"], edited_at=row["edited_at"], approved_by=row["approved_by"],
                         approved_at=row["approved_at"])


def tsquery(terms: list[str]) -> str:
    """Words → a to_tsquery text that matches any of them (prefixes for words of 3+ letters). Only [a-z0-9_] get in."""
    clean = [t for t in (re.sub(r"[^a-z0-9_]", "", t.lower()) for t in terms) if t]
    return " | ".join(f"{t}:*" if len(t) >= 3 else t for t in dict.fromkeys(clean))


# ---------------------------------------------------------------- Postgres


@traced_methods
class PostgresProjectRepo:
    def __init__(self, pool: Any):
        self.pool = pool

    async def _all(self, sql: str, *args: Any) -> list[dict]:
        async with self.pool.connection() as conn:
            cur = await conn.execute(sql, args)
            return list(await cur.fetchall()) if cur.description else []

    async def _one(self, sql: str, *args: Any) -> dict | None:
        rows = await self._all(sql, *args)
        return rows[0] if rows else None

    async def create_project(self, workspace_id: str, user_id: str, name: str, repo_full_name: str, repo_id: int | None,
                             private: bool, branch: str) -> Project:
        try:
            row = await self._one(
                f"insert into cloud.projects (id, workspace_id, name, repo_full_name, repo_id, private, branch, created_by)"
                f" values (%s, %s, %s, %s, %s, %s, %s, %s) returning {PROJECT_COLUMNS}",
                new_id("prj"), workspace_id, name, repo_full_name, repo_id, private, branch, user_id)
        except UniqueViolation:
            found = await self.find_project(workspace_id, repo_full_name, branch)
            raise DuplicateProject(found.id if found else "") from None
        assert row
        return _project(row)

    async def app_project(self, workspace_id: str, user_id: str, name: str, app_url: str) -> Project:
        """The app's project in this workspace: made now, or the one it already has (connecting again)."""
        row = await self._one(
            "insert into cloud.projects (id, workspace_id, name, repo_full_name, private, branch, created_by, kind, app_url)"
            " values (%s, %s, %s, '', true, '', %s, 'app', %s) on conflict (workspace_id, app_url) where kind = 'app'"
            f" do update set updated_at = now() returning {PROJECT_COLUMNS}", new_id("prj"), workspace_id, name, user_id, app_url)
        assert row
        return _project(row)

    async def set_pack(self, project_id: str, pack_hash: str) -> None:
        await self._all("update cloud.projects set pack_hash = %s, pack_at = now() where id = %s", pack_hash, project_id)

    async def add_connect(self, connect: AppConnect, code_hash: str, seconds: int) -> None:
        await self._all("delete from cloud.app_connects where expires_at < now()")
        await self._all("insert into cloud.app_connects (code_hash, workspace_id, user_id, name, app_url, challenge, expires_at)"
                        " values (%s, %s, %s, %s, %s, %s, now() + make_interval(secs => %s))", code_hash, connect.workspace_id,
                        connect.user_id, connect.name, connect.app_url, connect.challenge, seconds)

    async def take_connect(self, code_hash: str) -> AppConnect | None:
        """Used once: reading it deletes it."""
        row = await self._one("delete from cloud.app_connects where code_hash = %s returning workspace_id, user_id, name, app_url,"
                              " challenge, expires_at > now() as fresh", code_hash)
        return AppConnect(**{k: v for k, v in row.items() if k != "fresh"}) if row and row["fresh"] else None

    async def project(self, workspace_id: str, project_id: str) -> Project | None:
        row = await self._one(f"select {PROJECT_COLUMNS} from cloud.projects where id = %s and workspace_id = %s",
                              project_id, workspace_id)
        return _project(row) if row else None

    async def project_by_id(self, project_id: str) -> Project | None:
        row = await self._one(f"select {PROJECT_COLUMNS} from cloud.projects where id = %s", project_id)
        return _project(row) if row else None

    async def projects(self, workspace_id: str) -> list[Project]:
        rows = await self._all(f"select {PROJECT_COLUMNS} from cloud.projects where workspace_id = %s order by updated_at desc",
                               workspace_id)
        return [_project(r) for r in rows]

    async def find_project(self, workspace_id: str, repo_full_name: str, branch: str) -> Project | None:
        row = await self._one(f"select {PROJECT_COLUMNS} from cloud.projects where workspace_id = %s"
                              " and lower(repo_full_name) = lower(%s) and branch = %s", workspace_id, repo_full_name, branch)
        return _project(row) if row else None

    async def set_branch(self, project_id: str, branch: str) -> None:
        try:
            await self._all("update cloud.projects set branch = %s, updated_at = now() where id = %s", branch, project_id)
        except UniqueViolation:
            raise DuplicateProject("") from None

    async def set_linked(self, project_id: str, linked: list[dict]) -> None:
        await self._all("update cloud.projects set linked = %s, updated_at = now() where id = %s", Jsonb(linked), project_id)

    async def set_main(self, project_id: str, name: str, main: dict, linked: list[dict]) -> None:
        """Another of the project's repos becomes the main one ({repo, branch, private}); `linked` is the rest."""
        try:
            await self._all("update cloud.projects set name = %s, repo_full_name = %s, repo_id = null, private = %s, branch = %s,"
                            " linked = %s, updated_at = now() where id = %s",
                            name, main["repo"], bool(main.get("private")), main["branch"], Jsonb(linked), project_id)
        except UniqueViolation:
            raise DuplicateProject("") from None

    async def set_colours(self, project_id: str, colours: dict) -> None:
        await self._all("update cloud.projects set colours = %s where id = %s", Jsonb(colours), project_id)

    async def delete_project(self, workspace_id: str, project_id: str) -> bool:
        rows = await self._all("delete from cloud.projects where id = %s and workspace_id = %s returning id", project_id, workspace_id)
        return bool(rows)

    async def add_run(self, project_id: str, user_id: str, branch: str) -> Run:
        steps = [s.as_json() for s in fresh_steps()]
        row = await self._one(f"insert into cloud.project_runs (id, project_id, started_by, branch, steps) values"
                              f" (%s, %s, %s, %s, %s) returning {RUN_COLUMNS}", new_id("run"), project_id, user_id, branch, Jsonb(steps))
        await self._all("update cloud.projects set updated_at = now() where id = %s", project_id)
        assert row
        return _run(row)

    async def run(self, project_id: str, run_id: str) -> Run | None:
        row = await self._one(f"select {RUN_COLUMNS} from cloud.project_runs where id = %s and project_id = %s", run_id, project_id)
        return _run(row) if row else None

    async def runs(self, project_id: str, limit: int) -> list[Run]:
        rows = await self._all(f"select {RUN_COLUMNS} from cloud.project_runs where project_id = %s order by created_at desc limit %s",
                               project_id, limit)
        return [_run(r) for r in rows]

    async def latest_runs(self, project_ids: list[str]) -> dict[str, Run]:
        if not project_ids:
            return {}
        rows = await self._all(f"select distinct on (project_id) {RUN_COLUMNS} from cloud.project_runs where project_id = any(%s)"
                               " order by project_id, created_at desc", project_ids)
        return {r["project_id"]: _run(r) for r in rows}

    async def save_run(self, run: Run) -> bool:
        """Only while the run is still queued or running: once it has finished (or someone cancelled it, maybe from
        another Kohda), nothing writes over that. False = it had already finished."""
        rows = await self._all(
            "update cloud.project_runs set status = %s, steps = %s, stats = %s, commit_sha = %s, cost_usd = %s, input_tokens = %s,"
            " output_tokens = %s, model_calls = %s, error = %s, finished_at = %s, heartbeat_at = now()"
            " where id = %s and status = any(%s) returning id",
            run.status, Jsonb([s.as_json() for s in run.steps]), Jsonb(run.stats), run.commit_sha, round(run.cost_usd, 4),
            run.input_tokens, run.output_tokens, run.model_calls, run.error, run.finished_at, run.id, list(ACTIVE))
        return bool(rows)

    async def heartbeat(self, run_id: str) -> None:
        await self._all("update cloud.project_runs set heartbeat_at = now() where id = %s and status = any(%s)", run_id, list(ACTIVE))

    async def run_status(self, run_id: str) -> str | None:
        row = await self._one("select status from cloud.project_runs where id = %s", run_id)
        return row["status"] if row else None

    async def interrupt_stale(self, seconds: int) -> int:
        """Runs whose Kohda stopped writing their heartbeat (it restarted or died) become interrupted. A run another
        Kohda is still working on (local and Render share a database) keeps its heartbeat fresh and is left alone."""
        rows = await self._all("update cloud.project_runs set status = 'interrupted', finished_at = now(),"
                               " error = 'Kohda restarted while this ran. Run it again.'"
                               " where status = any(%s) and heartbeat_at < now() - make_interval(secs => %s) returning id",
                               list(ACTIVE), seconds)
        return len(rows)

    async def add_profile(self, project_id: str, run_id: str | None, commit_sha: str | None, profile: Profile, edits: Edits) -> StoredProfile:
        async with self.pool.connection() as conn, conn.transaction():
            cur = await conn.execute(
                f"insert into cloud.project_profiles (id, project_id, run_id, commit_sha, profile, edits) values (%s, %s, %s, %s, %s, %s)"
                f" returning {PROFILE_COLUMNS}",
                (new_id("prf"), project_id, run_id, commit_sha, Jsonb(profile.model_dump(mode="json")),
                 Jsonb(edits.model_dump(mode="json", exclude_none=True))))
            row = await cur.fetchone()
            await conn.execute("update cloud.projects set latest_profile_id = %s, updated_at = now() where id = %s", (row["id"], project_id))
        return _profile(row)

    async def profile(self, project_id: str, profile_id: str) -> StoredProfile | None:
        row = await self._one(f"select {PROFILE_COLUMNS} from cloud.project_profiles where id = %s and project_id = %s",
                              profile_id, project_id)
        return _profile(row) if row else None

    async def save_edits(self, project_id: str, profile_id: str, edits: Edits, user_id: str) -> None:
        await self._all("update cloud.project_profiles set edits = %s, edited_by = %s, edited_at = now() where id = %s and project_id = %s",
                        Jsonb(edits.model_dump(mode="json", exclude_none=True)), user_id, profile_id, project_id)

    async def approve(self, project_id: str, profile_id: str, user_id: str) -> None:
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("update cloud.project_profiles set approved_by = %s, approved_at = now() where id = %s and project_id = %s",
                               (user_id, profile_id, project_id))
            await conn.execute("update cloud.projects set approved_profile_id = %s, updated_at = now() where id = %s",
                               (profile_id, project_id))

    async def replace_files(self, project_id: str, files: list[FileRow], chunks: list[Chunk]) -> None:
        """The new snapshot replaces the old one in one transaction: the chat never sees half of each."""
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute("delete from cloud.project_chunks where project_id = %s", (project_id,))
            await conn.execute("delete from cloud.project_files where project_id = %s", (project_id,))
            async with conn.cursor() as cur:
                await cur.executemany(
                    "insert into cloud.project_files (project_id, path, language, size, lines, content) values (%s, %s, %s, %s, %s, %s)",
                    [(project_id, f.path, f.language, f.size, f.lines, f.content) for f in files])
                await cur.executemany(
                    "insert into cloud.project_chunks (project_id, path, start_line, end_line, kind, symbol, search)"
                    " values (%s, %s, %s, %s, %s, %s, setweight(to_tsvector('simple', %s), 'A') || to_tsvector('simple', %s))",
                    [(project_id, c.path, c.start_line, c.end_line, c.kind, c.symbol, f"{c.path} {c.symbol}", c.terms) for c in chunks])

    async def stored_size(self, workspace_id: str, except_project: str | None) -> int:
        row = await self._one("select coalesce(sum(f.size), 0) as n from cloud.project_files f join cloud.projects p on p.id = f.project_id"
                              " where p.workspace_id = %s and (%s::text is null or p.id <> %s)", workspace_id, except_project, except_project)
        return int(row["n"]) if row else 0

    async def file(self, project_id: str, path: str) -> FileRow | None:
        row = await self._one("select path, language, size, lines, content from cloud.project_files where project_id = %s and path = %s",
                              project_id, path)
        return FileRow(**row) if row else None

    async def paths(self, project_id: str) -> list[tuple[str, int]]:
        rows = await self._all("select path, size from cloud.project_files where project_id = %s order by path", project_id)
        return [(r["path"], int(r["size"])) for r in rows]

    async def search(self, project_id: str, terms: list[str], limit: int) -> list[Hit]:
        query = tsquery(terms)
        if not query:
            return []
        longest = max(terms, key=len).lower()
        rows = await self._all(
            "select path, start_line, end_line, symbol,"
            "  ts_rank_cd(search, to_tsquery('simple', %s)) + 0.5 * extensions.similarity(lower(symbol), %s) as score"
            " from cloud.project_chunks where project_id = %s"
            "  and (search @@ to_tsquery('simple', %s) or extensions.similarity(lower(symbol), %s) > 0.4)"
            " order by score desc, path, start_line limit %s",
            query, longest, project_id, query, longest, limit)
        return [Hit(path=r["path"], start_line=r["start_line"], end_line=r["end_line"], symbol=r["symbol"], score=float(r["score"]))
                for r in rows]

    async def link_thread(self, thread_id: str, project_id: str) -> None:
        await self._all("insert into cloud.project_threads (thread_id, project_id) values (%s, %s) on conflict (thread_id) do nothing",
                        thread_id, project_id)

    async def thread_project(self, thread_id: str) -> str | None:
        row = await self._one("select project_id from cloud.project_threads where thread_id = %s", thread_id)
        return row["project_id"] if row else None


# ---------------------------------------------------------------- memory (tests, local runs without a database)


@dataclass
class _ChunkRow:
    project_id: str
    chunk: Chunk
    words: set[str]


@dataclass
class MemoryProjectRepo:
    rows: dict[str, Project] = field(default_factory=dict)
    run_rows: dict[str, Run] = field(default_factory=dict)
    profile_rows: dict[str, StoredProfile] = field(default_factory=dict)
    file_rows: dict[tuple[str, str], FileRow] = field(default_factory=dict)
    chunk_rows: list[_ChunkRow] = field(default_factory=list)
    threads: dict[str, str] = field(default_factory=dict)
    connects: dict[str, tuple[AppConnect, datetime]] = field(default_factory=dict)  # code hash -> until when
    beats: dict[str, datetime] = field(default_factory=dict)  # run id -> its last heartbeat

    async def create_project(self, workspace_id: str, user_id: str, name: str, repo_full_name: str, repo_id: int | None,
                             private: bool, branch: str) -> Project:
        found = await self.find_project(workspace_id, repo_full_name, branch)
        if found:
            raise DuplicateProject(found.id)
        at = now()
        p = Project(id=new_id("prj"), workspace_id=workspace_id, name=name, repo_full_name=repo_full_name, repo_id=repo_id,
                    private=private, branch=branch, latest_profile_id=None, approved_profile_id=None, created_by=user_id,
                    created_at=at, updated_at=at)
        self.rows[p.id] = p
        return p

    async def app_project(self, workspace_id: str, user_id: str, name: str, app_url: str) -> Project:
        found = next((p for p in self.rows.values() if p.kind == "app" and (p.workspace_id, p.app_url) == (workspace_id, app_url)), None)
        at = now()
        p = replace(found, updated_at=at) if found else Project(
            id=new_id("prj"), workspace_id=workspace_id, name=name, repo_full_name="", repo_id=None, private=True, branch="",
            latest_profile_id=None, approved_profile_id=None, created_by=user_id, created_at=at, updated_at=at, kind="app", app_url=app_url)
        self.rows[p.id] = p
        return p

    async def set_pack(self, project_id: str, pack_hash: str) -> None:
        self.rows[project_id] = replace(self.rows[project_id], pack_hash=pack_hash, pack_at=now())

    async def add_connect(self, connect: AppConnect, code_hash: str, seconds: int) -> None:
        self.connects[code_hash] = (connect, now() + timedelta(seconds=seconds))

    async def take_connect(self, code_hash: str) -> AppConnect | None:
        connect, until = self.connects.pop(code_hash, (None, now()))
        return connect if until > now() else None

    async def project(self, workspace_id: str, project_id: str) -> Project | None:
        p = self.rows.get(project_id)
        return p if p and p.workspace_id == workspace_id else None

    async def project_by_id(self, project_id: str) -> Project | None:
        return self.rows.get(project_id)

    async def projects(self, workspace_id: str) -> list[Project]:
        return sorted((p for p in self.rows.values() if p.workspace_id == workspace_id), key=lambda p: p.updated_at, reverse=True)

    async def find_project(self, workspace_id: str, repo_full_name: str, branch: str) -> Project | None:
        return next((p for p in self.rows.values() if p.workspace_id == workspace_id and p.branch == branch
                     and p.repo_full_name.lower() == repo_full_name.lower()), None)

    async def set_branch(self, project_id: str, branch: str) -> None:
        p = self.rows[project_id]
        if await self.find_project(p.workspace_id, p.repo_full_name, branch):
            raise DuplicateProject("")
        self.rows[project_id] = replace(p, branch=branch, updated_at=now())

    async def set_linked(self, project_id: str, linked: list[dict]) -> None:
        if project_id in self.rows:
            self.rows[project_id] = replace(self.rows[project_id], linked=list(linked), updated_at=now())

    async def set_main(self, project_id: str, name: str, main: dict, linked: list[dict]) -> None:
        p = self.rows[project_id]
        if await self.find_project(p.workspace_id, main["repo"], main["branch"]):
            raise DuplicateProject("")
        self.rows[project_id] = replace(p, name=name, repo_full_name=main["repo"], repo_id=None, private=bool(main.get("private")),
                                        branch=main["branch"], linked=list(linked), updated_at=now())

    async def set_colours(self, project_id: str, colours: dict) -> None:
        if project_id in self.rows:
            self.rows[project_id] = replace(self.rows[project_id], colours=dict(colours))

    async def delete_project(self, workspace_id: str, project_id: str) -> bool:
        if not await self.project(workspace_id, project_id):
            return False
        del self.rows[project_id]
        self.run_rows = {k: v for k, v in self.run_rows.items() if v.project_id != project_id}
        self.profile_rows = {k: v for k, v in self.profile_rows.items() if v.project_id != project_id}
        self.file_rows = {k: v for k, v in self.file_rows.items() if k[0] != project_id}
        self.chunk_rows = [c for c in self.chunk_rows if c.project_id != project_id]
        self.threads = {k: v for k, v in self.threads.items() if v != project_id}
        return True

    def _touch(self, project_id: str, **changes: Any) -> None:
        self.rows[project_id] = replace(self.rows[project_id], updated_at=now(), **changes)

    async def add_run(self, project_id: str, user_id: str, branch: str) -> Run:
        r = Run(id=new_id("run"), project_id=project_id, started_by=user_id, branch=branch, status="queued",
                steps=fresh_steps(), created_at=now())
        self.run_rows[r.id] = r
        self._touch(project_id)
        return replace(r, steps=[replace(s) for s in r.steps])

    async def run(self, project_id: str, run_id: str) -> Run | None:
        r = self.run_rows.get(run_id)
        return replace(r, steps=[replace(s) for s in r.steps]) if r and r.project_id == project_id else None

    async def runs(self, project_id: str, limit: int) -> list[Run]:
        mine = sorted((r for r in self.run_rows.values() if r.project_id == project_id), key=lambda r: r.created_at, reverse=True)
        return mine[:limit]

    async def latest_runs(self, project_ids: list[str]) -> dict[str, Run]:
        out: dict[str, Run] = {}
        for r in sorted(self.run_rows.values(), key=lambda r: r.created_at):
            if r.project_id in project_ids:
                out[r.project_id] = r
        return out

    async def save_run(self, run: Run) -> bool:
        old = self.run_rows.get(run.id)
        if old and old.status not in ACTIVE:
            return False
        self.run_rows[run.id] = replace(run, steps=[replace(s) for s in run.steps], stats=dict(run.stats))
        self.beats[run.id] = now()
        return True

    async def heartbeat(self, run_id: str) -> None:
        if run_id in self.run_rows and self.run_rows[run_id].status in ACTIVE:
            self.beats[run_id] = now()

    async def run_status(self, run_id: str) -> str | None:
        r = self.run_rows.get(run_id)
        return r.status if r else None

    async def interrupt_stale(self, seconds: int) -> int:
        n = 0
        for k, r in list(self.run_rows.items()):
            beat = self.beats.get(k, r.created_at)
            if r.status in ACTIVE and (now() - beat).total_seconds() > seconds:
                self.run_rows[k] = replace(r, status="interrupted", finished_at=now(), error="Kohda restarted while this ran. Run it again.")
                n += 1
        return n

    async def add_profile(self, project_id: str, run_id: str | None, commit_sha: str | None, profile: Profile, edits: Edits) -> StoredProfile:
        sp = StoredProfile(id=new_id("prf"), project_id=project_id, run_id=run_id, commit_sha=commit_sha,
                           profile=profile.model_copy(deep=True), edits=edits.model_copy(deep=True), created_at=now())
        self.profile_rows[sp.id] = sp
        self._touch(project_id, latest_profile_id=sp.id)
        return sp

    async def profile(self, project_id: str, profile_id: str) -> StoredProfile | None:
        sp = self.profile_rows.get(profile_id)
        return sp if sp and sp.project_id == project_id else None

    async def save_edits(self, project_id: str, profile_id: str, edits: Edits, user_id: str) -> None:
        sp = await self.profile(project_id, profile_id)
        if sp:
            self.profile_rows[profile_id] = replace(sp, edits=edits.model_copy(deep=True), edited_at=now())

    async def approve(self, project_id: str, profile_id: str, user_id: str) -> None:
        sp = await self.profile(project_id, profile_id)
        if sp:
            self.profile_rows[profile_id] = replace(sp, approved_by=user_id, approved_at=now())
            self._touch(project_id, approved_profile_id=profile_id)

    async def replace_files(self, project_id: str, files: list[FileRow], chunks: list[Chunk]) -> None:
        self.file_rows = {k: v for k, v in self.file_rows.items() if k[0] != project_id}
        self.chunk_rows = [c for c in self.chunk_rows if c.project_id != project_id]
        for f in files:
            self.file_rows[(project_id, f.path)] = f
        for c in chunks:
            words = set(re.findall(r"[a-z0-9_]+", f"{c.path} {c.symbol} {c.terms}".lower()))
            self.chunk_rows.append(_ChunkRow(project_id, c, words))

    async def stored_size(self, workspace_id: str, except_project: str | None) -> int:
        mine = {p.id for p in self.rows.values() if p.workspace_id == workspace_id and p.id != except_project}
        return sum(f.size for (pid, _), f in self.file_rows.items() if pid in mine)

    async def file(self, project_id: str, path: str) -> FileRow | None:
        return self.file_rows.get((project_id, path))

    async def paths(self, project_id: str) -> list[tuple[str, int]]:
        return sorted((f.path, f.size) for (pid, _), f in self.file_rows.items() if pid == project_id)

    async def search(self, project_id: str, terms: list[str], limit: int) -> list[Hit]:
        wanted = [t for t in (re.sub(r"[^a-z0-9_]", "", t.lower()) for t in terms) if t]
        hits = []
        for row in self.chunk_rows:
            if row.project_id != project_id:
                continue
            score = sum(1.0 if t in row.words else 0.5 if len(t) >= 3 and any(w.startswith(t) for w in row.words) else 0
                        for t in wanted)
            name = f"{row.chunk.path} {row.chunk.symbol}".lower()
            score += sum(1.0 for t in wanted if t in name)
            if score:
                c = row.chunk
                hits.append(Hit(path=c.path, start_line=c.start_line, end_line=c.end_line, symbol=c.symbol, score=score))
        hits.sort(key=lambda h: (-h.score, h.path, h.start_line))
        return hits[:limit]

    async def link_thread(self, thread_id: str, project_id: str) -> None:
        self.threads.setdefault(thread_id, project_id)

    async def thread_project(self, thread_id: str) -> str | None:
        return self.threads.get(thread_id)
