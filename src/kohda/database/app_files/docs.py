UPDATES = ("set", "unset", "inc", "push", "pull")
KEYS = ("collection", "filter", "fields", "sort", "limit", "count", "aggregate", "delete", "insert", "group") + UPDATES
NOT_ALLOWED = ("$where", "$function", "$accumulator", "$out", "$merge", "$currentop", "$listsessions", "$listlocalsessions",
               "$getfield", "$objecttoarray", "$unionwith")
MOST = 5000  # documents one change may touch


def _request(text, write, engine):
    def bad(why):
        return Refused(400, "refused", why)

    try:
        r = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        raise bad("The request isn't JSON.") from None
    if not isinstance(r, dict):
        raise bad("The request isn't a JSON object.")
    for k in r:
        if k not in KEYS:
            raise bad(k + " isn't part of a request.")
    name = r.get("collection")
    if not isinstance(name, str) or not name or re.search(r"\$|^system\.|\0", name):
        raise bad("Name a collection.")
    names = []

    def look(v, depth):
        if depth > 30:
            raise bad("The request is nested too deep.")
        if isinstance(v, str) and v.startswith("$"):
            names.append(v)
        elif isinstance(v, list):
            for x in v:
                look(x, depth + 1)
        elif isinstance(v, dict):
            for k, x in v.items():
                if k.lower() in NOT_ALLOWED:
                    raise bad(k + " can't be used here.")
                names.append(k)
                look(x, depth + 1)

    look(r, 0)
    if isinstance(r.get("fields"), list):
        names += [str(f) for f in r["fields"]]
    updates = [k for k in UPDATES if k in r]
    if sum((bool(updates), "delete" in r, "insert" in r)) != (1 if write else 0):
        raise bad("Give one change: set, unset, inc, push or pull; delete; or insert." if write else "This is a change, not a read.")
    if write and "insert" not in r and "filter" not in r:
        raise bad("Give a filter: which documents.")
    if "delete" in r and r["delete"] is not True:
        raise bad('Write "delete": true.')
    if "insert" in r and not (isinstance(r["insert"], list) and 1 <= len(r["insert"]) <= 200 and all(isinstance(d, dict) for d in r["insert"])):
        raise bad("insert is a list of 1 to 200 documents.")
    for k in updates:
        fields = r[k] if k == "unset" else list(r[k]) if isinstance(r[k], dict) else None
        if not isinstance(fields, list) or not fields or any(not isinstance(f, str) or f.startswith("$") or f in ("_id", "id") for f in fields):
            raise bad("unset is a list of field names." if k == "unset" else k + " is an object: field names and values.")
    fire = engine == "firestore"
    r.setdefault("filter", [] if fire else {})
    if fire and not (isinstance(r["filter"], list) and all(isinstance(f, list) and len(f) == 3 for f in r["filter"])):
        raise bad('filter is a list like [["status", "==", "open"]].')
    if not fire and not isinstance(r["filter"], dict):
        raise bad("filter is a MongoDB filter object.")
    if "aggregate" in r and (fire or not isinstance(r["aggregate"], list) or not all(isinstance(x, dict) for x in r["aggregate"])):
        raise bad("aggregate is a list of stages (MongoDB only).")
    if not isinstance(r.get("sort", {}), dict):
        raise bad('sort is an object like {"created": -1}.')
    if not isinstance(r.get("fields", []), list):
        raise bad("fields is a list of names.")
    limit = r.get("limit")
    r["limit"] = max(1, min(limit if type(limit) is int else MAX_ROWS, MAX_ROWS))
    return r, updates, any(_is_secret(n) for n in names)


def _real(v, object_id=None):
    """{"$date": …} and {"$oid": …} in the request → the real thing."""
    if isinstance(v, list):
        return [_real(x, object_id) for x in v]
    if not isinstance(v, dict):
        return v
    if isinstance(v.get("$date"), str):
        return datetime.datetime.fromisoformat(v["$date"].replace("Z", "+00:00"))
    if isinstance(v.get("$oid"), str) and object_id:
        return object_id(v["$oid"])
    return {k: _real(x, object_id) for k, x in v.items()}


def _json(v, depth=0):
    """A stored value → JSON that a next request can use again."""
    if isinstance(v, datetime.datetime):
        return {"$date": (v if v.tzinfo else v.replace(tzinfo=datetime.timezone.utc)).isoformat()}
    if isinstance(v, (list, tuple)):
        return [_json(x, depth + 1) for x in v[:100]]
    if isinstance(v, dict):
        return "…" if depth > 12 else {str(k): _json(x, depth + 1) for k, x in v.items()}
    kind = type(v).__name__
    if kind == "ObjectId":
        return {"$oid": str(v)}
    if kind == "DocumentReference":
        return {"$ref": v.path}
    return v if v is None or isinstance(v, (bool, int, float, str, bytes)) else str(v)


