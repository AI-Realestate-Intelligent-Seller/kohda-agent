"""Sends Kohda's emails (workspace invites) through SMTP. KOHDA_MAIL_MODE=off logs instead of sending, and tests
read what would have gone out from `outbox`."""

from __future__ import annotations

import asyncio
import html
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid

from kohda.core.config import settings
from kohda.core.errors import KohdaError

log = logging.getLogger("kohda.mail")


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    text: str
    html: str


outbox: list[Mail] = []  # what mail_mode=off would have sent; tests read it


def _send(mail: Mail) -> None:
    s = settings()
    msg = EmailMessage()
    msg["From"] = s.mail_from
    msg["To"] = mail.to
    msg["Subject"] = mail.subject
    msg["Message-ID"] = make_msgid(domain=s.mail_from.rsplit("@", 1)[-1].strip("> ") or None)
    msg.set_content(mail.text)
    msg.add_alternative(mail.html, subtype="html")
    context = ssl.create_default_context()
    if s.smtp_ssl:
        with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, context=context, timeout=20) as smtp:
            smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)
    else:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            smtp.starttls(context=context)
            smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)


def sending() -> bool:
    s = settings()
    return s.mail_mode == "live" and bool(s.smtp_host and s.smtp_user and s.smtp_password)


async def send(mail: Mail) -> bool:
    """True when it went out; False when mail is off (logged and kept in `outbox`)."""
    if not sending():
        outbox.append(mail)
        log.info("mail off: not sending %r to %s", mail.subject, mail.to)
        return False
    try:
        await asyncio.to_thread(_send, mail)
    except (smtplib.SMTPException, OSError) as e:
        log.warning("mail to %s failed: %s", mail.to, e)
        raise KohdaError(502, "mail_failed", "The email couldn't be sent. Try again, or copy the link instead.") from e
    log.info("mail sent: %r to %s", mail.subject, mail.to)
    return True


def invite_mail(to: str, workspace: str, inviter: str, role: str, link: str, days: int) -> Mail:
    subject = f"{inviter} invited you to {workspace} on Kohda"
    text = (f"{inviter} invited you to join the {workspace} workspace on Kohda as {'an admin' if role == 'admin' else 'a member'}.\n\n"
            f"Accept the invite: {link}\n\nThe link works for {days} days. Sign in with this email address ({to}) to accept it.\n"
            "If you weren't expecting this, you can ignore it.")
    e = html.escape
    body = f"""<!doctype html><html><body style="margin:0;background:#f6f3ef;font-family:Arial,Helvetica,sans-serif;color:#271f18">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border-radius:12px">
<tr><td style="background:#271f18;color:#ffffff;padding:18px 24px;border-radius:12px 12px 0 0;font-size:18px;font-weight:bold">Kohda</td></tr>
<tr><td style="padding:24px">
<p style="font-size:16px;margin:0 0 12px"><strong>{e(inviter)}</strong> invited you to join <strong>{e(workspace)}</strong>
as {'an admin' if role == 'admin' else 'a member'}.</p>
<p style="margin:24px 0"><a href="{e(link)}" style="background:#271f18;color:#ffffff;text-decoration:none;padding:12px 20px;border-radius:8px;display:inline-block;font-weight:bold">Accept invite</a></p>
<p style="font-size:13px;color:#6b5f55;margin:0 0 8px">The link works for {days} days. Sign in with {e(to)} to accept it.</p>
<p style="font-size:13px;color:#6b5f55;margin:0">If the button doesn't work, open this link:<br><a href="{e(link)}" style="color:#6b5f55;word-break:break-all">{e(link)}</a></p>
<p style="font-size:12px;color:#9a8f86;margin:20px 0 0">If you weren't expecting this, you can ignore it.</p>
</td></tr></table></td></tr></table></body></html>"""
    return Mail(to=to, subject=subject, text=text, html=body)


def owner_mail(to: str, code: str, app: str, minutes: int) -> Mail:
    """The code an app's owner types in the app's own chat (panel/owner.py)."""
    m = code_mail(to, code, "owner", minutes)
    never = "Never share it: Kohda won't ask you for it."
    only = f"Type it only in the chat inside {' '.join(app.split())[:80]}. Whoever has it can have that app changed."
    return Mail(to=to, subject="Your Kohda owner code", text=m.text.replace(never, only),
                html=m.html.replace(never, html.escape(only)))


def member_mail(to: str, code: str, app: str, minutes: int) -> Mail:
    """The code a workspace member types to open the chat inside an app (panel/access.py)."""
    m = code_mail(to, code, "member", minutes)
    never = "Never share it: Kohda won't ask you for it."
    only = f"Type it only in the chat inside {' '.join(app.split())[:80]}."
    return Mail(to=to, subject="Your Kohda chat code", text=m.text.replace(never, only), html=m.html.replace(never, html.escape(only)))


def code_mail(to: str, code: str, purpose: str, minutes: int) -> Mail:
    """The 6-digit code (never in the subject: subjects are logged)."""
    why = {"sign_up": "finish creating your Kohda account", "owner": "confirm that you own this app",
           "member": "open the Kohda chat in your app"}.get(purpose, "choose a new Kohda password")
    subject = "Your Kohda sign-up code" if purpose == "sign_up" else "Your Kohda password code"
    text = (f"Your code to {why}: {code}\n\nIt works for {minutes} minutes. Never share it: Kohda won't ask you for it.\n"
            "If you didn't ask for this, you can ignore it.")
    body = f"""<!doctype html><html><body style="margin:0;background:#f6f3ef;font-family:Arial,Helvetica,sans-serif;color:#271f18">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border-radius:12px">
<tr><td style="background:#271f18;color:#ffffff;padding:18px 24px;border-radius:12px 12px 0 0;font-size:18px;font-weight:bold">Kohda</td></tr>
<tr><td style="padding:24px">
<p style="font-size:16px;margin:0 0 16px">Use this code to {why}:</p>
<p style="font-size:32px;letter-spacing:8px;font-weight:bold;margin:0 0 16px">{code}</p>
<p style="font-size:13px;color:#6b5f55;margin:0">It works for {minutes} minutes. Never share it: Kohda won't ask you for it.
If you didn't ask for this, you can ignore it.</p>
</td></tr></table></td></tr></table></body></html>"""
    return Mail(to=to, subject=subject, text=text, html=body)
