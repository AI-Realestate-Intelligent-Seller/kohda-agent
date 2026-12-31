import { ArrowUp, AudioLines, Loader2, Mic, Paperclip, Square, Volume2, VolumeX } from "lucide-react";
import { type FormEvent, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useParams, useSearchParams } from "react-router";

import { apiErrorFrom } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Markdown } from "@/features/chat/Markdown";
import { AttachmentTray } from "@/features/files/AttachmentTray";
import { PanelBar } from "@/features/panel/PanelBar";
import { useHello } from "@/features/visitors/useHello";
import { ACCEPT, type SentFile, useVisitorFiles } from "@/features/visitors/visitorFiles";
import { VisitorVoice } from "@/features/visitors/VisitorVoice";
import { LanguagePicker } from "@/features/voice/LanguagePicker";
import type { VoiceService, VoiceStatus } from "@/features/voice/voiceApi";
import { useVoiceInput } from "@/hooks/useVoiceInput";
import { config } from "@/lib/config";
import {
  panelView,
  setVisitedSite,
  showColours,
  tellPage,
  visitedPage,
  watchPanel,
  welcomeSeen,
} from "@/lib/panel";
import type { AppColours } from "@/lib/panelColours";

/** What Kohda says first, in the website's language, and things to ask. */
type Welcome = { text: string; topics: { label: string; ask: string }[] };
type Draft = { name: string; email: string; message: string };
type Chat = {
  chat: string | null;
  messages: { role: "visitor" | "kohda"; text: string; files?: string[] }[];
  draft: Draft | null;
  sent: boolean;
};
type Opened = Chat & {
  name: string;
  colours: AppColours | null;
  contactUrl: string;
  voice?: VoiceStatus;
  welcome?: Welcome;
  home?: string;
};

