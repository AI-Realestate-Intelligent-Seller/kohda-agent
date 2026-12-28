// @ts-nocheck
/* eslint-disable */
// Kohda's data access. Lets Kohda (and nobody else) read this app's database, and change rows after a workspace owner or
// admin pressed Confirm. Every request is signed by Kohda; the key below only checks signatures, so it isn't a secret.
// Keep this file as it is. To stop Kohda's access: disconnect the database in Kohda, or delete this file and its route.
import { createPublicKey, verify } from "node:crypto";

const APP = "__KOHDA_APP__";
const KEY = "__KOHDA_KEY__";
const MAX_ROWS = 200;
const SAMPLE = 20;
const MAX_COLUMNS = 8000;
const MAX_TEXT = 2000;
const WINDOW = 60; // seconds a request stays valid

const SECRET = /passw|passwd|pwd|secret|token|api_?key|private_?key|signing_?key|encryption_?key|credential|salt|otp|(^|_)hash$|_hash|session_?id|recovery_?code|cvv|card_?number/i;
const OUTSIDE = /\b(pg_read_\w+|pg_ls_\w+|pg_stat_file|pg_file_\w+|lo_import|lo_export|dblink\w*|pg_terminate_backend|pg_cancel_backend|pg_reload_conf|pg_rotate_logfile|set_config|pg_sleep\w*|load_file|outfile|dumpfile|sys_exec|sys_eval|load_extension|readfile|writefile|fts3_tokenizer|(sleep|benchmark|get_lock)\s*\()/i;
const seen = new Map();

class Refused extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const isSecret = (name) => SECRET.test(String(name).replace(/([a-z0-9])([A-Z])/g, "$1_$2"));

function opened(body) {
  const no = (why) => new Refused(401, "signature", why);
  let sent = body;
  try {
    if (typeof sent === "string") sent = JSON.parse(sent);
  } catch {
    throw no("Not a signed request.");
  }
  if (!sent || typeof sent.payload !== "string" || typeof sent.signature !== "string" || sent.payload.length > 100000)
    throw no("Not a signed request.");
  const der = Buffer.concat([Buffer.from("302a300506032b6570032100", "hex"), Buffer.from(KEY, "base64")]);
  const key = createPublicKey({ key: der, format: "der", type: "spki" });
  if (!verify(null, Buffer.from(sent.payload, "utf8"), key, Buffer.from(sent.signature, "base64")))
    throw no("The signature is wrong.");
  const p = JSON.parse(sent.payload);
  const now = Date.now() / 1000;
  if (p.app !== APP) throw no("Meant for another app.");
  if (typeof p.at !== "number" || Math.abs(now - p.at) > WINDOW) throw no("The request is too old.");
  for (const [id, until] of seen) if (until < now) seen.delete(id);
  if (typeof p.id !== "string" || p.id.length < 16 || seen.has(p.id)) throw no("This request was already used.");
  seen.set(p.id, now + 2 * WINDOW);
  return p;
}

function plain(v, secret) {
  if (v === null || v === undefined) return null;
  if (typeof v === "bigint") return Number.isSafeInteger(Number(v)) ? Number(v) : String(v);
  if (typeof v === "number" || typeof v === "boolean") return v;
  if (v instanceof Date) return isNaN(v) ? null : v.toISOString();
  if (v instanceof Uint8Array) return secret ? "[hidden]" : `(${v.length} bytes)`;
  if (typeof v === "object" && typeof v.toJSON === "function") return plain(v.toJSON(), secret);
  if (Array.isArray(v)) return v.slice(0, 200).map((x) => plain(x, secret));
  if (typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, plain(x, secret || isSecret(k))]));
  const text = String(v);
  if (secret && text) return "[hidden]";
  if (/^\s*[[{]/.test(text)) {
    // JSON that the driver gives as text: look inside it too
    try {
      return plain(JSON.parse(text), false);
    } catch {}
  }
  return text.length > MAX_TEXT ? text.slice(0, MAX_TEXT) + "…" : text;
}

/** Checks the request, does it, and turns whatever went wrong into an answer. act(request, note): note.at is how far it got. */
async function answered(body, engine, act) {
  const note = { at: "before" };
  try {
    return { status: 200, body: { ok: true, engine, ...(await act(opened(body), note)) } };
  } catch (e) {
    if (e instanceof Refused) return { status: e.status, body: { ok: false, code: e.code, message: e.message } };
    if (note.at === "saving") return { status: 500, body: { ok: false, code: "unsure", message: "The answer never came." } };
    const said = String((e && (e.sqlMessage || (e.cause && e.cause.message) || e.message)) || "error").slice(0, 500);
    return { status: 400, body: { ok: false, code: "database", message: said } };
  }
}

