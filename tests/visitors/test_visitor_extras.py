"""Visitors on a public website attach files, talk and hear the answer. Gemini and ElevenLabs are fakes."""

from __future__ import annotations

import base64
import io
import json

import pytest
from fakes import ai
from test_visitors import SITE, VISITOR, _code, _post, _settings, web  # noqa: F401  (the fixture)
from test_projects_api import _team, cloud  # noqa: F401  (the fixture)

from kohda.cloud import voice
from kohda.core.errors import KohdaError
from kohda.visitors import extras
from kohda.visitors import service as visitors


def _file(name: str, kind: str, data: bytes) -> dict:
    return {"name": name, "type": kind, "data": base64.b64encode(data).decode()}


def _png() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def chat(cloud, web):  # noqa: F811
    client, sign_in, model = cloud
    _, view = _settings(client, model, _team(client, sign_in))
    client.cookies.clear()
    model.seen.clear()
    extras._pictures.clear()
    return client, model, view


def test_a_visitor_attaches_files(chat):
    client, model, view = chat
    model.replies.extend(ai(text=t) for t in ("Room for 40.", "Still 40.", "Which one?"))
    got = _post(client, view, "ask", text="Does it fit?", files=[_file("room <1>.txt", "text/plain", b"My hall seats 40 people"), _file("hall.png", "image/png", _png())])
    assert got.status_code == 200, got.text
    assert got.json()["messages"][0] == {"role": "visitor", "text": "Does it fit?", "files": ["room 1 .txt", "hall.png"]}
    asked = model.seen[-1][-1].content
    assert any(b["type"] == "image" and b["source"]["type"] == "base64" for b in asked) and "seats 40" in json.dumps(asked)

    cid = got.json()["chat"]
    _post(client, view, "ask", chat=cid, text="Sure?")  # both are still there for the next question
    assert "seats 40" in str(model.seen[-1][1].content) and "'image'" in str(model.seen[-1][1].content)
    assert "seats 40" in str(visitors.repo().chats[cid].messages)  # type: ignore[attr-defined]
    assert "base64" not in str(visitors.repo().chats[cid].messages)  # type: ignore[attr-defined]  # pictures are never kept
    extras._pictures.clear()  # an hour later
    _post(client, view, "ask", chat=cid, text="And the picture?")
    assert "can't see it any more" in str(model.seen[-1][1].content)


def test_files_that_are_refused_use_up_no_question(chat, monkeypatch):
    client, model, view = chat
    for bad, code in ((_file("a.zip", "application/zip", b"PK"), "unsupported"), (_file("a.exe", "application/octet-stream", b"MZ"), "unsupported"),
                      (_file("a.pdf", "application/pdf", b"not a pdf"), "bad_file"), (_file("a.png", "image/png", b"no"), "bad_file"),
                      ({"name": "a.txt", "type": "text/plain", "data": "%%%"}, "bad_file")):
        assert _code(_post(client, view, "ask", text="hi", files=[bad])) == code
    monkeypatch.setattr(extras, "MAX_UNPACKED", 10)
    import docx

    out = io.BytesIO()
    docx.Document().save(out)
    assert _code(_post(client, view, "ask", text="hi", files=[_file("a.docx", "", out.getvalue())])) == "bad_file"
    assert _post(client, view, "ask", text="hi", files=[_file("a.txt", "text/plain", b"x")] * 4).status_code in (400, 422)
    assert not model.seen and not [k for k in visitors.repo().counts if k[2] == "site"]  # type: ignore[attr-defined]
    monkeypatch.setattr(extras, "FILES", (0, 100, 50))
    assert _code(_post(client, view, "ask", text="hi", files=[_file("a.txt", "text/plain", b"x")])) == "files_limit"


def test_talking_and_hearing_the_answer(chat, monkeypatch):
    client, model, view = chat
    said: list[str] = []

    async def transcribe(audio, mime, language):
        return f"Do you deliver? {language}"

    async def speak(text):
        said.append(text)
        return b"mp3"

    monkeypatch.setattr(voice, "transcribe", transcribe)
    monkeypatch.setattr(voice, "speak", speak)
    monkeypatch.setattr(voice, "status", lambda: {"transcribe": True, "speak": True})
    assert _post(client, view, "open").json()["voice"] == {"transcribe": True, "speak": True}

    def talk(**form):
        return client.post(f"/visit/{view['publicId']}/transcribe", data={"origin": SITE, "visitor": VISITOR, "language": "ur", **form},
                           files={"audio": ("s.wav", b"0" * 2000, "audio/wav")})

    assert talk().json() == {"text": "Do you deliver? ur"}
    assert _code(talk(origin="https://copy.test")) == "origin_not_allowed"
    model.replies.append(ai(text="**Yes**, see [delivery](https://shop.test/delivery)."))
    cid = _post(client, view, "ask", text="Do you deliver?").json()["chat"]
    heard = _post(client, view, "speak", chat=cid, text="Read my essay")
    assert heard.content == b"mp3" and said == ["Yes, see delivery."]  # its own answer, never a visitor's text
    other = client.post(f"/visit/{view['publicId']}/speak", json={"origin": SITE, "visitor": "visitor-0000000000000002", "chat": cid})
    assert _code(other) == "nothing_to_say"

    async def broken(*a):
        raise KohdaError(502, "upstream_refused", "Gemini refused the key. Check KOHDA_GEMINI_API_KEY.")

    monkeypatch.setattr(voice, "transcribe", broken)
    assert "KEY" not in talk().text and _code(talk()) == "voice_failed"
    monkeypatch.setattr(extras, "TALK", (0, 9, 9))
    monkeypatch.setattr(extras, "SPOKEN", (0, 9, 9))
    assert _code(talk()) == "talk_limit" and _code(_post(client, view, "speak", chat=cid)) == "spoken_limit"
