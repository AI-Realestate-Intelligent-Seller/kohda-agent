import { apiErrorFrom, ApiError } from "@/api/errors";
import type { Live, Thread } from "@/api/types";
import { config } from "@/lib/config";

type StreamEvent =
  | { type: "start"; threadId?: string }
  | { type: "text"; text: string }
  | { type: "steps"; steps: string[] }
  | { type: "done"; thread: Thread }
  | { type: "error"; status: number; error: { code?: string; message?: string } };

/** Splits server-sent events into the JSON payloads of their `data:` lines (": waiting" pings are skipped). */
export function parseEvents(buffer: string): { events: StreamEvent[]; rest: string } {
  const chunks = buffer.split("\n\n");
  const rest = chunks.pop() ?? "";
  const events = chunks
    .filter((c) => c.startsWith("data: "))
    .map((c) => JSON.parse(c.slice(6)) as StreamEvent);
  return { events, rest };
}

/**
 * POST to an answer route (/ask, /threads/{id}/confirm) and read the answer as it is written: onLive gets the text and
 * steps so far; the promise ends with the finished thread. Kohda may answer plain JSON (a refusal before it starts).
 */
export async function streamAnswer(
  path: string,
  body: unknown,
  headers: Record<string, string>,
  onLive: (live: Live) => void,
  /** The chat Kohda is answering in, known as soon as it starts (also for a new chat). */
  onStart?: (threadId: string) => void,
): Promise<Thread> {
  const res = await fetch(config.apiUrl + path, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream, application/json",
      ...headers,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.headers.get("content-type")?.includes("text/event-stream")) {
    const data = await res.json().catch(() => null);
    if (!res.ok) throw apiErrorFrom(res.status, data);
    return data as Thread;
  }
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  const live: Live = { text: "", steps: [] };
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    const parsed = parseEvents(buffer + value);
    buffer = parsed.rest;
    for (const e of parsed.events) {
      if (e.type === "done") return e.thread;
      if (e.type === "error") throw apiErrorFrom(e.status, { error: e.error });
      if (e.type === "start" && e.threadId) onStart?.(e.threadId);
      if (e.type === "text") live.text += e.text;
      if (e.type === "steps") live.steps = e.steps;
      onLive({ ...live });
    }
  }
  throw new ApiError("The answer was cut off. Open the chat again in a minute to see it.", 0, "cut_off");
}
