"""The coding desk API with a fake Managed Agents session and a fake GitHub: plan → change the plan → build → pull
request → ask for a change → approve (merge); reject and cancel; who may do what."""

from __future__ import annotations

import pytest
from test_projects_api import _onboard, _team, cloud  # noqa: F401  (the fixture)

from kohda.coding import github
from kohda.coding import service as desk
from kohda.coding.agent import SessionState
from kohda.core.errors import KohdaError


class FakeAgent:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.ended: list[str] = []
        self.status = "running"
        self.events: list[dict] = []
        self.files: dict[str, str] = {}
        self.changes: tuple[str, dict] | None = None
        self.n = 0

    def idle(self, **extra) -> None:
        self.n += 1
        self.status = "idle"
        self.events.append({"type": "session.status_idle", "processed_at": f"2026-12-24T00:00:{self.n:02d}Z",
                            "stop_reason": {"type": "end_turn"}, **extra})

    async def start(self, **kw) -> str:
        assert kw["token"] == "gh-token" and kw["repo"] == "acme/todo" and "<project_profile>" in kw["text"]
        self.sent.append(("plan", kw["text"]))
        return "ses_1"

    async def message(self, session_id, text):
        self.sent.append(("plan", text))
        self.status = "running"

    async def build(self, session_id, text):
        self.sent.append(("build", text))
        self.status = "running"

    async def read(self, session_id, since):
        new = [e for e in self.events if not since or e["processed_at"] > since]
        return SessionState(status=self.status, cost_usd=0.42, events=new)

    async def output(self, session_id, name):
        return self.files.get(name)

    async def newest_changes(self, session_id, known):
        return self.changes if self.changes and self.changes[0] != known else None

    async def end(self, session_id):
        self.ended.append(session_id)


@pytest.fixture
def desk_env(cloud, monkeypatch):  # noqa: F811
    client, sign_in, model = cloud
    fake = FakeAgent()
    desk.use(desk.repo(), fake)
    monkeypatch.setattr(desk, "SYNC_EVERY", 0)
    gh: dict = {"commits": [], "merged": None, "closed": None}

    async def token(caller):
        return "gh-token"

    async def commit_changes(caller, repo, branch, base, message, files):
        gh["commits"].append((branch, base, [f["path"] for f in files]))
        return f"sha{len(gh['commits'])}"

    async def open_pull(caller, repo, branch, base, title, body):
        return 7, "https://github.com/acme/todo/pull/7"

    async def checks(caller, repo, sha):
        return {"state": "passed"}

    async def merge(caller, repo, number, sha, title):
        gh["merged"] = (number, sha)
        return "merge-sha"

    async def close(caller, repo, number, branch):
        gh["closed"] = (number, branch)

    async def preview(caller, repo, sha):
        return {"state": "ready", "url": f"https://todo-git-{sha}.vercel.app", "host": "Preview"}

    async def branch_head(caller, repo, branch):
        return "dev-sha" if branch == "dev" else None

    async def app_addresses(caller, repo):
        return ["https://todo-prod.vercel.app/"]

    for name, fn in {"token": token, "commit_changes": commit_changes, "open_pull": open_pull, "checks": checks,
                     "merge": merge, "close": close, "preview": preview, "branch_head": branch_head, "app_addresses": app_addresses}.items():
        monkeypatch.setattr(github, name, fn)
    return client, sign_in, model, fake, gh


def test_the_plans_questions():
    from kohda.coding.plan import questions_in

    plan = "What you'll get:\n- Reminders\n\n**Questions:**\n- Email or text?\n- How many days before,\n  and at what time?\n\nAssumptions:\n- Email"
    assert questions_in(plan) == ["Email or text?", "How many days before, and at what time?"]
    assert questions_in("## Questions:\n1. Which page?\n2. None of them red?") == ["Which page?", "None of them red?"]
    assert questions_in("Questions: Which colour?\nSize: small") == ["Which colour?"]
    for none in ("Questions:\n- None", "Questions: None.", "Questions:\n- No questions\nSize: small", "What you'll get:\n- A?", None):
        assert questions_in(none) == []


def test_answering_the_plans_questions(desk_env):
    client, sign_in, model, fake, _ = desk_env
    ws = _team(client, sign_in)
    project = _onboard(client, model, ws)
    base = f"/workspaces/{ws}/projects/{project['id']}/coding"
    task = client.post(base, json={"title": "Add reminders", "details": "A day before."}).json()
    url = f"{base}/{task['id']}"
    fake.files[desk.repo().tasks[task["id"]].plan_file] = "Questions:\n- Email or text?\n- What time?\nAssumptions:\n- Email"  # type: ignore[attr-defined]
    fake.idle()
    assert client.get(url).json()["questions"] == ["Email or text?", "What time?"]
    again = client.post(f"{url}/plan", json={"answers": [{"question": "Email or text?", "answer": "Text"}, {"question": "What time?"}]}).json()
    assert again["status"] == "planning" and again["questions"] == [] and again["details"].startswith("A day before.")
    assert "Email or text?\n  Answer: Text" in fake.sent[-1][1] and "Your choice" in fake.sent[-1][1]


