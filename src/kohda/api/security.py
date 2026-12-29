"""Who is asking. Every request carries:
  X-Kohda-Key      the shared service key (KOHDA_SERVICE_KEY on both sides)
  X-Kohda-User     base64url JSON {id, name, email, role, languages?}: the signed-in person, checked by Node
  X-Kohda-Forward  base64url JSON of the person's cookie / authorization / x-spacematch-client headers, so Kohda's
                   calls to the app's API run as them
  X-Kohda-Channel  optional: web | slack_dm | slack_channel | coding (what knowledge and memory may be used: rag/access.py)

They are security schemes rather than plain headers, so Swagger fills them in once (Authorize) instead of on every route.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import logging
from typing import Annotated, Any

from fastapi import Depends
from fastapi.security import APIKeyHeader

from kohda.agent_folder.skills import agent, clean_languages
from kohda.core.caller import Caller
from kohda.core.config import settings
from kohda.core.errors import KohdaError
from kohda.core.trace import traced

log = logging.getLogger("kohda.auth")

CHANNELS = ("web", "slack_dm", "slack_channel", "coding")

key_header = APIKeyHeader(name="X-Kohda-Key", scheme_name="X-Kohda-Key", auto_error=False,
                          description="The shared service key (KOHDA_SERVICE_KEY).")
user_header = APIKeyHeader(name="X-Kohda-User", scheme_name="X-Kohda-User", auto_error=False,
                           description='base64url JSON {"id", "name", "email", "role", "languages"?}: the person, as Node checked them.')
forward_header = APIKeyHeader(name="X-Kohda-Forward", scheme_name="X-Kohda-Forward", auto_error=False,
                              description="Optional. base64url JSON of the person's cookie / authorization headers.")
channel_header = APIKeyHeader(name="X-Kohda-Channel", scheme_name="X-Kohda-Channel", auto_error=False,
                              description="Optional. web | slack_dm | slack_channel | coding.")


def _decode(raw: str | None, what: str) -> Any:
    if not raw:
        raise KohdaError(401, "unauthorized", f"Missing {what}.")
    try:
        return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except (binascii.Error, ValueError) as error:
        raise KohdaError(401, "unauthorized", f"Bad {what}.") from error


@traced
async def caller(
    x_kohda_key: Annotated[str | None, Depends(key_header)] = None,
    x_kohda_user: Annotated[str | None, Depends(user_header)] = None,
    x_kohda_forward: Annotated[str | None, Depends(forward_header)] = None,
    x_kohda_channel: Annotated[str | None, Depends(channel_header)] = None,
) -> Caller:
    key = settings().service_key
    if not key or not x_kohda_key or not hmac.compare_digest(key.encode(), x_kohda_key.encode()):
        raise KohdaError(401, "unauthorized", "Unknown caller.")
    user = _decode(x_kohda_user, "user")
    forward = _decode(x_kohda_forward, "forwarded headers") if x_kohda_forward else {}
    if not isinstance(user, dict) or not all(isinstance(user.get(k), str) and user.get(k) for k in ("id", "email", "role")):
        raise KohdaError(401, "unauthorized", "Bad user.")
    headers = {str(k).lower(): str(v) for k, v in (forward or {}).items() if isinstance(v, str)}
    # Where the question comes from (Node says; anything unknown counts as the Hub's own chat).
    channel = x_kohda_channel if x_kohda_channel in CHANNELS else "web"
    log.info("caller %s (%s) via %s", user["id"], user["role"], channel)
    return Caller(id=user["id"], name=str(user.get("name") or user["email"]), email=user["email"], role=user["role"], headers=headers,
                  channel=channel, open_channel=agent().open_channels, languages=clean_languages(user.get("languages")))


@traced
def admin(c: Annotated[Caller, Depends(caller)]) -> Caller:
    if not c.is_admin:
        raise KohdaError(403, "forbidden", "Admins only.")
    return c


@traced
def staff(c: Annotated[Caller, Depends(caller)]) -> Caller:
    if not c.is_staff:
        raise KohdaError(403, "forbidden", "Staff only.")
    return c
