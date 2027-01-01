"""Follow-up emails: approved once, sent on their days in one conversation, and ended by a reply, a bounce or an
unsubscribe. Gmail is faked; the same checks run on a real Postgres when KOHDA_CLOUD_TEST_DATABASE_URL names a throwaway one."""

from __future__ import annotations

import asyncio
import base64
import json
import os
from datetime import timedelta
from email import message_from_bytes, policy

import httpx
import pytest
from fakes import ai, call
from test_cloud import ANN, cloud  # noqa: F401 - the cloud-mode app fixture

from kohda import connectors
from kohda.cloud import connections, migrate
from kohda.cloud.models import Profile, Tokens, now
from kohda.cloud.repository import PostgresCloudRepo
from kohda.connectors import http as apps_http
from kohda.core.caller import Caller
from kohda.sequences import service
from kohda.sequences.repository import MemorySequenceRepo, PostgresSequenceRepo

URL = os.environ.get("KOHDA_CLOUD_TEST_DATABASE_URL", "")
ARGS = {"to": "Bob@x.test", "subject": "Your condo", "account": "ann@example.test",
        "emails": [{"day": d, "body": f"Words of day {d}."} for d in (1, 3, 7, 14)]}


class Gmail:
    """What the tools need of a mailbox: send, a message, a thread and a search."""

    def __init__(self) -> None:
        self.box: list[dict] = []
        self.mails: list = []
        self.trouble = ""

    def add(self, sender: str, thread: str, labels: list[str], **headers: str) -> None:
        self.box.append({"id": f"msg{len(self.box):05}", "threadId": thread, "labelIds": labels, "payload": {"headers": [
            {"name": k.replace("_", "-"), "value": v} for k, v in {"From": sender, **headers}.items()]}})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/gmail/v1/users/me/")
        if path == "messages/send":
            if self.trouble == "refused":
                return httpx.Response(500, json={"error": {"message": "backend"}})
            body = json.loads(request.content)
            mail = message_from_bytes(base64.urlsafe_b64decode(body["raw"]), policy=policy.default)
            self.add("ann@example.test", body.get("threadId") or "t1", ["SENT"], Message_ID=f"<{len(self.box)}@x>",
                     X_Kohda_Email=mail["X-Kohda-Email"])
            self.mails.append(mail)
            if self.trouble == "timeout":  # it went out, and the answer never came
                raise httpx.ReadTimeout("slow")
            return httpx.Response(200, json=self.box[-1])
        if path == "messages":
            q = request.url.params["q"]
            found = [m for m in self.box if ("SENT" in m["labelIds"] if "in:sent" in q else "bob@x.test" in m["payload"]["headers"][0]["value"])]
            return httpx.Response(200, json={"messages": [{"id": m["id"]} for m in found]})
        kind, _, what = path.partition("/")
        if kind == "threads":
            found = [m for m in self.box if m["threadId"] == what]
            return httpx.Response(200, json={"messages": found}) if found else httpx.Response(404)
        found = [m for m in self.box if m["id"] == what]
        return httpx.Response(200, json=found[0]) if found else httpx.Response(404)


@pytest.fixture
def gmail(monkeypatch):
    async def access_token(caller, app, *, account=None, force_refresh=False):
        return "token"

    monkeypatch.setattr(connections, "access_token", access_token)
    monkeypatch.setattr(service, "public", lambda: True)
    box = Gmail()
    apps_http.use_http(httpx.AsyncClient(transport=httpx.MockTransport(box)))
    yield box
    apps_http.use_http(None)


@pytest.fixture(params=["memory", "postgres"])
async def world(request, gmail):
    """(the person, the repo, hurry): hurry makes the next email due now."""
    if request.param == "memory":
        repo, who = MemorySequenceRepo(), Caller(id="wsp_1:usr_1", name="Ann", email="", role="owner")

        async def hurry(late=timedelta(0)):
            for s in repo.rows.values():
                s.due_at, s.hold_until = now() - late, None
        service.use(repo)
        yield who, repo, hurry
        service.use(None)
        return
    if not URL:
        pytest.skip("KOHDA_CLOUD_TEST_DATABASE_URL is not set")
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    pool = AsyncConnectionPool(URL, open=False, max_size=4, kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row})
    await pool.open()
    async with pool.connection() as conn:
        await conn.execute("drop schema if exists cloud cascade")
        await migrate.migrate(conn)
    people = PostgresCloudRepo(pool)
    ann = await people.sign_in(Profile(provider="google", subject="g1", email="ann@example.test", name="Ann"))
    ws = await people.create_workspace(ann.id, "One")
    repo = PostgresSequenceRepo(pool)

    async def hurry(late=timedelta(0)):
        async with pool.connection() as conn:
            await conn.execute("update cloud.email_sequences set due_at = now() - %s, hold_until = null", (late,))
    service.use(repo)
    yield Caller(id=f"{ws.id}:{ann.id}", name="Ann", email="", role="owner"), repo, hurry
    service.use(None)
    await pool.close()


