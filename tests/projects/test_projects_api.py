"""The projects API in cloud mode, end to end with a fake GitHub and a scripted Claude: pickers, onboarding, who may do
what, workspaces kept apart, review and approve, re-runs with what changed, and a chat about the project."""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlparse

import pytest
from fakes import Script, ai, call
from fastapi.testclient import TestClient
from projects_support import PROFILE_ARGS, FakeSource, profile_reply

from kohda.agent_folder import skills
from kohda.cloud import oauth
from kohda.cloud.models import Profile
from kohda.projects import service
from kohda.projects.github_source import SourceError

ANN = Profile(provider="google", subject="g-ann", email="ann@example.test", name="Ann Lee")
BEN = Profile(provider="google", subject="g-ben", email="ben@example.test", name="Ben Ray")


@pytest.fixture
def cloud(monkeypatch):
    from kohda.core import config
    from kohda.main import create_app

    s = config.settings()
    for key, value in {"mode": "cloud", "session_secret": "test-secret", "database_url": "", "web_url": "http://web.test",
                       "public_url": "http://testserver", "google_client_id": "g-id", "google_client_secret": "g-secret",
                       "github_client_id": "h-id", "github_client_secret": "h-secret", "daily_limit": 0,
                       "anthropic_api_key": "test-key"}.items():
        monkeypatch.setattr(s, key, value)
    skills.load_all.cache_clear()
    people: dict[str, Profile] = {}

    async def profile_from_code(provider, code):
        return people[code]

    monkeypatch.setattr(oauth, "profile_from_code", profile_from_code)
    model = Script(replies=[], seen=[], bound=[])

    def sign_in(client, profile: Profile) -> None:
        client.post("/auth/sign-out")
        people[profile.subject] = profile
        start = client.get("/auth/google/start", params={"next": "/w"}, follow_redirects=False)
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
        client.get("/auth/google/callback", params={"code": profile.subject, "state": state}, follow_redirects=False)

    from kohda.visitors import service as visitors

    monkeypatch.setattr(visitors, "greet_later", lambda site: None)  # it would take the next scripted reply (test_greeting.py)
    with TestClient(create_app(lambda: model)) as client:
        service.runner().source = FakeSource()
        yield client, sign_in, model
    skills.load_all.cache_clear()
    from kohda.storage import uploads

    uploads.use(uploads.HubUploads())


def _wait(client, ws: str, pid: str, rid: str) -> dict:
    for _ in range(200):
        run = client.get(f"/workspaces/{ws}/projects/{pid}/runs/{rid}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.02)
    raise AssertionError("the run didn't finish")


def _team(client, sign_in) -> str:
    """Ann's workspace with Ben as a member; Ann signed in at the end."""
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "Team"}).json()["id"]
    token = client.post(f"/workspaces/{ws}/invites", json={"email": BEN.email, "role": "member"}).json()["link"].rsplit("/", 1)[1]
    sign_in(client, BEN)
    assert client.post(f"/invites/{token}/accept").status_code == 200
    sign_in(client, ANN)
    return ws


def _onboard(client, model, ws: str) -> dict:
    model.replies.append(profile_reply())
    made = client.post(f"/workspaces/{ws}/projects", json={"repo": "https://github.com/acme/todo"})
    assert made.status_code == 201, made.text
    project = made.json()
    assert project["status"] == "onboarding" and project["branch"] == "main" and project["repo"] == "acme/todo"
    run = _wait(client, ws, project["id"], project["latestRun"]["id"])
    assert run["status"] == "needs_review", run
    return project


def test_pickers(cloud):
    client, sign_in, _ = cloud
    ws = _team(client, sign_in)
    assert [r["fullName"] for r in client.get(f"/workspaces/{ws}/github/repos", params={"q": "todo"}).json()] == ["acme/todo"]
    branches = client.get(f"/workspaces/{ws}/github/repos/acme/todo/branches").json()
    assert branches == {"defaultBranch": "main", "branches": ["main", "dev"]}  # the default first
    missing = client.get(f"/workspaces/{ws}/github/repos/acme/nope/branches")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "repo_not_found"
    assert client.get("/workspaces/wsp_other/github/repos").status_code == 404


