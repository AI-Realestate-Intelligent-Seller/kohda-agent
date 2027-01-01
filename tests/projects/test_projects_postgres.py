"""PostgresProjectRepo against a real database. Skipped unless KOHDA_CLOUD_TEST_DATABASE_URL names a throwaway Postgres
(its `cloud` schema is dropped and made again), e.g. docker run --rm -e POSTGRES_PASSWORD=test -p 55439:5432 postgres:17-alpine"""

from __future__ import annotations

import os

import pytest

from kohda.cloud import migrate
from kohda.cloud.models import Profile as SignIn
from kohda.cloud.repository import PostgresCloudRepo
from kohda.projects.models import Chunk, Edits, Endpoint, FileRow, Profile
from kohda.projects.repository import DuplicateProject, PostgresProjectRepo

URL = os.environ.get("KOHDA_CLOUD_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="KOHDA_CLOUD_TEST_DATABASE_URL is not set")


@pytest.fixture
async def repos():
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    pool = AsyncConnectionPool(URL, open=False, max_size=4, kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row})
    await pool.open()
    async with pool.connection() as conn:
        await conn.execute("drop schema if exists cloud cascade")
        await migrate.migrate(conn)
    yield PostgresCloudRepo(pool), PostgresProjectRepo(pool)
    await pool.close()


async def test_projects_runs_profiles_and_search(repos):
    cloud, repo = repos
    ann = await cloud.sign_in(SignIn(provider="google", subject="g1", email="ann@example.test", name="Ann"))
    one = await cloud.create_workspace(ann.id, "One")
    two = await cloud.create_workspace(ann.id, "Two")

    p = await repo.create_project(one.id, ann.id, "todo", "acme/todo", 1, True, "main")
    with pytest.raises(DuplicateProject) as dup:
        await repo.create_project(one.id, ann.id, "todo", "ACME/todo", 1, True, "main")
    assert dup.value.project_id == p.id
    other = await repo.create_project(two.id, ann.id, "todo", "acme/todo", 1, True, "main")  # another workspace may
    assert await repo.project(two.id, p.id) is None and [x.id for x in await repo.projects(one.id)] == [p.id]

    run = await repo.add_run(p.id, ann.id, "main")
    assert run.status == "queued" and run.steps[0].name == "access"
    run.status, run.cost_usd, run.stats, run.commit_sha = "running", 0.1234, {"a": 1}, "f" * 40
    run.steps[0].state = "done"
    await repo.save_run(run)
    again = await repo.run(p.id, run.id)
    assert again.status == "running" and again.cost_usd == 0.1234 and again.steps[0].state == "done" and again.stats == {"a": 1}
    assert (await repo.latest_runs([p.id, other.id]))[p.id].id == run.id
    assert await repo.interrupt_stale(120) == 0  # its heartbeat is fresh: another Kohda may be working on it
    await repo.heartbeat(run.id)
    assert await repo.interrupt_stale(0) == 1 and await repo.run_status(run.id) == "interrupted"
    run.status = "running"
    assert await repo.save_run(run) is False and await repo.run_status(run.id) == "interrupted"  # never written over

    sp = await repo.add_profile(p.id, run.id, "f" * 40, Profile(name="Todo", endpoints=[Endpoint(method="POST", path="/tasks", change=True)]),
                                Edits())
    assert (await repo.project(one.id, p.id)).latest_profile_id == sp.id
    await repo.save_edits(p.id, sp.id, Edits(summary="Ours", endpoint_switches={"POST /tasks": True}), ann.id)
    await repo.approve(p.id, sp.id, ann.id)
    fresh = await repo.profile(p.id, sp.id)
    assert fresh.effective().summary == "Ours" and fresh.switches() == {"POST /tasks": True} and fresh.approved_at
    assert (await repo.project(one.id, p.id)).approved_profile_id == sp.id

    files = [FileRow("src/tasks.ts", "TypeScript", 120, 3, "export function createTask() {}\n// due dates\n"),
             FileRow("README.md", "Markdown", 30, 1, "# Todo\nA to-do app")]
    chunks = [Chunk("src/tasks.ts", 1, 3, "code", "createTask", "export function createTask() {} create task due dates"),
              Chunk("README.md", 1, 2, "doc", "Todo", "# Todo A to-do app")]
    await repo.replace_files(p.id, files, chunks)
    await repo.replace_files(other.id, files[:1], chunks[:1])
    hits = await repo.search(p.id, ["create", "task"], 5)
    assert hits[0].path == "src/tasks.ts" and hits[0].symbol == "createTask"
    assert (await repo.search(p.id, ["creat"], 5))[0].path == "src/tasks.ts"  # prefixes match
    assert (await repo.search(p.id, ["createtsk"], 5))[0].path == "src/tasks.ts"  # names match loosely
    assert await repo.search(p.id, ["zebra"], 5) == [] and await repo.search(p.id, ["'; drop"], 5) == []
    assert await repo.paths(p.id) == [("README.md", 30), ("src/tasks.ts", 120)]
    assert (await repo.file(p.id, "README.md")).content.startswith("# Todo")
    assert await repo.stored_size(one.id, None) == 150 and await repo.stored_size(one.id, p.id) == 0
    await repo.replace_files(p.id, files[1:], chunks[1:])  # a new snapshot replaces the old one
    assert await repo.search(p.id, ["createtask"], 5) == []

    await repo.link_thread("thr_1", p.id)
    await repo.link_thread("thr_1", other.id)  # a chat keeps the project it started with
    assert await repo.thread_project("thr_1") == p.id
    with pytest.raises(DuplicateProject):
        await repo.create_project(one.id, ann.id, "todo", "acme/todo", 1, True, "dev") and await repo.set_branch(p.id, "dev")
    assert await repo.delete_project(one.id, p.id) and await repo.thread_project("thr_1") is None
    assert await repo.paths(p.id) == [] and not await repo.delete_project(one.id, p.id)