def test_plan_build_review_and_merge(desk_env):
    client, sign_in, model, fake, gh = desk_env
    ws = _team(client, sign_in)
    project = _onboard(client, model, ws)
    base = f"/workspaces/{ws}/projects/{project['id']}/coding"

    made = client.post(base, json={"title": "Add due-date reminders", "details": "Email a day before."})
    assert made.status_code == 201, made.text
    task = made.json()
    assert task["status"] == "planning" and task["branch"] == f"kohda/task-1-{task['id'][-6:]}" and task["baseBranch"] == "main"
    url = f"{base}/{task['id']}"

    assert client.get(url).json()["status"] == "planning"  # still working
    plan_file = desk.repo().tasks[task["id"]].plan_file  # type: ignore[attr-defined]
    fake.files[plan_file] = "What you'll get:\n- Reminders"
    fake.idle()
    got = client.get(url).json()
    assert got["status"] == "plan_ready" and got["plan"].startswith("What you'll get") and got["costUsd"] == 0.42

    assert client.post(f"{url}/plan", json={}).status_code == 400  # nothing to change
    assert client.post(f"{url}/plan", json={"change": "Text them too."}).json()["status"] == "planning"
    details = desk.repo().tasks[task["id"]].details  # type: ignore[attr-defined]
    assert details == "Email a day before.\n\nChange to the plan: Text them too."  # the request itself stays
    assert details in fake.sent[-1][1]
    plan_file = desk.repo().tasks[task["id"]].plan_file  # type: ignore[attr-defined]
    fake.files[plan_file] = "What you'll get:\n- Email and text reminders"
    fake.idle()
    assert "text reminders" in client.get(url).json()["plan"]

    assert client.post(f"{url}/build").json()["status"] == "building"
    assert fake.sent[-1][0] == "build" and "The plan that was approved" in fake.sent[-1][1]
    fake.status = "idle"  # still idle from planning: no new idle event, so nothing happens yet
    assert client.get(url).json()["status"] == "building"
    fake.changes = ("file_1", {"summary": "Reminders go out a day before.", "base": "abc",
                               "files": [{"path": "src/remind.ts", "status": "added", "content": "eA=="}]})
    fake.idle()
    ready = client.get(url).json()
    assert ready["status"] == "ready" and ready["prUrl"].endswith("/pull/7") and ready["checks"] == {"state": "passed"}
    assert ready["preview"]["url"] == "https://todo-git-sha1.vercel.app"
    assert ready["files"] == [{"path": "src/remind.ts", "status": "added"}] and gh["commits"] == [(task["branch"], "abc", ["src/remind.ts"])]

    assert client.post(f"{url}/changes", json={"text": "Say 'tomorrow' in the email"}).json()["status"] == "building"
    fake.changes = ("file_2", {"summary": "Now says tomorrow.", "base": "abc", "files": [{"path": "src/remind.ts", "status": "changed", "content": "eQ=="}]})
    fake.idle()
    assert client.get(url).json()["headSha"] == "sha2"

    sign_in(client, __import__("test_projects_api").BEN)  # a member sees it but can't approve
    assert client.get(url).status_code == 200
    assert client.post(f"{url}/approve").status_code == 403 and client.get(f"{base}/1").json()["canDecide"] is False
    assert client.post(base, json={"title": "Something else"}).status_code == 403
    sign_in(client, __import__("test_projects_api").ANN)

    merged = client.post(f"{url}/approve").json()
    assert merged["status"] == "merged" and gh["merged"] == (7, "sha2") and fake.ended == ["ses_1"]
    assert client.post(f"{url}/approve").status_code == 409
    assert [t["number"] for t in client.get(base).json()["tasks"]] == [1]


def test_reject_cancel_and_failures(desk_env, monkeypatch):
    client, sign_in, model, fake, gh = desk_env
    ws = _team(client, sign_in)
    project = _onboard(client, model, ws)
    base = f"/workspaces/{ws}/projects/{project['id']}/coding"

    one = client.post(base, json={"title": "First task"}).json()
    assert client.post(f"{base}/{one['id']}/cancel").json()["status"] == "cancelled"

    two = client.post(base, json={"title": "Second task"}).json()
    assert two["branch"].startswith("kohda/task-2-")
    monkeypatch.setattr(desk, "FILE_GRACE", 0)
    fake.idle()  # stopped without writing the plan: asked once more
    client.get(f"{base}/{two['id']}")
    fake.idle()  # and again
    failed = client.get(f"{base}/{two['id']}").json()
    assert failed["status"] == "failed" and "without writing a plan" in failed["error"]

    three = client.post(base, json={"title": "Third task"}).json()
    t = desk.repo().tasks[three["id"]]  # type: ignore[attr-defined]
    t.status, t.pr_number, t.head_sha = "ready", 9, "sha9"
    rejected = client.post(f"{base}/{three['id']}/reject").json()
    assert rejected["status"] == "rejected" and gh["closed"] == (9, three["branch"])
    assert fake.ended == ["ses_1", "ses_1", "ses_1"]


def test_merge_into_another_branch(desk_env):
    client, sign_in, model, _, _ = desk_env
    ws = _team(client, sign_in)
    project = _onboard(client, model, ws)
    base = f"/workspaces/{ws}/projects/{project['id']}/coding"
    task = client.post(base, json={"title": "On dev", "baseBranch": "dev"}).json()
    assert task["baseBranch"] == "dev"
    missing = client.post(base, json={"title": "Nowhere", "baseBranch": "nope"})
    assert missing.status_code == 400 and missing.json()["error"]["code"] == "unknown_branch"
    assert client.post(base, json={"title": "Bad", "baseBranch": "a..b"}).status_code == 400


