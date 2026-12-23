// Reference: the host backend's /assistant/* routes for Kohda, for an Express (v4 or v5) app on Node 18+.
// Adapted from the Hub's backend/src/modules/assistant/kohda.client.ts + assistant.routes.ts, without Hub code.
// See ../install-in-another-app.md, Step 4. Fill in the three TODOs, then mount it:
//   app.use("/api/v1/assistant", express.json(), requireSignIn, kohdaRouter);
// File uploads (Step 4c) are not here: add them to this router if the app has storage.
import { Router, type Request, type Response } from "express";

const KOHDA_URL = process.env.KOHDA_URL?.replace(/\/+$/, "");
const KOHDA_KEY = process.env.KOHDA_SERVICE_KEY;

// TODO 1: exactly AGENT.md's api.forward_headers (lowercase): the headers the API signs people in with.
const FORWARD = ["cookie", "authorization"];

// TODO 2: the signed-in person, as the app's own sign-in middleware left them on the request.
// role must be one of the roles named in AGENT.md (roles.staff / roles.admin, or a plain user role).
type Person = { id: string; name: string; email: string; role: string; languages?: string[] };
function personOf(req: Request): Person {
  const u = (req as unknown as { user?: { id: string; name?: string; email: string; role: string } }).user;
  if (!u) throw new KohdaHttpError(401, "unauthorized", "Please sign in.");
  return { id: String(u.id), name: u.name || u.email, email: u.email, role: u.role };
}

// TODO 3: who may see Kohda's admin routes in this app.
const isAdmin = (req: Request) => personOf(req).role === "admin";

class KohdaHttpError extends Error {
  constructor(readonly status: number, readonly code: string, message: string, readonly details?: unknown) {
    super(message);
  }
}

const b64 = (value: unknown) => Buffer.from(JSON.stringify(value)).toString("base64url");
type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

