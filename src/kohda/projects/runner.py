"""One onboarding run: access → download → map → read → profile → index, then the owner reviews.

Runs are asyncio tasks in this Kohda process, at most KOHDA_ONBOARD_CONCURRENCY at once (the rest wait as "queued").
Each step's progress is written to the run as it happens, so the page (it polls) and a restart both see the truth.
While a run is queued or running, its Kohda writes a heartbeat every HEARTBEAT seconds. Local Kohda and the one on
Render share a database, so a run is only marked "interrupted" once its heartbeat is STALE (its Kohda stopped), never
just because another Kohda started. Once a run has finished or been cancelled (from any Kohda), nothing writes over it:
its task notices and stops. Cancel stops the task at once. Whatever happens, the temporary folder is deleted at the
end; on startup, leftover folders are deleted too.

A run reads GitHub as the person who started it (their own connection). Their token is never written anywhere."""

from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from kohda.cloud.models import User, now
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.projects import archive, extractors, indexer, mapper, website
from kohda.projects import profile as profiler
from kohda.projects.github_source import GithubSource, RepoRef, SourceError
from kohda.projects.models import STEP_TITLES, Colours, Edits, Profile, Project, Run, StepName
from kohda.projects.repository import DuplicateProject, ProjectRepo

log = logging.getLogger("kohda.projects.runner")
TEMP_PREFIX = "kohda-onboard-"
LEFTOVER = 6 * 3600  # seconds: a work folder this old was left by a Kohda that stopped
HEARTBEAT = 20  # seconds between heartbeats
STALE = 120  # seconds without one: the run's Kohda has stopped


class StepFailed(Exception):
    """Stops the run with a sentence for the person."""


class RunGone(Exception):
    """The run already finished or was cancelled elsewhere: stop quietly, write nothing more."""


def _iso() -> str:
    return now().isoformat()


def theme_colours(repo: mapper.RepoMap) -> Colours:
    """The frontend's colours, from the theme scan (theme/scan.py). Nothing found is fine."""
    from kohda.theme.scan import ThemeError, scan

    why = "No web frontend found."
    for folder in repo.frontend_roots or [""]:
        root = repo.root / folder if folder else repo.root
        try:
            data = scan(root, repo.root, shown_as=folder or ".").data
        except ThemeError as e:
            why = str(e)
            continue
        except Exception:  # a theme file Kohda can't parse never stops onboarding
            log.warning("theme scan failed in %s", folder or ".", exc_info=True)
            why = "The colours couldn't be read."
            continue
        return Colours(found=True, light=data.get("light") or {}, dark=data.get("dark") or {}, font=str(data.get("font") or ""),
                       note=f"From {folder or 'the top folder'}.")
    return Colours(found=False, note=why)


def has_chat(repo_map: Any) -> bool:
    """Is Kohda's chat button in this code?"""
    for f in repo_map.files:
        try:
            if "kohda-panel.js" in indexer.read_text(repo_map.root, f.path):
                return True
        except OSError:
            continue
    return False


def folder_for(full: str, repos: list[tuple[str, str]]) -> str:
    """The folder a repo of a project of several repos sits in: its name, or owner-name when two share a name."""
    name = full.split("/", 1)[1]
    clash = sum(1 for other, _ in repos if other.split("/", 1)[1].lower() == name.lower()) > 1
    return full.replace("/", "-") if clash else name