def test_onboard_review_approve_and_rerun(cloud):
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    project = _onboard(client, model, ws)
    pid = project["id"]
    assert client.get(f"/workspaces/{ws}/projects").json()[0]["status"] == "draft"

    again = client.post(f"/workspaces/{ws}/projects", json={"repo": "acme/todo", "branch": "main"})
    assert again.status_code == 409 and again.json()["error"]["details"] == {"projectId": pid}
    bad = client.post(f"/workspaces/{ws}/projects", json={"repo": "acme/todo", "branch": "nope"})
    assert bad.status_code == 404 and bad.json()["error"]["code"] == "branch_not_found"
    assert client.post(f"/workspaces/{ws}/projects", json={"repo": "gitlab.com/x/y"}).json()["error"]["code"] == "bad_repo"

    review = client.get(f"/workspaces/{ws}/projects/{pid}/profile").json()
    assert review["approved"] is None and review["changes"] == {"first": True}
    latest = review["latest"]
    assert latest["profile"]["summary"].startswith("Todo is a to-do list app")
    assert latest["switches"]["POST /api/tasks"] is True and latest["switches"]["GET /api/tasks"] is True

    # the owner edits, then approves
    prid = latest["id"]
    edited = client.patch(f"/workspaces/{ws}/projects/{pid}/profiles/{prid}",
                          json={"summary": "Our team's to-do app.", "promptIdeas": ["What's due today?"],
                                "endpointSwitches": {"POST /api/tasks": True}})
    assert edited.status_code == 200, edited.text
    assert edited.json()["profile"]["summary"] == "Our team's to-do app." and edited.json()["switches"]["POST /api/tasks"] is True
    assert edited.json()["generated"]["summary"].startswith("Todo is")  # what onboarding wrote is kept
    blocked = client.patch(f"/workspaces/{ws}/projects/{pid}/profiles/{prid}", json={"endpointSwitches": {"DELETE /api/tasks/:id": True}})
    assert blocked.status_code == 400 and blocked.json()["error"]["code"] == "blocked"
    assert client.patch(f"/workspaces/{ws}/projects/{pid}/profiles/{prid}", json={"endpointSwitches": {"GET /nope": True}}).status_code == 400
    approved = client.post(f"/workspaces/{ws}/projects/{pid}/profiles/{prid}/approve")
    assert approved.status_code == 200 and approved.json()["status"] == "ready"
    assert approved.json()["summary"] == "Our team's to-do app." and approved.json()["promptIdeas"] == ["What's due today?"]

    # reading the same branch again writes a newer profile; the approved one stays until reviewed
    changed = {**PROFILE_ARGS, "endpoints": [*PROFILE_ARGS["endpoints"], {"method": "PATCH", "path": "/api/tasks/:id", "change": True}]}
    model.replies.append(ai(call("write_profile", changed, "p2")))
    rerun = client.post(f"/workspaces/{ws}/projects/{pid}/runs", json={"branch": "main"})
    assert rerun.status_code == 201
    assert client.post(f"/workspaces/{ws}/projects/{pid}/runs", json={}).status_code in (201, 409)  # one at a time
    _wait(client, ws, pid, rerun.json()["id"])
    view = client.get(f"/workspaces/{ws}/projects/{pid}").json()
    assert view["branch"] == "main" and view["status"] in ("review", "onboarding")
    for r in view["runs"]:
        _wait(client, ws, pid, r["id"])
    review = client.get(f"/workspaces/{ws}/projects/{pid}/profile").json()
    assert review["approved"]["id"] == prid and review["changes"]["endpointsAdded"] == ["PATCH /api/tasks/:id"]
    assert review["latest"]["switches"]["POST /api/tasks"] is True  # the owner's switches carry over
    assert client.post(f"/workspaces/{ws}/projects/{pid}/profiles/{prid}/approve").json()["error"]["code"] == "not_latest"