def _shown(docs, most, named):
    return {"columns": ["document"], "rows": [[_plain(_json(d), named)] for d in docs[:most]], "hidden": named}


def _kind(v):
    j = _json(v)
    if isinstance(j, dict):
        return "date" if "$date" in j else "ObjectId" if "$oid" in j else "reference" if "$ref" in j else "object"
    return ("null" if j is None else "list" if isinstance(j, list) else "boolean" if isinstance(j, bool)
            else "number" if isinstance(j, (int, float)) else "string")


def _shape(collection, count, docs, id):
    """What the documents of a collection look like, from a few of them."""
    fields = {}
    for d in docs:
        for k, v in d.items():
            fields.setdefault(k, {})[_kind(v)] = 1
            inner = next((x for x in v if isinstance(x, dict)), None) if isinstance(v, list) else v if _kind(v) == "object" else None
            for k2, v2 in list((inner or {}).items())[:30]:
                fields.setdefault("%s%s.%s" % (k, "[]" if isinstance(v, list) else "", k2), {})[_kind(v2)] = 1
    if not fields:
        fields[id] = {"string": 1}
    out = []
    for name, kinds in list(fields.items())[:200]:
        real = [k for k in kinds if k != "null"]
        out.append(["", collection, count, name, " or ".join(real) or "unknown", len(real) < len(kinds), None, name == id, None, None])
    return out


def _wrong(count):
    return {"count": count, "changed": False}


def _rows(p, most):
    if type(p.get("rows")) is not int or p["rows"] < 1:
        raise Refused(400, "refused", "No row count.")
    if p["rows"] > most:
        raise Refused(400, "refused", "One change can touch at most %d documents. Do it in steps." % most)
    return p["rows"]


def _mongo(p, note, client, db, ObjectId):
    time_ = {"max_time_ms": 15000}
    op = p.get("op")
    if op == "tables":
        columns = []
        for n in sorted(n for n in db.list_collection_names() if not n.startswith("system."))[:150]:
            docs = list(db[n].find({}, **time_).sort("_id", -1).limit(SAMPLE))
            columns += _shape(n, db[n].estimated_document_count(maxTimeMS=15000), docs, "_id")
        return {"database": db.name, "columns": columns[:MAX_COLUMNS]}
    if op not in ("query", "preview", "change"):
        raise Refused(400, "refused", "Unknown request.")
    r, updates, named = _request(p.get("sql"), op != "query", "mongodb")
    r = _real(r, ObjectId)
    c, where = db[r["collection"]], r["filter"]
    if op == "query":
        if r.get("count"):
            return {"columns": ["count"], "rows": [[c.count_documents(where, maxTimeMS=15000)]], "count": 1}
        most = MAX_ROWS if "aggregate" in r else r["limit"]
        if "aggregate" in r:
            got = list(c.aggregate(r["aggregate"] + [{"$limit": MAX_ROWS + 1}], maxTimeMS=15000))
        else:
            found = c.find(where, {f: 1 for f in r["fields"]} if r.get("fields") else None, **time_)
            got = list((found.sort(list(r["sort"].items())) if r.get("sort") else found).limit(most + 1))
        return {**_shown(got, most, named), "count": min(len(got), most), "more": len(got) > most}
    if op == "preview":
        if "insert" in r:
            return {"count": len(r["insert"]), "columns": [], "rows": []}
        return {**_shown(list(c.find(where, **time_).limit(SAMPLE)), SAMPLE, named), "count": c.count_documents(where, maxTimeMS=15000)}
    rows = _rows(p, MOST)
    hello = client.admin.command("hello")
    session = client.start_session() if hello.get("setName") or hello.get("msg") == "isdbgrid" else None  # a lone server has no transactions
    try:
        if session:
            session.start_transaction()
        if "insert" in r:
            if len(r["insert"]) != rows:
                return _wrong(len(r["insert"]))
            if not session:
                note["at"] = "saving"
            count = len(c.insert_many(r["insert"], session=session).inserted_ids)
        else:
            ids = [d["_id"] for d in c.find(where, {"_id": 1}, session=session, **time_).limit(rows + 1)]
            if len(ids) != rows:
                return _wrong(c.count_documents(where, maxTimeMS=15000) if len(ids) > rows else len(ids))
            which = {"$and": [where, {"_id": {"$in": ids}}]}  # never more than the ones that were counted
            if not session:
                note["at"] = "saving"
            if "delete" in r:
                count = c.delete_many(which, session=session).deleted_count
            else:
                change = {"$" + k: {f: "" for f in r[k]} if k == "unset" else r[k] for k in updates}
                count = c.update_many(which, change, session=session).matched_count
        if session:
            if count != rows:
                return _wrong(count)
            note["at"] = "saving"
            session.commit_transaction()
        return {"count": count, "changed": True}
    finally:
        if session:
            session.end_session()  # undoes what wasn't committed


