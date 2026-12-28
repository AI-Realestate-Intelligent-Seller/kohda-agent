# ruff: noqa
# Kohda's data access. Lets Kohda (and nobody else) read this app's database, and change rows after a workspace owner or
# admin pressed Confirm. Every request is signed by Kohda; the key below only checks signatures, so it isn't a secret.
# Keep this file as it is. To stop Kohda's access: disconnect the database in Kohda, or delete this file and its route.
# Needs the `cryptography` package.
import base64
import datetime
import json
import re
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

APP = "__KOHDA_APP__"
KEY = "__KOHDA_KEY__"
MAX_ROWS = 200
SAMPLE = 20
MAX_COLUMNS = 8000
MAX_TEXT = 2000
WINDOW = 60  # seconds a request stays valid

SECRET = re.compile(r"passw|passwd|pwd|secret|token|api_?key|private_?key|signing_?key|encryption_?key|credential|salt|otp|(^|_)hash$|_hash|session_?id|recovery_?code|cvv|card_?number", re.I)
OUTSIDE = re.compile(r"\b(pg_read_\w+|pg_ls_\w+|pg_stat_file|pg_file_\w+|lo_import|lo_export|dblink\w*|pg_terminate_backend|pg_cancel_backend|pg_reload_conf|pg_rotate_logfile|set_config|pg_sleep\w*|load_file|outfile|dumpfile|sys_exec|sys_eval|load_extension|readfile|writefile|fts3_tokenizer|(sleep|benchmark|get_lock)\s*\()", re.I)
_seen = {}


class Refused(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _is_secret(name):
    return bool(SECRET.search(re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))))


def _opened(body):
    def no(why):
        return Refused(401, "signature", why)

    try:
        sent = json.loads(body) if isinstance(body, (str, bytes, bytearray)) else body
        payload, signature = sent["payload"], sent["signature"]
        if len(payload) > 100000:
            raise ValueError
        Ed25519PublicKey.from_public_bytes(base64.b64decode(KEY)).verify(base64.b64decode(signature), payload.encode())
        p = json.loads(payload)
    except InvalidSignature:
        raise no("The signature is wrong.") from None
    except (KeyError, TypeError, ValueError, AttributeError):
        raise no("Not a signed request.") from None
    now = time.time()
    if p.get("app") != APP:
        raise no("Meant for another app.")
    if not isinstance(p.get("at"), (int, float)) or abs(now - p["at"]) > WINDOW:
        raise no("The request is too old.")
    for old in [k for k, until in list(_seen.items()) if until < now]:
        _seen.pop(old, None)
    if not isinstance(p.get("id"), str) or len(p["id"]) < 16 or p["id"] in _seen:
        raise no("This request was already used.")
    _seen[p["id"]] = now + 2 * WINDOW
    return p


def _plain(v, secret):
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "[hidden]" if secret else "(%d bytes)" % len(bytes(v))
    if isinstance(v, (datetime.datetime, datetime.date, datetime.time)):
        return v.isoformat()
    if isinstance(v, dict):
        return {str(k): _plain(x, secret or _is_secret(k)) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_plain(x, secret) for x in list(v)[:200]]
    text = str(v)
    if secret and text:
        return "[hidden]"
    if re.match(r"\s*[\[{]", text):  # JSON that the driver gives as text: look inside it too
        try:
            return _plain(json.loads(text), False)
        except (ValueError, RecursionError):
            pass
    return text[:MAX_TEXT] + "…" if len(text) > MAX_TEXT else text


def _answered(body, engine, act):
    """Checks the request, does it, and turns whatever went wrong into an answer. act(request, note): note["at"] is how far it got."""
    note = {"at": "before"}
    try:
        return 200, {"ok": True, "engine": engine, **act(_opened(body), note)}
    except Refused as e:
        return e.status, {"ok": False, "code": e.code, "message": e.message}
    except Exception as e:
        if note["at"] == "saving":
            return 500, {"ok": False, "code": "unsure", "message": "The answer never came."}
        return 400, {"ok": False, "code": "database", "message": str(getattr(e, "orig", None) or e)[:500]}


