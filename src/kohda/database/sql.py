"""What Kohda runs on an app's database: one statement at a time, a read or a change to rows. Tables are changed by a
coding task, never from here. The same rules as the Hub's database tool (backend/src/modules/admin-db/sql-guard.ts)."""

from __future__ import annotations

import re
from typing import Literal

READ = {"select", "with", "table", "values", "explain", "show"}
WRITE = {"insert", "update", "delete"}
# Functions that reach past the tables: the server's files, other servers, other people's sessions.
OUTSIDE = re.compile(r"\b(pg_read_\w+|pg_ls_\w+|pg_stat_file|pg_file_\w+|lo_import|lo_export|dblink\w*|pg_terminate_backend|"
                     r"pg_cancel_backend|pg_reload_conf|pg_rotate_logfile|set_config|pg_sleep\w*)\s*\(", re.IGNORECASE)


class BadSql(ValueError):
    """A sentence Kohda can act on."""


def code(sql: str, *, names: bool = False) -> str:
    """The text with strings, comments and quoted names blanked out (same length); `names` keeps the quoted names."""
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        c, start = sql[i], i
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end < 0 else end
        elif sql.startswith("/*", i):
            depth = 0
            while i < n:
                if sql.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif sql.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                    if not depth:
                        break
                else:
                    i += 1
            i = min(i, n)
        elif c in "'\"":
            escapes = c == "'" and i > 0 and sql[i - 1] in "eE" and not (i > 1 and re.match(r"\w", sql[i - 2]))
            i += 1
            while i < n:
                if escapes and sql[i] == "\\":
                    i += 2
                elif sql[i] == c:
                    if sql.startswith(c, i + 1):
                        i += 2
                    else:
                        break
                else:
                    i += 1
            i = min(i + 1, n)
            if c == '"' and names:
                out.append(sql[start:i])
                continue
        elif c == "$" and not (i and re.match(r"\w", sql[i - 1])) and (tag := re.match(r"\$([A-Za-z_]\w*)?\$", sql[i:])):
            end = sql.find(tag[0], i + len(tag[0]))
            i = n if end < 0 else end + len(tag[0])
        else:
            out.append(c)
            i += 1
            continue
        out.append(" " * (i - start))
    return "".join(out)


def statement(sql: str) -> tuple[Literal["read", "write"], str]:
    """("read" | "write", the statement without its last ;). Anything else is refused."""
    bare = code(sql)
    semi = bare.find(";")
    if semi >= 0:
        if bare[semi:].strip("; \t\r\n"):
            raise BadSql("Send one statement at a time (no ; between statements).")
        sql, bare = sql[:semi], bare[:semi]
    first = re.match(r"\s*([A-Za-z]+)", bare)
    word = first[1].lower() if first else ""
    if not bare.strip():
        raise BadSql("The SQL is empty.")
    if found := OUTSIDE.search(code(sql, names=True).replace('"', "")):
        raise BadSql(f"{found[1]} can't be used here.")
    if word in READ:
        return "read", sql.strip()
    if word in WRITE:
        return "write", sql.strip()
    raise BadSql(f"{word.upper() or 'That'} can't run here: only reads (SELECT, WITH) and changes to rows (INSERT, UPDATE, "
                 "DELETE, without WITH). New or changed tables are a coding task.")


# ---------------------------------------------------------------- secret columns

_SECRET = re.compile(r"passw|passwd|pwd|secret|token|api_?key|private_?key|signing_?key|encryption_?key|credential|"
                     r"salt|otp|(^|_)hash$|_hash|session_?id|recovery_?code|cvv|card_?number", re.IGNORECASE)
HIDDEN = "[hidden]"


def is_secret(name: str) -> bool:
    return bool(_SECRET.search(re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)))


def mask(value: object, secret: bool) -> object:
    """Text under a secret name is hidden (a date or a count isn't a secret); JSON is looked through by its keys."""
    if isinstance(value, dict):
        return {k: mask(v, secret or is_secret(str(k))) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [mask(v, secret) for v in value]
    return HIDDEN if secret and isinstance(value, str | bytes | memoryview) and value else value
