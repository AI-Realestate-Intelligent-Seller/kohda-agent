"""The databases Kohda can use, and the files it puts into apps (app_files/: a shared part, then SQL or documents)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

SQL = {"postgresql": "PostgreSQL", "mysql": "MySQL", "sqlite": "SQLite", "mssql": "SQL Server"}
DOCS = {"mongodb": "MongoDB", "firestore": "Firestore"}
LABELS = {**SQL, **DOCS}

_DIR = Path(__file__).parent / "app_files"


def _file(kind: str, end: str) -> str:
    return (_DIR / f"common.{end}").read_text() + (_DIR / f"{kind}.{end}").read_text()


# (file name in the app, for which databases) → its text
FILES = {(name, kind): _file(kind, name.rpartition(".")[2]) for name in ("kohda-data.js", "kohda_data.py") for kind in ("sql", "docs")}


def _module(kind: str) -> ModuleType:
    m = ModuleType(f"kohda_app_{kind}")
    sys.modules[m.__name__] = m
    exec(compile(FILES[("kohda_data.py", kind)], f"kohda_data.py ({kind})", "exec"), m.__dict__)  # noqa: S102 - our own file
    return m


# The app's rules, for Supabase and Firebase, where there is no app to run them.
sql_rules = _module("sql")
doc_rules = _module("docs")

DOC_REQUEST = """A JSON object with "collection" and one of:
- read: "filter", "fields": [names], "sort": {"field": -1}, "limit"; or "filter" and "count": true%s
- change: "filter" and one or more of "set": {field: value}, "unset": [fields], "inc": {field: number}, "push": {field: value},
  "pull": {field: value}; or "filter" and "delete": true; or "insert": [documents].
%s Dates are {"$date": "2026-01-31T00:00:00Z"}."""
DOC_HELP = {
    "mongodb": DOC_REQUEST % ('; or "aggregate": [stages]', 'filter is a MongoDB filter like {"status": "open"}. Ids are {"$oid": "…"}.'),
    "firestore": DOC_REQUEST % ("", 'filter is a list like [["status", "==", "open"], ["id", "==", "abc"]] (operators as in the '
                                'Firestore SDK). "id" is the document\'s id. A subcollection is its path (users/abc/orders), or '
                                '"group": true with its name for all of them.'),
}
SQL_HELP = {
    "postgresql": "",
    "mysql": " MySQL has no RETURNING: before a change, look at the rows with db_query and the same WHERE. Give every column of a "
             "query its own name.",
    "sqlite": "",
    "mssql": " SQL Server: use TOP with ORDER BY, no OUTPUT, no comments; a column named like a keyword goes in [brackets]. Before a "
             "change, look at the rows with db_query and the same WHERE.",
}