def test_change_branch(cloud):
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    at = f"/workspaces/{ws}/projects/{pid}"
    first = client.get(f"{at}/profile").json()["latest"]["id"]
    client.patch(f"{at}/profiles/{first}", json={"endpointSwitches": {"POST /api/tasks": False}})
    client.post(f"{at}/profiles/{first}/approve")
    assert client.post(f"{at}/runs", json={"branch": "nope"}).status_code == 404
    assert client.post(f"{at}/runs", json={"branch": "dev", "repo": "acme/other"}).json()["error"]["code"] == "not_linked"

    # the project stays on main until dev has been read, and when reading it fails
    service.runner().source = FakeSource(fail_download=SourceError("github_down", "GitHub didn't answer."))
    run = client.post(f"{at}/runs", json={"branch": "dev"}).json()
    assert run["stats"]["switch"] == {"repo": "acme/todo", "from": "main", "to": "dev", "use": True}
    assert client.get(at).json()["branch"] == "main"
    assert _wait(client, ws, pid, run["id"])["status"] == "failed"
    view = client.get(at).json()
    assert view["branch"] == "main" and view["approvedProfileId"] == first and view["status"] == "ready"

    # then the chatbot goes along by itself, with the owner's switches
    service.runner().source = FakeSource()
    model.replies.append(ai(call("write_profile", {**PROFILE_ARGS, "summary": "The new one."}, "p2")))
    _wait(client, ws, pid, client.post(f"{at}/runs", json={"branch": "dev"}).json()["id"])
    view, review = client.get(at).json(), client.get(f"{at}/profile").json()
    assert view["branch"] == "dev" and view["status"] == "ready" and view["summary"] == "The new one."
    assert review["approved"]["id"] == review["latest"]["id"] != first and review["latest"]["switches"]["POST /api/tasks"] is False

    # a project nobody approved yet still waits for its owner; two projects can't share a branch
    other = _onboard(client, model, ws)["id"]  # acme/todo at main again
    clash = client.post(f"/workspaces/{ws}/projects/{other}/runs", json={"branch": "dev"})
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "already_onboarded"
    assert client.delete(at).status_code == 204
    model.replies.append(profile_reply())
    _wait(client, ws, other, client.post(f"/workspaces/{ws}/projects/{other}/runs", json={"branch": "dev"}).json()["id"])
    view = client.get(f"/workspaces/{ws}/projects/{other}").json()
    assert view["branch"] == "dev" and view["status"] == "draft"


async def test_the_chat_button_can_be_missing_on_the_new_branch(tmp_path):
    from datetime import timedelta
    from types import SimpleNamespace

    from kohda.cloud.models import now
    from kohda.projects.repository import MemoryProjectRepo
    from kohda.projects.runner import has_chat

    (tmp_path / "a.html").write_text("<script src='https://k/kohda-panel.js'></script>")
    at = SimpleNamespace(root=tmp_path, files=[SimpleNamespace(path="a.html")])
    assert has_chat(at) is True
    (tmp_path / "a.html").write_text("<p>hi</p>")
    assert has_chat(at) is False

    before = service.repo()
    repo = MemoryProjectRepo()
    service.use(repo)
    try:
        p = await repo.create_project("w", "u", "todo", "acme/todo", 1, True, "dev")
        run = await repo.add_run(p.id, "u", "dev")
        run.status, run.stats = "needs_review", {"chatCode": False}
        await repo.save_run(run)
        merged = SimpleNamespace(status="merged", updated_at=now() - timedelta(hours=1))
        assert await service.chat_missing(p, merged) is True
        merged.updated_at = now() + timedelta(hours=1)  # added again since
        assert await service.chat_missing(p, merged) is False
        assert await service.chat_missing(p, None) is False
    finally:
        service.use(before)


