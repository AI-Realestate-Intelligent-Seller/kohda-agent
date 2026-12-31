"""A whole onboarding run with a fake GitHub and a scripted Claude: steps, profile, index, cost, cancel, failures,
restarts, and the temp folder gone every time."""

from __future__ import annotations

import asyncio
import os
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import Script, ai, call
from projects_support import PROFILE_ARGS, SHA, FakeSource, profile_reply

from kohda.cloud.models import User
from kohda.core import config
from kohda.projects import profile as profiler
from kohda.projects.github_source import SourceError
from kohda.projects.repository import MemoryProjectRepo
from kohda.projects.runner import TEMP_PREFIX, Runner

ANN = User(id="usr_ann", email="ann@example.test", name="Ann Lee")


def _temp_dirs() -> set[str]:
    return {p.name for p in Path(tempfile.gettempdir()).glob(f"{TEMP_PREFIX}*")}


async def _start(runner: Runner, repo: MemoryProjectRepo, branch: str = "main"):
    project = await repo.find_project("wsp_1", "acme/todo", branch) or await repo.create_project(
        "wsp_1", ANN.id, "todo", "acme/todo", 1, True, branch)
    run = await repo.add_run(project.id, ANN.id, branch)
    runner.start(project, run, ANN, "owner")
    return project, run, runner.tasks[run.id]


async def test_a_whole_run():
    before = _temp_dirs()
    repo, model, source = MemoryProjectRepo(), Script(replies=[profile_reply()], seen=[]), FakeSource()
    runner = Runner(repo, lambda: model, source)
    project, run, task = await _start(runner, repo)
    await task
    done = await repo.run(project.id, run.id)
    assert done.status == "needs_review" and done.error is None and done.commit_sha == SHA
    assert [(s.name, s.state) for s in done.steps] == [(n, "done") for n in ("access", "download", "map", "read", "profile", "index")]
    assert "acme/todo is readable (private)" in done.steps[0].detail
    assert "2 skipped" not in done.steps[1].detail and "3 skipped" in done.steps[1].detail  # .env, key.pem, logo.png
    assert done.stats["download"]["skippedSecret"] == 2
    assert done.model_calls == 1 and done.input_tokens == 100 and done.output_tokens == 20
    assert done.cost_usd == pytest.approx((30 * 4 + 20 * 20 + 60 * 0.2 + 10 * 5) / 1e6)
    # GitHub was read as Ann, in her workspace (her own connection)
    assert {c.id for c in source.callers} == {"wsp_1:usr_ann"}

    # what Claude was given: the repo's files as untrusted content, never the secrets
    prompt = model.seen[0][1].content
    assert "<untrusted_repo_content>" in prompt and "server/src/routes/tasks.ts" in prompt
    assert "DATABASE_URL" not in prompt and "PRIVATE KEY" not in prompt and "sk-ant-" not in prompt

    fresh = await repo.project("wsp_1", project.id)
    stored = await repo.profile(project.id, fresh.latest_profile_id)
    p = stored.profile
    assert p.name == "Todo" and p.domain.label == "task management" and p.prompt_ideas[0] == "Where are tasks created?"
    by_key = {e.key: e for e in p.endpoints}
    # found by the extractor (with its line) and corrected for the /api/tasks mount by Claude
    assert by_key["POST /api/tasks"].source == "found" and by_key["POST /api/tasks"].line and by_key["POST /api/tasks"].inputs == "title, dueAt"
    assert by_key["DELETE /api/tasks/:id"].source == "found" and by_key["DELETE /api/tasks/:id"].blocked
    assert by_key["POST /api/auth/login"].source == "inferred"  # Claude's own
    assert "GET /" not in by_key  # the un-prefixed copies were matched, not repeated
    assert {e.name: e.source for e in p.entities} == {"Task": "found", "List": "found"}
    assert {pg.route: pg.source for pg in p.pages} == {"/tasks/:id": "found", "/": "found"}
    assert p.skills[0].name == "tasks" and p.blocked_paths == ["^/api/auth(/|$)", "DELETE ^/api/tasks/[^/]+$"]  # bad regex dropped
    assert p.colours.found and p.colours.light.get("accent")
    assert fresh.colours == p.colours.model_dump(mode="json")
    assert stored.switches() == {"GET /api/tasks": True, "POST /api/tasks": True, "DELETE /api/tasks/:id": False,
                                 "POST /api/auth/login": False}

    assert {path for path, _ in await repo.paths(project.id)} >= {"README.md", "server/src/routes/tasks.ts"}
    assert ".env" not in {path for path, _ in await repo.paths(project.id)}
    assert (await repo.search(project.id, ["createtask"], 5))[0].path == "server/src/routes/tasks.ts"
    assert _temp_dirs() <= before  # nothing left behind


