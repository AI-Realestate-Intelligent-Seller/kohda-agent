"""Signing up and in with an email and password.

POST /auth/sign-up {firstName, lastName, email, password, acceptTerms} → {id}   a code is emailed; no account yet
POST /auth/verify  {id, code}                                          → 204    the account, signed in
POST /auth/sign-in {email, password}                                   → 204
POST /auth/forgot  {email}                                             → {id}   the same answer for any address
POST /auth/reset   {id, code, password}                                → 204    new password, every other session ended

Nothing says whether an address has an account. A code belongs to the browser that asked for it (its id), so a code
can't finish somebody else's sign-up."""

from __future__ import annotations

import hmac
import logging
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Request, Response
from pydantic import BaseModel, StringConstraints

from kohda.api.tracing import TracedRoute
from kohda.cloud import mail, passwords
from kohda.cloud.models import TERMS_VERSION, new_id, now
from kohda.cloud.routes.auth import _start_session, on_localhost
from kohda.cloud.security import Repo
from kohda.core.errors import KohdaError

log = logging.getLogger("kohda.cloud.auth")
router = APIRouter(prefix="/auth", tags=["Sign-in"], route_class=TracedRoute)
CODE_MINUTES = 15

Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=3, max_length=200,
                                         pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Password = Annotated[str, StringConstraints(min_length=8, max_length=128)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{6}$")]
Id = Annotated[str, StringConstraints(min_length=5, max_length=60)]


class SignUp(BaseModel):
    firstName: Name
    lastName: Name
    email: Email
    password: Password
    acceptTerms: bool


class Verify(BaseModel):
    id: Id
    code: Code


class SignIn(BaseModel):
    email: Email
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class Forgot(BaseModel):
    email: Email


class Reset(Verify):
    password: Password


def _check_password(password: str) -> None:
    if password.isdigit() or password.isalpha():
        raise KohdaError(400, "weak_password", "Use letters and at least one number or symbol in your password.")


def _can_mail() -> None:
    if not mail.sending() and not on_localhost():
        raise KohdaError(503, "mail_off", "Email sign-up isn't set up on this Kohda. Continue with Google or GitHub.")


async def _new_code(r, email: str, purpose: Literal["sign_up", "reset"], data: dict) -> tuple[str, str]:
    code_id, code = new_id("cod"), passwords.new_code()
    if not await r.add_code(code_id, email, purpose, passwords.hash_code(code_id, code), data,
                            now() + timedelta(minutes=CODE_MINUTES)):
        raise KohdaError(429, "too_many_codes", "Too many codes were sent to that address. Try again in an hour.")
    return code_id, code


async def _send(email: str, code: str, purpose: Literal["sign_up", "reset"]) -> None:
    try:
        sent = await mail.send(mail.code_mail(email, code, purpose, CODE_MINUTES))
    except KohdaError as e:
        raise KohdaError(502, "mail_failed", "The email couldn't be sent. Check the address and try again.") from e
    if not sent and on_localhost():
        log.warning("mail is off: the code for %s is %s (local development only)", email, code)


async def _use_code(r, body: Verify, purpose: Literal["sign_up", "reset"]) -> tuple[str, dict]:
    row = await r.try_code(body.id, purpose)  # counts the try: five per code
    if not row:
        raise KohdaError(400, "code_expired", "That code has expired. Ask for a new one.")
    if not hmac.compare_digest(row["code_hash"], passwords.hash_code(body.id, body.code)):
        raise KohdaError(400, "wrong_code", "That code isn't right. Check the email and try again.")
    if not await r.use_code(body.id):
        raise KohdaError(400, "code_expired", "That code was already used. Ask for a new one.")
    return row["email"], row["data"]


@router.post("/sign-up", summary="Start signing up: emails a code")
async def sign_up(body: SignUp, r: Repo):
    if not body.acceptTerms:
        raise KohdaError(400, "terms", "Accept the Terms and Conditions to create an account.")
    _check_password(body.password)
    _can_mail()
    name = " ".join(f"{body.firstName} {body.lastName}".split())
    data = {"name": name, "password": await passwords.hash_password(body.password), "terms": TERMS_VERSION}
    code_id, code = await _new_code(r, body.email, "sign_up", data)
    await _send(body.email, code, "sign_up")
    return {"id": code_id}


@router.post("/verify", status_code=204, summary="Finish signing up with the emailed code")
async def verify(body: Verify, request: Request, r: Repo):
    email, data = await _use_code(r, body, "sign_up")
    # An address that already has an account (Google, GitHub or a password) is the same person: they get this password.
    user = await r.password_account(email, data["name"], data["password"], data["terms"])
    response = Response(status_code=204)
    await _start_session(response, user.id, request)
    log.info("signed up %s with email", user.id)
    return response


@router.post("/sign-in", status_code=204, summary="Sign in with an email and password")
async def sign_in(body: SignIn, request: Request, r: Repo):
    if await r.sign_in_failures(body.email) >= 10:
        raise KohdaError(429, "too_many_tries", "Too many tries. Wait 15 minutes, or reset your password.")
    found = await r.password_of(body.email)
    if not await passwords.check_password(body.password, found[1] if found else None) or not found:
        await r.add_sign_in_failure(body.email)
        raise KohdaError(401, "wrong_password", "That email and password don't match. Try again, or reset your password.")
    await r.clear_sign_in_failures(body.email)
    response = Response(status_code=204)
    await _start_session(response, found[0].id, request)
    log.info("signed in %s with a password", found[0].id)
    return response


@router.post("/forgot", summary="Email a code to choose a new password")
async def forgot(body: Forgot, r: Repo, later: BackgroundTasks):
    _can_mail()
    code_id, code = await _new_code(r, body.email, "reset", {})
    if await r.password_of(body.email):  # after the answer, so its timing doesn't say who has an account
        later.add_task(_send_quietly, body.email, code)
    return {"id": code_id}


async def _send_quietly(email: str, code: str) -> None:
    try:
        await _send(email, code, "reset")
    except KohdaError:
        log.warning("the new-password email couldn't be sent")


@router.post("/reset", status_code=204, summary="Choose a new password with the emailed code")
async def reset(body: Reset, request: Request, r: Repo):
    _check_password(body.password)
    email, _ = await _use_code(r, body, "reset")
    found = await r.password_of(email)
    if not found:
        raise KohdaError(400, "code_expired", "That code has expired. Ask for a new one.")
    await r.set_password(found[0].id, await passwords.hash_password(body.password))
    await r.clear_sign_in_failures(email)
    response = Response(status_code=204)
    await _start_session(response, found[0].id, request)
    return response
