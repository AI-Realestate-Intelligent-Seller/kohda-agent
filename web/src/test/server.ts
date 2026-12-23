import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

/** A fake Kohda API for tests. Override per test with server.use(...). */
export const api = (path: string) => `http://localhost:3000/api${path}`;

export const server = setupServer(
  http.get(api("/auth/me"), () =>
    HttpResponse.json({ error: { code: "unauthorized", message: "Please sign in." } }, { status: 401 }),
  ),
  http.get(api("/auth/providers"), () => HttpResponse.json({ google: true, github: false })),
  http.get(api("/voice"), () => HttpResponse.json({ transcribe: false, speak: false })),
  http.get(api("/workspaces/:id/connections"), () => HttpResponse.json([])),
);
