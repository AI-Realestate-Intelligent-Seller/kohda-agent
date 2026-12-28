"""Kohda's logs: set up once (setup), a request id on every line, and the step-by-step trace of a request (traced).

KOHDA_ENV=development (or KOHDA_LOG_LEVEL=DEBUG): every @traced function logs when it starts, with its file and
folder, what it does, each parameter (type, value, what it means), and when it ends, with what it returned and how
long it took. Nested calls are indented, so a request reads top to bottom as it flows through the code:

    10:42:07.118 INFO  [7f3a2c] → POST /ask
    10:42:07.120 DEBUG [7f3a2c] ┌ api/routes/chat.py · ask()  Ask Kohda (JSON, or a stream …)
    10:42:07.120 DEBUG [7f3a2c] │   body: AskBody = AskBody(text='how many listings…', threadId=None, attachments=[])  — the JSON body, checked
    10:42:07.121 DEBUG [7f3a2c] │ ┌ chat/service.py · ChatService.ask()  …
    …
    10:42:09.904 DEBUG [7f3a2c] └ ask() → dict{id, title, messages[2], pending[0]}  2.78 s
    10:42:09.905 INFO  [7f3a2c] ← 200 POST /ask  2.79 s

KOHDA_ENV=production (the default): INFO and up only. That is the request in and out, who asked, each call to
Claude and to the app, changes waiting for Confirm, and errors. Secrets, cookies and emails are never logged.
The words of a question appear only in DEBUG, and shortened.
"""

from __future__ import annotations

import contextvars
import dataclasses
import functools
import inspect
import logging
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

log = logging.getLogger("kohda.trace")
F = TypeVar("F", bound=Callable[..., Any])

PACKAGE = Path(__file__).resolve().parents[1]  # src/kohda
request_id: contextvars.ContextVar[str] = contextvars.ContextVar("kohda_request_id", default="-")
_depth: contextvars.ContextVar[int] = contextvars.ContextVar("kohda_trace_depth", default=0)

# Parameters and fields named with any of these words (split on "_") are never shown, nor x_kohda_user (it holds the email).
HIDDEN = {"code", "key", "token", "password", "secret", "cookie", "authorization", "headers", "forward", "email", "x_kohda_user"}
# Shown by class name only: big objects whose contents say nothing about the flow.
OPAQUE = ("Store", "Service", "Runtime", "Saver", "Rag", "Retriever", "Request", "Pool")
# What common parameters mean, so most functions need no descriptions of their own (@traced(name="…") overrides).
MEANING = {
    "c": "who is asking (from the X-Kohda-* headers)",
    "_": "who is asking (from the X-Kohda-* headers)",
    "caller": "who is asking: id, role, channel",
    "svc": "the service on app.state that does the work",
    "x": "the RAG runtime (the route answers 503 rag_off when RAG is off)",
    "body": "the JSON body, checked against its schema",
    "request": "the raw HTTP request",
    "text": "the person's question",
    "thread_id": "the conversation's id (None = a new chat)",
    "message_id": "the question's id in the chat",
    "emit": "sends a streaming event to the browser (None = a plain JSON answer)",
    "attachments": "files the person attached (images, documents)",
    "payload": "what the graph is run with: a new question, or Command(resume=…) after Confirm / Cancel",
    "ctx": "this run's context: caller, store, thread, web limits",
    "state": "the graph state: messages so far, loaded skills, halt flag",
    "runtime": "LangGraph's runtime (carries ctx)",
    "messages": "the chat history so far",
    "method": "HTTP method of the call to the app",
    "path": "path of the call to the app, under /api/v1",
    "store": "where chats, the action log and usage are kept",
    "checkpointer": "where LangGraph saves conversations",
    "days": "how many days back",
    "is_staff": "whether the person is staff (sees staff-only skills)",
    "user_id": "the person's id in the app",
    "title": "the chat's title (from the first question)",
    "tokens": "token counts to add to usage",
    "model": "the Claude model used (None for a question or RAG row)",
    "asked": "1 when this row counts a question, else 0",
    "search": "whether web search is on for this question",
    "fetch": "whether web fetch is on for this question",
    "rag": "whether RAG is on (adds the knowledge-search rules)",
    "lean": "RAG_PROMPT_MODE=lean: AGENT.md's long sections are searched instead of sent",
    "languages": "the person's chosen languages, main first",
    "notes": "the person's saved notes",
    "threads": "the person's chats (their titles carry over)",
    "query": "what to search for",
    "scope": "who is searching and what they may see (RAG access)",
    "proposals": "changes waiting for Confirm",
    "from_status": "the status the actions must have now",
    "to_status": "the status they move to",
}


