"""Who may use Kohda inside an app (panel/access.py): everyone signed in to it, or only the workspace's members."""

from __future__ import annotations

import json
import re

import pytest
from test_panel import ORIGIN, _ready_panel, _token
from test_projects_api import ANN, BEN, _onboard, _team, cloud  # noqa: F401  (the fixture)

from kohda.cloud import mail


@pytest.fixture
def team_only(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    pid, panel, secret = _ready_panel(client, model, ws)
    base = f"/workspaces/{ws}/projects/{pid}/panel"

    def switch(on: bool) -> dict:
        res = client.put(base, json={"enabled": True, "origins": [ORIGIN], "openToUsers": on})
        assert res.status_code == 200, res.text
        return res.json()

    assert switch(False)["openToUsers"] is False
    return client, sign_in, ws, panel["publicId"], secret, switch


def _open(client, public, token, **more):
    return client.post(f"/panel/{public}/session", json={"token": token, "origin": ORIGIN, **more})


def _access(client, public, token, **more) -> str:
    res = client.post(f"/panel/{public}/access", content=json.dumps({"token": token, "origin": ORIGIN, **more}),
                      headers={"Content-Type": "text/plain;charset=UTF-8", "Origin": ORIGIN})
    assert res.headers["access-control-allow-origin"] == "*"
    return res.json()["access"]


def _code(res) -> str:
    return res.json()["error"]["code"]


def test_onboarding_asks_and_new_projects_start_with_the_team(cloud):  # noqa: F811
    client, sign_in, model = cloud
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    assert client.get(f"/workspaces/{ws}/projects/{pid}/panel").json()["openToUsers"] is False
    made = client.post(f"/workspaces/{ws}/projects", json={"repo": "acme/todo", "branch": "dev", "openToUsers": True}).json()
    assert client.get(f"/workspaces/{ws}/projects/{made['id']}/panel").json()["openToUsers"] is True


def test_team_only_lets_in_members_with_an_account_in_the_app(team_only):
    client, _, ws, public, secret, switch = team_only
    ann = _token(secret, public, sub="u-ann", email=ANN.email.upper(), role="agent")  # who onboarded it
    ben = _token(secret, public, sub="u-ben", email=BEN.email)  # a member
    sam = _token(secret, public)  # one of the app's other users
    nobody = _token(secret, public, sub="u-0", email="")
    assert client.get(f"/panel/{public}/theme").json()["open"] is False
    assert [_access(client, public, t) for t in (ann, ben, sam, nobody)] == ["yes", "yes", "no", "no"]
    assert _open(client, public, ann).status_code == _open(client, public, ben).status_code == 200
    from kohda.panel import service as panels

    known = len(panels.repo().app_users)  # type: ignore[attr-defined]
    assert _code(_open(client, public, sam)) == _code(_open(client, public, nobody)) == "team_only"
    assert len(panels.repo().app_users) == known  # type: ignore[attr-defined]  # nothing is kept of them

    switch(True)
    assert "open" not in client.get(f"/panel/{public}/theme").json()
    assert _access(client, public, sam) == "yes" and _open(client, public, sam).status_code == 200


def test_switching_it_off_and_leaving_the_team_work_at_once(team_only):
    client, sign_in, ws, public, secret, switch = team_only
    switch(True)
    heads = {}
    for who, claims in {"sam": {}, "ben": {"sub": "u-ben", "email": BEN.email}}.items():
        heads[who] = {"Authorization": f"Bearer {_open(client, public, _token(secret, public, **claims)).json()['session']}",
                      "X-Kohda-Workspace": ws}
    threads = lambda who: client.get("/threads", headers=heads[who])  # noqa: E731
    assert threads("sam").status_code == threads("ben").status_code == 200
    switch(False)
    assert threads("ben").status_code == 200
    assert threads("sam").status_code == 403 and _code(threads("sam")) == "team_only"
    assert client.post("/ask", json={"text": "hi"}, headers=heads["sam"]).status_code == 403
    ben = next(m for m in client.get(f"/workspaces/{ws}/members").json() if m["email"] == BEN.email)
    assert client.delete(f"/workspaces/{ws}/members/{ben['id']}").status_code < 300
    assert _code(threads("ben")) == "team_only"


def test_an_email_only_the_page_says_needs_a_code(team_only, monkeypatch):
    """Clerk's tokens carry no email: the page says it, and a page can say any address."""
    from kohda.panel import hosted, tokens
    from kohda.panel import service as panels

    client, _, ws, public, secret, _ = team_only
    repo = panels.repo()
    panel = next(p for p in repo.panels.values() if p.public_id == public)  # type: ignore[attr-defined]
    panel.auth_provider = "clerk"
    repo.secrets.clear()  # type: ignore[attr-defined]

    async def verify(token, *_):
        return tokens.AppUser(external_id=token, name="Ben", email="", role=""), "https://clerk.test"

    monkeypatch.setattr(hosted, "verify", verify)
    mail.outbox.clear()
    me, thief = "clerk-user-ben", "clerk-user-thief"
    assert _access(client, public, me, email=BEN.email) == "confirm"
    assert _access(client, public, me, email="sam@todo.test") == "no"
    assert _code(_open(client, public, me, email=BEN.email)) == "confirm_email" and not mail.outbox  # no email unasked

    monkeypatch.setattr("kohda.panel.owner.mail.send", _sent)
    body = {"origin": ORIGIN, "email": BEN.email}
    assert client.post(f"/panel/{public}/code", json={**body, "token": me}).json() == {"email": BEN.email}
    code = re.search(r"\b(\d{6})\b", mail.outbox[-1].text).group(1)
    assert mail.outbox[-1].to == BEN.email and "open the Kohda chat" in mail.outbox[-1].text
    assert _code(_open(client, public, me, email=BEN.email, code="000000" if code != "000000" else "111111")) == "bad_code"
    assert _code(_open(client, public, thief, email=BEN.email, code=code)) == "bad_code"  # only for the account that asked
    assert _open(client, public, me, email=BEN.email, code=code).status_code == 200
    assert _open(client, public, me, email=BEN.email).status_code == 200 and _access(client, public, me, email=BEN.email) == "yes"  # once
    assert _code(_open(client, public, me, email=ANN.email)) == "confirm_email"  # another address starts again
    assert client.post(f"/panel/{public}/code", json={**body, "email": "sam@todo.test", "token": thief}).status_code == 403


async def _sent(m) -> bool:
    mail.outbox.append(m)
    return True


def test_only_managers_switch_it_and_saving_the_rest_leaves_it(team_only):
    client, sign_in, ws, _, _, switch = team_only
    switch(True)
    pid = client.get(f"/workspaces/{ws}/projects").json()[0]["id"]
    url = f"/workspaces/{ws}/projects/{pid}/panel"
    assert client.put(url, json={"enabled": True, "origins": [ORIGIN]}).json()["openToUsers"] is True
    sign_in(client, BEN)
    assert client.put(url, json={"enabled": True, "origins": [ORIGIN], "openToUsers": False}).status_code == 403


async def test_slack_follows_the_same_rule(team_only):
    from kohda.cloud.models import User
    from kohda.panel import access

    client, _, ws, _, _, switch = team_only
    r = client.app.state.cloud
    pid = client.get(f"/workspaces/{ws}/projects").json()[0]["id"]
    people = [User(id=i, email=e, name=i, panel_project=pid, email_verified=True) for i, e in (("a", BEN.email), ("b", "sam@todo.test"))]
    assert [u.id for u in await access.among(ws, people, r)] == ["a"]
    switch(True)
    assert len(await access.among(ws, people, r)) == 2