class Runner:
    def __init__(self, repo: ProjectRepo, model_factory: Callable[[], Any], source: Any | None = None):
        self.repo = repo
        self.model_factory = model_factory
        self.source = source or GithubSource()
        self.tasks: dict[str, asyncio.Task] = {}
        self.stopping = False  # Kohda is shutting down: runs cut short show as interrupted, not cancelled
        self._gate: asyncio.Semaphore | None = None

    @property
    def gate(self) -> asyncio.Semaphore:
        if self._gate is None:
            self._gate = asyncio.Semaphore(max(1, settings().onboard_concurrency))
        return self._gate

    # ---------------------------------------------------------------- lifecycle

    async def recover(self) -> None:
        """At startup: runs cut short by a restart, and temp folders left behind."""
        n = await self.repo.interrupt_stale(STALE)
        if n:
            log.warning("%d onboarding run(s) were cut short by a restart: marked interrupted", n)
        for leftover in Path(tempfile.gettempdir()).glob(f"{TEMP_PREFIX}*"):
            try:
                old = time.time() - leftover.stat().st_mtime > LEFTOVER
            except OSError:  # its own run just removed it
                continue
            if old:  # a newer one may belong to another Kohda on this machine that is onboarding right now
                shutil.rmtree(leftover, ignore_errors=True)

    def start(self, project: Project, run: Run, user: User, role: str) -> None:
        caller = Caller(id=f"{project.workspace_id}:{user.id}", name=user.name, email=user.email, role=role, headers={}, channel="web")
        task = asyncio.create_task(self._guarded(project, run, caller), name=f"onboard-{run.id}")
        self.tasks[run.id] = task
        task.add_done_callback(lambda _: self.tasks.pop(run.id, None))

    async def cancel(self, run: Run) -> Run:
        task = self.tasks.get(run.id)
        if task and not task.done():
            task.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=10)
            except (asyncio.CancelledError, TimeoutError):
                pass
        fresh = await self.repo.run(run.project_id, run.id)
        if fresh and fresh.active:  # not running here (another instance, or already gone): mark it
            fresh.status, fresh.finished_at, fresh.error = "cancelled", now(), None
            for s in fresh.steps:
                if s.state in ("pending", "running"):
                    s.state = "skipped"
            await self.repo.save_run(fresh)
        return fresh or run

    async def stop(self) -> None:
        self.stopping = True
        for task in list(self.tasks.values()):
            task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    # ---------------------------------------------------------------- one run

    async def _beat(self, run_id: str) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT)
            try:
                await self.repo.heartbeat(run_id)
            except Exception:  # a missed heartbeat is fine; STALE allows several
                log.warning("heartbeat for %s failed", run_id, exc_info=True)

    async def _save(self, run: Run) -> None:
        if not await self.repo.save_run(run):
            raise RunGone()

    async def _guarded(self, project: Project, run: Run, caller: Caller) -> None:
        work = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX))
        beat = asyncio.create_task(self._beat(run.id))
        try:
            async with self.gate:
                run.status = "running"
                await self._save(run)
                await self._run(project, run, caller, work)
        except RunGone:
            log.info("run %s was finished or cancelled elsewhere: stopped", run.id)
        except asyncio.CancelledError:
            if self.stopping:
                self._close(run, "interrupted", "Kohda restarted while this ran. Run it again.")
            else:
                self._close(run, "cancelled", None)
            await asyncio.shield(self.repo.save_run(run))
            log.info("run %s cancelled", run.id)
            raise
        except StepFailed as why:
            self._close(run, "failed", str(why))
            await self.repo.save_run(run)
        except Exception:
            log.exception("run %s failed", run.id)
            self._close(run, "failed", "Something went wrong on Kohda's side. Run it again; if it keeps failing, tell the admin.")
            await self.repo.save_run(run)
        finally:
            beat.cancel()
            shutil.rmtree(work, ignore_errors=True)

    @staticmethod
    def _close(run: Run, status: str, error: str | None) -> None:
        run.status, run.error, run.finished_at = status, error, now()  # type: ignore[assignment]
        for s in run.steps:
            if s.state == "running":
                s.state, s.finished_at = ("failed" if status == "failed" else "skipped"), _iso()
            elif s.state == "pending":
                s.state = "skipped"

    async def _step(self, run: Run, name: StepName, detail: str = "") -> None:
        for s in run.steps:
            if s.name == name:
                s.state, s.detail, s.started_at = "running", detail or f"{STEP_TITLES[name]}…", _iso()
        await self._save(run)

    async def _done(self, run: Run, name: StepName, detail: str) -> None:
        for s in run.steps:
            if s.name == name:
                s.state, s.detail, s.finished_at = "done", detail, _iso()
        await self._save(run)

    async def _detail(self, run: Run, name: StepName, detail: str) -> None:
        for s in run.steps:
            if s.name == name:
                s.detail = detail
        await self._save(run)

    async def _run(self, project: Project, run: Run, caller: Caller, work: Path) -> None:
        s = settings()
        ref = RepoRef(*project.repo_full_name.split("/", 1))

        # 1. Access: the person's connection reaches each repo; its branch → its newest commit.
        await self._step(run, "access")
        switch = run.stats.get("switch")  # {repo, from, to, use}: one of the repos changes to another branch with this run
        # the main one first; more when the project has a frontend and a backend
        repos = [(full, switch["to"] if switch and switch["repo"] == full else branch) for full, branch in project.repos]
        many = len(repos) > 1

        async def reach(full: str, branch: str) -> tuple[str, str]:
            ref = RepoRef(*full.split("/", 1))
            try:
                info = await self.source.repo(caller, ref)  # first: it says it best when the repo can't be reached
                sha = await self.source.commit(caller, ref, branch)
            except SourceError as e:
                raise StepFailed(e.message if not many else f"{full}: {e.message}") from e
            return sha, f"{info.full_name} is readable ({'private' if info.private else 'public'}) · {branch} at {sha[:7]}"

        found = await profiler.together(*(reach(full, branch) for full, branch in repos))
        shas, notes = [sha for sha, _ in found], [note for _, note in found]
        run.commit_sha = shas[0]
        if many:
            run.stats = {**run.stats, "repos": [{"repo": full, "branch": br, "sha": sha}
                                                for (full, br), sha in zip(repos, shas, strict=True)]}
        await self._done(run, "access", " · ".join(notes) if not many else "; ".join(notes))

        # 2. Download: one archive of each commit, unpacked safely; secrets never written. Several repos sit side by
        # side in one folder each (named after the repo), so the rest of onboarding reads them as one app.
        await self._step(run, "download")
        tree = work / "repo"
        tree.mkdir()
        kept = size = total_bytes = skipped = 0
        stats: dict = {}

        async def fetch(i: int, full: str, sha: str) -> tuple[int, archive.Unpacked]:
            ref = RepoRef(*full.split("/", 1))
            into = tree / folder_for(full, repos) if many else tree
            into.mkdir(exist_ok=True)
            tarball = work / f"repo-{i}.tar.gz"
            try:
                got = await self.source.download(caller, ref, sha, tarball, s.onboard_archive_mb << 20)
                unpacked = await asyncio.to_thread(archive.unpack, tarball, into, archive.Limits(
                    max_entries=s.onboard_max_entries, max_total_bytes=s.onboard_unpacked_mb << 20, max_file_bytes=s.onboard_file_kb << 10))
            except SourceError as e:
                raise StepFailed(e.message if not many else f"{full}: {e.message}") from e
            except archive.ArchiveError as e:
                raise StepFailed(e.message if not many else f"{full}: {e.message}") from e
            finally:
                tarball.unlink(missing_ok=True)
            return got, unpacked

        for got, unpacked in await profiler.together(*(fetch(i, full, sha) for i, ((full, _), sha) in enumerate(zip(repos, shas, strict=True)))):
            size += got
            kept += unpacked.kept
            total_bytes += unpacked.bytes
            skipped += unpacked.skipped_secret + unpacked.skipped_binary + unpacked.skipped_large + unpacked.skipped_other
            stats = unpacked.as_json() if not stats else {k: (stats.get(k, 0) + v if isinstance(v, int) else v)
                                                          for k, v in unpacked.as_json().items()}
        run.stats = {**run.stats, "download": {"archiveBytes": size, **stats}}
        if not kept:
            raise StepFailed("The repository has no text files Kohda can read.")
        await self._done(run, "download", f"{kept:,} files, {total_bytes / (1 << 20):.1f} MB"
                                          + (f" from {len(repos)} repos" if many else "")
                                          + (f" · {skipped:,} skipped (secrets, builds, binaries, large files)" if skipped else ""))

        # 3. Map: languages, package files, frameworks, layout, colours. Plain code.
        await self._step(run, "map")
        repo_map = await asyncio.to_thread(mapper.map_repo, tree)
        colours = await asyncio.to_thread(theme_colours, repo_map)
        if colours.found:  # saved now: the chat panel looks like the app without waiting for the profile
            await self.repo.set_colours(project.id, colours.model_dump(mode="json"))
        run.stats = {**run.stats, "chatCode": await asyncio.to_thread(has_chat, repo_map)}
        langs = " · ".join(lang["name"] for lang in repo_map.languages[:3])
        await self._done(run, "map", " · ".join(x for x in (langs, ", ".join(repo_map.frameworks[:6])) if x) or "No code languages found")

        # 4. Read: the extractors, then the parts Claude reads.
        await self._step(run, "read", "Finding endpoints, data and pages…")
        findings = await asyncio.to_thread(extractors.run_all, repo_map)
        selection = await asyncio.to_thread(profiler.select, repo_map, findings, s.onboard_part_chars, s.onboard_read_parts)
        run.stats = {**run.stats, "found": {"endpoints": len(findings.endpoints), "entities": len(findings.entities),
                                            "pages": len(findings.pages)},
                     "read": {"parts": len(selection.parts), "files": sum(len(p.files) for p in selection.parts),
                              "unreadImportant": selection.unread_important[:50]}}
        await self._detail(run, "read", f"Found {findings.counts()} · reading {len(selection.parts)} part(s)…")
        usage = profiler.Usage()
        model = self.model_factory()
        previous = await self.repo.profile(project.id, project.latest_profile_id) if project.latest_profile_id else None
        said = previous.edits.website if previous else None  # the owner knows better
        public = said if said is not None else await asyncio.to_thread(website.is_public, repo_map, findings)

        async def build_index() -> indexer.Kept:
            """Made while Claude reads and writes (it needs nothing from Claude); saved in step 6."""
            room = (s.onboard_workspace_mb << 20) - await self.repo.stored_size(project.workspace_id, project.id)
            return await asyncio.to_thread(indexer.build, repo_map, max(0, min(s.onboard_index_mb << 20, room)))

        # 5. Profile: Claude writes it (for a repo of more than one part, the parts are read first, inside write()).
        read_done = False

        async def mark_read_done() -> None:
            nonlocal read_done
            if not read_done:
                read_done = True
                self._usage(run, usage)
                await self._done(run, "read", f"Found {findings.counts()} · read {sum(len(p.files) for p in selection.parts):,} "
                                              f"files in {len(selection.parts)} part(s)")
                await self._step(run, "profile", "Writing the profile…")

        async def progress(text: str) -> None:
            self._usage(run, usage)
            await self._detail(run, "read", f"Found {findings.counts()} · {text}")
            if text.startswith("Read the whole") or text == f"Read part {len(selection.parts)} of {len(selection.parts)}":
                await mark_read_done()

        async def write_profile() -> Profile:
            try:
                return await profiler.write(model, " + ".join(full for full, _ in repos), run.branch, repo_map, findings,
                                            selection, usage, progress)
            except profiler.ProfileError as e:
                raise StepFailed(str(e)) from e
            except RunGone:
                raise
            except Exception as e:
                from kohda.graph.model import model_failure

                raise StepFailed(model_failure(e).message) from e
            finally:
                self._usage(run, usage)

        async def learn_website() -> dict | None:
            """What its visitors can read, for its chat. The rest of onboarding never fails for it."""
            if not public:
                return None
            try:
                return await website.learn(model, " + ".join(full for full, _ in repos), repo_map, findings, usage)
            except Exception:
                log.warning("couldn't learn the website of %s from its code", project.id, exc_info=True)
                return {}

        written, index, learned = await profiler.together(write_profile(), build_index(), learn_website())
        await mark_read_done()
        written.colours = colours
        self._usage(run, usage)
        written.website = bool(public)
        keep = Edits(website=said,
                     endpoint_switches={k: v for k, v in (previous.edits.endpoint_switches if previous else {}).items()
                                        if k in {e.key for e in written.endpoints}},
                     allow_deletes=bool(previous and previous.edits.allow_deletes))
        if switch:
            await self._move(project, switch)
        stored = await self.repo.add_profile(project.id, run.id, run.commit_sha, written, keep)
        await self._done(run, "profile", f"{len(written.endpoints)} endpoints, {len(written.entities)} data models, "
                                         f"{len(written.pages)} pages, {len(written.skills)} skills · ${run.cost_usd:.2f}")

        # 6. Index: the text files (within the storage limits) and their searchable pieces, replacing the old ones.
        await self._step(run, "index")
        await self.repo.replace_files(project.id, index.files, index.chunks)
        run.stats = {**run.stats, "index": {"files": len(index.files), "pieces": len(index.chunks), "bytes": index.bytes,
                                            "leftOut": index.left_out[:200], "leftOutCount": len(index.left_out),
                                            "redactedLines": index.redacted_lines}}
        await self._done(run, "index", f"{len(index.files):,} files, {len(index.chunks):,} searchable pieces"
                                       + (f" · {len(index.left_out):,} left out (storage limit)" if index.left_out else ""))

        if learned is not None:
            from kohda.visitors import service as visitors

            try:
                await visitors.learned(project, caller, learned)
            except Exception:  # the project itself is fine
                log.warning("couldn't keep the website of %s", project.id, exc_info=True)
        # A website's owner has nothing to check first: no actions, no data, and its chat only knows what visitors can read.
        # After a change of branch, the chatbot of a project approved before goes along with it.
        if learned is not None or (switch and switch["use"]):
            await self.repo.approve(project.id, stored.id, caller.id.partition(":")[2])
        run.status, run.finished_at = "needs_review", now()
        await self._save(run)
        log.info("run %s done: profile %s, $%.4f, %d model call(s)", run.id, stored.id, run.cost_usd, run.model_calls)

    async def _move(self, project: Project, switch: dict) -> None:
        """The new branch has been read: the project is on it from now on. The main repo may have changed meanwhile."""
        fresh = await self.repo.project(project.workspace_id, project.id)
        if not fresh:
            raise RunGone()
        if fresh.repo_full_name == switch["repo"]:
            try:
                await self.repo.set_branch(project.id, switch["to"])
            except DuplicateProject as e:
                raise StepFailed(f"{switch['repo']} ({switch['to']}) is already another project here.") from e
        else:
            await self.repo.set_linked(project.id, [{**x, "branch": switch["to"]} if x["repo"] == switch["repo"] else x for x in fresh.linked])

    @staticmethod
    def _usage(run: Run, usage: profiler.Usage) -> None:
        run.cost_usd, run.input_tokens, run.output_tokens, run.model_calls = (usage.cost_usd, usage.input_tokens,
                                                                               usage.output_tokens, usage.calls)