async function send(req: Request, method: Method, path: string, body: unknown, accept: string, timeoutMs: number) {
  if (!KOHDA_URL || !KOHDA_KEY) throw new KohdaHttpError(503, "assistant_off", "The assistant isn't set up (KOHDA_URL / KOHDA_SERVICE_KEY).");
  const forward: Record<string, string> = {};
  for (const name of FORWARD) {
    const value = req.headers[name];
    if (typeof value === "string" && value) forward[name] = value;
  }
  try {
    return await fetch(KOHDA_URL + path, {
      method,
      headers: {
        Accept: accept,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        "X-Kohda-Key": KOHDA_KEY,
        "X-Kohda-User": b64(personOf(req)),
        "X-Kohda-Forward": b64(forward),
        "X-Kohda-Channel": "web",
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (error) {
    if (error instanceof KohdaHttpError) throw error;
    const timedOut = error instanceof Error && error.name === "TimeoutError";
    throw new KohdaHttpError(timedOut ? 504 : 502, "kohda_unreachable", timedOut ? "The assistant took too long. Try again." : "The assistant isn't reachable. Try again in a minute.");
  }
}

async function read(res: globalThis.Response): Promise<unknown> {
  const data = (await res.json().catch(() => null)) as { error?: { code?: string; message?: string; details?: unknown } } | null;
  if (res.ok) return data;
  // Kohda's 401 = the service keys differ: a setup problem, not the person being signed out.
  if (res.status === 401) throw new KohdaHttpError(502, "kohda_misconfigured", "The assistant refused the backend (KOHDA_SERVICE_KEY differs).");
  throw new KohdaHttpError(res.status, data?.error?.code ?? "kohda_failed", data?.error?.message ?? "The assistant couldn't answer. Try again.", data?.error?.details);
}

const kohda = async (req: Request, method: Method, path: string, body?: unknown) =>
  read(await send(req, method, path, body, "application/json", 170_000));

/** ask / confirm: streamed when the browser asks for text/event-stream, plain JSON otherwise. */
async function answer(req: Request, res: Response, path: string, body?: unknown) {
  if (!req.headers.accept?.includes("text/event-stream")) return void res.json(await kohda(req, "POST", path, body));
  const upstream = await send(req, "POST", path, body, "text/event-stream", 285_000);
  if (!upstream.ok || !upstream.body || !upstream.headers.get("content-type")?.includes("text/event-stream")) {
    return void res.json(await read(upstream));
  }
  res.status(200).set({ "Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "private, no-store, no-transform", "X-Accel-Buffering": "no" });
  res.flushHeaders();
  try {
    for await (const chunk of upstream.body as unknown as AsyncIterable<Uint8Array>) {
      if (res.destroyed) return; // the page closed: Kohda still finishes, and the chat shows it later
      res.write(chunk);
    }
  } catch {
    if (!res.destroyed) res.write(`data: ${JSON.stringify({ type: "error", status: 502, error: { code: "kohda_unreachable", message: "The answer was cut off. Reopen the chat in a minute to see it." } })}\n\n`);
  }
  if (!res.destroyed) res.end();
}

const threadPath = (id: string, rest = "") => {
  if (!/^[\w:.-]{1,64}$/.test(id)) throw new KohdaHttpError(404, "not_found", "Not found.");
  return `/threads/${encodeURIComponent(id)}${rest}`;
};
const adminOnly = (req: Request) => {
  if (!isAdmin(req)) throw new KohdaHttpError(403, "forbidden", "Admins only.");
};
// Express 4 doesn't catch async errors: wrap every handler.
const h = (fn: (req: Request, res: Response) => Promise<unknown>) => (req: Request, res: Response) =>
  fn(req, res).catch((e: unknown) => {
    const err = e instanceof KohdaHttpError ? e : new KohdaHttpError(500, "internal", "Something went wrong.");
    if (!res.headersSent) res.status(err.status).json({ error: { code: err.code, message: err.message, ...(err.details ? { details: err.details } : {}) } });
  });

export const kohdaRouter = Router();
kohdaRouter.use((_req, res, next) => {
  res.set("Cache-Control", "private, no-store");
  next();
});
// Add `files: true` here once the app has chat uploads (Step 4c), so the panel shows the paperclip.
kohdaRouter.get("/status", h(async (req, res) => res.json(await kohda(req, "GET", "/status"))));
kohdaRouter.get("/theme", h(async (req, res) => res.json(await kohda(req, "GET", "/theme").catch(() => null))));
kohdaRouter.get("/threads", h(async (req, res) => res.json(await kohda(req, "GET", "/threads"))));
kohdaRouter.get("/threads/:id", h(async (req, res) => res.json(await kohda(req, "GET", threadPath(String(req.params.id))))));
kohdaRouter.delete("/threads/:id", h(async (req, res) => res.json(await kohda(req, "DELETE", threadPath(String(req.params.id))))));
kohdaRouter.post("/ask", h(async (req, res) => answer(req, res, "/ask", req.body)));
kohdaRouter.post("/threads/:id/confirm", h(async (req, res) => answer(req, res, threadPath(String(req.params.id), "/confirm"))));
kohdaRouter.post("/threads/:id/cancel", h(async (req, res) => res.json(await kohda(req, "POST", threadPath(String(req.params.id), "/cancel")))));
kohdaRouter.get("/admin/actions", h(async (req, res) => { adminOnly(req); res.json(await kohda(req, "GET", "/admin/actions")); }));
kohdaRouter.get("/admin/usage", h(async (req, res) => {
  adminOnly(req);
  const days = Math.min(365, Math.max(1, Number(req.query.days) || 30));
  res.json(await kohda(req, "GET", `/admin/usage?days=${days}`));
}));
kohdaRouter.get("/admin/settings", h(async (req, res) => { adminOnly(req); res.json(await kohda(req, "GET", "/admin/settings")); }));
kohdaRouter.put("/admin/settings", h(async (req, res) => { adminOnly(req); res.json(await kohda(req, "PUT", "/admin/settings", req.body)); }));
