const UPDATES = ["set", "unset", "inc", "push", "pull"];
const KEYS = ["collection", "filter", "fields", "sort", "limit", "count", "aggregate", "delete", "insert", "group", ...UPDATES];
const NOT_ALLOWED = ["$where", "$function", "$accumulator", "$out", "$merge", "$currentop", "$listsessions", "$listlocalsessions",
  "$getfield", "$objecttoarray", "$unionwith"];
const MOST = 5000; // documents one change may touch

const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

function request(text, write, engine) {
  const bad = (why) => new Refused(400, "refused", why);
  let r;
  try {
    r = JSON.parse(text);
  } catch {
    throw bad("The request isn't JSON.");
  }
  if (!isObject(r)) throw bad("The request isn't a JSON object.");
  const unknown = Object.keys(r).find((k) => !KEYS.includes(k));
  if (unknown) throw bad(`${unknown} isn't part of a request.`);
  if (typeof r.collection !== "string" || !r.collection || /\$|^system\.|\0/.test(r.collection)) throw bad("Name a collection.");
  const names = [];
  (function look(v, depth) {
    if (depth > 30) throw bad("The request is nested too deep.");
    if (typeof v === "string") {
      if (v.startsWith("$")) names.push(v);
    } else if (Array.isArray(v)) v.forEach((x) => look(x, depth + 1));
    else if (isObject(v))
      for (const [k, x] of Object.entries(v)) {
        if (NOT_ALLOWED.includes(k.toLowerCase()) || k === "__proto__") throw bad(`${k} can't be used here.`);
        names.push(k);
        look(x, depth + 1);
      }
  })(r, 0);
  if (Array.isArray(r.fields)) names.push(...r.fields.map(String));
  const updates = UPDATES.filter((k) => k in r);
  const kinds = [updates.length > 0, "delete" in r, "insert" in r].filter(Boolean).length;
  if (kinds !== (write ? 1 : 0)) throw bad(write ? "Give one change: set, unset, inc, push or pull; delete; or insert." : "This is a change, not a read.");
  if (write && !("insert" in r) && !("filter" in r)) throw bad("Give a filter: which documents.");
  if ("delete" in r && r.delete !== true) throw bad('Write "delete": true.');
  if ("insert" in r && !(Array.isArray(r.insert) && r.insert.length && r.insert.length <= 200 && r.insert.every(isObject)))
    throw bad("insert is a list of 1 to 200 documents.");
  for (const k of updates) {
    const fields = k === "unset" ? r[k] : isObject(r[k]) && Object.keys(r[k]);
    if (!Array.isArray(fields) || !fields.length || fields.some((f) => typeof f !== "string" || f.startsWith("$") || f === "_id" || f === "id"))
      throw bad(k === "unset" ? "unset is a list of field names." : `${k} is an object: field names and values.`);
  }
  const filter = "filter" in r ? r.filter : engine === "firestore" ? [] : {};
  if (engine === "firestore" ? !(Array.isArray(filter) && filter.every((f) => Array.isArray(f) && f.length === 3)) : !isObject(filter))
    throw bad(engine === "firestore" ? 'filter is a list like [["status", "==", "open"]].' : "filter is a MongoDB filter object.");
  if (r.aggregate !== undefined && !(engine === "mongodb" && Array.isArray(r.aggregate) && r.aggregate.every(isObject))) throw bad("aggregate is a list of stages (MongoDB only).");
  if (r.sort !== undefined && !isObject(r.sort)) throw bad('sort is an object like {"created": -1}.');
  if (r.fields !== undefined && !Array.isArray(r.fields)) throw bad("fields is a list of names.");
  return { ...r, filter, limit: Math.max(1, Math.min(Number(r.limit) || MAX_ROWS, MAX_ROWS)), named: names.some(isSecret), updates };
}

/** {"$date": …} and {"$oid": …} in the request → the real thing. */
function real(v, ObjectId) {
  if (Array.isArray(v)) return v.map((x) => real(x, ObjectId));
  if (!isObject(v)) return v;
  if (typeof v.$date === "string") return new Date(v.$date);
  if (typeof v.$oid === "string" && ObjectId) return new ObjectId(v.$oid);
  return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, real(x, ObjectId)]));
}

/** A stored value → JSON that a next request can use again. */
function json(v, depth = 0) {
  if (v === null || v === undefined) return null;
  if (v instanceof Date) return isNaN(v) ? null : { $date: v.toISOString() };
  if (Array.isArray(v)) return v.slice(0, 100).map((x) => json(x, depth + 1));
  if (typeof v !== "object" || v instanceof Uint8Array) return v;
  if (/^ObjectI[dD]$/.test(v._bsontype || "")) return { $oid: String(v) };
  if (v._bsontype === "Binary") return "(binary)";
  if (v._bsontype) return String(v);
  if (typeof v.toDate === "function") return { $date: v.toDate().toISOString() };
  if (typeof v.path === "string" && v.firestore) return { $ref: v.path };
  if (depth > 12) return "…";
  return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, json(x, depth + 1)]));
}

