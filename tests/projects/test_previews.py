"""The preview of a coding task's work: Kohda's own link, no sign-in, for an hour or until someone decides."""

from __future__ import annotations

import base64
from datetime import timedelta

import pytest
from test_coding_desk import desk_env  # noqa: F401  (the fixture)
from test_projects_api import BEN, _onboard, _team, cloud  # noqa: F401  (the fixture)

from kohda.cloud.models import now
from kohda.coding import migrations, previews
from kohda.core.errors import KohdaError

CSS = "0123456789abcdef.css"
PAGES = {"pages": [{"path": "/", "title": "Home", "text": "Hi", "html": f'<link rel=stylesheet href="{CSS}"><script>x</script>',
                    "chat": {"kind": "visitors", "id": "vis_someone_else", "offset": "9"}},
                   {"path": "/work", "title": "Work", "text": "Work", "html": "<p>Work</p>", "chat": {"kind": "panel", "id": "pnl_1", "offset": 90}}],
         "files": {CSS: {"type": "text/css", "data": base64.b64encode(b"p{}").decode()},
                   "../evil.js": {"type": "text/javascript", "data": "eA=="}, "fedcba9876543210.js": {"type": "text/javascript", "data": "eA=="}}}


def _ready(env, preview) -> tuple[str, str]:
    client, sign_in, model, fake, _ = env
    ws = _team(client, sign_in)
    base = f"/workspaces/{ws}/projects/{_onboard(client, model, ws)['id']}/coding"
    task = client.post(base, json={"title": "New hero", "details": "Make the hero bigger"}).json()
    url = f"{base}/{task['id']}"
    fake.files[previews_plan(task)] = "Plan"
    fake.idle()
    client.get(url)
    client.post(f"{url}/build")
    fake.changes = ("file_1", {"summary": "Bigger.", "base": "abc", "files": [{"path": "a.tsx", "status": "changed", "content": "eA=="}],
                               **({"preview": preview} if preview else {})})
    fake.idle()
    return url, client.get(url).json()


def previews_plan(task) -> str:
    from kohda.coding import service as desk

    return desk.repo().tasks[task["id"]].plan_file  # type: ignore[attr-defined]


def test_the_link_needs_no_sign_in_and_ends(desk_env):  # noqa: F811
    client, sign_in, _, fake, _ = desk_env
    url, ready = _ready(desk_env, PAGES)
    assert ready["preview"] == {"state": "ready", "pages": 2}
    made = client.post(f"{url}/preview").json()
    assert made["url"].startswith("http://web.test/preview/") and client.post(f"{url}/preview").json() == made  # the same while it is new
    path = made["url"].removeprefix("http://web.test")

    cookies = dict(client.cookies)
    client.cookies.clear()  # anyone with the link
    seen = client.get(path)
    assert seen.status_code == 200 and seen.headers["cache-control"] == "no-store"
    got = seen.json()
    assert [(p["path"], p["file"]) for p in got["pages"]] == [("/", "page-0.html"), ("/work", "page-1.html")]
    # a page can't bring the chat of another website; an app's own panel only shows where the button is
    assert got["pages"][0]["chat"] is None and got["pages"][1]["chat"] == {"kind": "panel", "id": "pnl_1", "offset": 90}
    assert "text" not in got["pages"][0] and "repo" not in seen.text

    page = client.get(f"{path}/page-0.html")
    assert page.headers["content-type"].startswith("text/plain") and "sandbox" in page.headers["content-security-policy"]  # never runs here
    style = client.get(f"{path}/{CSS}")
    assert style.text == "p{}" and style.headers["content-type"].startswith("text/css") and style.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"{path}/fedcba9876543210.js").status_code == client.get(f"{path}/nope").status_code == 404  # no scripts were kept
    assert client.get("/preview/wrong").json()["error"]["code"] == "preview_over"
    assert client.post(f"{url}/preview").status_code == 401  # making a link stays behind the sign-in
    client.cookies.update(cookies)

    # an hour later the link is dead; asking again makes a new one
    row = next(iter(previews.repo().rows.values()))  # type: ignore[attr-defined]
    assert timedelta(minutes=59) < row.expires_at - now() <= timedelta(hours=1)
    row.expires_at = now() - timedelta(seconds=1)
    assert client.get(path).status_code == 404 and client.get(f"{path}/page-0.html").status_code == 404
    again = client.post(f"{url}/preview").json()["url"].removeprefix("http://web.test")
    assert again != path and client.get(again).status_code == 200

    # asked for a change: the old look is gone, and the new one comes with the new work
    client.post(f"{url}/changes", json={"text": "Smaller please"})
    assert client.get(again).status_code == 404
    fake.changes = ("file_2", {"summary": "Smaller.", "base": "abc", "files": [{"path": "a.tsx", "status": "changed", "content": "eQ=="}], "preview": PAGES})
    fake.idle()
    assert client.get(url).json()["preview"]["state"] == "ready"
    last = client.post(f"{url}/preview").json()["url"].removeprefix("http://web.test")
    assert client.get(last).status_code == 200
    assert client.post(f"{url}/approve").json()["status"] == "merged"
    assert client.get(last).status_code == 404 and not previews.repo().rows  # type: ignore[attr-defined]


@pytest.mark.parametrize(("preview", "note"), [({"note": "Only the server changed"}, "Only the server changed"), (None, ""),
                                               ({"pages": [{"nope": 1}]}, "The preview couldn't be read.")])
def test_without_a_preview_the_work_is_still_ready(desk_env, preview, note):  # noqa: F811
    url, ready = _ready(desk_env, preview)
    assert ready["status"] == "ready" and ready["preview"] == {"state": "none", "note": note}
    assert desk_env[0].post(f"{url}/preview").json()["error"]["code"] == "no_preview"


def test_a_database_change_goes_live_with_approve(desk_env, monkeypatch):  # noqa: F811
    client, gh, ran = desk_env[0], desk_env[4], []
    url, _ = _ready(desk_env, PAGES)

    async def refused(task, project, caller):
        raise KohdaError(409, "migration_refused", "Nothing was merged.")

    monkeypatch.setattr(migrations, "waiting", refused)
    assert client.post(f"{url}/approve").status_code == 409
    assert gh["merged"] is None and client.get(url).json()["status"] == "ready"

    async def waiting(task, project, caller):
        return [("0032_x", "select 1")]

    async def put_live(task, todo):
        ran.append((gh["merged"] is not None, todo[0][0]))
        return migrations.DONE + "0032_x"

    monkeypatch.setattr(migrations, "waiting", waiting)
    monkeypatch.setattr(migrations, "put_live", put_live)
    assert client.post(f"{url}/approve").json()["status"] == "merged"
    assert ran == [(True, "0032_x")]  # only once the code is in
    assert client.get(url).json()["database"] == "Kohda's database is updated: 0032_x"