async def test_chat_starts_follows_and_decides_tasks(monkeypatch):
    from kohda.coding import chat
    from kohda.coding.repository import MemoryCodingRepo
    from kohda.core.caller import Caller
    from kohda.projects import service as projects
    from kohda.projects.repository import MemoryProjectRepo

    pr = MemoryProjectRepo()
    project = await pr.create_project("wsp_1", "usr_ann", "todo", "acme/todo", 1, True, "main")
    projects.use(pr, None)
    fake = FakeAgent()
    desk.use(MemoryCodingRepo(), fake)

    async def token(caller):
        return "gh-token"

    async def no_context(p):
        return "<project_profile>{}</project_profile>"

    monkeypatch.setattr(github, "token", token)
    monkeypatch.setattr(desk, "_context", no_context)
    try:
        admin = Caller(id="wsp_1:usr_ann", name="Ann", email="", role="admin", headers={}, channel="web")
        member = Caller(id="wsp_1:usr_ben", name="Ben", email="", role="member", headers={}, channel="web")
        assert [t["name"] for t in chat.tools_for(member)] == ["coding_status"]
        assert chat.problem("coding_start", {"title": "Add reminders"}, member)
        assert chat.problem("coding_start", {"title": "Add reminders"}, admin) is None
        assert chat.problem("coding_decide", {"number": 1, "action": "changes"}, admin)

        ok, text = await chat.run_action(admin, {"tool": "coding_start", "project": project.id,
                                                 "args": {"title": "Add reminders", "details": "A day before"}})
        assert ok and "Task #1 started" in text and "live card" in text and "/projects/" not in text
        slack = Caller(id="wsp_1:usr_ann", name="Ann", email="", role="admin", headers={}, channel="slack_dm")
        told, _ = await chat.status(slack, project.id, {"number": 1})
        assert "live card in this Slack thread" in told
        listed, bad = await chat.status(member, project.id, {})
        assert not bad and "#1 Add reminders: planning" in listed

        task = (await desk.repo().list(project.id))[0]
        fake.files[task.plan_file] = "What you'll get:\n- Reminders"
        fake.idle()
        one, _ = await chat.status(member, project.id, {"number": 1})
        assert "plan_ready" in one and "Reminders" in one
        ok, text = await chat.run_action(admin, {"tool": "coding_decide", "project": project.id,
                                                 "args": {"number": 1, "action": "build"}})
        assert ok and "building" in text and fake.sent[-1][0] == "build"
        ok, text = await chat.run_action(member, {"tool": "coding_decide", "project": project.id,
                                                  "args": {"number": 1, "action": "cancel"}})
        assert not ok
        ok, text = await chat.run_action(admin, {"tool": "coding_decide", "project": "prj_other",
                                                 "args": {"number": 1, "action": "cancel"}})
        assert not ok and "No such project" in text
    finally:
        projects.use(None)
        desk.use(None)


async def test_preview_found_from_what_the_host_reported(monkeypatch):
    import httpx

    from kohda.cloud import connections
    from kohda.connectors import http as connector_http
    from kohda.core.caller import Caller

    replies: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        for key, body in replies.items():
            if key in str(request.url):
                return httpx.Response(200, json=body)
        return httpx.Response(404, json={"message": "Not Found"})

    async def access_token(caller, app, account=None, force_refresh=False):
        return "gh-token"

    monkeypatch.setattr(connections, "access_token", access_token)
    connector_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    who = Caller(id="wsp_1:usr_ann", name="", email="", role="admin", headers={}, channel="web")
    try:
        replies.update({"/deployments?sha=s1": [{"id": 5, "environment": "Preview"}],
                        "/deployments/5/statuses": [{"state": "success", "environment_url": "https://x-git-b.vercel.app"}]})
        assert await github.preview(who, "acme/todo", "s1") == {"state": "ready", "url": "https://x-git-b.vercel.app", "host": "Preview"}
        replies.clear()
        replies.update({"/deployments?sha=s2": [], "/commits/s2/status": {"statuses": [
            {"context": "netlify/todo/deploy-preview", "state": "success", "target_url": "https://deploy-preview-7--todo.netlify.app"}]}})
        assert (await github.preview(who, "acme/todo", "s2"))["url"].endswith("netlify.app")
        replies.clear()
        replies.update({"/deployments?sha=s3": [{"id": 6}], "/deployments/6/statuses": [{"state": "in_progress"}],
                        "/commits/s3/status": {"statuses": []}})
        assert await github.preview(who, "acme/todo", "s3") == {"state": "building"}
        replies.clear()
        replies.update({"/deployments?sha=s4": [], "/commits/s4/status": {"statuses": [{"context": "ci/test", "state": "success", "target_url": "https://ci"}]}})
        assert await github.preview(who, "acme/todo", "s4") == {"state": "none"}
    finally:
        connector_http.use_http(None)


