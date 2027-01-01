"""What coding tasks cost and how long they took: the price list, the time added up, a project's totals, the Analytics
page's API (with who may see it) and older tasks that have no data ("—", never 0)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from test_coding_desk import FakeAgent, desk_env  # noqa: F401  (the fixtures)
from test_projects_api import BEN, _onboard, _team, cloud  # noqa: F401

from kohda.coding import chat as coding_chat
from kohda.coding import costs
from kohda.coding import service as desk
from kohda.coding.agent import SessionState, usage_of
from kohda.coding.models import Task
from kohda.core.config import settings

T0 = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)


def _task(**kw) -> Task:
    base = {"id": "cod_1", "workspace_id": "wsp_1", "project_id": "prj_1", "number": 1, "created_by": "usr_1",
            "title": "A task", "details": "", "status": "merged", "base_branch": "main", "branch": "kohda/task-1",
            "created_at": T0, "updated_at": T0}
    return Task(**{**base, **kw})


def _phase(kind: str, start_min: float, minutes: float | None, cost: float = 0.0) -> dict:
    began = T0 + timedelta(minutes=start_min)
    return {"kind": kind, "model": "claude-opus-5-5", "startedAt": began.isoformat(),
            "finishedAt": (began + timedelta(minutes=minutes)).isoformat() if minutes is not None else None,
            "base": {}, "tokens": dict.fromkeys(costs.TOKENS, 0), "costUsd": cost}


def test_cost_comes_from_the_price_list(monkeypatch):
    tokens = {"input": 1_000_000, "output": 100_000, "cache_read": 2_000_000, "cache_write": 0}
    assert costs.cost_of("claude-opus-5-5", tokens) == pytest.approx(5 + 2.5 + 1)
    assert costs.cost_of("claude-sonnet-4-5", tokens, reported=9) == pytest.approx(3 + 1.5 + 0.6)
    assert costs.cost_of("some-new-model", tokens, reported=0.37) == 0.37  # not priced: Anthropic's own figure
    assert costs.cost_of("claude-opus-5-5", dict.fromkeys(costs.TOKENS, 0), reported=0.2) == 0.2  # no token counts
    monkeypatch.setitem(settings().model_prices, "some-new-model", {"input": 1, "output": 2})
    assert costs.cost_of("some-new-model", tokens) == pytest.approx(1 + 0.2)


def test_the_sessions_tokens_are_read():
    assert usage_of({"usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 7,
                               "cache_creation": {"ephemeral_5m_input_tokens": 2, "ephemeral_1h_input_tokens": 1}}}) == {
        "input": 10, "output": 5, "cache_read": 7, "cache_write": 3}
    assert usage_of({}) == dict.fromkeys(costs.TOKENS, 0)


def test_each_step_is_priced_from_the_tokens_it_used():
    t = _task(status="planning")
    costs.start(t, "plan", T0.isoformat())
    costs.update(t, {"input": 100_000, "output": 10_000}, 0.9)
    costs.end(t, (T0 + timedelta(minutes=3)).isoformat())
    costs.start(t, "build", (T0 + timedelta(minutes=10)).isoformat())
    costs.update(t, {"input": 300_000, "output": 50_000, "cache_read": 1_000_000}, 2.5)
    plan, build = t.phases
    assert plan["tokens"] == {"input": 100_000, "output": 10_000, "cache_read": 0, "cache_write": 0}
    assert plan["costUsd"] == pytest.approx(0.5 + 0.25)
    assert build["tokens"] == {"input": 200_000, "output": 40_000, "cache_read": 1_000_000, "cache_write": 0}
    assert build["costUsd"] == pytest.approx(1 + 1 + 0.5)
    assert costs.task_cost(t) == pytest.approx(3.25)


def test_time_taken_adds_up_the_steps_and_the_total_runs_to_the_end():
    t = _task(phases=[_phase("plan", 0, 4.5), _phase("replan", 20, 2), _phase("build", 60, 12)],
              finished_at=T0 + timedelta(hours=3))
    assert costs.active_seconds(t) == (4.5 + 2 + 12) * 60
    assert costs.total_seconds(t) == 3 * 3600
    open_task = _task(status="building", phases=[_phase("plan", 0, 5), _phase("build", 10, None)])
    now = T0 + timedelta(minutes=30)
    assert costs.active_seconds(open_task, now) == (5 + 20) * 60 and costs.total_seconds(open_task, now) == 30 * 60
    assert costs.phases_json(t)[1] | {"startedAt": None, "finishedAt": None} == {
        "kind": "replan", "label": "New plan", "model": "claude-opus-5-5", "startedAt": None, "finishedAt": None,
        "seconds": 120, "inputTokens": 0, "outputTokens": 0, "cacheReadTokens": 0, "cacheWriteTokens": 0, "costUsd": 0.0}


def test_older_tasks_have_no_data_not_zero():
    old = _task()
    assert costs.summary_json(old) == {"costUsd": None, "timeSeconds": None, "totalSeconds": None}
    assert costs.summary_json(_task(cost_usd=0.42))["costUsd"] == 0.42  # the cost it saved is kept
    assert costs.stats([old]) == {"tasks": 1, "merged": 1, "byStatus": {"merged": 1}, "costUsd": None, "seconds": None,
                                  "avgCostUsd": None, "avgSeconds": None}
    mixed = costs.stats([old, _task(status="ready", phases=[_phase("plan", 0, 10, 0.5)]),
                         _task(phases=[_phase("plan", 0, 20, 1.5)])])
    assert mixed["tasks"] == 3 and mixed["merged"] == 2 and mixed["costUsd"] == 2 and mixed["seconds"] == 1800
    assert mixed["avgCostUsd"] == 1 and mixed["avgSeconds"] == 900  # over the tasks with data only


def test_formats():
    assert [costs.money(x) for x in (None, 0, 0.0042, 0.5, 12.345)] == ["—", "$0.00", "$0.0042", "$0.50", "$12.35"]
    assert [costs.duration(x) for x in (None, 45, 272, 4320)] == ["—", "45s", "4m 32s", "1h 12m"]


class Metered(FakeAgent):
    """A session whose tokens grow by one step's worth each time the AI stops."""

    def __init__(self) -> None:
        super().__init__()
        self.used = dict.fromkeys(costs.TOKENS, 0)

    def spend(self, input_tokens: int, output_tokens: int) -> None:
        self.used["input"] += input_tokens
        self.used["output"] += output_tokens

    async def read(self, session_id, since):
        new = [e for e in self.events if not since or e["processed_at"] > since]
        return SessionState(status=self.status, cost_usd=0.42, events=new, usage=dict(self.used))