const shown = (docs, most, named) => ({ columns: ["document"], rows: docs.slice(0, most).map((d) => [plain(json(d), named)]), hidden: named });

function kindOf(v) {
  const j = json(v);
  return j === null ? "null" : Array.isArray(j) ? "list" : isObject(j) ? (j.$date ? "date" : j.$oid ? "ObjectId" : j.$ref ? "reference" : "object") : typeof j;
}

/** What the documents of a collection look like, from a few of them. */
function shape(collection, count, docs, id) {
  const fields = new Map();
  const add = (name, v) => {
    if (!fields.has(name)) fields.set(name, new Set());
    fields.get(name).add(kindOf(v));
  };
  for (const d of docs)
    for (const [k, v] of Object.entries(d)) {
      add(k, v);
      const inner = kindOf(v) === "list" ? v.find((x) => kindOf(x) === "object") : kindOf(v) === "object" ? v : null;
      if (inner) for (const [k2, v2] of Object.entries(inner).slice(0, 30)) add(`${k}${Array.isArray(v) ? "[]" : ""}.${k2}`, v2);
    }
  if (!fields.size) add(id, "");
  return [...fields].slice(0, 200).map(([name, kinds]) => {
    const real = [...kinds].filter((k) => k !== "null");
    return ["", collection, count, name, real.join(" or ") || "unknown", real.length < kinds.size, null, name === id, null, null];
  });
}

const wrongCount = (count) => ({ count, changed: false });
const tooMany = () => new Refused(400, "refused", `One change can touch at most ${MOST} documents. Do it in steps.`);

async function mongo(p, note, { client, db, ObjectId }) {
  const time = { maxTimeMS: 15000 };
  if (p.op === "tables") {
    const names = (await db.listCollections({}, { nameOnly: true }).toArray()).map((c) => c.name).filter((n) => !n.startsWith("system.")).sort();
    const columns = [];
    for (const n of names.slice(0, 150)) {
      const docs = await db.collection(n).find({}, time).sort({ _id: -1 }).limit(SAMPLE).toArray();
      columns.push(...shape(n, await db.collection(n).estimatedDocumentCount(time), docs, "_id"));
    }
    return { database: db.databaseName, columns: columns.slice(0, MAX_COLUMNS) };
  }
  if (p.op === "query") {
    const r = real(request(p.sql, false, "mongodb"), ObjectId);
    const c = db.collection(r.collection);
    if (r.count) return { columns: ["count"], rows: [[await c.countDocuments(r.filter, time)]], count: 1 };
    const got = r.aggregate
      ? await c.aggregate([...r.aggregate, { $limit: MAX_ROWS + 1 }], time).toArray()
      : await c.find(r.filter, { ...time, projection: r.fields && Object.fromEntries(r.fields.map((f) => [f, 1])) }).sort(r.sort || {}).limit(r.limit + 1).toArray();
    const most = r.aggregate ? MAX_ROWS : r.limit;
    return { ...shown(got, most, r.named), count: Math.min(got.length, most), more: got.length > most };
  }
  if (p.op !== "preview" && p.op !== "change") throw new Refused(400, "refused", "Unknown request.");
  const r = real(request(p.sql, true, "mongodb"), ObjectId);
  const c = db.collection(r.collection);
  if (p.op === "preview") {
    if (r.insert) return { count: r.insert.length, columns: [], rows: [] };
    const count = await c.countDocuments(r.filter, time);
    return { ...shown(await c.find(r.filter, time).limit(SAMPLE).toArray(), SAMPLE, r.named), count };
  }
  if (!(Number.isInteger(p.rows) && p.rows > 0)) throw new Refused(400, "refused", "No row count.");
  if (p.rows > MOST) throw tooMany();
  const hello = await db.command({ hello: 1 }).catch(() => ({}));
  const session = hello.setName || hello.msg === "isdbgrid" ? client.startSession() : undefined; // a lone server has no transactions
  const o = session ? { session } : {};
  try {
    if (session) session.startTransaction();
    let count;
    if (r.insert) {
      if (r.insert.length !== p.rows) return wrongCount(r.insert.length);
      if (!session) note.at = "saving";
      count = (await c.insertMany(r.insert, o)).insertedCount;
    } else {
      const ids = (await c.find(r.filter, { ...time, ...o, projection: { _id: 1 } }).limit(p.rows + 1).toArray()).map((d) => d._id);
      if (ids.length !== p.rows) return wrongCount(ids.length > p.rows ? await c.countDocuments(r.filter, time) : ids.length);
      const which = { $and: [r.filter, { _id: { $in: ids } }] }; // never more than the ones that were counted
      if (!session) note.at = "saving";
      if (r.delete) count = (await c.deleteMany(which, o)).deletedCount;
      else {
        const change = {};
        if (r.set) change.$set = r.set;
        if (r.unset) change.$unset = Object.fromEntries(r.unset.map((f) => [f, ""]));
        if (r.inc) change.$inc = r.inc;
        if (r.push) change.$push = r.push;
        if (r.pull) change.$pull = r.pull;
        count = (await c.updateMany(which, change, o)).matchedCount;
      }
    }
    if (session) {
      if (count !== p.rows) return wrongCount(count);
      note.at = "saving";
      await session.commitTransaction();
    }
    return { count, changed: true };
  } finally {
    if (session) {
      if (session.inTransaction()) await session.abortTransaction().catch(() => {});
      await session.endSession();
    }
  }
}