async def test_coding_tasks(repos):
    from kohda.coding.repository import PostgresCodingRepo

    cloud, projects = repos
    ann = await cloud.sign_in(SignIn(provider="google", subject="g1", email="ann@example.test", name="Ann"))
    ws = await cloud.create_workspace(ann.id, "One")
    p = await projects.create_project(ws.id, ann.id, "todo", "acme/todo", 1, True, "main")
    repo = PostgresCodingRepo(projects.pool)
    one = await repo.add(ws.id, p.id, ann.id, "First", "", "main")
    two = await repo.add(ws.id, p.id, ann.id, "Second", "details", "main")
    assert (one.number, one.branch, two.branch, two.status) == (1, f"kohda/task-1-{one.id[-6:]}", f"kohda/task-2-{two.id[-6:]}", "planning")
    two.status, two.cost_usd, two.pr_number = "ready", 1.2345, 7
    two.note("2026-12-24T00:00:00Z", "Ready")
    two.files = [{"path": "a.ts", "status": "added"}]
    await repo.save(two)
    again = await repo.get(p.id, two.id)
    assert again.status == "ready" and again.cost_usd == 1.2345 and again.log[0]["text"] == "Ready" and again.files[0]["path"] == "a.ts"
    assert [t.number for t in await repo.list(p.id)] == [2, 1] and await repo.get("prj_other", two.id) is None
    from kohda.coding import costs

    costs.start(two, "plan", "2026-12-24T00:00:00+00:00")
    costs.update(two, {"input": 1000, "output": 100}, 0.01)
    costs.finish(two, "2026-12-24T00:04:32+00:00")
    await repo.save(two)
    again = await repo.get(p.id, two.id)
    assert again.phases == two.phases and again.usage["input"] == 1000 and again.finished_at == two.finished_at
    assert costs.active_seconds(again) == 272 and costs.task_cost(one) is None
    light = await repo.summaries(ws.id)
    assert [t.number for t in light] == [2, 1] and light[0].phases == two.phases and light[0].log == []
    assert [t.number for t in await repo.summaries(ws.id, p.id)] == [2, 1] and await repo.summaries(ws.id, "prj_other") == []