def test_add_the_chatbot(desk_env):
    client, sign_in, model, fake, _gh = desk_env
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    base = f"/workspaces/{ws}/projects/{pid}"
    assert client.post(f"{base}/panel/install").json()["error"]["code"] == "not_approved"
    prid = client.get(f"{base}/profile").json()["latest"]["id"]
    client.post(f"{base}/profiles/{prid}/approve")

    made = client.post(f"{base}/panel/install")  # one click: nothing asked
    assert made.status_code == 201, made.text
    out = made.json()
    task, panel = out["task"], out["panel"]
    assert task["title"] == "Add the Kohda chat panel" and not panel["hasSecret"]
    assert panel["publicId"] in task["details"] and "/api/kohda-panel/verify" in task["details"]
    assert panel["origins"] == [] and panel["enabled"] is False
    assert panel["install"] == {"taskId": task["id"], "number": 1, "status": "building", "prUrl": None}
    assert "PLANNING ONLY" not in fake.sent[-1][1] and "submit.py" in fake.sent[-1][1]  # nothing to approve before it's built
    assert client.post(f"{base}/panel/install").json()["error"]["code"] == "install_running"

    # plan → build → pull request → Approve: the panel switches on
    url = f"{base}/coding/{task['id']}"
    from kohda.coding import service as desk_service

    fake.files[desk_service.repo().tasks[task["id"]].plan_file] = "What you'll get:\n- A chat button"  # type: ignore[attr-defined]
    fake.idle()
    client.get(url)
    client.post(f"{url}/build")
    fake.changes = ("f1", {"summary": "Added the panel.\nApp address: https://todo.example.com/home\nPanel path: /api/kohda-panel", "base": "abc", "files": [{"path": "src/layout.tsx", "status": "changed", "content": "eA=="}]})
    fake.idle()
    assert client.get(url).json()["status"] == "ready"
    merged = client.post(f"{url}/approve").json()
    assert merged["status"] == "merged" and "switched on" in merged["log"][-1]["text"]
    on = client.get(f"{base}/panel").json()
    assert on["enabled"] is True and on["appPath"] == "/api/kohda-panel"
    assert on["origins"] == ["https://todo-prod.vercel.app", "https://todo.example.com"]

    client.put(f"{base}/panel", json={"enabled": True, "origins": on["origins"], "openToUsers": True})  # its users too, not only the team

    # signed in by the app itself: Kohda asks the app's /verify
    from kohda.panel import service as panel_service

    asked = []

    async def verify_with_app(origin, app_path, token):
        asked.append((origin, app_path))
        return panel_service.AppUser(external_id="u1", name="Ann", email="ann@todo.test", role="agent")

    import pytest

    mp = pytest.MonkeyPatch()
    mp.setattr(panel_service, "verify_with_app", verify_with_app)
    try:
        opened = client.post(f"/panel/{on['publicId']}/session", json={"token": "x" * 20, "origin": "https://todo.example.com"})
        assert opened.status_code == 200, opened.text
        assert asked == [("https://todo.example.com", "/api/kohda-panel")] and opened.json()["user"]["role"] == "agent"
        # an address Kohda didn't know waits for the owner, who allows it with one click
        other = client.post(f"/panel/{on['publicId']}/session", json={"token": "x" * 20, "origin": "https://todo.app"})
        assert other.json()["error"]["code"] == "origin_not_allowed"
        seen = client.get(f"{base}/panel").json()
        assert seen["waitingOrigins"] == ["https://todo.app"]
        saved = client.put(f"{base}/panel", json={"enabled": True, "origins": [*seen["origins"], "https://todo.app"]}).json()
        assert "https://todo.app" in saved["origins"] and saved["waitingOrigins"] == []
    finally:
        mp.undo()


def test_late_plan_file_waits_then_asks_again(desk_env, monkeypatch):
    """The AI's file reaches the Files API a little after it stops: Kohda waits, asks once more, then gives up."""
    client, sign_in, model, fake, _gh = desk_env
    ws = _team(client, sign_in)
    base = f"/workspaces/{ws}/projects/{_onboard(client, model, ws)['id']}/coding"
    task = client.post(base, json={"title": "Add reminders", "details": "Email a day before."}).json()
    url = f"{base}/{task['id']}"
    plan_file = desk.repo().tasks[task["id"]].plan_file  # type: ignore[attr-defined]

    fake.idle()
    assert client.get(url).json()["status"] == "planning"  # stopped, file not there yet: wait
    desk._missing.clear()  # Kohda restarted while waiting: it still looks again
    fake.files[plan_file] = "What you'll get:\n- Reminders"
    assert client.get(url).json()["status"] == "plan_ready"  # it arrived

    second = client.post(base, json={"title": "Add notes", "details": "A notes field."}).json()
    url2 = f"{base}/{second['id']}"
    monkeypatch.setattr(desk, "FILE_GRACE", 0)
    fake.idle()
    asked = client.get(url2).json()
    assert asked["status"] == "planning" and asked["log"][-1]["text"] == desk.ASKED_AGAIN and fake.status == "running"
    fake.idle()
    gone = client.get(url2).json()
    assert gone["status"] == "failed" and gone["error"] == "The AI stopped without writing a plan."


def test_github_down_keeps_the_work(desk_env, monkeypatch):
    """A network drop on the way to GitHub never throws the AI's finished work away: the next sync tries again."""
    client, sign_in, model, fake, gh = desk_env
    ws = _team(client, sign_in)
    base = f"/workspaces/{ws}/projects/{_onboard(client, model, ws)['id']}/coding"
    task = client.post(base, json={"title": "Add reminders", "details": "Email a day before."}).json()
    url = f"{base}/{task['id']}"
    fake.files[desk.repo().tasks[task["id"]].plan_file] = "What you'll get:\n- Reminders"  # type: ignore[attr-defined]
    fake.idle()
    client.get(url)
    client.post(f"{url}/build")
    fake.changes = ("f1", {"summary": "Done.", "base": "abc", "files": [{"path": "a.py", "status": "changed", "content": "eA=="}]})
    fake.idle()
    real = github.commit_changes

    async def down(*a, **kw):
        raise KohdaError(503, github.UNREACHABLE, "GitHub didn't answer (ConnectTimeout).")

    monkeypatch.setattr(github, "commit_changes", down)
    waiting = client.get(url).json()
    assert waiting["status"] == "building" and waiting["log"][-1]["text"] == "GitHub didn't answer. Trying again…"
    assert fake.ended == []  # the session (and the work in it) is kept
    monkeypatch.setattr(github, "commit_changes", real)
    assert client.get(url).json()["status"] == "ready" and gh["commits"]


