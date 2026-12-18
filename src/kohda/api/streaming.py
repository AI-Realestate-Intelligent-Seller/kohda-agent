"""Answers sent as they are written: server-sent events, for /ask and /confirm with Accept: text/event-stream.

Events {type: "start" | "text" | "steps"}, then {type: "done", thread} (the same JSON the route otherwise returns)
or {type: "error", error}.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

from fastapi import Request
from fastapi.responses import StreamingResponse

from kohda.core.errors import KohdaError
from kohda.core.trace import traced

log = logging.getLogger("kohda")

PING_SECONDS = 15  # a comment line this often keeps proxies from closing a quiet stream
_running: set[asyncio.Task] = set()  # asyncio only keeps weak references to tasks


def wants_stream(request: Request) -> bool:
    return "text/event-stream" in request.headers.get("accept", "")


@traced
async def streamed(work: Callable[[Callable[[dict], None]], Awaitable[dict]]) -> StreamingResponse:
    """Run `work` and send its events as they come. It runs in its own task: if the person closes the page, the answer
    (or the change they confirmed) still finishes and is in the chat when they come back. A refusal before anything
    starts (daily limit, unknown chat) is raised as a normal error response."""
    queue: asyncio.Queue[dict] = asyncio.Queue()

    async def run() -> None:
        try:
            queue.put_nowait({"type": "done", "thread": await work(queue.put_nowait)})
        except KohdaError as error:
            queue.put_nowait({"type": "error", "status": error.status, "error": {"code": error.code, "message": error.message, "details": error.details}})
        except Exception:
            log.exception("A streamed answer failed")
            queue.put_nowait({"type": "error", "status": 500, "error": {"code": "internal", "message": "Something went wrong. Try again."}})

    task = asyncio.create_task(run())
    _running.add(task)
    task.add_done_callback(_running.discard)

    first = await queue.get()
    if first["type"] == "error":
        e = first["error"]
        raise KohdaError(first["status"], e["code"], e["message"], e.get("details"))

    async def events():
        event = first
        while True:
            yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
            if event["type"] in ("done", "error"):
                return
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), PING_SECONDS)
                    break
                except TimeoutError:
                    yield ": waiting\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