async def test_a_bigger_repo_is_read_in_parts(monkeypatch):
    s = config.settings()
    monkeypatch.setattr(s, "onboard_part_chars", 400)
    monkeypatch.setattr(s, "onboard_read_parts", 2)
    notes = ai(call("record_notes", {"files": [{"path": "README.md", "purpose": "what it is"}],
                                     "purpose_clues": ["a to-do app"], "mounts": ["routes/tasks.ts is mounted at /api/tasks"]}, "n"))
    parts = [ai(call(t["name"], {k: v for k, v in PROFILE_ARGS.items() if k in t["input_schema"]["properties"]}, t["name"]))
             for t in profiler.SPLIT]  # the profile in three calls at the same time
    model = Script(replies=[notes, notes.model_copy(), *parts], seen=[])
    repo = MemoryProjectRepo()
    runner = Runner(repo, lambda: model, FakeSource())
    project, run, task = await _start(runner, repo)
    await task
    done = await repo.run(project.id, run.id)
    assert done.status == "needs_review" and done.model_calls == 5
    assert done.stats["read"]["parts"] == 2 and done.stats["read"]["unreadImportant"]
    assert "Notes from reading the repository in 2 parts" in model.seen[-1][1].content
    stored = await repo.profile(project.id, (await repo.project("wsp_1", project.id)).latest_profile_id)
    p = stored.profile  # put together again as if it were one
    assert p.name == "Todo" and p.skills[0].name == "tasks" and "GET /api/tasks" in {e.key for e in p.endpoints} and p.prompt_ideas
    assert stored.profile.read_partly and "weren't read" in stored.profile.notes[0]


async def test_a_reply_in_the_wrong_shape_is_asked_again_then_fails():
    model = Script(replies=[ai(text="Here is the profile!"), ai(text="Sorry")], seen=[])
    repo = MemoryProjectRepo()
    runner = Runner(repo, lambda: model, FakeSource())
    project, run, task = await _start(runner, repo)
    await task
    done = await repo.run(project.id, run.id)
    assert done.status == "failed" and "expected shape" in done.error and done.model_calls == 2
    assert [s.state for s in done.steps][-2:] == ["failed", "skipped"]
    assert "Call the write_profile tool" in model.seen[1][1].content


async def test_download_failures_and_empty_repos():
    repo = MemoryProjectRepo()
    runner = Runner(repo, lambda: Script(replies=[], seen=[]),
                    FakeSource(fail_download=SourceError("repo_too_large", "The repository is bigger than 100 MB.", 413)))
    project, run, task = await _start(runner, repo)
    await task
    done = await repo.run(project.id, run.id)
    assert done.status == "failed" and done.error == "The repository is bigger than 100 MB."
    assert [s.state for s in done.steps] == ["done", "failed", "skipped", "skipped", "skipped", "skipped"]

    runner.source = FakeSource(files={".env": "X=1", "logo.png": b"\x00\x01"})
    project2, run2, task2 = await _start(runner, repo, "dev")
    await task2
    assert (await repo.run(project2.id, run2.id)).error == "The repository has no text files Kohda can read."


async def test_cancel_stops_at_once_and_cleans_up():
    before = _temp_dirs()
    repo = MemoryProjectRepo()
    runner = Runner(repo, lambda: Script(replies=[], seen=[]), FakeSource(slow=5))
    project, run, task = await _start(runner, repo)
    await asyncio.sleep(0.05)
    stopped = await runner.cancel(await repo.run(project.id, run.id))
    assert stopped.status == "cancelled" and task.done()
    assert [s.state for s in stopped.steps][:2] == ["done", "skipped"]
    assert _temp_dirs() <= before


