"""PostgresAgentRepo against a real database (KOHDA_CLOUD_TEST_DATABASE_URL, a throwaway one: see test_projects_postgres)."""

from __future__ import annotations

from dataclasses import replace

from test_projects_postgres import pytestmark, repos  # noqa: F401  (the fixture, and the skip without a database)

from kohda.agents.models import Draft
from kohda.agents.repository import PostgresAgentRepo
from kohda.cloud.models import Profile

ONE = Draft("Writer", "Captions", "Write.", ("web", "gmail"))


async def test_agents_versions_and_chats(repos):  # noqa: F811
    cloud, projects = repos
    repo = PostgresAgentRepo(projects.pool)
    ann = await cloud.sign_in(Profile(provider="google", subject="g1", email="ann@example.test", name="Ann"))
    ben = await cloud.sign_in(Profile(provider="google", subject="g2", email="ben@example.test", name="Ben"))
    ws, other = await cloud.create_workspace(ann.id, "One"), await cloud.create_workspace(ann.id, "Two")

    a = await repo.add(ws.id, ann.id, "Ann", ONE)
    assert (a.draft, a.version, a.shared, a.creator) == (ONE, 1, False, "Ann")
    assert await repo.get(other.id, a.id) is None and await repo.visible(ws.id, ben.id) == []

    two = replace(ONE, instructions="Shorter.", tools=())
    assert await repo.save(a, two, ann.id, "Ann") and not await repo.save(a, ONE, ann.id, "Ann")  # the second is late
    assert [(v.version, v.draft, v.saved_by) for v in await repo.versions(a.id)] == [(2, two, "Ann"), (1, ONE, "Ann")]

    await repo.set_shared(a.id, True)
    assert [x.id for x in await repo.visible(ws.id, ben.id)] == [a.id] and await repo.count_shared(ws.id) == 1
    private = await repo.add(ws.id, ann.id, "Ann", ONE)
    await repo.member_left(ws.id, ann.id)
    assert await repo.get(ws.id, private.id) is None and await repo.get(ws.id, a.id)

    await repo.link_thread("t1", a.id)
    await repo.link_thread("t1", private.id)  # a chat keeps its agent
    await repo.delete(a.id)
    assert await repo.thread_agent("t1") == a.id and await repo.get(ws.id, a.id) is None and await repo.get(ws.id, a.id, deleted=True)
    assert not await repo.save(replace(a, version=2), ONE, ann.id, "Ann")


async def test_an_apps_agents_are_its_own(repos):  # noqa: F811
    cloud, projects = repos
    repo = PostgresAgentRepo(projects.pool)
    ann = await cloud.sign_in(Profile(provider="google", subject="g1", email="ann@example.test", name="Ann"))
    ben = await cloud.sign_in(Profile(provider="google", subject="g2", email="ben@example.test", name="Ben"))
    ws = await cloud.create_workspace(ann.id, "One")
    app = await projects.app_project(ws.id, ann.id, "Hub", "https://hub.example.test")
    a = await repo.add(ws.id, ann.id, "Ann", ONE, app.id, shared=True)
    assert a.project_id == app.id and a.shared
    assert await repo.visible(ws.id, ann.id) == [] and [x.id for x in await repo.visible(ws.id, ben.id, app.id)] == [a.id]
    assert (await repo.count_shared(ws.id), await repo.count_shared(ws.id, app.id)) == (0, 1)
    await repo.set_shared(a.id, False)
    assert await repo.visible(ws.id, ben.id, app.id) == [] and [x.id for x in await repo.visible(ws.id, ben.id, app.id, True)] == [a.id]