const FILES_ONLY = "Please take a look at the attached files.";
const MAX_TEXT = 1000;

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
  const bare = query.has("bare");
  const topLevel = window.self === window.top;
  const view = useSyncExternalStore(watchPanel, panelView);
  const [site, setSite] = useState<{
    origin: string;
    name: string;
    contactUrl: string;
    voice: VoiceStatus;
    welcome?: Welcome;
  } | null>(null);
  const [chat, setChat] = useState<Chat>({ chat: null, messages: [], draft: null, sent: false });
  const [text, setText] = useState("");
  const [asking, setAsking] = useState<{ text: string; files: string[] } | null>(null);
  const [talking, setTalking] = useState(false);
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
  const picker = useRef<HTMLInputElement>(null);
  const files = useVisitorFiles(setProblem);
  const chatId = useRef<string | null>(null); // the latest, also for a voice turn that began before the chat did
  const service = useMemo<VoiceService>(() => {
    const call = async (what: string, init: RequestInit) => {
      const res = await fetch(`${config.apiUrl}/visit/${encodeURIComponent(publicId)}/${what}`, {
        method: "POST",
        credentials: "omit",
        ...init,
      });
      if (!res.ok) throw apiErrorFrom(res.status, await res.json().catch(() => null));
      return res;
    };
    const who = { origin: site?.origin ?? "", visitor, ...(pass ? { pass } : {}) };
    return {
      status: site?.voice ?? NO_VOICE,
      transcribe: async (wav, language, signal) => {
        const body = new FormData();
        for (const [k, v] of Object.entries({ ...who, language })) body.append(k, v);
        body.append("audio", wav, "speech.wav");
        return ((await (await call("transcribe", { body, signal })).json()) as { text: string }).text;
      },
      speak: async (signal) =>
        (
          await call("speak", {
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...who, chat: chatId.current }),
            signal,
          })
        ).blob(),
    };
  }, [publicId, site, visitor, pass]);
  const greetingService = useMemo<VoiceService>(() => {
    let sound: Promise<Blob> | null = null; // asked for once: a second try, after a click, plays at once
    return {
      ...service,
      speak: () =>
        (sound ??= fetch(`${config.apiUrl}/visit/${encodeURIComponent(publicId)}/hello`, {
          method: "POST",
          credentials: "omit",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ origin: site?.origin ?? "", visitor, ...(pass ? { pass } : {}) }),
        }).then(async (res) => {
          if (!res.ok) throw apiErrorFrom(res.status, await res.json().catch(() => null));
          return res.blob();
        })),
    };
  }, [service, publicId, site, visitor, pass]);
  const greeting =
    site?.welcome?.text ??
    `Hi! Ask me anything about ${site?.name ?? "this website"}. You can write in your own language.`;
  const hello = useHello(greetingService, greeting);
  const mic = useVoiceInput({
    service,
    onText: (said) =>
      said && setText((t) => `${t}${t && !/\s$/.test(t) ? " " : ""}${said}`.slice(0, MAX_TEXT)),
  });
  const recording = mic.state === "recording";
  const writing = mic.state === "transcribing";

  useEffect(() => {
    if (topLevel) return;
    let done = false;
    const start = async (origin: string) => {
      if (done) return;
      done = true;
      try {
        const got = await opening.current<Opened>("open", { origin, chat: keep(chatKey) ?? undefined });
        showColours(got.colours);
        setSite({
          origin,
          name: got.name,
          contactUrl: got.contactUrl,
          voice: got.voice ?? NO_VOICE,
          welcome: got.welcome,
        });
        setVisitedSite({ origin, home: got.home ?? "", stays: !bare });
        chatId.current = got.chat;
        setChat(got);
      } catch (e) {
        setProblem(e instanceof Error ? e.message : "The chat couldn't open.");
        tellPage({ type: "kohda:failed" }); // one that opened by itself goes away again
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
  }, [topLevel, chatKey, pass, bare]);

  const greeted = useRef(false);
  const sayHello = hello.start;
  // the greeting is on the screen: the website's page can show the chat it opened by itself
  useEffect(() => {
    if (!site || !welcomeSeen() || greeted.current) return;
    greeted.current = true;
    sayHello();
  }, [site, view?.welcome, sayHello]);

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [chat, asking, problem]);

  const ready =
    (!!text.trim() || !!files.files.length) && !asking && !files.reading && !recording && !writing;

  /** One question. Null when it failed: `problem` says why. */
  const put = async (words: string, sent: SentFile[] = []): Promise<Chat | null> => {
    if (!site) return null;
    setAsking({ text: words, files: sent.map((f) => f.name) });
    setProblem(null);
    hello.stop();
    tellPage({ type: "kohda:engaged" });
    try {
      const page = await visitedPage();
      const got = await post<Chat>("ask", {
        origin: site.origin,
        chat: chatId.current ?? undefined,
        text: words.slice(0, MAX_TEXT),
        ...(sent.length ? { files: sent } : {}),
        ...(page ? { page } : {}),
      });
      keep(chatKey, got.chat);
      chatId.current = got.chat;
      setChat(got);
      return got;
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "I couldn't answer just now.");
      return null;
    } finally {
      setAsking(null);
    }
  };
  const ask = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!ready) return;
    const words = text.trim();
    setText("");
    const done = await put(
      words || FILES_ONLY,
      files.files.map((f) => f.sent),
    );
    if (done) files.clear();
    else setText(words);
  };

  return (
    <div className="relative flex h-full flex-col bg-background text-foreground">
      {!topLevel && !bare && <PanelBar title={site?.name ?? "Chat"} />}
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4 text-sm" aria-live="polite">
        {site && (
          <div className="rounded-xl border bg-card px-4 py-3" dir="auto">
            {greeting}
            {hello.available && !bare && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="mt-1 -ml-2 flex h-7 px-2 text-xs text-muted-foreground"
                onClick={(e) => {
                  e.stopPropagation();
                  if (hello.saying) hello.stop();
                  else hello.say();
                }}
              >
                {hello.saying ? <VolumeX className="size-3.5" /> : <Volume2 className="size-3.5" />}
                {hello.saying ? "Stop" : "Hear it"}
              </Button>
            )}
          </div>
        )}
        {!!site?.welcome?.topics.length && !chat.messages.length && !asking && (
          <ul className="flex flex-wrap gap-2" aria-label="Things to ask" dir="auto">
            {site.welcome.topics.map((t) => (
              <li key={t.label}>
                <button
                  type="button"
                  onClick={() => void put(t.ask)}
                  className="rounded-full border border-primary/40 px-3 py-1.5 text-left font-medium text-primary transition-colors hover:bg-primary/10 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                >
                  {t.label}
                </button>
              </li>
            ))}
          </ul>
        )}
        {chat.messages.map((m, i) => (
          <Bubble key={i} mine={m.role === "visitor"} text={m.text} files={m.files} />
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
        {asking && <Bubble mine text={asking.text} files={asking.files} />}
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
        <form
          onSubmit={ask}
          onDragOver={(e) => e.dataTransfer.types.includes("Files") && e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            void files.add(e.dataTransfer.files);
          }}
          className="border-t p-3"
        >
          <AttachmentTray files={files.files} onRemove={files.remove} className="pb-2" />
          <div className="flex items-end gap-2">
            <Textarea
              value={recording && mic.interim ? `${text} ${mic.interim}`.trim() : text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) void ask(e);
              }}
              onFocus={() => tellPage({ type: "kohda:engaged" })}
              onPaste={(e) => {
                if (!e.clipboardData.files.length) return;
                e.preventDefault();
                void files.add(e.clipboardData.files);
              }}
              readOnly={recording || writing}
              rows={1}
              maxLength={MAX_TEXT}
              dir="auto"
              aria-label="Your question"
              placeholder={
                writing
                  ? "Writing out what you said…"
                  : recording
                    ? "Listening… press stop when you're done"
                    : "Type your question"
              }
              className="max-h-32 min-h-10 resize-none"
            />
            <Button type="submit" size="icon" disabled={!ready} aria-label="Send">
              <ArrowUp className="size-4" />
            </Button>
          </div>
          {mic.error && (
            <p role="alert" className="mt-1 text-xs text-destructive">
              {mic.error}
            </p>
          )}
          <div className="mt-1 flex items-center gap-1">
            <input
              ref={picker}
              type="file"
              accept={ACCEPT}
              multiple
              hidden
              aria-label="Files"
              onChange={(e) => {
                if (e.target.files) void files.add(Array.from(e.target.files));
                e.target.value = "";
              }}
            />
            <Tool
              label="Attach files"
              disabled={!!asking || files.reading}
              onClick={() => picker.current?.click()}
            >
              {files.reading ? <Loader2 className="size-4 animate-spin" /> : <Paperclip className="size-4" />}
            </Tool>
            {mic.supported && (
              <>
                <Tool
                  label={writing ? "Writing it out" : recording ? "Stop and write it out" : "Dictate"}
                  disabled={!!asking || writing}
                  pressed={recording}
                  onClick={() => {
                    hello.stop();
                    if (recording) mic.stop();
                    else mic.start();
                  }}
                >
                  {writing ? (
                    <Loader2 className="size-4 animate-spin" />
                  ) : recording ? (
                    <Square className="size-3.5 fill-current" />
                  ) : (
                    <Mic className="size-4" />
                  )}
                </Tool>
                <LanguagePicker disabled={!!asking || recording || writing} />
                <span className="ml-auto" />
                <Tool
                  label="Voice chat"
                  disabled={!!asking || recording || writing}
                  onClick={() => {
                    hello.stop();
                    setTalking(true);
                  }}
                >
                  <AudioLines className="size-4" />
                </Tool>
              </>
            )}
          </div>
          <p className="mt-2 text-center text-xs text-muted-foreground">
            This is an AI assistant and can make mistakes. Don't share private or medical details.
          </p>
        </form>
      )}
      {talking && site && (
        <VisitorVoice
          service={service}
          onAsk={async (words) => {
            const got = await put(words);
            return { said: got?.messages.at(-1)?.text ?? "", end: !!got?.draft };
          }}
          onClose={() => setTalking(false)}
        />
      )}
    </div>
  );
}

const NO_VOICE: VoiceStatus = { transcribe: false, speak: false };

function Tool({
  label,
  pressed,
  ...props
}: React.ComponentProps<typeof Button> & { label: string; pressed?: boolean }) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      aria-label={label}
      title={label}
      aria-pressed={pressed}
      className={pressed ? "size-9 bg-destructive/10 text-destructive hover:bg-destructive/15" : "size-9"}
      {...props}
    />
  );
}

function Bubble({ mine, text, files }: { mine?: boolean; text: string; files?: string[] }) {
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
        {!!files?.length && (
          <p className="mb-1 flex items-center gap-1.5 text-xs text-muted-foreground">
            <Paperclip className="size-3 shrink-0" aria-hidden />
            <span className="min-w-0 truncate">{files.join(", ")}</span>
          </p>
        )}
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