async def test_github_call_retries_a_dropped_connection(monkeypatch):
    import httpx

    from kohda.coding import github as gh_module
    from kohda.connectors.http import ToolError

    tries = []

    async def call(caller, provider, method, url, **kw):
        tries.append(method)
        if len(tries) < 3:
            raise ToolError("Couldn't reach GitHub") from httpx.ConnectTimeout("slow")
        return httpx.Response(200, json={"ok": True}, request=httpx.Request(method, url))

    monkeypatch.setattr(gh_module, "call", call)
    monkeypatch.setattr(gh_module, "RETRY_WAIT", (0, 0, 0))
    assert await gh_module._gh(None, "PATCH", "acme/todo", "/pulls/1") == {"ok": True} and len(tries) == 3

    tries.clear()

    async def write_timeout(caller, provider, method, url, **kw):  # may have reached GitHub: not repeated for a merge
        tries.append(method)
        raise ToolError("Couldn't reach GitHub") from httpx.WriteTimeout("slow")

    monkeypatch.setattr(gh_module, "call", write_timeout)
    try:
        await gh_module._gh(None, "PUT", "acme/todo", "/pulls/1/merge", {})
        raise AssertionError("should have raised")
    except KohdaError as e:
        assert e.code == gh_module.UNREACHABLE and tries == ["PUT"]


def _install_and_merge(client, model, fake, ws, summary: str) -> tuple[str, dict]:
    pid = _onboard(client, model, ws)["id"]
    base = f"/workspaces/{ws}/projects/{pid}"
    prid = client.get(f"{base}/profile").json()["latest"]["id"]
    client.post(f"{base}/profiles/{prid}/approve")
    task = client.post(f"{base}/panel/install").json()["task"]
    url = f"{base}/coding/{task['id']}"
    fake.files[desk.repo().tasks[task["id"]].plan_file] = "What you'll get:\n- A chat button"  # type: ignore[attr-defined]
    fake.idle()
    client.get(url)
    client.post(f"{url}/build")
    fake.changes = ("f1", {"summary": summary, "base": "abc", "files": [{"path": "app/layout.tsx", "status": "changed", "content": "eA=="}]})
    fake.idle()
    assert client.get(url).json()["status"] == "ready"
    assert client.post(f"{url}/approve").json()["status"] == "merged"
    return base, client.get(f"{base}/panel").json()


def test_add_the_chatbot_the_short_way_with_clerk(desk_env, monkeypatch):
    """An app on Clerk: only the frontend changes, and Kohda checks Clerk's own tokens."""
    from test_panel_hosted import CLERK, EC_JWK, claims, es256

    from kohda.panel import hosted

    client, sign_in, model, fake, _gh = desk_env
    ws = _team(client, sign_in)
    summary = ("Added the chat button.\nApp address: https://shop.example.com\nSign-in: hosted Clerk\n"
               f"Sign-in issuer: {CLERK}\nPanel path: none")
    base, panel = _install_and_merge(client, model, fake, ws, summary)
    assert panel["enabled"] and panel["appPath"] == "" and panel["signIn"] == {"provider": "clerk", "issuer": CLERK}
    client.put(f"{base}/panel", json={"enabled": True, "origins": panel["origins"], "openToUsers": True})  # its users too

    async def fetch(url, *, fresh=False):
        return [EC_JWK]

    monkeypatch.setattr(hosted, "_fetch_keys", fetch)
    opened = client.post(f"/panel/{panel['publicId']}/session", json={
        "token": es256(claims()), "origin": "https://shop.example.com", "name": "Ann Shop", "email": "ann@shop.test"})
    assert opened.status_code == 200, opened.text
    assert opened.json()["user"]["name"] == "Ann Shop"  # Clerk's token has no name: the page's is shown
    other = client.post(f"/panel/{panel['publicId']}/session", json={
        "token": es256(claims(iss="https://other-dog-9.clerk.accounts.dev")), "origin": "https://shop.example.com"})
    assert other.json()["error"]["code"] == "bad_token"


def test_a_task_across_frontend_and_backend(desk_env, monkeypatch):
    """A project of two repos: one session sees both, each changed repo gets a pull request, Approve merges both."""
    client, sign_in, model, fake, gh = desk_env
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    from dataclasses import replace

    from kohda.projects import service as projects_service

    rows = projects_service.repo().rows  # type: ignore[attr-defined]
    rows[pid] = replace(rows[pid], linked=[{"repo": "acme/todo-api", "branch": "main", "private": True}])
    started = {}
    real_start = fake.start

    async def start(**kw):
        started.update(kw)
        return await real_start(**kw)

    fake.start = start
    base = f"/workspaces/{ws}/projects/{pid}/coding"
    task = client.post(base, json={"title": "Add notes", "details": "A notes field."}).json()
    assert started["extra"] == [{"repo": "acme/todo-api", "baseBranch": "main", "mount": "/workspace/todo-api"}]
    assert "/workspace/todo-api: acme/todo-api" in started["text"] and task["repos"] == [{"repo": "acme/todo-api", "baseBranch": "main"}]
    url = f"{base}/{task['id']}"
    fake.files[desk.repo().tasks[task["id"]].plan_file] = "What you'll get:\n- Notes"  # type: ignore[attr-defined]
    fake.idle()
    client.get(url)
    client.post(f"{url}/build")
    fake.changes = ("f1", {"summary": "Notes added.", "base": "abc", "files": [{"path": "web/notes.tsx", "status": "added", "content": "eA=="}],
                           "repos": [{"repo": "acme/todo-api", "base": "def", "files": [{"path": "routes/notes.ts", "status": "added", "content": "eA=="}]},
                                     {"repo": "evil/other", "base": "x", "files": [{"path": "a", "status": "added", "content": "eA=="}]}]})
    fake.idle()
    ready = client.get(url).json()
    assert ready["status"] == "ready" and ready["prNumber"] == 7
    assert [c[2] for c in gh["commits"]] == [["web/notes.tsx"], ["routes/notes.ts"]]  # never a repo outside the project
    assert ready["repos"][0]["prNumber"] == 7 and ready["repos"][0]["files"] == [{"path": "routes/notes.ts", "status": "added"}]
    merged = []

    async def merge(caller, repo, number, sha, title):
        merged.append(repo)
        return f"m-{repo}"

    monkeypatch.setattr(github, "merge", merge)
    done = client.post(f"{url}/approve").json()
    assert done["status"] == "merged" and merged == ["acme/todo-api", "acme/todo"]  # the backend first


