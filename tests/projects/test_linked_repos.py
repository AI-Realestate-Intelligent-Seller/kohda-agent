"""Projects of more than one repo: Kohda finds the backend, and onboarding reads both."""

from __future__ import annotations

from projects_support import TODO_APP, profile_reply
from test_projects_api import _onboard, _team, _wait, cloud  # noqa: F401  (the fixture)

from kohda.projects import linking, service
from kohda.projects.github_source import RepoInfo
from kohda.projects.models import Project

API = {"README.md": "# todo-api\nThe to-do app's API.", "routes/notes.ts": "router.get('/api/notes', list)\n"}


def test_find_link_and_onboard_the_backend(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    source = service.runner().source
    source.files = {**TODO_APP, "web/src/api/client.ts": "export const api = axios.create({ baseURL: 'https://todo-api.onrender.com/v1' })\n"}
    source.others["acme/todo-api"] = (RepoInfo("acme/todo-api", 3, True, "main", "", None,
                                               homepage="https://todo-api.onrender.com"), API)
    pid = _onboard(client, model, ws)["id"]
    base = f"/workspaces/{ws}/projects/{pid}"

    found = client.get(f"{base}/linked/suggestions").json()
    assert found["apiHosts"] == ["todo-api.onrender.com"]
    assert [s["repo"] for s in found["suggestions"]] == ["acme/todo-api"]
    assert "todo-api.onrender.com" in found["suggestions"][0]["why"]

    model.replies.append(profile_reply())
    linked = client.post(f"{base}/linked", json={"repo": "acme/todo-api"})
    assert linked.status_code == 201, linked.text
    assert linked.json()["linked"] == [{"repo": "acme/todo-api", "branch": "main", "private": True}]
    run = _wait(client, ws, pid, linked.json()["run"]["id"])
    assert run["status"] == "needs_review", run
    assert [r["repo"] for r in run["stats"]["repos"]] == ["acme/todo", "acme/todo-api"]
    download = next(s for s in run["steps"] if s["name"] == "download")["detail"]
    assert "from 2 repos" in download
    paths = [p for p, _ in __import__("asyncio").run(service.repo().paths(pid))]
    assert "todo-api/routes/notes.ts" in paths and any(p.startswith("todo/") for p in paths)
    assert client.post(f"{base}/linked", json={"repo": "acme/todo-api"}).json()["error"]["code"] == "already_linked"
    assert client.get(f"{base}/linked/suggestions").json()["suggestions"] == []

    model.replies.append(profile_reply())
    gone = client.delete(f"{base}/linked/acme/todo-api").json()
    assert gone["linked"] == []
    _wait(client, ws, pid, gone["run"]["id"])


def test_rank_by_name():
    from datetime import UTC, datetime

    at = datetime.now(UTC)
    p = Project(id="p", workspace_id="w", name="shop-web", repo_full_name="acme/shop-web", repo_id=1, private=True, branch="main",
                latest_profile_id=None, approved_profile_id=None, created_by=None, created_at=at, updated_at=at)
    repos = [RepoInfo(n, i, True, "main", "", None) for i, n in enumerate(["acme/shop-web", "acme/shop-api", "acme/blog", "bob/shop-server"])]
    ranked = linking.rank(p, repos, [], {})
    assert [s.repo for s in ranked] == ["acme/shop-api", "bob/shop-server"]
    assert linking.stem("shop_frontend") == "shop" and linking.stem("Shop-API") == "shop"


def test_several_repos_from_the_start_and_another_main(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    service.runner().source.others["acme/todo-api"] = (RepoInfo("acme/todo-api", 3, False, "main", "", None), API)
    model.replies.append(profile_reply())
    url = f"/workspaces/{ws}/projects"
    assert client.post(url, json={"repo": "acme/todo", "others": [{"repo": "acme/nope"}]}).status_code == 404
    assert client.get(url).json() == []  # nothing half made
    made = client.post(url, json={"repo": "acme/todo", "others": [{"repo": "acme/todo-api"}, {"repo": "acme/todo"}]}).json()
    pid = made["id"]
    assert made["linked"] == [{"repo": "acme/todo-api", "branch": "main", "private": False}]
    run = _wait(client, ws, pid, made["latestRun"]["id"])
    assert [r["repo"] for r in run["stats"]["repos"]] == ["acme/todo", "acme/todo-api"]  # one run read both

    base = f"{url}/{pid}"
    assert client.post(f"{base}/main", json={"repo": "acme/other"}).status_code == 404
    changed = client.post(f"{base}/main", json={"repo": "acme/todo-api"}).json()
    assert changed["repo"] == "acme/todo-api" and changed["name"] == "todo-api" and changed["private"] is False
    assert changed["linked"] == [{"repo": "acme/todo", "branch": "main", "private": True}]
    assert changed["latestRun"]["id"] == run["id"]  # nothing was read again
    back = client.post(f"{base}/main", json={"repo": "acme/todo"}).json()
    assert back["repo"] == "acme/todo" and back["linked"][0]["repo"] == "acme/todo-api"


def test_adding_a_repo_while_it_runs_starts_again_with_both(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    source = service.runner().source
    source.others["acme/todo-api"] = (RepoInfo("acme/todo-api", 3, True, "main", "", None), API)
    source.slow = 5
    made = client.post(f"/workspaces/{ws}/projects", json={"repo": "acme/todo"}).json()
    source.slow = 0
    model.replies.append(profile_reply())
    linked = client.post(f"/workspaces/{ws}/projects/{made['id']}/linked", json={"repo": "acme/todo-api"}).json()
    assert _wait(client, ws, made["id"], made["latestRun"]["id"])["status"] == "cancelled"
    run = _wait(client, ws, made["id"], linked["run"]["id"])
    assert run["status"] == "needs_review" and len(run["stats"]["repos"]) == 2


def test_another_repo_changes_branch_even_when_it_becomes_the_main_one(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    source = service.runner().source
    source.others["acme/todo-api"] = (RepoInfo("acme/todo-api", 3, False, "main", "", None), API)
    model.replies.append(profile_reply())
    made = client.post(f"/workspaces/{ws}/projects", json={"repo": "acme/todo", "others": [{"repo": "acme/todo-api"}]}).json()
    base = f"/workspaces/{ws}/projects/{made['id']}"
    _wait(client, ws, made["id"], made["latestRun"]["id"])
    source.slow = 0.5
    model.replies.append(profile_reply())
    run = client.post(f"{base}/runs", json={"repo": "acme/todo-api", "branch": "dev"}).json()
    assert run["branch"] == "main" and client.get(base).json()["linked"][0]["branch"] == "main"
    assert client.post(f"{base}/main", json={"repo": "acme/todo-api"}).status_code == 200
    done = _wait(client, ws, made["id"], run["id"])
    assert {r["repo"]: r["branch"] for r in done["stats"]["repos"]} == {"acme/todo": "main", "acme/todo-api": "dev"}
    view = client.get(base).json()
    assert (view["repo"], view["branch"]) == ("acme/todo-api", "dev") and view["linked"][0]["branch"] == "main"

    # taking the other repo out meanwhile doesn't lose the change
    source.slow = 5
    client.post(f"{base}/runs", json={"branch": "main"})
    source.slow = 0
    model.replies.append(profile_reply())
    out = client.delete(f"{base}/linked/acme/todo").json()
    _wait(client, ws, made["id"], out["run"]["id"])
    assert client.get(base).json()["branch"] == "main"