def _run_task(client, fake: Metered, base: str, title: str) -> str:
    """Plan → build → ready → approve, the AI using 100k in / 10k out for each step."""
    fake.used = dict.fromkeys(costs.TOKENS, 0)  # a new session
    task = client.post(base, json={"title": title}).json()
    url = f"{base}/{task['id']}"
    fake.files[desk.repo().tasks[task["id"]].plan_file] = "What you'll get:\n- It"  # type: ignore[attr-defined]
    fake.spend(100_000, 10_000)
    fake.idle()
    assert client.get(url).json()["status"] == "plan_ready"
    client.post(f"{url}/build")
    fake.spend(100_000, 10_000)
    fake.changes = (f"f-{task['id']}", {"summary": "Done.", "base": "abc", "files": [{"path": "a.ts", "status": "added", "content": "eA=="}]})
    fake.idle()
    assert client.get(url).json()["status"] == "ready"
    assert client.post(f"{url}/approve").json()["status"] == "merged"
    return task["id"]


@pytest.fixture
def metered(desk_env):  # noqa: F811
    client, sign_in, model, _, _ = desk_env
    fake = Metered()
    desk.use(desk.repo(), fake)
    return client, sign_in, model, fake


def test_a_projects_tasks_show_cost_and_time_and_their_totals(metered):
    client, sign_in, model, fake = metered
    ws = _team(client, sign_in)
    project = _onboard(client, model, ws)
    base = f"/workspaces/{ws}/projects/{project['id']}/coding"
    tid = _run_task(client, fake, base, "Add reminders")
    one = client.get(f"{base}/{tid}").json()
    assert [p["kind"] for p in one["phases"]] == ["plan", "build"]
    assert [p["costUsd"] for p in one["phases"]] == [0.75, 0.75] and one["costUsd"] == 1.5
    assert one["phases"][0]["inputTokens"] == 100_000 and one["phases"][1]["outputTokens"] == 10_000
    assert one["timeSeconds"] is not None and one["totalSeconds"] is not None and one["finishedAt"]
    assert one["reportedCostUsd"] == 0.42

    t = desk.repo().tasks[tid]  # type: ignore[attr-defined]
    old = desk.repo().tasks  # type: ignore[attr-defined]
    from dataclasses import replace

    old["cod_old"] = replace(t, id="cod_old", number=99, title="From before", phases=[], usage={}, finished_at=None, cost_usd=0)
    listed = client.get(base).json()
    rows = {x["number"]: x for x in listed["tasks"]}
    assert rows[99]["costUsd"] is None and rows[99]["timeSeconds"] is None  # shown as "—"
    assert rows[1]["costUsd"] == 1.5 and "phases" in rows[1]
    stats = listed["stats"]
    assert stats["tasks"] == 2 and stats["merged"] == 2 and stats["costUsd"] == 1.5 and stats["avgCostUsd"] == 1.5
    assert stats["seconds"] == rows[1]["timeSeconds"] == stats["avgSeconds"]

    sign_in(client, BEN)  # members see the project's tasks and totals too
    assert client.get(base).json()["stats"]["tasks"] == 2


