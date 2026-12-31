"""A cloned project that is a public website: Kohda sees it, learns it and has nothing to ask its owner."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fakes import ai
from projects_support import PROFILE_ARGS, TODO_APP
from test_coding_desk import desk_env  # noqa: F401  (the fixture)
from test_projects_api import _team, _wait, cloud  # noqa: F401  (the fixture)

from kohda.projects import extractors, mapper, profile, service
from kohda.projects.website import is_public
from kohda.visitors import service as visitors
from kohda.visitors import website

PORTFOLIO = {
    "package.json": '{"name": "me", "dependencies": {"react": "^19", "react-router-dom": "^7", "framer-motion": "^12"}, "devDependencies": {"vite": "^7"}}',
    "index.html": "<title>Mina Ray</title><div id=root></div>",
    "src/App.tsx": "export default () => <main><h1>Mina Ray</h1><p>I design brands for small food companies in Lahore.</p></main>",
    "src/data/projects.ts": 'export const projects = [{ title: "Chai House", text: "A new logo and menu for a tea house." }]',
    ".env": "SECRET=abc",
}
LEARNED = {"name": "Mina Ray", "contact_path": "/#contact", "pages": [
    {"path": "/", "title": "Mina Ray", "text": "I design brands for small food companies in Lahore."},
    {"path": "/work", "title": "Work", "text": "Chai House: a new logo and menu for a tea house."}, {"path": "/empty", "text": " "}]}


def _map(tmp_path: Path, files: dict) -> tuple:
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text if isinstance(text, str) else "")
    repo = mapper.map_repo(tmp_path)
    return repo, extractors.run_all(repo)


@pytest.mark.parametrize(("change", "public"), [
    ({}, True),
    ({"src/api/contact.ts": "export async function POST(req) { await send(await req.json()) }"}, True),
    ({"package.json": '{"dependencies": {"next": "16", "@prisma/client": "7"}}'}, False),
    ({"package.json": '{"dependencies": {"react": "19", "@clerk/clerk-react": "6"}}'}, False),
    ({"app/login/page.tsx": "export default () => <form>Password</form>", "package.json": '{"dependencies": {"next": "16", "react": "19"}}'}, False),
    ({"package.json": '{"dependencies": {"react-native": "1", "react": "19"}}'}, False),
])
def test_which_projects_are_public_websites(tmp_path, change, public):
    assert is_public(*_map(tmp_path, {**PORTFOLIO, **change})) is public


def test_other_projects_are_not(tmp_path):
    assert not is_public(*_map(tmp_path / "a", TODO_APP))
    assert not is_public(*_map(tmp_path / "b", {"pyproject.toml": '[project]\nname="x"\ndependencies=["httpx"]', "x.py": "print('a library')"}))
    assert is_public(*_map(tmp_path / "c", {"index.html": "<h1>Joe's garage</h1>", "style.css": ""}))


def _portfolio(client, model, ws, monkeypatch, reply=None) -> dict:
    monkeypatch.setattr(service.runner().source, "files", PORTFOLIO)
    async def answered(model, tool, prompt, usage, **options):  # the two are written at the same time, in any order
        if tool["name"] == "write_website":
            assert "small food companies" in prompt and "SECRET" not in prompt
            return LEARNED if reply is None else reply
        return PROFILE_ARGS

    monkeypatch.setattr(profile, "_call", answered)
    made = client.post(f"/workspaces/{ws}/projects", json={"repo": "acme/todo"}).json()
    assert _wait(client, ws, made["id"], made["latestRun"]["id"])["status"] == "needs_review"
    return client.get(f"/workspaces/{ws}/projects/{made['id']}").json()


@pytest.fixture
def offline(monkeypatch):
    async def request(method, url, *, body=None, seconds=12):
        raise website.WebsiteError("It didn't answer.")

    monkeypatch.setattr(website, "request", request)


def test_a_portfolio_is_learned_with_nothing_to_explain(desk_env, offline, monkeypatch):  # noqa: F811
    client, sign_in, model, *_ = desk_env
    ws = _team(client, sign_in)
    model.replies.clear()
    project = _portfolio(client, model, ws, monkeypatch)
    assert project["website"] and project["status"] == "ready"  # nothing to approve first
    base = f"/workspaces/{ws}/projects/{project['id']}"
    view = client.get(f"{base}/visitors").json()
    assert view["name"] == "Mina Ray" and view["fromCode"] and [p["url"] for p in view["pages"]] == ["/", "/work"]
    assert not view["enabled"] and view["origins"] == [] and view["pagesError"] == ""  # its address didn't answer: not kept

    # try it at once, on Kohda's own page: before it's on the website, and without using up the visitors' questions
    ask = {"origin": "http://web.test", "visitor": "visitor-0000000000000001", "text": "What do you do?"}
    url = f"/visit/{view['publicId']}/ask"
    assert client.post(url, json=ask).status_code == 404  # off for everyone else
    model.seen.clear()
    model.replies[:] = [ai(text="She designs brands.")]
    got = client.post(url, json={**ask, "pass": view["tryPass"]})
    assert got.status_code == 200 and got.json()["messages"][-1]["text"] == "She designs brands."
    said = json.dumps([m.content for m in model.seen[0]])
    assert "small food companies" in said and "General questions" in said and "SECRET" not in said
    assert client.get(f"{base}/visitors").json()["usedToday"] == 0
    for wrong in (view["tryPass"][:-1] + "x", view["tryPass"].replace("vis_", "vis_x"), "x", "vis_a.9999999999.x"):
        assert client.post(url, json={**ask, "pass": wrong}).status_code == 404
    monkeypatch.setattr(visitors.time, "time", lambda: 9e9)
    assert client.post(url, json={**ask, "pass": view["tryPass"]}).status_code == 404  # it ends by itself


def test_the_live_website_is_better_than_the_code(desk_env, monkeypatch):  # noqa: F811
    client, sign_in, model, *_ = desk_env

    async def request(method, url, *, body=None, seconds=12):
        ok = url == "https://todo-prod.vercel.app/"
        return (200, {"content-type": "text/html"}, b"<title>Mina Ray</title><p>" + b"Now booking for spring. " * 12) if ok else (404, {}, b"")

    monkeypatch.setattr(website, "request", request)
    ws = _team(client, sign_in)
    model.replies.clear()
    project = _portfolio(client, model, ws, monkeypatch)
    view = client.get(f"/workspaces/{ws}/projects/{project['id']}/visitors").json()
    assert view["origins"] == ["https://todo-prod.vercel.app"] and not view["fromCode"] and view["contactUrl"] == "https://todo-prod.vercel.app/#contact"
    assert "Now booking" in visitors.repo().sites[project["id"]].pages[0]["text"]  # type: ignore[attr-defined]


def test_learning_that_fails_never_fails_onboarding(desk_env, offline, monkeypatch):  # noqa: F811
    client, sign_in, model, *_ = desk_env
    ws = _team(client, sign_in)
    model.replies.clear()
    project = _portfolio(client, model, ws, monkeypatch, reply={"pages": 7})
    assert project["status"] == "ready" and project["website"]


def test_the_preview_teaches_a_website_drawn_in_the_browser(desk_env, monkeypatch):  # noqa: F811
    client, sign_in, model, fake, _ = desk_env

    async def request(method, url, *, body=None, seconds=12):
        return (200, {"content-type": "text/html"}, b"<title>Mina</title><div id=root></div>")  # an empty shell

    monkeypatch.setattr(website, "request", request)
    ws = _team(client, sign_in)
    model.replies.clear()
    project = _portfolio(client, model, ws, monkeypatch)
    base = f"/workspaces/{ws}/projects/{project['id']}"
    view = client.get(f"{base}/visitors").json()
    assert view["origins"] == ["https://todo-prod.vercel.app"] and view["fromCode"] and view["pagesError"] == ""
    taken = client.post(f"{base}/visitors/install").json()
    assert "preview.py without paths" in fake.sent[-1][1]
    chat = {"kind": "visitors", "id": taken["publicId"], "offset": 20}
    pages = [{"path": "/", "title": "Mina", "text": "I design brands.\n" * 3 + "Prices start at 900 dollars for a logo. " * 8, "html": "x", "chat": chat},
             {"path": "/work", "title": "Work", "text": "Chai House and forty other small food companies.", "html": "x", "chat": chat},
             {"path": "/staff", "title": "Staff", "text": "Salaries", "html": "x", "chat": None}]
    fake.changes = ("f1", {"summary": "Added.\n\nSite address: unknown\nContact page: none", "base": "a",
                           "files": [{"path": "index.html", "status": "changed", "content": "eA=="}], "preview": {"pages": pages, "files": {}}})
    fake.idle()
    url = f"{base}/coding/{taken['install']['taskId']}"
    assert client.get(url).json()["preview"]["pages"] == 3
    link = client.post(f"{url}/preview").json()["url"].removeprefix("http://web.test")
    shown = client.get(link).json()
    assert shown["pages"][0]["chat"] == chat and visitors.pass_opens(shown["chatPass"], taken["publicId"])
    client.post(f"{url}/approve")
    after = client.get(f"{base}/visitors").json()
    known = json.dumps(visitors.repo().sites[project["id"]].pages)  # type: ignore[attr-defined]
    assert after["enabled"] and "900 dollars" in known and "Salaries" not in known


def test_the_owner_can_say_it_is_not_a_website(desk_env, offline, monkeypatch):  # noqa: F811
    client, sign_in, model, *_ = desk_env
    ws = _team(client, sign_in)
    model.replies.clear()
    project = _portfolio(client, model, ws, monkeypatch)
    base = f"/workspaces/{ws}/projects/{project['id']}"
    assert client.patch(f"{base}/profiles/{project['latestProfileId']}", json={"website": False}).status_code == 200
    assert client.get(base).json()["website"] is False
    run = client.post(f"{base}/runs", json={}).json()
    _wait(client, ws, project["id"], (run.get("latestRun") or run)["id"])
    assert client.get(base).json()["website"] is False  # still what the owner said
