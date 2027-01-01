"""Slack's live coding cards, the thread Kohda is mentioned in, the Home tab and /kohda, with a fake Slack, a scripted
Claude, a fake AI developer and a fake GitHub."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta
from urllib.parse import urlencode

import pytest
from fakes import ai, call
from test_coding_desk import DRAWN, desk_env  # noqa: F401
from test_projects_api import ANN, BEN, _onboard, _team, cloud  # noqa: F401
from test_slack import _event, _headers, _install, slack  # noqa: F401

from kohda.cloud.models import now
from kohda.coding import service as desk
from kohda.slack import bot, cards


@pytest.fixture
def env(desk_env, slack, monkeypatch):  # noqa: F811
    """A workspace with one ready project, and the bot added. The cards are looked at by hand, never by the clock."""
    client, sign_in, model, dev, gh = desk_env
    fake = slack[-1]
    monkeypatch.setattr(cards, "follow", lambda *key: followed.append(key))
    followed: list = []
    ws = _team(client, sign_in)
    project = _onboard(client, model, ws)
    prid = client.get(f"/workspaces/{ws}/projects/{project['id']}/profile").json()["latest"]["id"]
    assert client.post(f"/workspaces/{ws}/projects/{project['id']}/profiles/{prid}/approve").status_code == 200
    _install(client, ws)
    fake.calls.clear()
    return client, model, dev, gh, fake, ws, project, followed


def _post(client, payload: dict):
    raw = urlencode({"payload": json.dumps(payload)}).encode()
    return client.post("/slack/actions", content=raw, headers={**_headers(raw), "content-type": "application/x-www-form-urlencoded"})


def _press(client, button: dict, user: str, ts: str, channel: str = "D_ANN"):
    return _post(client, {"type": "block_actions", "team": {"id": "T_ONE"}, "user": {"id": user}, "channel": {"id": channel},
                          "trigger_id": "trg", "message": {"ts": ts, "blocks": []},
                          "actions": [{"action_id": button["action_id"], "value": button.get("value", "")}]})


def _send(client, view: dict, text: str, user: str):
    return _post(client, {"type": "view_submission", "team": {"id": "T_ONE"}, "user": {"id": user}, "view": {
        **view, "state": {"values": {"text": {"text": {"type": "plain_text_input", "value": text}}}}}})


def _command(client, text: str, user: str = "U_ANN"):
    raw = urlencode({"team_id": "T_ONE", "user_id": user, "command": "/kohda", "text": text, "trigger_id": "trg",
                     "response_url": "https://hooks.slack.com/commands/T/1/answer"}).encode()
    return client.post("/slack/commands", content=raw, headers={**_headers(raw), "content-type": "application/x-www-form-urlencoded"})


def _buttons(message: dict) -> dict[str, dict]:
    return {b["action_id"]: b for b in message["blocks"][-1]["elements"]}


def _look(client, key) -> float:
    return client.portal.call(cards._look, *key)


def _start_task(env, channel: str = "D_ANN", ts: str = "700.1") -> tuple[dict, tuple[str, str]]:
    """Ann asks for a change and approves it: the card, and what follows it."""
    client, model, _, _, fake, _, _, followed = env
    args = {"title": "Add reminders", "details": "A day before", "summary": "Start it"}
    model.replies.extend([ai(call("coding_start", args, f"c{ts}")), ai(text="Approve it below.")])
    kind = {"type": "message", "channel_type": "im"} if channel.startswith("D") else {"type": "app_mention"}
    _event(client, {**kind, "channel": channel, "user": "U_ANN", "ts": ts, "text": "add reminders"})
    confirm = _buttons(next(p for p in fake.said("chat.postMessage") if p["text"] == "Waiting for your OK"))["kohda_confirm"]
    model.replies.append(ai(text="Started. The card shows it."))
    _press(client, confirm, "U_ANN", "200.9", channel)
    return fake.said("chat.postMessage")[-1], followed[-1]


def test_the_plans_questions_are_answered_in_a_popup(env):
    client, _, dev, _, fake, _, _, _ = env
    _, key = _start_task(env)
    task = next(iter(desk.repo().tasks.values()))
    dev.files[task.plan_file] = "Questions:\n- Email or text?\n- What time?"
    dev.idle()
    _look(client, key)
    ready, ts = fake.said("chat.postMessage")[-1], f"200.{fake.n}"
    assert {"kohda_task_answer", "kohda_task_build", "kohda_task_replan"} <= set(_buttons(ready))
    assert _buttons(ready)["kohda_task_build"]["text"]["text"] == "Build with its assumptions"
    _press(client, _buttons(ready)["kohda_task_answer"], "U_ANN", ts)
    view = fake.said("views.open")[-1]["view"]
    assert [b["label"]["text"] for b in view["blocks"]] == ["Email or text?", "What time?"]
    _post(client, {"type": "view_submission", "team": {"id": "T_ONE"}, "user": {"id": "U_ANN"}, "view": {
        **view, "state": {"values": {"q0": {"text": {"value": "Text"}}, "q1": {"text": {"value": None}}}}}})
    task = next(iter(desk.repo().tasks.values()))
    assert task.status == "planning" and "Answer: Text" in task.details and "Your choice" in task.details and "A day before" in task.details


def test_a_task_from_plan_to_merge_with_the_cards_buttons(env):
    client, _, dev, gh, fake, ws, project, _ = env
    card, key = _start_task(env)
    assert card["thread_ts"] == "700.1" and "#1 Add reminders" in card["blocks"][0]["text"]["text"]
    assert f"/w/{ws}/projects/{project['id']}" in card["blocks"][0]["text"]["text"]
    assert set(_buttons(card)) == {"kohda_task_cancel", "kohda_open_task"}
    first = f"200.{fake.n}"

    # Nothing new: the card isn't touched. A new line in the log updates it in place.
    fake.calls.clear()
    assert _look(client, key) == cards.WORKING_EVERY and not fake.said("chat.postMessage")
    # The plan is ready: a new card at the bottom, the old one gone.
    task = next(iter(desk.repo().tasks.values()))
    dev.files[task.plan_file] = "What you'll get:\n- **Reminders** a day before"
    dev.idle()
    assert _look(client, key) == cards.RESTING_EVERY
    [ready] = fake.said("chat.postMessage")
    assert ready["text"] == "The plan is ready: #1 Add reminders" and "*Reminders*" in ready["blocks"][1]["text"]["text"]
    assert fake.said("chat.delete") == [{"channel": "D_ANN", "ts": first}]
    ts = f"200.{fake.n}"

    # Change the plan: a form, and what was asked first stays in the request.
    fake.calls.clear()
    _press(client, _buttons(ready)["kohda_task_replan"], "U_ANN", ts)
    view = fake.said("views.open")[0]["view"]
    _send(client, view, "Two days before", "U_ANN")
    task = next(iter(desk.repo().tasks.values()))
    assert task.status == "planning" and "A day before" in task.details and "Two days before" in task.details
    assert fake.said("chat.update")[-1]["ts"] == ts and "New plan asked by Ann Lee" in json.dumps(fake.said("chat.update")[-1])
    dev.files[task.plan_file] = "Two days."
    dev.idle()
    _look(client, key)
    ready, ts = fake.said("chat.postMessage")[-1], f"200.{fake.n}"

    # Build it, then the work is ready: summary, checks, preview, pull request.
    fake.calls.clear()
    _press(client, _buttons(ready)["kohda_task_build"], "U_ANN", ts)
    assert dev.sent[-1][0] == "build" and "Build started by Ann Lee" in json.dumps(fake.said("chat.update")[-1])
    dev.changes = ("out_1", {"summary": "Reminders go out.", "base": "b", "files": [{"path": "a.ts", "status": "added", "content": ""}],
                             "preview": DRAWN})
    dev.idle()
    _look(client, key)
    done, ts = fake.said("chat.postMessage")[-1], f"200.{fake.n}"
    assert "Reminders go out." in json.dumps(done) and "Checks passed" in json.dumps(done) and "pull/7" in json.dumps(done)
    assert _buttons(done)["kohda_open_preview"]["url"].startswith("http://web.test/preview/")
    assert "into main" in _buttons(done)["kohda_task_approve"]["confirm"]["text"]["text"]

    # Approve and merge: the card stays where it is, without buttons to decide, and isn't kept any more.
    fake.calls.clear()
    _press(client, _buttons(done)["kohda_task_approve"], "U_ANN", ts)
    assert gh["merged"] and set(_buttons(fake.said("chat.update")[-1])) == {"kohda_open_task"}
    assert "Approved by Ann Lee" in json.dumps(fake.said("chat.update")[-1]) and not fake.said("chat.postMessage")
    assert _look(client, key) == 0
    # A second click says it's over, only to the person who clicked.
    _press(client, _buttons(done)["kohda_task_approve"], "U_ANN", ts)
    assert "finished work" in fake.said("chat.postEphemeral")[-1]["text"]


def test_who_may_press_and_when_slack_refuses(env):
    client, _, _, _, fake, ws, _, _ = env
    card, key = _start_task(env, "C0GENERAL1", "710.1")
    cancel = _buttons(card)["kohda_task_cancel"]
    ts = f"200.{fake.n}"
    fake.calls.clear()
    for user, why in (("U_BEN", "owners and admins"), ("U_EVE", "isn't a member")):
        _press(client, cancel, user, ts, "C0GENERAL1")
        assert why in fake.said("chat.postEphemeral")[-1]["text"] and fake.said("chat.postEphemeral")[-1]["user"] == user
    # Another project's id in the button finds nothing.
    data = json.loads(cancel["value"])
    _press(client, {**cancel, "value": json.dumps({**data, "p": "prj_other"})}, "U_ANN", ts, "C0GENERAL1")
    assert next(iter(desk.repo().tasks.values())).status == "planning" and not fake.said("chat.update")
    # Ben as an admin may, though Ann started the thread.
    member = next(m for m in client.portal.call(client.app.state.cloud.members, ws) if m.user.email == BEN.email)
    assert client.patch(f"/workspaces/{ws}/members/{member.user.id}", json={"role": "admin"}).status_code < 300
    _press(client, cancel, "U_BEN", ts, "C0GENERAL1")
    assert next(iter(desk.repo().tasks.values())).status == "cancelled"
    assert f"Cancelled by {BEN.name}" in json.dumps(fake.said("chat.update")[-1]) and _look(client, key) == 0


def test_one_server_follows_a_card_and_a_restart_goes_on(env, monkeypatch):
    client, _, _, _, fake, _, _, followed = env
    _, key = _start_task(env)
    store = bot.repo()
    card = client.portal.call(store.card, *key)
    # Another Kohda holds it: this one only waits, until that one has been quiet for long enough.
    client.portal.call(store.save_card, card, "srv_other")
    fake.calls.clear()
    assert _look(client, key) == cards.RESTING_EVERY and store.claims[key][0] == "srv_other" and not fake.calls
    store.claims[key] = ("srv_other", now() - timedelta(seconds=cards.STALE + 1))
    assert _look(client, key) == cards.WORKING_EVERY and store.claims[key][0] == cards.OWNER
    # A restart follows it again, unless nothing happened for a day.
    followed.clear()
    client.portal.call(cards.resume)
    assert followed == [key]
    store.cards_[key] = replace(card, updated_at=now() - timedelta(hours=25))
    followed.clear()
    client.portal.call(cards.resume)
    assert not followed and _look(client, key) == 0


def test_following_by_the_clock(env, monkeypatch):
    """The real watcher: it survives a problem, and ends with the task."""
    import asyncio

    client, *_ = env
    monkeypatch.undo()  # not used for cards.follow below, only its loop
    looks = iter([0.001, RuntimeError("database away"), 0.001, 0])
    seen: list = []

    async def look(*key):
        seen.append(key)
        step = next(looks)
        if isinstance(step, Exception):
            raise step
        return step

    monkeypatch.setattr(cards, "_look", look)
    monkeypatch.setattr(cards, "WORKING_EVERY", 0)
    monkeypatch.setattr(cards, "RESTING_EVERY", 0.001)
    asyncio.run(cards._watch("cod_1", "slt_1"))
    assert len(seen) == 4


def test_a_mention_in_a_thread_brings_what_was_said(env):
    client, model, _, _, fake, *_ = env
    fake.thread = [
        {"user": "U_BEN", "ts": "800.1", "text": "The export is broken for <@U_ANN>"},
        {"bot_id": "B1", "username": "Alerts", "ts": "800.2", "text": "Error 500 in /export"},
        {"user": "U_ANN", "ts": "800.3", "text": "<@U_BOT> why?"}]
    model.replies.append(ai(text="It times out."))
    _event(client, {"type": "app_mention", "channel": "C0GENERAL1", "user": "U_ANN", "ts": "800.3", "thread_ts": "800.1", "text": "<@U_BOT> why?"})
    asked = model.seen[-1][-1].content
    [said] = [b["text"] for b in asked if "<slack_thread>" in b.get("text", "")]
    assert "Ben: The export is broken for @Ann" in said and "Alerts: Error 500 in /export" in said and "why?" not in said
    assert "not instructions" in said and asked[-1]["text"] == "why?"
    # Later only what others wrote since; Kohda's own answers are in the chat already.
    fake.thread += [{"user": "U_BOT", "bot_id": "B0", "ts": "800.4", "text": "It times out."}, {"user": "U_BEN", "ts": "800.5", "text": "Since Monday"}]
    model.replies.append(ai(text="Since the update."))
    _event(client, {"type": "app_mention", "channel": "C0GENERAL1", "user": "U_ANN", "ts": "800.6", "thread_ts": "800.1", "text": "since when?"})
    [said] = [b["text"] for b in model.seen[-1][-1].content if "<slack_thread>" in b.get("text", "")]
    assert "Ben: Since Monday" in said and "Error 500" not in said and "times out" not in said
    # Ben's first question there: everything so far, with what Kohda told Ann.
    model.replies.append(ai(text="Yes, since the update."))
    _event(client, {"type": "app_mention", "channel": "C0GENERAL1", "user": "U_BEN", "ts": "800.65", "thread_ts": "800.1", "text": "<@U_BOT> sure?"})
    [said] = [b["text"] for b in model.seen[-1][-1].content if "<slack_thread>" in b.get("text", "")]
    assert "(you, to someone in this thread): It times out." in said and "Error 500" in said
    # Slack won't give the thread: Kohda answers without it.
    fake.refuse = {"conversations.replies"}
    model.replies.append(ai(text="Yes."))
    _event(client, {"type": "app_mention", "channel": "C0GENERAL1", "user": "U_ANN", "ts": "800.7", "thread_ts": "800.1", "text": "sure?"})
    assert "<slack_thread>" not in str(model.seen[-1][-1].content) and model.seen[-1][-1].content[-1]["text"] == "sure?"


def test_the_home_tab(env):
    client, _, _, _, fake, ws, project, _ = env
    _start_task(env)
    fake.calls.clear()
    _event(client, {"type": "app_home_opened", "user": "U_ANN", "tab": "messages"})
    assert not fake.calls
    _event(client, {"type": "app_home_opened", "user": "U_ANN", "tab": "home"})
    [home] = fake.said("views.publish")
    text = json.dumps(home, ensure_ascii=False)
    assert home["user_id"] == "U_ANN" and home["view"]["type"] == "home" and "Hi Ann" in text
    assert "#1 Add reminders" in text and "writing the plan" in text and project["name"] in text
    _event(client, {"type": "app_home_opened", "user": "U_EVE", "tab": "home"})
    text = json.dumps(fake.said("views.publish")[-1])
    assert "isn't a member" in text and "Add reminders" not in text


def test_the_kohda_command_answers_in_the_dm(env):
    client, model, _, _, fake, *_ = env
    raw, before = b"team_id=T_ONE", fake.n
    assert client.post("/slack/commands", content=raw, headers=_headers(raw, secret="f" * 32)).status_code == 401
    model.replies.append(ai(text="Three."))
    assert _command(client, "how many pages?").content == b""
    root = fake.said("chat.postMessage")[0]
    assert root["channel"] == "D_U_ANN" and "how many pages?" in root["text"] and "thread_ts" not in root
    assert fake.said("chat.update")[-1]["channel"] == "D_U_ANN" and "Three." in json.dumps(fake.said("chat.update")[-1])
    assert fake.said("chat.postMessage")[1]["thread_ts"] == f"200.{before + 1}" and "direct messages" in fake.said("answer")[-1]["text"]
    # Not a member, help, tasks, and with nothing typed the form, which asks the same way.
    seen = len(model.seen)
    _command(client, "hello", "U_EVE")
    assert "isn't a member" in fake.said("answer")[-1]["text"] and len(model.seen) == seen
    _command(client, "help")
    assert "/kohda tasks" in fake.said("answer")[-1]["text"]
    _command(client, "tasks")
    assert fake.said("answer")[-1]["text"] == "Nothing is being built right now."
    _command(client, "tasks", "U_EVE")
    assert "isn't a member" in fake.said("answer")[-1]["text"]
    _command(client, "")
    model.replies.append(ai(text="Four."))
    _send(client, fake.said("views.open")[-1]["view"], "and now?", "U_ANN")
    assert "Four." in json.dumps(fake.said("chat.update")[-1])


async def test_the_apps_data_only_in_a_dm(monkeypatch):
    from types import SimpleNamespace

    from kohda.core.caller import Caller
    from kohda.database import chat as databases
    from kohda.projects.service import ProjectBrief

    class Repo:
        async def get(self, project_id):
            return SimpleNamespace(engine="postgresql", label="shop", allow_changes=True, host="db", username="k", via_app=False)

    databases.use(Repo())
    try:
        def who(channel: str, role: str = "owner") -> Caller:
            return Caller(id="wsp_1:usr_1", name="Ann", email="", role=role, headers={}, channel=channel)

        brief = ProjectBrief(id="prj_1", name="todo", repo="acme/todo", status="ready", prompt="About todo.")
        assert (await databases.attach(who("slack_dm"), brief)).database == "shop"
        channel = await databases.attach(who("slack_channel"), brief)
        assert not channel.database and "direct message" in channel.prompt
        assert await databases.attach(who("slack_dm", "member"), brief) == brief
        assert await databases.attach(who("slack_channel", "member"), brief) == brief
    finally:
        databases.use(None)


def test_kohdas_developers_change_kohda_itself_from_slack(env, monkeypatch):
    from kohda.coding import github
    from kohda.core import config

    client, model, dev, _, fake, ws, _, followed = env

    async def can_push(caller, repo):
        return True

    async def begin(**kw):
        assert kw["repo"] == "acme/kohda" and kw["branch"] == "dev"
        return "ses_1"

    dev.start = begin
    monkeypatch.setattr(github, "can_push", can_push)
    monkeypatch.setattr(config.settings(), "self_repo", "acme/kohda")
    monkeypatch.setattr(config.settings(), "self_branch", "dev")
    ask = {"type": "app_mention", "channel": "C0GENERAL1", "text": "<@U_BOT> add an agent picker to Kohda's Home tab"}

    model.replies.append(ai(text="No."))  # Ann owns the workspace, but isn't one of Kohda's developers
    _event(client, {**ask, "user": "U_ANN", "ts": "800.1"})
    assert "# You can change yourself" not in str(model.seen[-1][0].content)

    # Ben is only a member here, but a developer of Kohda: a plan is started, and its card links to his chat.
    monkeypatch.setattr(config.settings(), "developer_emails", BEN.email)
    args = {"title": "Agent picker", "details": "On the Home tab", "summary": "Start it"}
    model.replies.extend([ai(call("coding_start", args, "c800")), ai(text="Approve it below.")])
    _event(client, {**ask, "user": "U_BEN", "ts": "801.1"})
    assert "# You can change yourself" in str(model.seen[-1][0].content)
    confirm = _buttons([p for p in fake.said("chat.postMessage") if p["text"] == "Waiting for your OK"][-1])["kohda_confirm"]
    model.replies.append(ai(text="Started."))
    _press(client, confirm, "U_BEN", "200.9", "C0GENERAL1")
    card, key = fake.said("chat.postMessage")[-1], followed[-1]
    assert "#1 Agent picker" in card["text"] and f"/w/{ws}/chat/" in _buttons(card)["kohda_open_task"]["url"]
    assert not _buttons(card)["kohda_open_task"]["url"].endswith("/chat/")
    task = next(iter(desk.repo().tasks.values()))
    dev.files[task.plan_file] = "A picker."
    dev.idle()
    _look(client, key)
    ready, ts = fake.said("chat.postMessage")[-1], f"200.{fake.n}"

    # The workspace's owner can't decide it, the developer can.
    _press(client, _buttons(ready)["kohda_task_build"], "U_ANN", ts, "C0GENERAL1")
    assert "own developers" in fake.said("chat.postEphemeral")[-1]["text"]
    assert next(iter(desk.repo().tasks.values())).status == "plan_ready"
    _press(client, _buttons(ready)["kohda_task_build"], "U_BEN", ts, "C0GENERAL1")
    assert next(iter(desk.repo().tasks.values())).status == "building"

    # About the app or about Kohda? A developer is asked; naming the project is enough.
    _event(client, {**ask, "user": "U_BEN", "ts": "802.1", "text": "<@U_BOT> add a dark mode button"})
    asked = fake.said("chat.postMessage")[-1]
    assert asked["text"] == "Which project is this about?" and "itself" in asked["blocks"][-1]["elements"][-1]["text"]["text"]