async def test_restart_marks_runs_interrupted_and_shutdown_too():
    repo = MemoryProjectRepo()
    project = await repo.create_project("wsp_1", ANN.id, "todo", "acme/todo", 1, True, "main")
    stale = await repo.add_run(project.id, ANN.id, "main")
    elsewhere = await repo.add_run(project.id, ANN.id, "main")  # another Kohda (local or Render) still working on it
    repo.beats[stale.id] = datetime.now(UTC) - timedelta(minutes=10)
    leftover = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX))
    os.utime(leftover, (0, 0))  # from long ago
    runner = Runner(repo, lambda: Script(replies=[], seen=[]), FakeSource(slow=5))
    await runner.recover()
    assert (await repo.run(project.id, stale.id)).status == "interrupted" and not leftover.exists()
    assert (await repo.run(project.id, elsewhere.id)).status == "queued"

    _, run, _ = await _start(runner, repo)
    await asyncio.sleep(0.05)
    await runner.stop()
    assert (await repo.run(project.id, run.id)).status == "interrupted"


async def test_a_run_cancelled_by_another_kohda_stops_and_is_not_written_over():
    repo = MemoryProjectRepo()
    other = Runner(repo, lambda: Script(replies=[], seen=[]), FakeSource())  # e.g. Render, which isn't running it
    runner = Runner(repo, lambda: Script(replies=[], seen=[]), FakeSource(slow=0.2))
    project, run, task = await _start(runner, repo)
    await asyncio.sleep(0.05)
    stopped = await other.cancel(await repo.run(project.id, run.id))
    assert stopped.status == "cancelled"
    await asyncio.wait_for(task, timeout=5)
    done = await repo.run(project.id, run.id)
    assert done.status == "cancelled" and done.finished_at == stopped.finished_at


async def test_runs_wait_their_turn(monkeypatch):
    monkeypatch.setattr(config.settings(), "onboard_concurrency", 1)
    repo = MemoryProjectRepo()
    runner = Runner(repo, lambda: Script(replies=[], seen=[]), FakeSource(slow=5))
    first, run1, _ = await _start(runner, repo)
    second, run2, _ = await _start(runner, repo, "dev")
    await asyncio.sleep(0.05)
    assert (await repo.run(first.id, run1.id)).status == "running"
    assert (await repo.run(second.id, run2.id)).status == "queued"
    await runner.stop()


def test_merge_keeps_found_endpoints_claude_missed():
    from kohda.projects.extractors import Findings
    from kohda.projects.mapper import RepoMap
    from kohda.projects.models import Endpoint

    found = Findings(endpoints=[Endpoint(method="GET", path="/health", file="a.ts", line=3)])
    p = profiler.merge({**PROFILE_ARGS, "endpoints": []}, RepoMap(root=Path(".")), found, profiler.Selection([], []))
    assert [(e.key, e.source) for e in p.endpoints] == [("GET /health", "found")]


async def test_the_apps_colours_are_saved_before_the_profile_is_written():
    repo, model = MemoryProjectRepo(), Script(replies=[profile_reply()], seen=[])
    at_step: dict[str, bool] = {}
    save = repo.save_run

    async def watch(run):
        step = next((s.name for s in run.steps if s.state == "running"), None)
        if step:
            at_step.setdefault(step, bool((await repo.project_by_id(run.project_id)).colours))
        return await save(run)

    repo.save_run = watch
    _, _, task = await _start(Runner(repo, lambda: model, FakeSource()), repo)
    await task
    assert at_step["map"] is False and at_step["read"] is True


async def test_starting_leaves_another_kohdas_work_alone(tmp_path, monkeypatch):
    """Two Kohdas on one machine: the one that starts must not empty the folder the other is onboarding from."""
    import time

    from kohda.projects import runner as module
    from kohda.projects.repository import MemoryProjectRepo

    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    busy, old = tmp_path / f"{module.TEMP_PREFIX}busy", tmp_path / f"{module.TEMP_PREFIX}old"
    for folder in (busy, old):
        folder.mkdir()
    os.utime(old, (time.time() - module.LEFTOVER - 60,) * 2)
    await module.Runner(MemoryProjectRepo(), lambda: None).recover()
    assert busy.exists() and not old.exists()


def test_the_split_covers_the_whole_profile():
    whole = set(profiler.PROFILE_TOOL["input_schema"]["properties"])
    assert sorted(f for t in profiler.SPLIT for f in t["input_schema"]["properties"]) == sorted(whole)


async def test_together_stops_the_rest_when_one_fails():
    went_on = []

    async def slow():
        await asyncio.sleep(0.2)
        went_on.append(1)

    async def fails():
        raise ValueError("no")

    with pytest.raises(ValueError):
        await profiler.together(slow(), fails())
    await asyncio.sleep(0.25)
    assert not went_on