def test_the_apps_owner_follows_and_approves_a_task_inside_the_app(desk_env, monkeypatch):
    """The live card in an app's chat: the reply names its task, and only the app's owner (a verified email) reaches it."""
    from fakes import ai, call
    from test_panel import ORIGIN, _ready_panel, _token
    from test_projects_api import ANN, BEN

    from kohda.core import config

    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")
    client, sign_in, model, fake, gh = desk_env
    ws = _team(client, sign_in)
    pid, panel, secret = _ready_panel(client, model, ws)
    public, base = panel["publicId"], f"/workspaces/{ws}/projects/{pid}/coding"

    def session(**claims) -> dict:
        s = client.post(f"/panel/{public}/session", json={"token": _token(secret, public, **claims), "origin": ORIGIN}).json()
        return {"Authorization": f"Bearer {s['session']}", "X-Kohda-Workspace": ws}

    ann, sam = session(sub="u-ann", email=ANN.email, name="Ann"), session()
    ben = session(sub="u-ben", email=BEN.email, name="Ben")  # a member of the workspace, not an admin
    client.post("/auth/sign-out")

    model.replies += [ai(call("coding_start", {"title": "Make the header blue", "summary": "Make the header blue"}, "k1")),
                      ai(text="On it: the card below shows how it goes.")]
    chat = client.post("/ask", json={"text": "Make the header blue"}, headers=ann).json()
    done = client.post(f"/threads/{chat['id']}/confirm", headers=ann, json={}).json()
    assert done["messages"][-1]["codingTasks"] == [1] and done["project"]["id"] == pid

    for other in (sam, ben):
        assert client.get(f"{base}/1", headers=other).status_code == 404
        assert client.post(f"{base}/1/build", headers=other).status_code == 404
    assert client.get(f"/workspaces/{ws}/projects/prj_other/coding/1", headers=ann).status_code == 404
    assert client.get(f"/workspaces/{ws}/members", headers=ann).status_code == 404  # still not the team's pages

    task = next(iter(desk.repo().tasks.values()))  # type: ignore[attr-defined]
    fake.files[task.plan_file] = "Blue header"
    fake.idle()
    got = client.get(f"{base}/1", headers=ann).json()
    assert got["status"] == "plan_ready" and got["canDecide"] is True
    assert client.post(f"{base}/1/build", headers=ann).json()["status"] == "building"
    fake.changes = ("file_1", {"summary": "Blue now.", "base": "abc", "files": [{"path": "a.css", "status": "changed", "content": "eA=="}]})
    fake.idle()
    assert client.get(f"{base}/1", headers=ann).json()["preview"]["state"] == "ready"
    merged = client.post(f"{base}/1/approve", headers=ann).json()
    assert merged["status"] == "merged" and gh["merged"] == (7, "sha1")


def test_developers_change_kohda_itself_from_a_plain_chat(desk_env, monkeypatch):
    from fakes import ai, call
    from test_agents_chat import _add
    from test_projects_api import ANN, BEN

    from kohda.core import config

    client, sign_in, model, fake, _gh = desk_env
    ws = _team(client, sign_in)
    headers = {"X-Kohda-Workspace": ws}
    started: list[dict] = []
    writes = True

    async def start(**kw):
        started.append(kw)
        return "ses_1"

    async def can_push(caller, repo):
        return writes

    fake.start = start
    monkeypatch.setattr(github, "can_push", can_push)
    monkeypatch.setattr(config.settings(), "self_repo", "acme/kohda")
    monkeypatch.setattr(config.settings(), "self_branch", "dev")

    def ask(text: str, **more) -> dict:
        return client.post("/ask", json={"text": text, **more}, headers=headers).json()

    def start_task() -> dict:
        model.replies += [ai(call("coding_start", {"title": "Notion connection", "details": "Read pages", "summary": "Add Notion"}, f"c{len(model.seen)}")),
                          ai(text="Started.")]
        chat = ask("Add a Notion connection")
        assert len(chat["pending"]) == 1
        return client.post(f"/threads/{chat['id']}/confirm", headers=headers, json={}).json()

    model.replies.append(ai(text="No."))  # Ann owns the workspace, but isn't one of Kohda's developers
    assert ask("Add a Notion connection")["codingProjectId"] is None
    assert "coding_start" not in model.bound[-1] and "# You can change yourself" not in model.seen[-1][0].content

    monkeypatch.setattr(config.settings(), "developer_emails", f"x@example.test, {BEN.email.upper()}")
    sign_in(client, BEN)  # only a member of this workspace
    writes = False
    refused = start_task()  # his GitHub can't write there: told why, and nothing is started
    assert "can't write to acme/kohda" in str(refused["messages"][-1]) + str(model.seen[-1]) and not started
    model.replies.clear()
    writes = True
    done = start_task()
    pid = done["codingProjectId"]
    assert done["project"] is None and done["messages"][-1]["codingTasks"] == [1]
    assert started[0]["repo"] == "acme/kohda" and started[0]["branch"] == "dev" and "Notion connection" in started[0]["text"]
    assert "# You can change yourself" in model.seen[-1][0].content and "project_search" not in model.bound[-1]
    base = f"/workspaces/{ws}/projects"
    assert client.get(f"{base}/{pid}/coding/1").json()["canDecide"] is True

    # an agent's own chat keeps to that agent's tools
    made = _add(client, ws)
    model.replies.append(ai(text="Hi."))
    assert ask("Hi", agentId=made["id"])["agent"] and "# You can change yourself" not in model.seen[-1][0].content

    # nobody else sees it, and it isn't a project
    assert client.get(base).json() == [] and client.get(f"{base}/{pid}").status_code == 404
    sign_in(client, ANN)
    assert client.get(base).json() == [] and client.delete(f"{base}/{pid}").status_code == 404
    assert client.get(f"{base}/{pid}/coding/1").status_code == 404 and client.get(f"{base}/{pid}/coding").status_code == 404
    assert client.post(f"{base}/{pid}/coding/1/build").status_code == 404

    # in a project's chat, a coding task is about that project
    todo = _onboard(client, model, ws)["id"]
    sign_in(client, BEN)
    model.replies.append(ai(text="Hi."))
    chat = ask("Hi", projectId=todo)
    assert chat["codingProjectId"] == todo and "coding_start" not in model.bound[-1]