async function firestore(p, note, { db, FieldValue }) {
  const document = (s) => ({ id: s.id, ...s.data() });
  if (p.op === "tables") {
    const columns = [];
    for (const c of (await db.listCollections()).slice(0, 100)) {
      const docs = await c.limit(SAMPLE).get();
      columns.push(...shape(c.id, (await c.count().get()).data().count, docs.docs.map(document), "id"));
      if (docs.docs[0])
        for (const sub of (await docs.docs[0].ref.listCollections()).slice(0, 10)) {
          const some = await sub.limit(SAMPLE).get();
          columns.push(...shape(`${c.id}/{id}/${sub.id}`, -1, some.docs.map(document), "id"));
        }
    }
    return { database: db.databaseId && db.databaseId !== "(default)" ? db.databaseId : "Firestore", columns };
  }
  const write = p.op !== "query";
  const r = real(request(p.sql, write, "firestore"));
  if (r.collection.split("/").length % 2 === 0) throw new Refused(400, "refused", "That path is a document. Name its collection and filter by id.");
  const base = r.group ? db.collectionGroup(r.collection) : db.collection(r.collection);
  const query = r.filter.reduce((q, [f, op, v]) => q.where(f === "id" ? "__name__" : f, op, v), base);
  if (p.op === "query") {
    if (r.count) return { columns: ["count"], rows: [[(await query.count().get()).data().count]], count: 1 };
    let q = Object.entries(r.sort || {}).reduce((x, [f, way]) => x.orderBy(f === "id" ? "__name__" : f, Number(way) < 0 ? "desc" : "asc"), query);
    if (r.fields) q = q.select(...r.fields.filter((f) => f !== "id"));
    const got = (await q.limit(r.limit + 1).get()).docs.map(document);
    return { ...shown(got, r.limit, r.named), count: Math.min(got.length, r.limit), more: got.length > r.limit };
  }
  if (p.op !== "preview" && p.op !== "change") throw new Refused(400, "refused", "Unknown request.");
  if (r.group && r.insert) throw new Refused(400, "refused", "Name the collection to add to.");
  if (p.op === "preview") {
    if (r.insert) return { count: r.insert.length, columns: [], rows: [] };
    const count = (await query.count().get()).data().count;
    return { ...shown((await query.limit(SAMPLE).get()).docs.map(document), SAMPLE, r.named), count };
  }
  if (!(Number.isInteger(p.rows) && p.rows > 0)) throw new Refused(400, "refused", "No row count.");
  if (p.rows > 400) throw new Refused(400, "refused", "One change can touch at most 400 documents here. Do it in steps.");
  if (r.insert && r.insert.length !== p.rows) return wrongCount(r.insert.length);
  let count = p.rows;
  await db.runTransaction(async (t) => {
    if (r.insert) {
      for (const d of r.insert) t.create(base.doc(), d);
    } else {
      const got = await t.get(query.limit(p.rows + 1));
      count = got.size;
      if (count !== p.rows) return;
      const change = { ...r.set };
      for (const f of r.unset || []) change[f] = FieldValue.delete();
      for (const [f, n] of Object.entries(r.inc || {})) change[f] = FieldValue.increment(n);
      for (const [f, v] of Object.entries(r.push || {})) change[f] = FieldValue.arrayUnion(v);
      for (const [f, v] of Object.entries(r.pull || {})) change[f] = FieldValue.arrayRemove(v);
      for (const s of got.docs) r.delete ? t.delete(s.ref) : t.update(s.ref, change);
    }
    note.at = "saving";
  }, { maxAttempts: 1 });
  if (count !== p.rows) return wrongCount((await query.count().get()).data().count);
  return { count, changed: true };
}

/**
 * body: the request's JSON body. Then the app's own, already connected client:
 * MongoDB:   { engine: "mongodb", client, db, ObjectId } (the driver's MongoClient, Db and ObjectId)
 * Firestore: { engine: "firestore", db, FieldValue } (from firebase-admin/firestore, on the server)
 * Answers { status, body }: send body as JSON with that status.
 */
export async function kohdaData(body, app) {
  return answered(body, app.engine, (p, note) => (app.engine === "firestore" ? firestore : mongo)(p, note, app));
}
