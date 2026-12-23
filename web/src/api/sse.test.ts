import { http, HttpResponse } from "msw";

import { parseEvents, streamAnswer } from "@/api/sse";
import { api, server } from "@/test/server";

const thread = { id: "t1", title: "Hi", messages: [], pending: [] };

describe("parseEvents", () => {
  it("returns complete data events and keeps the unfinished rest", () => {
    const { events, rest } = parseEvents(
      'data: {"type":"start"}\n\n: waiting\n\ndata: {"type":"text","text":"He',
    );
    expect(events).toEqual([{ type: "start" }]);
    expect(rest).toBe('data: {"type":"text","text":"He');
  });
});

describe("streamAnswer", () => {
  it("reports the answer as it is written, then returns the thread", async () => {
    const body = [
      { type: "start" },
      { type: "steps", steps: ["Thinking"] },
      { type: "text", text: "Hel" },
      { type: "text", text: "lo" },
      { type: "done", thread },
    ]
      .map((e) => `data: ${JSON.stringify(e)}\n\n`)
      .join(": waiting\n\n");
    let workspace: string | null = null;
    server.use(
      http.post(api("/ask"), ({ request }) => {
        workspace = request.headers.get("X-Kohda-Workspace");
        return new HttpResponse(body, { headers: { "Content-Type": "text/event-stream" } });
      }),
    );
    const seen: string[] = [];
    const result = await streamAnswer("/ask", { text: "hi" }, { "X-Kohda-Workspace": "wsp_1" }, (l) =>
      seen.push(l.text),
    );
    expect(result).toEqual(thread);
    expect(seen.at(-1)).toBe("Hello");
    expect(workspace).toBe("wsp_1");
  });

  it("turns a refusal into an error with Kohda's message", async () => {
    server.use(
      http.post(api("/ask"), () =>
        HttpResponse.json({ error: { code: "limit", message: "That's all for today." } }, { status: 429 }),
      ),
    );
    await expect(streamAnswer("/ask", {}, {}, () => undefined)).rejects.toMatchObject({
      message: "That's all for today.",
      status: 429,
      code: "limit",
    });
  });
});
