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
