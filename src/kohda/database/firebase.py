"""An app whose data is in Firestore and that has no server of its own: through Google's Firestore API, as the owner who
connected Firebase. The same requests and rules as the file Kohda puts into apps (app_files/docs.py). A change reads the
documents and writes them in one Firestore transaction."""

from __future__ import annotations

import base64
import re
import secrets
from datetime import UTC, datetime
from typing import Any

import httpx

from kohda.cloud import connections
from kohda.core.caller import Caller
from kohda.core.errors import KohdaError
from kohda.database.bridge import read_tables
from kohda.database.connect import SAMPLE, DbError, Result, Table, rows_text
from kohda.database.engines import doc_rules as rules
from kohda.database.sql import BadSql
from kohda.database.supabase import as_owner

FIRESTORE = "https://firestore.googleapis.com/v1"
OPS = {"==": "EQUAL", "!=": "NOT_EQUAL", "<": "LESS_THAN", "<=": "LESS_THAN_OR_EQUAL", ">": "GREATER_THAN", ">=": "GREATER_THAN_OR_EQUAL",
       "in": "IN", "not-in": "NOT_IN", "array-contains": "ARRAY_CONTAINS", "array-contains-any": "ARRAY_CONTAINS_ANY"}


async def call(who: Caller, method: str, url: str, body: dict | None = None) -> Any:
    for attempt in (1, 2):
        try:
            token = await connections.access_token(who, "firebase", force_refresh=attempt == 2)
        except KohdaError as e:
            raise DbError(f"{e.message} An owner can do that on the project's page, under Database.") from None
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8)) as http:
                res = await http.request(method, url, json=body, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as e:
            raise DbError("Firebase didn't answer.", cut_off=not isinstance(e, httpx.ConnectError | httpx.ConnectTimeout)) from None
        if res.status_code != 401 or attempt == 2:
            break
    try:
        got = res.json()
    except ValueError:
        got = None
    if res.status_code < 300:
        return got
    first = got[0] if isinstance(got, list) and got else got
    said = str(((first or {}).get("error") or {}).get("message") or "")[:600] if isinstance(first, dict | None) else ""
    if res.status_code == 401:
        raise DbError("Google no longer accepts this connection. An owner can connect Firebase again under Database.")
    if "has not been used" in said or "is disabled" in said:
        raise DbError("The Firestore and Firebase Management APIs aren't turned on in Kohda's Google Cloud project yet (an admin "
                      "enables them in Google Cloud › APIs & Services).")
    raise DbError(f"Firestore refused: {said}" if said else f"Firestore answered with an error (HTTP {res.status_code}).",
                  cut_off=res.status_code >= 500)


async def projects(who: Caller) -> list[dict[str, str]]:
    got = await call(who, "GET", "https://firebase.googleapis.com/v1beta1/projects?pageSize=100") or {}
    return [{"id": str(p["projectId"]), "name": str(p.get("displayName") or p["projectId"])} for p in got.get("results") or []]


# ---------------------------------------------------------------- values


def encode(v: Any) -> dict:
    if v is None:
        return {"nullValue": None}
    if isinstance(v, bool):
        return {"booleanValue": v}
    if isinstance(v, int):
        return {"integerValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, datetime):
        return {"timestampValue": (v if v.tzinfo else v.replace(tzinfo=UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")}
    if isinstance(v, list):
        return {"arrayValue": {"values": [encode(x) for x in v]}}
    if isinstance(v, dict):
        return {"mapValue": {"fields": {k: encode(x) for k, x in v.items()}}}
    return {"stringValue": str(v)}


def decode(v: dict) -> Any:
    [(kind, x)] = v.items() if v else [("nullValue", None)]
    if kind == "integerValue":
        return int(x)
    if kind == "timestampValue":
        return {"$date": x}
    if kind == "referenceValue":
        return {"$ref": str(x).partition("/documents/")[2]}
    if kind == "arrayValue":
        return [decode(i) for i in x.get("values") or []]
    if kind == "mapValue":
        return {k: decode(i) for k, i in (x.get("fields") or {}).items()}
    if kind == "bytesValue":
        return f"({len(base64.b64decode(x))} bytes)"
    return None if kind == "nullValue" else x


def _document(d: dict) -> dict:
    return {"id": d["name"].rpartition("/")[2], **{k: decode(v) for k, v in (d.get("fields") or {}).items()}}


def _path(field: str) -> str:
    """A dotted name as Firestore writes it: parts that aren't plain words in backticks."""
    if field == "id":
        return "__name__"
    return ".".join(p if re.fullmatch(r"[A-Za-z_]\w*", p) else "`" + p.replace("\\", "\\\\").replace("`", "\\`") + "`" for p in field.split("."))


# ---------------------------------------------------------------- questions


def _root(params: dict[str, Any]) -> str:
    return f"projects/{params['project']}/databases/(default)/documents"


def _parent(params: dict[str, Any], collection: str) -> tuple[str, str]:
    parts = collection.strip("/").split("/")
    if len(parts) % 2 == 0:
        raise BadSql("That path is a document. Name its collection and filter by id.")
    if any(not p or p in (".", "..") or re.search(r"[?#%:]", p) for p in parts):
        raise BadSql("That isn't a collection's path.")
    return "/".join([_root(params), *parts[:-1]]), parts[-1]


def _structured(params: dict[str, Any], r: dict, limit: int | None = None) -> tuple[str, dict]:
    parent, name = _parent(params, r["collection"])
    filters = []
    for field, op, value in r["filter"]:
        if op not in OPS:
            raise BadSql(f"{op} isn't an operator here. Use one of {', '.join(OPS)}.")
        where = {"field": {"fieldPath": _path(str(field))}}
        if field == "id":
            ref = lambda v: {"referenceValue": f"{parent}/{name}/{v}"}  # noqa: B023,E731
            value = {"arrayValue": {"values": [ref(v) for v in value]}} if isinstance(value, list) else ref(value)
        elif value is None and op in ("==", "!="):
            filters.append({"unaryFilter": {**where, "op": "IS_NULL" if op == "==" else "IS_NOT_NULL"}})
            continue
        else:
            value = encode(value)
        filters.append({"fieldFilter": {**where, "op": OPS[op], "value": value}})
    q: dict[str, Any] = {"from": [{"collectionId": name, **({"allDescendants": True} if r.get("group") else {})}]}
    if filters:
        q["where"] = {"compositeFilter": {"op": "AND", "filters": filters}}
    if r.get("sort"):
        q["orderBy"] = [{"field": {"fieldPath": _path(f)}, "direction": "DESCENDING" if way in (-1, "-1") else "ASCENDING"}
                        for f, way in r["sort"].items()]
    if r.get("fields"):
        q["select"] = {"fields": [{"fieldPath": _path(str(f))} for f in r["fields"]]}
    if limit:
        q["limit"] = limit
    return parent, q


async def _found(params: dict[str, Any], r: dict, limit: int, transaction: str = "") -> list[dict]:
    parent, q = _structured(params, r, limit)
    got = await call(as_owner(params), "POST", f"{FIRESTORE}/{parent}:runQuery",
                     {"structuredQuery": q, **({"transaction": transaction} if transaction else {})})
    return [x["document"] for x in got or [] if x.get("document")]


async def _count(params: dict[str, Any], r: dict) -> int:
    parent, q = _structured(params, {k: v for k, v in r.items() if k in ("collection", "filter", "group")})
    got = await call(as_owner(params), "POST", f"{FIRESTORE}/{parent}:runAggregationQuery",
                     {"structuredAggregationQuery": {"structuredQuery": q, "aggregations": [{"alias": "n", "count": {}}]}})
    return int(got[0]["result"]["aggregateFields"]["n"]["integerValue"])


def _request(text: str, write: bool) -> tuple[dict, bool]:
    try:
        r, _, named = rules._request(text, write, "firestore")
        return rules._real(r), named
    except rules.Refused as e:
        raise BadSql(e.message) from None
    except ValueError:
        raise BadSql("A $date must look like 2026-01-31T00:00:00Z.") from None


def _shown(docs: list[dict], most: int, named: bool, count: int, more: bool = False) -> Result:
    got = rules._shown([_document(d) for d in docs], most, named)
    return Result(got["columns"], got["rows"], count, more)


async def connect(owner: str, project: str, name: str) -> tuple[dict[str, Any], int]:
    if not re.fullmatch(r"[a-z0-9:.-]{4,60}", project):
        raise DbError("That isn't a Firebase project.")
    params = {"via": "firebase", "owner": owner, "project": project, "engine": "firestore", "host": "firestore.googleapis.com",
              "port": 443, "dbname": name or project, "user": ""}
    return params, len(await tables(params))


async def tables(params: dict[str, Any], name: str | None = None) -> list[Table]:
    who, out = as_owner(params), []

    async def below(parent: str) -> list[str]:
        got = await call(who, "POST", f"{FIRESTORE}/{parent}:listCollectionIds", {"pageSize": 100}) or {}
        return got.get("collectionIds") or []

    for c in (await below(_root(params)))[:60]:
        docs = await _found(params, {"collection": c, "filter": []}, SAMPLE)
        out += rules._shape(c, await _count(params, {"collection": c, "filter": []}), [_document(d) for d in docs], "id")
        for sub in (await below(docs[0]["name"]) if docs else [])[:10]:
            inner = await _found(params, {"collection": f"{c}/{docs[0]['name'].rpartition('/')[2]}/{sub}", "filter": []}, SAMPLE)
            out += rules._shape(f"{c}/{{id}}/{sub}", -1, [_document(d) for d in inner], "id")
    return read_tables(out, name)


async def query(params: dict[str, Any], text: str) -> Result:
    r, named = _request(text, False)
    if r.get("count"):
        return Result(["count"], [[await _count(params, r)]], 1)
    docs = await _found(params, r, r["limit"] + 1)
    return _shown(docs, r["limit"], named, min(len(docs), r["limit"]), len(docs) > r["limit"])


async def preview(params: dict[str, Any], text: str) -> Result:
    r, named = _request(text, True)
    if "insert" in r:
        _parent(params, r["collection"])
        return Result([], [], len(r["insert"]))
    return _shown(await _found(params, r, SAMPLE), SAMPLE, named, await _count(params, r))


def _nested(fields: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, value in fields.items():
        *way, last = name.split(".")
        at = out
        for p in way:
            at = at.setdefault(p, {})
        at[last] = value
    return out


def _write(name: str, r: dict) -> dict:
    if "delete" in r:
        return {"delete": name, "currentDocument": {"exists": True}}
    put = r.get("set") or {}
    turn = [{"fieldPath": _path(f), "increment": encode(n)} for f, n in (r.get("inc") or {}).items()]
    turn += [{"fieldPath": _path(f), "appendMissingElements": {"values": [encode(v)]}} for f, v in (r.get("push") or {}).items()]
    turn += [{"fieldPath": _path(f), "removeAllFromArray": {"values": [encode(v)]}} for f, v in (r.get("pull") or {}).items()]
    return {"update": {"name": name, "fields": {k: encode(v) for k, v in _nested(put).items()}},
            "updateMask": {"fieldPaths": [_path(f) for f in [*put, *(r.get("unset") or [])]]},
            **({"updateTransforms": turn} if turn else {}), "currentDocument": {"exists": True}}


async def execute(params: dict[str, Any], text: str, expected: int) -> int:
    r, _ = _request(text, True)
    if expected > 400:
        raise BadSql("One change can touch at most 400 documents here. Do it in steps.")
    who, base = as_owner(params), f"{FIRESTORE}/{_root(params)}"
    if "insert" in r:
        parent, name = _parent(params, r["collection"])
        count = len(r["insert"])
        writes = [{"update": {"name": f"{parent}/{name}/{secrets.token_hex(10)}", "fields": {k: encode(v) for k, v in d.items()}},
                   "currentDocument": {"exists": False}} for d in r["insert"]]
        transaction = ""
    else:
        transaction = (await call(who, "POST", f"{base}:beginTransaction", {"options": {"readWrite": {}}}))["transaction"]
        found = await _found(params, r, expected + 1, transaction)
        count = len(found)
        writes = [_write(d["name"], r) for d in found]
    if count != expected:
        if transaction:
            try:
                await call(who, "POST", f"{base}:rollback", {"transaction": transaction})
            except DbError:  # it ends by itself
                pass
            count = await _count(params, r)
        raise DbError(f"It would now change {rows_text(count)}, not the {expected} on the Confirm card. Nothing was changed: "
                      "preview it again.")
    await call(who, "POST", f"{base}:commit", {"writes": writes, **({"transaction": transaction} if transaction else {})})
    return count
