"""Delete project › Remove the chatbot from my code first."""

from __future__ import annotations

from test_coding_desk import desk_env  # noqa: F401  (the fixture)
from test_projects_api import _onboard, _team, cloud  # noqa: F401  (the fixture)

from kohda.coding import service as desk
from kohda.slack.blocks import card_blocks


def _with_chatbot(env) -> tuple:
    client, sign_in, model, fake, _ = env
    ws = _team(client, sign_in)
    base = f"/workspaces/{ws}/projects/{_onboard(client, model, ws)['id']}"
    assert client.get(f"{base}/removal").json() == {"chatbot": False, "task": None}
    client.post(f"{base}/profiles/{client.get(f'{base}/profile').json()['latest']['id']}/approve")
    task = client.post(f"{base}/panel/install").json()["task"]
    assert client.post(f"{base}/removal").json()["error"]["code"] == "install_running"
    _built(client, fake, base, task["id"], "f1")
    assert client.post(f"{base}/coding/{task['id']}/approve").json()["status"] == "merged"
    assert client.get(base).status_code == 200  # an ordinary task never deletes anything
    return client, fake, base


def _built(client, fake, base, task_id, name) -> None:
    fake.changes = (name, {"summary": "Done.", "base": "abc", "files": [{"path": "src/layout.tsx", "status": "changed", "content": "eA=="}]})
    fake.idle()
    assert client.get(f"{base}/coding/{task_id}").json()["status"] == "ready"


def test_approving_it_deletes_the_project(desk_env):  # noqa: F811
    client, fake, base = _with_chatbot(desk_env)
    assert client.get(f"{base}/removal").json()["chatbot"] is True
    made = client.post(f"{base}/removal")
    assert made.status_code == 201, made.text
    task = made.json()["task"]
    assert task["status"] == "building" and "src/layout.tsx" in fake.sent[-1][1] and "kohda-panel.js" in fake.sent[-1][1]
    assert client.post(f"{base}/removal").json()["error"]["code"] == "removal_running"
    _built(client, fake, base, task["taskId"], "f2")
    kept = desk.repo().tasks[task["taskId"]]  # type: ignore[attr-defined]
    assert kept.ends_project and "deleted" in str(card_blocks("t", kept, "http://x", {}, "", True))
    assert client.get(base).status_code == 200  # nothing goes before Approve
    done = client.post(f"{base}/coding/{task['taskId']}/approve").json()
    assert done["status"] == "merged" and done["endsProject"] and "deleted from Kohda" in done["log"][-1]["text"]
    assert client.get(base).status_code == 404


def test_rejecting_it_or_a_failed_merge_keeps_the_project(desk_env, monkeypatch):  # noqa: F811
    from kohda.coding import github
    from kohda.core.errors import KohdaError

    client, fake, base = _with_chatbot(desk_env)
    task = client.post(f"{base}/removal").json()["task"]
    _built(client, fake, base, task["taskId"], "f2")

    async def refused(*a):
        raise KohdaError(409, "not_mergeable", "GitHub refused.")

    async def no(*a):
        return False

    monkeypatch.setattr(github, "merge", refused)
    monkeypatch.setattr(github, "conflicts", no)
    assert client.post(f"{base}/coding/{task['taskId']}/approve").status_code == 409
    assert client.get(base).status_code == 200
    client.post(f"{base}/coding/{task['taskId']}/reject")
    assert client.get(base).status_code == 200
    again = client.get(f"{base}/removal").json()
    assert again["chatbot"] and again["task"]["status"] == "rejected"
    assert client.post(f"{base}/removal").status_code == 201  # it can be asked again