async def test_coding_status_tells_the_cost_and_time(monkeypatch):
    from kohda.coding.repository import MemoryCodingRepo
    from kohda.projects import service as projects
    from kohda.projects.repository import MemoryProjectRepo

    prepo = MemoryProjectRepo()
    projects.use(prepo)
    repo = MemoryCodingRepo()
    desk.use(repo, FakeAgent())
    try:
        p = await prepo.create_project("wsp_1", "usr_1", "todo", "acme/todo", 1, True, "main")
        t = await repo.add("wsp_1", p.id, "usr_1", "Reminders", "", "main")
        t.status, t.phases, t.finished_at = "merged", [_phase("plan", 0, 4 + 32 / 60, 0.0042)], T0 + timedelta(hours=1)
        t.created_at = T0
        await repo.save(t)
        old = await repo.add("wsp_1", p.id, "usr_1", "Older", "", "main")
        old.status = "merged"
        await repo.save(old)
        caller = desk.caller_for("wsp_1", "usr_1", "owner")
        listed, _ = await coding_chat.status(caller, p.id, {})
        assert "#1 Reminders: merged · time taken 4m 32s · cost $0.0042" in listed
        assert "#2 Older: merged · time taken — · cost —" in listed
        one, _ = await coding_chat.status(caller, p.id, {"number": 1})
        assert "'timeTaken': '4m 32s'" in one and "'totalTime': '1h 0m'" in one and "'cost': '$0.0042'" in one
        assert "Plan: 4m 32s, $0.0042" in one
    finally:
        projects.use(None)
        desk.use(None)


def test_analytics_across_projects_for_owners_and_admins(metered):
    client, sign_in, model, fake = metered
    ws = _team(client, sign_in)
    first = _onboard(client, model, ws)
    base = f"/workspaces/{ws}/projects/{first['id']}/coding"
    a = _run_task(client, fake, base, "Alpha")
    b = _run_task(client, fake, base, "Beta")
    from dataclasses import replace

    from kohda.projects import service as projects_service

    rows = projects_service.repo().rows  # type: ignore[attr-defined]
    rows["prj_second"] = replace(rows[first["id"]], id="prj_second", name="second")
    tasks = desk.repo().tasks  # type: ignore[attr-defined]
    tasks["cod_x"] = replace(tasks[a], id="cod_x", project_id="prj_second", number=1, title="Gamma", phases=[], usage={},
                             cost_usd=0, created_at=datetime(2020, 1, 5, tzinfo=UTC))
    tasks["cod_other_ws"] = replace(tasks[a], id="cod_other_ws", workspace_id="wsp_other", title="Not ours")
    url = f"/workspaces/{ws}/analytics/coding"

    got = client.get(url).json()
    assert got["total"] == 3 and {t["title"] for t in got["tasks"]} == {"Alpha", "Beta", "Gamma"}
    assert got["stats"]["tasks"] == 3 and got["stats"]["costUsd"] == 3 and got["stats"]["avgCostUsd"] == 1.5
    assert {p["id"] for p in got["projects"]} == {first["id"], "prj_second"}
    gamma = next(t for t in got["tasks"] if t["title"] == "Gamma")
    assert gamma["costUsd"] is None and gamma["timeSeconds"] is None and gamma["projectName"] == "second"
    assert set(gamma) >= {"id", "projectId", "number", "title", "status", "createdAt", "timeSeconds", "costUsd"}

    assert [t["title"] for t in client.get(url, params={"sort": "title", "order": "asc"}).json()["tasks"]] == ["Alpha", "Beta", "Gamma"]
    assert client.get(url, params={"sort": "cost"}).json()["tasks"][-1]["title"] == "Gamma"  # no data: last
    assert client.get(url, params={"sort": "cost", "order": "asc"}).json()["tasks"][-1]["title"] == "Gamma"
    assert [t["id"] for t in client.get(url, params={"project": first["id"]}).json()["tasks"]] == [b, a]
    assert [t["title"] for t in client.get(url, params={"until": "2020-01-31"}).json()["tasks"]] == ["Gamma"]
    assert client.get(url, params={"since": "2020-01-06"}).json()["total"] == 2
    paged = client.get(url, params={"size": 2, "page": 2}).json()
    assert paged["total"] == 3 and len(paged["tasks"]) == 1 and paged["page"] == 2
    assert client.get(url, params={"sort": "nope"}).status_code in (400, 422)

    sign_in(client, BEN)  # a member
    denied = client.get(url)
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "forbidden"
    assert client.get("/workspaces/wsp_other/analytics/coding").status_code == 404  # not their workspace
