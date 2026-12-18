"""Logs: the development trace (files, functions, parameters), what is never logged, and the request id."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pytest
from fakes import Script, ai, b64
from fastapi.testclient import TestClient

from kohda.core import trace
from kohda.core.trace import brief, first_sentence, hidden, traced
from kohda.main import create_app


@dataclass
class Person:
    id: str
    email: str
    headers: dict


@traced(note="what to write down")
async def save(person: Person, note: str, api_key: str = "sk-secret") -> dict:
    """Keep a note. Longer text that isn't shown."""
    return {"saved": True, "words": [note]}


@pytest.fixture
def lines():
    """Kohda's log lines, captured at DEBUG (setup() keeps them off the root logger, so caplog can't see them)."""
    got: list[str] = []

    class Grab(logging.Handler):
        def emit(self, record):
            got.append(record.getMessage())

    logger = logging.getLogger("kohda")
    old = logger.level
    handler = Grab()
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    yield got
    logger.removeHandler(handler)
    logger.setLevel(old)


async def test_trace_shows_where_what_and_parameters(lines):
    await save(Person("u1", "sam@x.test", {"cookie": "c"}), "call the seller")
    text = "\n".join(lines)
    assert "test_trace.py:" in text and "save()  Keep a note." in text
    assert "note: str = 'call the seller'  — what to write down" in text
    assert "person: Person = Person(id='u1', email=***, headers=***)" in text
    assert "api_key: str = ***" in text
    assert "sk-secret" not in text and "sam@x.test" not in text
    assert "└ save() → dict{saved, words[1]}" in text


async def test_nothing_is_traced_above_debug(lines):
    logging.getLogger("kohda").setLevel(logging.INFO)
    await save(Person("u1", "a@b", {}), "x")
    assert lines == []


def test_what_is_hidden_and_how_values_are_shortened():
    assert hidden("x_kohda_key") and hidden("api_key") and hidden("email") and hidden("x_kohda_user")
    assert not hidden("tokens") and not hidden("user_id")
    assert brief("a" * 100, 10).endswith("…(100 chars)")
    assert brief(b"12345") == "bytes[5]"
    assert brief([1, 2, 3]) == "list[3]: 1, …"
    assert first_sentence("One line\nwrapped here. Second sentence.") == "One line wrapped here."


def test_setup_picks_the_level_from_the_environment():
    assert trace.setup("development") == logging.DEBUG
    assert trace.setup("production") == logging.INFO
    assert trace.setup("production", "warning") == logging.WARNING
    assert len([h for h in logging.getLogger("kohda").handlers if getattr(h, "_kohda", False)]) == 1  # not added twice
    trace.setup("production")


def test_every_answer_has_a_request_id_and_every_line_logs_it(lines):
    app = create_app(model_factory=lambda: Script(replies=[ai(text="Hi.")], seen=[]))
    logging.getLogger("kohda").setLevel(logging.DEBUG)  # create_app set the level from the environment
    seen: list[str] = []

    class Ids(logging.Handler):
        def emit(self, record):
            seen.append(trace.request_id.get())

    ids = Ids()
    logging.getLogger("kohda").addHandler(ids)
    try:
        with TestClient(app) as c:
            headers = {"X-Kohda-Key": "svc-test", "X-Kohda-User": b64({"id": "u1", "name": "Sam", "email": "sam@spacematch.test", "role": "agent"})}
            r = c.post("/ask", json={"text": "hello"}, headers=headers)
            given = c.get("/status", headers={**headers, "X-Request-Id": "node-req-42"})
    finally:
        logging.getLogger("kohda").removeHandler(ids)
    assert r.status_code == 200 and len(r.headers["x-request-id"]) == 6
    assert given.headers["x-request-id"] == "node-req-42"
    text = "\n".join(lines)
    assert "→ POST /ask" in text and "← 200 POST /ask" in text
    assert "api/routes/chat.py:" in text and "chat/service.py:" in text and "graph/builder.py:" in text
    assert "Claude replied" in text
    assert r.headers["x-request-id"] in seen and "node-req-42" in seen
