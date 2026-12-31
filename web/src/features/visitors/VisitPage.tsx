import { ArrowUp, Loader2 } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router";

import { apiErrorFrom } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Markdown } from "@/features/chat/Markdown";
import { PanelBar } from "@/features/panel/PanelBar";
import { config } from "@/lib/config";
import { showColours } from "@/lib/panel";
import type { AppColours } from "@/lib/panelColours";

type Draft = { name: string; email: string; message: string };
type Chat = {
  chat: string | null;
  messages: { role: "visitor" | "kohda"; text: string }[];
  draft: Draft | null;
  sent: boolean;
};
type Opened = Chat & { name: string; colours: AppColours | null; contactUrl: string };

/** Kept in the visitor's browser, so the chat is still there on the next page. Without storage it lasts for this page. */
function keep(key: string, value?: string | null): string | null {
  try {
    if (value) localStorage.setItem(key, value);
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function newVisitor(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join(
    "",
  );
}

/**
 * /visit/:publicId — Kohda on a public website, in an iframe from its script tag (data-visitors). Nobody signs in. It
 * talks only to /visit/* on Kohda's API: apart from the normal chat, with no session.
 */
export function VisitPage() {
  const { publicId = "" } = useParams();
  const [query] = useSearchParams();
  const pass = query.get("pass"); // on Kohda's own pages: the project's page (without the bar) and a preview
  const topLevel = window.self === window.top;
  const [site, setSite] = useState<{ origin: string; name: string; contactUrl: string } | null>(null);
  const [chat, setChat] = useState<Chat>({ chat: null, messages: [], draft: null, sent: false });
  const [text, setText] = useState("");
  const [asking, setAsking] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(
    topLevel ? "This chat opens on a website, from its Kohda script tag." : null,
  );
  const [visitor] = useState(() => {
    const key = `kohda-visitor:${publicId}`;
    return keep(key) ?? keep(key, newVisitor()) ?? newVisitor();
  });
  const end = useRef<HTMLDivElement>(null);
  const chatKey = `kohda-visit:${publicId}`;

  const post = async <T,>(what: string, body: object): Promise<T> => {
    const res = await fetch(`${config.apiUrl}/visit/${encodeURIComponent(publicId)}/${what}`, {
      method: "POST",
      credentials: "omit",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ visitor, ...(pass ? { pass } : {}), ...body }),
    });
    const got = (await res.json().catch(() => null)) as T | null;
    if (!res.ok || !got) throw apiErrorFrom(res.status, got);
    return got;
  };
  const opening = useRef(post);

  useEffect(() => {
    if (topLevel) return;
    let done = false;
    const start = async (origin: string) => {
      if (done) return;
      done = true;
      try {
        const got = await opening.current<Opened>("open", { origin, chat: keep(chatKey) ?? undefined });
        showColours(got.colours);
        setSite({ origin, name: got.name, contactUrl: got.contactUrl });
        setChat(got);
      } catch (e) {
        setProblem(e instanceof Error ? e.message : "The chat couldn't open.");
      }
    };
    if (pass) {
      void start(window.location.origin);
      return;
    }
    const onMessage = (event: MessageEvent) => {
      if (event.source === window.parent && (event.data as { type?: string })?.type === "kohda:hello")
        void start(event.origin);
    };
    window.addEventListener("message", onMessage);
    window.parent.postMessage({ type: "kohda:ready" }, "*"); // carries nothing: the browser tells us which website answers
    return () => window.removeEventListener("message", onMessage);
  }, [topLevel, chatKey, pass]);

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [chat, asking, problem]);

  const ask = async (e?: FormEvent) => {
    e?.preventDefault();
    const words = text.trim();
    if (!words || !site || asking) return;
    setAsking(words);
    setText("");
    setProblem(null);
    try {
      const got = await post<Chat>("ask", {
        origin: site.origin,
        chat: chat.chat ?? undefined,
        text: words,
      });
      keep(chatKey, got.chat);
      setChat(got);
    } catch (e) {
      setText(words);
      setProblem(e instanceof Error ? e.message : "I couldn't answer just now.");
    } finally {
      setAsking(null);
    }
  };

  return (
    <div className="flex h-full flex-col bg-background text-foreground">
      {!topLevel && !query.has("bare") && <PanelBar title={site?.name ?? "Chat"} />}
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4 text-sm" aria-live="polite">
        {site && (
          <div className="rounded-xl border bg-card px-4 py-3" dir="auto">
            Hi! Ask me anything about {site.name}. You can write in your own language.
          </div>
        )}
        {chat.messages.map((m, i) => (
          <Bubble key={i} mine={m.role === "visitor"} text={m.text} />
        ))}
        {chat.draft && chat.chat && site && !asking && (
          <MessageForm
            key={chat.messages.length}
            draft={chat.draft}
            onSend={async (d) =>
              setChat(await post<Chat>("send", { origin: site.origin, chat: chat.chat, ...d }))
            }
            onClose={() => setChat({ ...chat, draft: null })}
          />
        )}
        {chat.sent && (
          <p role="status" className="text-center text-muted-foreground">
            Sent. The team will get back to you by email.
          </p>
        )}
        {asking && <Bubble mine text={asking} />}
        {asking && (
          <p role="status" className="flex items-center gap-2 text-muted-foreground">
            <Loader2 className="size-4 animate-spin" aria-hidden /> Thinking
          </p>
        )}
        {problem && (
          <div role="alert" className="rounded-xl border px-4 py-3">
            {problem}{" "}
            {site?.contactUrl && (
              <a className="underline" href={site.contactUrl} target="_blank" rel="noreferrer">
                Contact page
              </a>
            )}
          </div>
        )}
        <div ref={end} />
      </div>
      {site && (
        <form onSubmit={ask} className="border-t p-3">
          <div className="flex items-end gap-2">
            <Textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) void ask(e);
              }}
              rows={1}
              maxLength={1000}
              dir="auto"
              aria-label="Your question"
              placeholder="Type your question"
              className="max-h-32 min-h-10 resize-none"
            />
            <Button type="submit" size="icon" disabled={!text.trim() || !!asking} aria-label="Send">
              <ArrowUp className="size-4" />
            </Button>
          </div>
          <p className="mt-2 text-center text-xs text-muted-foreground">
            This is an AI assistant and can make mistakes. Don't share private or medical details.
          </p>
        </form>
      )}
    </div>
  );
}