async def begin(who, action="act-1", **args):
    args = {**ARGS, **args}
    assert connectors.CHANGES["sequence_start"][2](args) is None
    return await connectors.run_action(who, {"tool": "sequence_start", "args": args, "call": action})


async def only(who) -> dict:
    return json.loads(await connectors.READS["sequence_list"](who, {}))[0]


async def test_four_emails_on_their_days_in_one_conversation(world, gmail):
    who, repo, hurry = world
    assert (await begin(who))[0]
    assert (await begin(who))[0] and len(await repo.mine(*who.id.split(":"))) == 1  # the same card twice: one sequence
    ok, said = await begin(who, "act-2")
    assert not ok and "already getting" in said
    for n, gap in enumerate((2, 4, 7), 1):
        await asyncio.gather(service.run_due(), service.run_due())  # two servers: one email
        assert len(gmail.mails) == n
        s = (await repo.mine(*who.id.split(":")))[0]
        assert abs(s.due_at - now() - timedelta(days=gap)) < timedelta(minutes=1)
        await service.run_due()
        assert len(gmail.mails) == n  # the next isn't due yet
        await hurry()
    await service.run_due()
    first, last = gmail.mails[0], gmail.mails[3]
    link = service.unsubscribe_url(s.token)
    assert first["To"] == "bob@x.test" and first["Subject"] == "Your condo" and first["In-Reply-To"] is None
    assert first["List-Unsubscribe"] == f"<{link}>" and first["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert "Words of day 1." in first.get_content() and link in first.get_content()
    assert last["Subject"] == "Re: Your condo" and last["In-Reply-To"] == "<2@x>" and {m["threadId"] for m in gmail.box} == {"t1"}
    assert (await only(who))["status"] == "done" and (await only(who))["sent"] == "4 of 4"
    assert (await begin(who, "act-3"))[0]  # once it ended, another may start


@pytest.mark.parametrize(("sender", "headers", "status", "mails"), [
    ("Bob <bob@x.test>", {}, "replied", 1),
    ("Bob's other mail <bob@home.test>", {}, "replied", 1),
    ("Mail Delivery Subsystem <mailer-daemon@googlemail.com>", {"Auto_Submitted": "auto-replied"}, "bounced", 1),
    ("Bob <bob@x.test>", {"Auto_Submitted": "auto-replied"}, "active", 2)])  # out of office isn't an answer
async def test_a_reply_or_a_bounce_ends_it(world, gmail, sender, headers, status, mails):
    who, _, hurry = world
    await begin(who)
    await service.run_due()
    gmail.add(sender, "t1", ["INBOX"], **headers)
    await hurry()
    await service.run_due()
    assert (await only(who))["status"] == status and len(gmail.mails) == mails


async def test_a_new_email_from_them_ends_it_too(world, gmail):
    who, _, hurry = world
    await begin(who)
    await service.run_due()
    gmail.add("bob@x.test", "t2", ["INBOX"])
    await hurry()
    await service.run_due()
    assert (await only(who))["status"] == "replied" and len(gmail.mails) == 1


async def test_an_unanswered_send_is_never_sent_twice(world, gmail):
    who, _, hurry = world
    await begin(who)
    gmail.trouble = "timeout"
    await service.run_due()
    assert (await only(who))["sent"] == "0 of 4" and "may or may not" in (await only(who))["note"]
    gmail.trouble = ""
    await hurry()
    await service.run_due()
    assert len(gmail.mails) == 1 and (await only(who))["sent"] == "1 of 4" and (await only(who))["note"] is None
    gmail.trouble = "refused"  # this one really didn't go
    await hurry()
    await service.run_due()
    assert (await only(who))["sent"] == "1 of 4"
    gmail.trouble = ""
    await hurry()
    await service.run_due()
    assert len(gmail.mails) == 2 and (await only(who))["sent"] == "2 of 4"


async def test_late_emails_keep_their_distance_and_old_ones_are_dropped(world, gmail):
    who, repo, hurry = world
    await begin(who)
    await hurry(timedelta(days=3))
    await service.run_due()
    s = (await repo.mine(*who.id.split(":")))[0]
    assert len(gmail.mails) == 1 and s.due_at > now() + timedelta(days=1, hours=23)
    await hurry(timedelta(days=8))
    await service.run_due()
    assert len(gmail.mails) == 1 and (await only(who))["status"] == "failed"


async def test_stop_unsubscribe_and_leaving(world, gmail):
    who, repo, hurry = world
    await begin(who)
    await service.run_due()
    s = await only(who)
    stop = connectors.CHANGES["sequence_stop"][1]
    assert not (await stop(who, {"id": s["id"], "to": "eve@x.test"}))[0]  # the card named someone else
    assert not (await stop(Caller(id="wsp_1:usr_2", name="", email="", role=""), {"id": s["id"], "to": s["to"]}))[0]
    assert (await stop(who, {"id": s["id"], "to": s["to"]}))[0]
    await hurry()
    await service.run_due()
    assert len(gmail.mails) == 1 and (await only(who))["status"] == "stopped"
    await begin(who, "act-2")
    ws, user = who.id.split(":")
    await repo.unsubscribe(ws, "bob@x.test")
    await service.run_due()
    assert len(gmail.mails) == 1 and (await only(who))["status"] == "unsubscribed"
    ok, said = await begin(who, "act-3")
    assert not ok and "unsubscribed" in said
    await begin(who, "act-4", to="cat@x.test")
    await service.member_left(ws, user)
    await service.run_due()
    assert len(gmail.mails) == 1


@pytest.mark.parametrize(("change", "says"), [
    ({"to": "bob"}, "email address"), ({"emails": []}, "1 to 8"), ({"emails": [{"day": 3, "body": "a"}, {"day": 3, "body": "b"}]}, "Days go up"),
    ({"emails": [{"day": 1, "body": "Hi [Name],"}]}, "blank to fill in"), ({"emails": [{"day": 1, "body": "Hi {{first}},"}]}, "blank to fill in"),
    ({"start": "2027-01-05"}, "offset"), ({"start": "2020-01-05T09:00:00-06:00"}, "from today")])
def test_refused_before_the_card(change, says):
    assert says in connectors.CHANGES["sequence_start"][2]({**ARGS, **change})


def test_several_accounts():
    two = {"gmail": ("ann@example.test", "ann@work.test")}
    tools = {t["name"]: t["input_schema"]["properties"] for t in connectors.tools_for(two, set())}
    assert "account" in tools["sequence_start"] and "account" not in tools["sequence_list"]
    assert connectors.choose("sequence_start", {}, two)[0]["account"] == "ann@example.test"


async def test_a_kohda_without_a_public_address_sends_nothing(world, gmail, monkeypatch):
    monkeypatch.setattr(service, "public", lambda: False)
    ok, said = await begin(world[0])
    assert not ok and "no public https address" in said
    service.resume()
    assert service._loop is None


async def test_list_with_several_accounts(world):
    assert await connectors.read(world[0], "sequence_list", {}, {"gmail": ("a@x.test", "b@x.test")}) == "No follow-up emails yet."


def test_in_the_chat_and_the_unsubscribe_page(cloud, gmail, monkeypatch):  # noqa: F811
    from kohda.core import config

    client, sign_in, model = cloud
    monkeypatch.setattr(config.settings(), "token_key", "test-token-key")
    sign_in(client, ANN)
    ws = client.post("/workspaces", json={"name": "Team"}).json()["id"]
    h = {"X-Kohda-Workspace": ws}
    me = client.get("/auth/me").json()["user"]["id"]
    people = client.app.state.cloud
    client.portal.call(lambda: people.save_connection(ws, me, "gmail", "ann@example.test", "", Tokens("a", "r", now() + timedelta(hours=1)), "k"))
    args = {k: v for k, v in ARGS.items() if k != "account"} | {"summary": "Send Bob four emails over two weeks."}
    model.replies.extend([ai(call("sequence_start", args, "s1")), ai(text="Started.")])
    asked = client.post("/ask", headers=h, json={"text": "keep following up with bob"}).json()
    card = asked["pending"][0]
    fields = dict(card["fields"])
    assert card["label"] == "Start follow-up emails" and fields["Account"] == "ann@example.test" and not gmail.mails
    assert [v for k, v in fields.items() if k.lower().startswith("email ")] == [e["body"] for e in ARGS["emails"]]
    client.post(f"/threads/{asked['id']}/confirm", headers=h)
    client.portal.call(service.run_due)
    assert len(gmail.mails) == 1

    link = f"/unsubscribe/{gmail.mails[0]['List-Unsubscribe'].strip('<>').rsplit('/', 1)[1]}"
    client.cookies.clear()  # the person who got the email has no account
    page = client.get(link)
    assert page.status_code == 200 and "<button>Unsubscribe</button>" in page.text and "bob" not in page.text
    assert client.portal.call(lambda: service.repo().mine(ws, me))[0].status == "active"  # opening it changes nothing
    assert client.post(link, data={"List-Unsubscribe": "One-Click"}).status_code == 200
    assert client.portal.call(lambda: service.repo().mine(ws, me))[0].status == "unsubscribed"
    assert client.get("/unsubscribe/nope").status_code == 404 and client.post("/unsubscribe/nope").status_code == 404