async def test_panel(repos, monkeypatch):
    from kohda.cloud.tokens import hash_token
    from kohda.core import config
    from kohda.panel.repository import PostgresPanelRepo

    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")
    cloud, projects = repos
    ann = await cloud.sign_in(SignIn(provider="google", subject="g1", email="ann@example.test", name="Ann"))
    ws = await cloud.create_workspace(ann.id, "One")
    p = await projects.create_project(ws.id, ann.id, "todo", "acme/todo", 1, True, "main")
    assert p.colours is None
    await projects.set_colours(p.id, {"found": True, "light": {"accent": "#1D4ED8"}, "dark": {}})
    assert (await projects.project_by_id(p.id)).colours["light"] == {"accent": "#1D4ED8"}
    repo = PostgresPanelRepo(projects.pool)
    panel = await repo.create(p.id)
    assert panel.public_id.startswith("pnl_") and not panel.has_secret and (await repo.create(p.id)).public_id == panel.public_id
    secret = await repo.new_secret(p.id)
    assert await repo.secret(p.id) == secret and (await repo.panel(p.id)).has_secret
    panel.enabled, panel.origins, panel.roles, panel.role_switches = True, ["https://todo.test"], ["agent"], {"agent": {"GET /x": False}}
    assert panel.open_to_users is False
    panel.open_to_users = True
    await repo.save(panel)
    again = await repo.by_public_id(panel.public_id)
    assert again.open_to_users and again.enabled and again.origins == ["https://todo.test"] and again.role_switches == {"agent": {"GET /x": False}}

    # an app user with Ann's email is a different person, and never blocks or matches her account
    sam = await repo.app_user(p.id, "u-1", "ann@example.test", "Sam", "agent")
    same = await repo.app_user(p.id, "u-1", "sam@todo.test", "Sam Doe", "broker")
    assert same.id == sam.id and same.app_role == "broker" and same.panel_project == p.id and sam.id != ann.id
    assert (await cloud.sign_in(SignIn(provider="github", subject="h1", email="ann@example.test", name="Ann"))).id == ann.id
    await cloud.add_session(sam.id, hash_token("tok"), __import__("datetime").datetime.now(__import__("datetime").UTC)
                            + __import__("datetime").timedelta(hours=1), None)
    assert (await cloud.session_user(hash_token("tok"))).panel_project == p.id

    await repo.count(p.id, sam.id, chats=1, messages=1)
    await repo.count(p.id, sam.id, messages=1, actions=1)
    [day] = await repo.usage(p.id, 30)
    assert (day["people"], day["chats"], day["messages"], day["actions"]) == (1, 1, 2, 1)

    # the app's admin page: only its own people, and changes rather than reads
    from kohda.core.caller import Caller
    from kohda.storage.store import PostgresStore, Proposal

    store = PostgresStore(projects.pool)
    await store.setup()
    assert await repo.app_user_ids(p.id) == [sam.id] and await repo.app_user_ids("prj_other") == []
    me, other = f"{ws.id}:{sam.id}", f"{ws.id}:{ann.id}"
    for uid in (me, other):
        who = Caller(id=uid, name="Sam", email="sam@todo.test", role="", headers={})
        await store.add_usage("t", who, "m", 1, {"input": 5})
        await store.add_proposals("t", who, [Proposal(f"{uid}-get", "L", "GET", "x", {}, "s"), Proposal(f"{uid}-post", "L", "POST", "x", {}, "s")])
    log = await store.action_log(users=[me])
    assert [a["tool_call_id"] for a in log] == [f"{me}-post"]
    await store.finish(log[0]["id"], "done", "ok")
    assert await store.actions_run(30, [me]) == 1 and await store.actions_run(30, [other]) == 0 and await store.actions_run(30, []) == 0
    assert [u["questions"] for u in await store.usage(30, [me])] == [1] and await store.usage(30, []) == []


async def test_app_projects_without_a_repo(repos):
    from kohda.projects.repository import AppConnect

    cloud, repo = repos
    ann = await cloud.sign_in(SignIn(provider="google", subject="g1", email="ann@example.test", name="Ann"))
    ws = await cloud.create_workspace(ann.id, "One")
    hub = await repo.app_project(ws.id, ann.id, "Hub", "https://hub.example.com")
    assert hub.kind == "app" and hub.repo_full_name == "" and hub.repos == []
    assert (await repo.app_project(ws.id, ann.id, "Hub", "https://hub.example.com")).id == hub.id  # connecting again
    assert (await repo.app_project(ws.id, ann.id, "Shop", "https://shop.example.com")).id != hub.id
    sp = await repo.add_profile(hub.id, None, None, Profile(name="Hub"), Edits())
    await repo.approve(hub.id, sp.id, ann.id)
    await repo.set_pack(hub.id, "abc")
    fresh = await repo.project(ws.id, hub.id)
    assert (fresh.pack_hash, fresh.approved_profile_id) == ("abc", sp.id) and fresh.pack_at

    waiting = AppConnect(ws.id, ann.id, "Hub", "https://hub.example.com", "c" * 64)
    await repo.add_connect(waiting, "one", 600)
    await repo.add_connect(waiting, "late", 0)
    assert await repo.take_connect("one") == waiting and await repo.take_connect("one") is None  # once
    assert await repo.take_connect("late") is None
    # a repository is still one project per workspace and branch
    await repo.create_project(ws.id, ann.id, "todo", "acme/todo", 1, True, "main")
    with pytest.raises(DuplicateProject):
        await repo.create_project(ws.id, ann.id, "todo", "ACME/todo", 1, True, "main")


async def test_another_main_repo(repos):
    cloud, repo = repos
    ann = await cloud.sign_in(SignIn(provider="google", subject="g1", email="ann@example.test", name="Ann"))
    ws = await cloud.create_workspace(ann.id, "One")
    p = await repo.create_project(ws.id, ann.id, "crm", "acme/crm", 1, True, "main")
    api, crm = {"repo": "acme/api", "branch": "dev", "private": False}, {"repo": "acme/crm", "branch": "main", "private": True}
    await repo.set_linked(p.id, [api])
    await repo.set_main(p.id, "api", api, [crm])
    now = await repo.project(ws.id, p.id)
    assert now.repos == [("acme/api", "dev"), ("acme/crm", "main")] and now.name == "api" and not now.private and now.linked == [crm]
    await repo.create_project(ws.id, ann.id, "crm", "acme/crm", 1, True, "main")  # crm as a project of its own
    with pytest.raises(DuplicateProject):
        await repo.set_main(p.id, "crm", crm, [api])
    assert (await repo.project(ws.id, p.id)).repo_full_name == "acme/api"