async def test_kohdas_own_github_key_is_only_for_its_own_repository(monkeypatch):
    import httpx

    from kohda.cloud import connections
    from kohda.coding.repository import MemoryCodingRepo
    from kohda.connectors import http as connector_http
    from kohda.core import config
    from kohda.projects import service as projects
    from kohda.projects.repository import MemoryProjectRepo

    seen: list[tuple[str, str]] = []
    answer = {"status": 200, "push": True}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers["authorization"]))
        return httpx.Response(answer["status"], json={"permissions": {"push": answer["push"]}, "sha": "merged", "object": {"sha": "head"}})

    async def person(caller, provider, **kw):
        return "gh-person"

    started: list[dict] = []

    class Dev(FakeAgent):
        async def start(self, **kw):
            started.append(kw)
            return "ses_1"

    s = config.settings()
    monkeypatch.setattr(s, "self_repo", "acme/kohda")
    monkeypatch.setattr(s, "self_branch", "dev")
    monkeypatch.setattr(s, "self_github_token", "gh-kohda")
    monkeypatch.setattr(connections, "access_token", person)
    connector_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    pr = MemoryProjectRepo()
    projects.use(pr, None)
    desk.use(MemoryCodingRepo(), Dev())
    try:
        me = desk.caller_for("wsp_1", "usr_ann", "owner")
        own = await pr.create_project("wsp_1", "usr_ann", projects.SELF_NAME, "acme/kohda", None, True, "dev")
        task = await desk.create("wsp_1", own, me, "usr_ann", "Add Outlook", "")
        assert started[-1]["token"] == "gh-kohda" and {a for _, a in seen} == {"Bearer gh-kohda"}
        task.status, task.pr_number, task.head_sha = "ready", 3, "sha3"
        seen.clear()
        assert (await desk.approve(task, own, me)).merged_sha == "merged"
        assert ("/repos/acme/kohda/pulls/3/merge", "Bearer gh-kohda") in seen
        assert "never ask this person to connect" in projects.own_brief(own).prompt

        # A project someone onboarded, even of the same repository: that person's own GitHub.
        for full in ("acme/todo", "acme/kohda"):
            seen.clear()
            other = await pr.create_project("wsp_2", "usr_ann", "todo", full, 1, True, "main")
            await desk.create("wsp_2", other, me, "usr_ann", "Dark mode", "", "dev")
            assert started[-1]["token"] == "gh-person" and {a for _, a in seen} == {"Bearer gh-person"}

        # The key can't write, or has expired: the person isn't sent to connect theirs.
        for status, push in ((200, False), (401, True)):
            answer.update(status=status, push=push)
            with pytest.raises(KohdaError) as e:
                await desk.create("wsp_1", own, me, "usr_ann", "Again", "")
            assert e.value.code == "no_access" and "KOHDA_SELF_GITHUB_TOKEN" in e.value.message

        monkeypatch.setattr(s, "self_github_token", "")
        assert not desk.acting(me, own).own_github and "offer it with connect_account" in projects.own_brief(own).prompt
    finally:
        projects.use(None)
        desk.use(None)
        connector_http.use_http(None)


def test_a_conflict_is_solved_and_approved_again(desk_env, monkeypatch):
    """The backend is merged; the main repo's newer code clashes: the AI solves it, and the person approves again."""
    client, sign_in, model, fake, gh = desk_env
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    from dataclasses import replace

    from kohda.projects import service as projects_service

    rows = projects_service.repo().rows  # type: ignore[attr-defined]
    rows[pid] = replace(rows[pid], linked=[{"repo": "acme/todo-api", "branch": "main", "private": True}])
    base = f"/workspaces/{ws}/projects/{pid}/coding"
    task = client.post(base, json={"title": "Add notes"}).json()
    url = f"{base}/{task['id']}"
    fake.files[desk.repo().tasks[task["id"]].plan_file] = "What you'll get:\n- Notes"  # type: ignore[attr-defined]
    fake.idle()
    client.get(url)
    client.post(f"{url}/build")
    api = {"repo": "acme/todo-api", "base": "def", "files": [{"path": "routes/notes.ts", "status": "added", "content": "eA=="}]}
    web = [{"path": "web/notes.tsx", "status": "added", "content": "eA=="}]
    fake.changes = ("f1", {"summary": "Notes.", "base": "abc", "files": web, "repos": [api]})
    fake.idle()
    assert client.get(url).json()["status"] == "ready"

    clash, merged = {"acme/todo"}, []

    async def merge(caller, repo, number, sha, title):
        if repo in clash:
            raise KohdaError(502, "github_error", "GitHub refused: Pull Request is not mergeable")
        merged.append(repo)
        return f"m-{repo}"

    async def conflicts(caller, repo, number):
        return repo in clash

    monkeypatch.setattr(github, "merge", merge)
    monkeypatch.setattr(github, "conflicts", conflicts)
    got = client.post(f"{url}/approve").json()
    assert got["status"] == "building" and merged == ["acme/todo-api"] and fake.ended == []
    asked = fake.sent[-1][1]
    assert "/workspace/repo (acme/todo): git fetch origin main && git merge origin/main" in asked
    assert "/workspace/todo-api (acme" not in asked and "change nothing there: acme/todo-api" in asked

    commits = len(gh["commits"])
    fake.changes = ("f2", {"summary": "Notes, with the newer code kept.", "base": "new", "files": web, "repos": [api]})
    fake.idle()
    assert client.get(url).json()["status"] == "ready"
    assert [c[1] for c in gh["commits"][commits:]] == ["new"]  # the merged repo isn't touched again
    clash.clear()
    assert client.post(f"{url}/approve").json()["status"] == "merged" and merged == ["acme/todo-api", "acme/todo"]