def test_members_read_but_dont_change_and_workspaces_stay_apart(cloud):
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    sign_in(client, BEN)  # a member
    assert client.get(f"/workspaces/{ws}/projects").json()[0]["id"] == pid
    assert client.get(f"/workspaces/{ws}/projects/{pid}/profile").status_code == 200
    for method, path, body in [("post", "/projects", {"repo": "acme/todo", "branch": "dev"}), ("post", f"/projects/{pid}/runs", {}),
                               ("delete", f"/projects/{pid}", None)]:
        res = client.request(method.upper(), f"/workspaces/{ws}{path}", json=body)
        assert res.status_code == 403, (path, res.text)
    mine = client.post("/workspaces", json={"name": "Ben's"}).json()["id"]
    assert client.get(f"/workspaces/{mine}/projects").json() == []
    assert client.get(f"/workspaces/{mine}/projects/{pid}").status_code == 404  # not in this workspace
    # a chat in Ben's own workspace can't reach Ann's project
    missing = client.post("/ask", json={"text": "hi", "projectId": pid}, headers={"X-Kohda-Workspace": mine})
    assert missing.status_code == 404

    sign_in(client, ANN)
    assert client.delete(f"/workspaces/{ws}/projects/{pid}").status_code == 204
    assert client.get(f"/workspaces/{ws}/projects").json() == []


def test_cancel_a_run(cloud):
    client, sign_in, _ = cloud
    ws = _team(client, sign_in)
    service.runner().source = FakeSource(slow=5)
    project = client.post(f"/workspaces/{ws}/projects", json={"repo": "acme/todo"}).json()
    rid = project["latestRun"]["id"]
    stopped = client.post(f"/workspaces/{ws}/projects/{project['id']}/runs/{rid}/cancel")
    assert stopped.status_code == 200 and stopped.json()["status"] == "cancelled"
    assert client.post(f"/workspaces/{ws}/projects/{project['id']}/runs/{rid}/cancel").status_code == 409
    assert client.get(f"/workspaces/{ws}/projects/{project['id']}").json()["status"] == "failed"  # no profile yet


def test_a_chat_about_the_project(cloud):
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    h = {"X-Kohda-Workspace": ws}
    model.replies += [ai(call("project_search", {"query": "createTask"}, "c1"), call("project_read", {"path": "server/src/routes/tasks.ts"}, "c2")),
                      ai(text="Tasks are created in server/src/routes/tasks.ts (createTask).")]
    seen = len(model.seen)
    answer = client.post("/ask", json={"text": "Where are tasks created?", "projectId": pid}, headers=h)
    assert answer.status_code == 200, answer.text
    chat = answer.json()
    assert chat["project"] == {"id": pid, "name": "todo", "repo": "acme/todo"}
    assert chat["messages"][-1]["steps"][:2] == ["Searched the project", "Read tasks.ts"]
    first = model.seen[seen]
    system = first[0].content
    assert "This chat is about the project todo" in system and "hasn't reviewed" in system and "<project_profile>" in system
    assert {"project_search", "project_list", "project_read"} <= set(model.bound[-1])
    results = [m.content for m in model.seen[-1] if m.type == "tool"]
    assert any("createTask" in r and "server/src/routes/tasks.ts" in r for r in results)
    assert any("router.post('/', createTask);" in r for r in results)

    # the same chat stays about the project; a plain chat has no project tools
    model.replies.append(ai(text="Yes."))
    client.post("/ask", json={"text": "And lists?", "threadId": chat["id"]}, headers=h)
    assert "project_search" in model.bound[-1]
    model.replies.append(ai(text="Hello."))
    plain = client.post("/ask", json={"text": "hi"}, headers=h).json()
    assert plain["project"] is None and "project_search" not in model.bound[-1]


def test_allow_deletes_and_blocked_switches(cloud):
    """Deletes and blocked endpoints stay off until the owner allows them; then "all on" can include them."""
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    base = f"/workspaces/{ws}/projects/{pid}"
    prid = client.get(f"{base}/profile").json()["latest"]["id"]
    url = f"{base}/profiles/{prid}"
    blocked = {"DELETE /api/tasks/:id": True, "POST /api/auth/login": True}
    assert client.patch(url, json={"endpointSwitches": blocked}).json()["error"]["code"] == "blocked"

    allowed = client.patch(url, json={"allowDeletes": True, "endpointSwitches": blocked})
    assert allowed.status_code == 200, allowed.text
    out = allowed.json()
    assert out["allowDeletes"] is True and all(out["switches"].values())

    off = client.patch(url, json={"allowDeletes": False}).json()  # taking it back turns them off again
    assert off["switches"]["DELETE /api/tasks/:id"] is False and off["switches"]["POST /api/auth/login"] is False
    assert off["switches"]["POST /api/tasks"] is True