function Bubble({ mine, text }: { mine?: boolean; text: string }) {
  return (
    <div className={mine ? "flex justify-end" : ""}>
      <div
        dir="auto"
        className={
          mine
            ? "max-w-[85%] rounded-xl bg-muted px-4 py-2.5 break-words whitespace-pre-wrap"
            : "rounded-xl border bg-card px-4 py-3 break-words"
        }
      >
        {mine ? text : <Markdown text={text} />}
      </div>
    </div>
  );
}

/** What the visitor told the chat, to check and change. Only this button sends it. */
function MessageForm({
  draft,
  onSend,
  onClose,
}: {
  draft: Draft;
  onSend: (d: Draft) => Promise<void>;
  onClose: () => void;
}) {
  const [d, setD] = useState(draft);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      await onSend(d);
    } catch (err) {
      setProblem(err instanceof Error ? err.message : "It couldn't be sent. Try again.");
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit} className="space-y-3 rounded-xl border p-4" aria-label="Send the team a message">
      <p className="font-medium">Send the team a message</p>
      <div className="space-y-1">
        <Label htmlFor="visitor-name">Name</Label>
        <Input
          id="visitor-name"
          value={d.name}
          onChange={(e) => setD({ ...d, name: e.target.value })}
          required
          maxLength={100}
          autoComplete="name"
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor="visitor-email">Email</Label>
        <Input
          id="visitor-email"
          type="email"
          value={d.email}
          onChange={(e) => setD({ ...d, email: e.target.value })}
          required
          maxLength={200}
          autoComplete="email"
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor="visitor-message">Message</Label>
        <Textarea
          id="visitor-message"
          value={d.message}
          onChange={(e) => setD({ ...d, message: e.target.value })}
          required
          minLength={5}
          maxLength={3000}
          rows={4}
          dir="auto"
        />
      </div>
      {problem && (
        <p role="alert" className="text-destructive">
          {problem}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy}>
          {busy && <Loader2 className="size-4 animate-spin" />} Send message
        </Button>
        <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={onClose}>
          Not now
        </Button>
      </div>
    </form>
  );
}