def test_a_refusal_that_is_no_conflict_and_too_many_conflicts(desk_env, monkeypatch):
    client, sign_in, model, fake, _ = desk_env
    ws = _team(client, sign_in)
    pid = _onboard(client, model, ws)["id"]
    base = f"/workspaces/{ws}/projects/{pid}/coding"
    task = client.post(base, json={"title": "Add notes"}).json()
    t = desk.repo().tasks[task["id"]]  # type: ignore[attr-defined]
    t.status, t.pr_number, t.head_sha = "ready", 9, "sha9"
    real = {"conflict": False}

    async def merge(*a):
        raise KohdaError(502, "github_error", "GitHub refused: a review is required")

    async def conflicts(*a):
        return real["conflict"]

    monkeypatch.setattr(github, "merge", merge)
    monkeypatch.setattr(github, "conflicts", conflicts)
    refused = client.post(f"{base}/{task['id']}/approve")
    assert refused.status_code == 502 and "review is required" in refused.text
    real["conflict"] = True
    t = desk.repo().tasks[task["id"]]  # type: ignore[attr-defined]
    for _ in range(desk.MAX_SOLVES):
        t.note("2026-12-31T00:00:00Z", desk.SOLVING)
        t.note("2026-12-31T00:00:01Z", "Ready to review: pull request #9")
    stuck = client.post(f"{base}/{task['id']}/approve")
    assert stuck.status_code == 409 and stuck.json()["error"]["code"] == "still_conflicts"


async def test_the_solved_commit_names_the_newer_code(monkeypatch):
    """GitHub only stops seeing the conflict when the newer commit is a parent too."""
    made: list[dict] = []
    status = {"now": "diverged"}

    async def _gh(caller, method, repo, path, body=None, *, missing_ok=False):
        if path.startswith("/git/ref/"):
            return {"object": {"sha": "head"}}
        if path.startswith("/compare/"):
            assert path == "/compare/new...head"
            return {"status": status["now"]}
        if path == "/git/commits":
            made.append(body)
        return {"sha": "made", "tree": {"sha": f"tree-of-{path}"}}

    monkeypatch.setattr(github, "_gh", _gh)
    files = [{"path": "a", "status": "changed", "content": "eA=="}]
    await github.commit_changes(None, "acme/todo", "b", "new", "m", files)  # type: ignore[arg-type]
    status["now"] = "ahead"  # the same base as before: one parent, as always
    await github.commit_changes(None, "acme/todo", "b", "new", "m", files)  # type: ignore[arg-type]
    assert [m["parents"] for m in made] == [["head", "new"], ["head"]]


def test_submit_after_a_conflict_with_real_git(tmp_path):
    """The submit script after `git fetch && git merge`: the new base, and the solved file only."""
    import base64
    import json
    import subprocess
    import sys

    from kohda.coding import agent

    def git(where, *args, ok=True):
        done = subprocess.run(["git", "-C", str(where), "-c", "user.name=T", "-c", "user.email=t@example.test", *args],
                              capture_output=True, text=True)
        assert done.returncode == 0 or not ok, done.stderr
        return done.stdout.strip()

    origin, work, out = tmp_path / "origin", tmp_path / "work", tmp_path / "out"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "app.js").write_text("routes()\n")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "one")
    git(tmp_path, "clone", "-q", str(origin), str(work))
    (work / "app.js").write_text("routes()\nmine()\n")
    git(work, "commit", "-q", "-am", "mine")
    (origin / "app.js").write_text("routes()\ntheirs()\n")
    (origin / "other.js").write_text("x\n")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "theirs")
    git(work, "fetch", "-q", "origin", "main")
    git(work, "merge", "origin/main", ok=False)
    assert "<<<<<<<" in (work / "app.js").read_text()  # a real conflict
    (work / "app.js").write_text("routes()\ntheirs()\nmine()\n")
    script = tmp_path / "submit.py"
    script.write_text(agent.submit_script("main").replace(agent.REPO, str(work)).replace(agent.OUTPUTS, str(out)))
    (tmp_path / "s.md").write_text("Solved.")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    done = subprocess.run([sys.executable, str(script), str(tmp_path / "s.md")], capture_output=True, text=True, env=env)
    assert "Submitted." in done.stdout, done.stderr
    sent = json.loads(next(out.glob("changes-*.json")).read_text())
    assert sent["base"] == git(origin, "rev-parse", "HEAD") and [f["path"] for f in sent["files"]] == ["app.js"]
    assert base64.b64decode(sent["files"][0]["content"]).decode() == "routes()\ntheirs()\nmine()\n"
