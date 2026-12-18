"""Logging around every request (see core/trace.py for the levels).

RequestLog   ASGI middleware: gives the request an id (X-Request-Id, sent back too), logs "→ POST /ask" when it
             arrives and "← 200 POST /ask  2.3 s" when the answer has been sent in full (streams included).
TracedRoute  the route class every router uses: the route function is @traced, so in development the log shows
             which file and function handled the request, with its parameters.
"""

import logging
import time
from typing import Any

from fastapi.routing import APIRoute

from kohda.core.trace import new_request_id, request_id, took, traced

log = logging.getLogger("kohda.http")
QUIET = {"/health"}  # Render's health check: DEBUG only


class TracedRoute(APIRoute):
    def __init__(self, path: str, endpoint: Any, **kwargs: Any):
        super().__init__(path, traced(endpoint, what=kwargs.get("summary")), **kwargs)


class RequestLog:
    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"x-request-id"), None)
        rid = new_request_id(given)
        token = request_id.set(rid)
        method, path = scope["method"], scope["path"]
        level = logging.DEBUG if path in QUIET else logging.INFO
        log.log(level, "→ %s %s", method, path)
        began = time.perf_counter()
        status = 500

        async def sending(message: dict) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", [])
                message["headers"] = [*message["headers"], (b"x-request-id", rid.encode())]
            await send(message)

        try:
            await self.app(scope, receive, sending)
        except Exception:
            log.exception("✗ %s %s failed", method, path)
            raise
        finally:
            log.log(logging.WARNING if status >= 500 else level, "← %s %s %s  %s", status, method, path, took(began))
            request_id.reset(token)
