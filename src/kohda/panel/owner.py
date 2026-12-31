"""The app's owner proves who they are in the app's own chat, once.

Some sign-in services (Clerk, by default) don't put the person's email in their token, so only the page says it, and a
page can say anything. When that email is an owner's or admin's of the Kohda workspace, Kohda emails it a 6-digit code
and the person types it in the chat. From then on this app account counts as that owner or admin."""

from __future__ import annotations

import hmac
import logging
import re
from datetime import timedelta
from typing import Any

from kohda.cloud import mail, passwords
from kohda.cloud.models import Member, new_id, now
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError
from kohda.panel import service as panels

log = logging.getLogger("kohda.panel")
MINUTES = 15
# Kept with the password codes, but told apart by `panelUser` in its data; its id never leaves the server, so the two can't be mixed.
PURPOSE = "reset"

TOOL = {
    "name": "confirm_owner",
    "description": "Check that this person owns the app, when they want the app itself changed (pages, features, design). Without a code: "
    "emails a 6-digit code to their address. With the code they typed: confirms them, and you can then start the change at once.",
    "input_schema": {"type": "object", "properties": {"code": {"type": "string", "description": "The 6 digits they typed; leave out to send one"}}},
}

_repo: Any = None


def use(repo: Any) -> None:
    global _repo
    _repo = repo


def offered(caller: Caller) -> bool:
    return bool(_repo and panels.is_panel(caller) and caller.email and not caller.email_verified)


async def _owner(caller: Caller) -> Member | None:
    email = caller.email.strip().lower()
    return next((m for m in await _repo.members(caller.id.partition(":")[0])
                 if m.role in ("owner", "admin") and (m.user.email or "").strip().lower() == email), None)


async def confirm(caller: Caller, app: str, typed: str) -> tuple[str, bool, Member | None]:
    """(text for the model, failed?, the owner or admin they turned out to be)."""
    user = caller.id.partition(":")[2]
    owner = await _owner(caller)
    if not owner:
        return (f"{caller.email} isn't an owner's or admin's email in this app's Kohda workspace, so changes to the app can't be started here. "
                "Its owner can invite this email as an admin in Kohda (Settings › Members)."), True, None
    if not typed.strip():
        problem = await send_code(user, owner, app)
        return problem or (f"A 6-digit code is on its way to {owner.user.email} (it works for {MINUTES} minutes). Ask them to type it here. It's needed "
                           "only this once."), bool(problem), None
    if problem := await check_code(user, typed, caller.email):
        return problem, True, None
    log.info("panel user %s confirmed as %s %s", user, owner.role, owner.user.id)
    return "Confirmed: they own this app. Now do what they asked for; don't make them ask again.", False, owner


async def send_code(user: str, member: Member, app: str) -> str:
    """Emails this workspace member a code for app user `user`. "" when it's on its way, else why not."""
    to = member.user.email
    code_id, code = new_id("cod"), passwords.new_code()
    if not await _repo.add_code(code_id, to, PURPOSE, passwords.hash_code(code_id, code), {"panelUser": user},
                                now() + timedelta(minutes=MINUTES)):
        return "Too many codes were sent to that address. Use the last one, or try again in an hour."
    # an owner's or admin's code also lets them have the app changed: their mail says so
    make = mail.owner_mail if member.role in ("owner", "admin") else mail.member_mail
    try:
        sent = await mail.send(make(to, code, app, MINUTES))
    except KohdaError:
        return "The email with the code couldn't be sent. Try again in a minute."
    if not sent:
        log.warning("mail is off: the code wasn't sent")
        return "This Kohda can't send emails, so it can't check who you are here. Use the project's chat in Kohda."
    return ""


async def check_code(user: str, typed: str, email: str) -> str:
    """The code they typed proves the email is theirs. "" when it did, else why not."""
    digits = re.sub(r"\D", "", typed)
    code_id = await _repo.panel_code(user, PURPOSE)
    row = await _repo.try_code(code_id, PURPOSE) if code_id else None  # counts the try: five per code
    if not row or row["email"].strip().lower() != email.strip().lower():
        return "That code has expired. Send a new one."
    if not hmac.compare_digest(row["code_hash"], passwords.hash_code(code_id, digits)):
        return "That code isn't right. Check the newest email."
    if not await _repo.use_code(code_id):
        return "That code was already used. Send a new one."
    await panels.repo().prove_email(user, email)
    return ""