def _firestore(p, note, db, firestore):
    from google.cloud.firestore_v1.base_query import FieldFilter

    def document(s):
        return {"id": s.id, **(s.to_dict() or {})}

    def counted(q):
        return int(q.count().get()[0][0].value)

    op = p.get("op")
    if op == "tables":
        columns = []
        for c in list(db.collections())[:100]:
            docs = list(c.limit(SAMPLE).stream())
            columns += _shape(c.id, counted(c), [document(d) for d in docs], "id")
            for sub in (list(docs[0].reference.collections())[:10] if docs else []):
                columns += _shape("%s/{id}/%s" % (c.id, sub.id), -1, [document(d) for d in sub.limit(SAMPLE).stream()], "id")
        return {"database": "Firestore", "columns": columns}
    if op not in ("query", "preview", "change"):
        raise Refused(400, "refused", "Unknown request.")
    r, _, named = _request(p.get("sql"), op != "query", "firestore")
    r = _real(r)
    if len(r["collection"].split("/")) % 2 == 0:
        raise Refused(400, "refused", "That path is a document. Name its collection and filter by id.")
    base = db.collection_group(r["collection"]) if r.get("group") else db.collection(r["collection"])
    query = base
    for f, how, v in r["filter"]:
        if f == "id":
            v = [base.document(x) for x in v] if isinstance(v, list) else base.document(v)
        query = query.where(filter=FieldFilter("__name__" if f == "id" else f, how, v))
    if op == "query":
        if r.get("count"):
            return {"columns": ["count"], "rows": [[counted(query)]], "count": 1}
        for f, way in (r.get("sort") or {}).items():
            query = query.order_by("__name__" if f == "id" else f, direction="DESCENDING" if way in (-1, "-1") else "ASCENDING")
        if r.get("fields"):
            query = query.select([f for f in r["fields"] if f != "id"])
        got = [document(d) for d in query.limit(r["limit"] + 1).stream()]
        return {**_shown(got, r["limit"], named), "count": min(len(got), r["limit"]), "more": len(got) > r["limit"]}
    if r.get("group") and "insert" in r:
        raise Refused(400, "refused", "Name the collection to add to.")
    if op == "preview":
        if "insert" in r:
            return {"count": len(r["insert"]), "columns": [], "rows": []}
        return {**_shown([document(d) for d in query.limit(SAMPLE).stream()], SAMPLE, named), "count": counted(query)}
    rows = _rows(p, 400)
    if "insert" in r and len(r["insert"]) != rows:
        return _wrong(len(r["insert"]))

    def write(t):
        if "insert" in r:
            for d in r["insert"]:
                t.create(base.document(), d)
        else:
            got = list(query.limit(rows + 1).stream(transaction=t))
            if len(got) != rows:
                return len(got)
            change = dict(r.get("set") or {})
            change.update({f: firestore.DELETE_FIELD for f in r.get("unset") or []})
            change.update({f: firestore.Increment(n) for f, n in (r.get("inc") or {}).items()})
            change.update({f: firestore.ArrayUnion([v]) for f, v in (r.get("push") or {}).items()})
            change.update({f: firestore.ArrayRemove([v]) for f, v in (r.get("pull") or {}).items()})
            for s in got:
                t.delete(s.reference) if "delete" in r else t.update(s.reference, change)
        note["at"] = "saving"
        return rows

    count = firestore.transactional(write)(db.transaction(max_attempts=1))
    return {"count": count, "changed": True} if count == rows else _wrong(counted(query))


def kohda_data(body, *, engine, **app):
    """body: the request's body (bytes, text or parsed JSON). Then the app's own, already connected client:
    MongoDB:   engine="mongodb", client=, db=, ObjectId= (pymongo's MongoClient and Database, bson's ObjectId)
    Firestore: engine="firestore", db=, firestore= (firebase_admin's firestore.client(), and the module google.cloud.firestore)
    Returns (status, answer): send answer as JSON with that status."""
    return _answered(body, engine, lambda p, note: (_firestore if engine == "firestore" else _mongo)(p, note, **app))
