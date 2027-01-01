"""In Slack: Stop (the button and the word), voice notes, and files Kohda can't take. Fake Slack, scripted Claude."""

from __future__ import annotations

import asyncio
import json

import pytest
from fakes import ai
from test_projects_api import _team, cloud  # noqa: F401  (the fixture)
from test_slack import _click, _event, _install, slack  # noqa: F401  (the fixture)

from kohda.cloud import voice
from kohda.slack import bot
from kohda.slack.client import Slack


@pytest.fixture
def dm(slack, monkeypatch):  # noqa: F811
    client, sign_in, model, fake = slack
    _install(client, _team(client, sign_in))
    fake.calls.clear()
    heard: list[str] = []

    async def transcribe(data: bytes, mime: str, language: str | None = None) -> str:
        heard.append(mime)
        return "what's <new> today"

    async def download(self, file, most):
        return b"0123456789"

    monkeypatch.setattr(voice, "transcribe", transcribe)
    monkeypatch.setattr(Slack, "download", download)

    def send(ts: str, text: str = "", **more) -> None:
        _event(client, {"type": "message", "channel_type": "im", "channel": "D_ANN", "user": "U_ANN", "ts": ts, "text": text,
                        **({"subtype": "file_share"} if "files" in more else {}), **more})

    return client, model, fake, send, heard


def _posts(fake) -> str:
    return json.dumps([b for m, b, _ in fake.calls if m.startswith("chat.")], ensure_ascii=False)


def test_a_voice_note_is_the_question(dm):
    _, model, fake, send, heard = dm
    model.replies.append(ai(text="Nothing new."))
    send("1.1", files=[{"name": "audio_message.m4a", "subtype": "slack_audio", "mimetype": "audio/mp4", "size": 10}])
    assert heard == ["audio/mp4"] and "what's <new> today" in str(model.seen[-1][-1].content)
    assert "what's &lt;new&gt; today" in _posts(fake) and "Nothing new." in _posts(fake)


def test_music_with_words_beside_it_is_a_file(dm):
    _, model, _, send, heard = dm
    model.replies.append(ai(text="Ok."))
    send("1.1", "use this song", files=[{"name": "song.mp3", "mimetype": "audio/mpeg", "size": 10}])
    assert not heard and "song.mp3" in str(model.seen[-1][-1].content)


def test_a_file_too_big_is_said(dm):
    _, model, fake, send, _ = dm
    big = {"name": "tour.mp4", "mimetype": "video/mp4", "size": 30 * 1024 * 1024}
    send("1.1", files=[big])
    assert "tour.mp4 is too big" in _posts(fake) and not model.seen
    model.replies.append(ai(text="Ok."))
    send("2.1", "make a reel", files=[big])
    assert "tour.mp4 is too big" in str(model.seen[-1][-1].content)


def test_a_full_workspace_takes_no_more(dm, monkeypatch):
    _, model, fake, send, _ = dm
    monkeypatch.setattr(bot, "WORKSPACE_BYTES", 5)
    send("1.1", files=[{"name": "a.pdf", "mimetype": "application/pdf", "size": 10}])
    assert "file space is full" in _posts(fake) and not model.seen


@pytest.mark.parametrize("how", ["button", "word", "new message"])
def test_stop(dm, monkeypatch, how):
    """Stop comes in while the answer runs; it ends there, and the next question is answered."""
    client, model, fake, send, _ = dm
    service = client.app.state.service
    real, asked = service._run, []

    async def run(caller, thread_id, payload, emit=None, message_id=None):
        if not asked:
            asked.append(thread_id)
            live = next(iter(bot._live.values()))
            other = {"type": "message", "channel_type": "im", "channel": "D_ANN", "ts": "1.2", "text": "Stop!"}
            await bot.handle_event(service, "T_ONE", {**other, "user": "U_BEN", "thread_ts": "1.1"})
            assert not live.stopping  # someone else's word
            if how == "button":
                click = {"type": "block_actions", "user": {"id": "U_ANN"}, "channel": {"id": "D_ANN"},
                         "actions": [{"action_id": "kohda_stop", "value": live.thread.id}]}
                await bot.handle_action(service, "T_ONE", click)
            else:
                await bot.handle_event(service, "T_ONE", {**other, "user": "U_ANN", **({"thread_ts": "1.1"} if how == "word" else {})})
            assert service._stops[thread_id].is_set()
            await asyncio.sleep(0)
        await real(caller, thread_id, payload, emit, message_id)

    monkeypatch.setattr(service, "_run", run)
    model.replies.append(ai(text="A very long answer."))
    send("1.1", "tell me everything")
    first = fake.said("chat.postMessage")[0]
    assert first["blocks"][-1]["elements"][0]["action_id"] == "kohda_stop"
    assert "_Stopped._" in _posts(fake) and "A very long answer." not in _posts(fake) and not bot._live
    model.replies[:] = [ai(text="Short one.")]
    send("1.3", "shorter", thread_ts="1.1")
    assert "Short one." in _posts(fake)
    _click(client, "kohda_stop", "gone", "U_ANN")  # a late click does nothing


def test_what_counts_as_stop():
    assert all(bot.STOP.match(x) for x in ("stop", "Stop!", "please stop", "cancel that"))
    assert not any(bot.STOP.match(x) for x in ("stop the mailing series", "cancel my CMA", "don't stop"))