# ---------------------------------------------------------------- setup


class _RequestId(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.rid = request_id.get()
        return True


def setup(env: str = "production", level: str = "") -> int:
    """Send Kohda's logs ("kohda" and "kohda.*") to stderr with a time, level and request id. Safe to call twice.
    Returns the level used: `level` if given, else DEBUG in development and INFO in production."""
    chosen = logging.getLevelName(level.upper()) if level else (logging.DEBUG if env == "development" else logging.INFO)
    if not isinstance(chosen, int):
        chosen = logging.INFO
    root = logging.getLogger("kohda")
    root.setLevel(chosen)
    if not any(getattr(h, "_kohda", False) for h in root.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler._kohda = True  # type: ignore[attr-defined]
        handler.addFilter(_RequestId())
        handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-5s [%(rid)s] %(message)s", "%H:%M:%S"))
        root.addHandler(handler)
        root.propagate = False  # uvicorn's own setup would print them twice
    return chosen


def new_request_id(given: str | None = None) -> str:
    """The id put on every line of one request: the caller's X-Request-Id when sensible, else a new short one."""
    if given and len(given) <= 64 and given.replace("-", "").isalnum():
        return given
    return uuid.uuid4().hex[:6]


def indent() -> str:
    return "│ " * _depth.get()


# ---------------------------------------------------------------- showing values


def hidden(name: str) -> bool:
    n = name.lower()
    return n in HIDDEN or any(word in HIDDEN for word in n.split("_"))


def brief(value: Any, width: int = 80, depth: int = 0) -> str:
    """A short, safe picture of a value for a log line: never a secret, never a whole document. Objects open one
    level deep (Caller(id=…, role=…)); inside that, only their class name shows."""
    if value is None or isinstance(value, bool | int | float):
        return repr(value)
    if isinstance(value, str):
        return repr(value) if len(value) <= width else repr(value[:width]) + f"…({len(value)} chars)"
    if isinstance(value, bytes | bytearray):
        return f"bytes[{len(value)}]"
    if isinstance(value, dict):
        keys = [str(k) for k in value]
        shown = ", ".join(f"{k}[{len(v)}]" if isinstance(v, list | dict) else k for k, v in zip(keys[:8], list(value.values())[:8], strict=True))
        return "dict{" + shown + (", …" if len(keys) > 8 else "") + "}"
    if isinstance(value, list | tuple | set):
        kind = type(value).__name__
        return f"{kind}[{len(value)}]" + (f": {brief(next(iter(value)), 40, depth + 1)}{', …' if len(value) > 1 else ''}" if value else "")
    if callable(value) and hasattr(value, "__qualname__"):
        return f"{value.__qualname__}()"
    name = type(value).__name__
    if name.endswith("Message") and hasattr(value, "content"):  # LangChain messages
        return f"{name}(id={getattr(value, 'id', None)})"
    if name.endswith(OPAQUE):
        return name
    fields = _fields(value)
    if fields is not None and depth == 0:
        parts = [f"{k}=***" if hidden(k) else f"{k}={brief(v, 40, 1)}" for k, v in list(fields.items())[:6]]
        return f"{name}(" + ", ".join(parts) + (", …" if len(fields) > 6 else "") + ")"
    return name


def _fields(value: Any) -> dict[str, Any] | None:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
    if not isinstance(value, type) and hasattr(type(value), "model_fields"):  # pydantic
        return {k: getattr(value, k, None) for k in type(value).model_fields}
    return None


def _type_of(param: inspect.Parameter) -> str:
    ann = param.annotation
    if ann is inspect.Parameter.empty:
        return ""
    text = ann if isinstance(ann, str) else getattr(ann, "__name__", None) or str(ann)
    text = text.replace("typing.", "").replace("kohda.", "")
    if text.startswith("Annotated["):  # FastAPI dependency aliases: show the type, not the wiring
        text = text[len("Annotated["):].split(",", 1)[0]
    return text


# ---------------------------------------------------------------- @traced


def first_sentence(doc: str) -> str:
    """The docstring's opening sentence, however its lines wrap."""
    paragraph = " ".join(doc.strip().split("\n\n", 1)[0].split())
    end = paragraph.find(". ")
    text = paragraph[: end + 1] if end > 0 else paragraph
    return text if len(text) <= 160 else text[:159] + "…"


def where(fn: Callable[..., Any]) -> str:
    """'chat/service.py:194' for a function inside the kohda package."""
    try:
        file = Path(inspect.getsourcefile(fn) or "").resolve()
        line = inspect.getsourcelines(fn)[1]
    except (OSError, TypeError):
        return fn.__module__
    try:
        return f"{file.relative_to(PACKAGE).as_posix()}:{line}"
    except ValueError:
        return f"{file.name}:{line}"


def traced(fn: F | None = None, *, what: str | None = None, **meaning: str) -> Any:
    """Log this function's start and end at DEBUG (see the module docstring). Costs one level check when DEBUG is off.

        @traced                                         what it does = its docstring's first line
        @traced(what="…", thread_id="the chat to go on") or say it, and what a parameter means here
    """
    if fn is None:
        return lambda f: traced(f, what=what, **meaning)

    sig = inspect.signature(fn)
    doc = what or first_sentence(inspect.getdoc(fn) or "")
    name = fn.__qualname__.replace(".<locals>", "")
    short = fn.__name__
    location = where(fn)

    def start(args: tuple, kwargs: dict) -> None:
        bar = indent()
        log.debug("%s┌ %s · %s()%s", bar, location, name, f"  {doc}" if doc else "")
        try:
            bound = sig.bind_partial(*args, **kwargs)
        except TypeError:
            return
        bound.apply_defaults()  # parameters left at their default are shown too
        for pname, value in bound.arguments.items():
            if pname in ("self", "cls"):
                continue
            param = sig.parameters[pname]
            kind = _type_of(param)
            shown = "***" if hidden(pname) else brief(value)
            means = meaning.get(pname) or MEANING.get(pname, "")
            log.debug("%s│   %s%s = %s%s", bar, pname, f": {kind}" if kind else "", shown, f"  — {means}" if means else "")

    def end(began: float, result: Any = None, error: BaseException | None = None) -> None:
        took_ = took(began)
        if error is None:
            log.debug("%s└ %s() → %s  %s", indent(), short, brief(result), took_)
        else:
            code = getattr(error, "code", None)
            log.debug("%s└ %s() raised %s%s  %s", indent(), short, type(error).__name__, f" ({code})" if code else "", took_)

    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def run_async(*args: Any, **kwargs: Any) -> Any:
            if not log.isEnabledFor(logging.DEBUG):
                return await fn(*args, **kwargs)
            start(args, kwargs)
            token = _depth.set(_depth.get() + 1)
            began = time.perf_counter()
            try:
                result = await fn(*args, **kwargs)
            except BaseException as error:
                _depth.reset(token)
                end(began, error=error)
                raise
            _depth.reset(token)
            end(began, result)
            return result
        return run_async

    @functools.wraps(fn)
    def run(*args: Any, **kwargs: Any) -> Any:
        if not log.isEnabledFor(logging.DEBUG):
            return fn(*args, **kwargs)
        start(args, kwargs)
        token = _depth.set(_depth.get() + 1)
        began = time.perf_counter()
        try:
            result = fn(*args, **kwargs)
        except BaseException as error:
            _depth.reset(token)
            end(began, error=error)
            raise
        _depth.reset(token)
        end(began, result)
        return result
    return run


def traced_methods(cls: type) -> type:
    """@traced on every public method a class defines itself (for the stores: each read and write shows up)."""
    for attr, value in list(vars(cls).items()):
        if not attr.startswith("_") and inspect.isfunction(value):
            setattr(cls, attr, traced(value))
    return cls


def took(began: float) -> str:
    """'240 ms' or '2.31 s' since a time.perf_counter() reading."""
    ms = (time.perf_counter() - began) * 1000
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.2f} s"
