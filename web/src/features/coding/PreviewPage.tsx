import { Check, Link2, Loader2 } from "lucide-react";
import { type MouseEvent as ReactMouseEvent, useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router";

import { ApiError, apiErrorFrom } from "@/api/errors";
import { KohdaFace } from "@/components/kohda/KohdaFace";
import { Button } from "@/components/ui/button";
import { config } from "@/lib/config";

type Page = {
  file: string;
  path: string;
  title: string;
  /** Drawn with made-up answers instead of the app's own data. */
  sample?: boolean;
  /** The chat button on this page. visitors: it can be tried here. panel: it needs the app's own sign-in. */
  chat: { kind: "visitors" | "panel"; id: string; offset?: number } | null;
};
type Preview = {
  name: string;
  title: string;
  expiresAt: string | null;
  pages: Page[];
  chatPass: string | null;
};
type PanelApi = {
  navigate?: (path: string) => void;
  page?: () => string;
  offset?: (px: number) => void;
  remove?: () => void;
};
const panel = window as unknown as { KohdaPanel?: PanelApi };

const LOW = 20; // the chat button's usual distance from the bottom
// the drawn page is only looked at: links are followed by this page, and nothing can be typed or pressed
const STILL =
  "input,textarea,select,button,video,audio,[contenteditable]{pointer-events:none!important}a{cursor:pointer}";

async function get(url: string, signal?: AbortSignal): Promise<Response> {
  const res = await fetch(url, { credentials: "omit", signal });
  if (!res.ok) throw apiErrorFrom(res.status, await res.json().catch(() => null));
  return res;
}

const pathOf = (path: string) => path.split(/[?#]/)[0]?.replace(/\/+$/, "") || "/";

/**
 * /preview/:token: finished work before it is approved, for anyone with the link. No sign-in. The pages are pictures of
 * the real ones (HTML and styles, no scripts), so nothing in them runs, saves or changes anything.
 */
export function PreviewPage() {
  const { token = "" } = useParams();
  const base = `${new URL(config.apiUrl, window.location.origin).href}/preview/${encodeURIComponent(token)}`;
  const [preview, setPreview] = useState<Preview>();
  const [at, setAt] = useState(0);
  const [html, setHtml] = useState<{ file: string; text: string }>();
  const [failed, setFailed] = useState<string>();
  const [now, setNow] = useState(() => Date.now());
  const [copied, setCopied] = useState(false);
  const hash = useRef("");
  const frame = useRef<HTMLIFrameElement>(null);

  const fail = useCallback((e: unknown) => {
    if (e instanceof DOMException && e.name === "AbortError") return;
    setFailed(e instanceof ApiError ? e.message : "Couldn't reach Kohda. Please try again.");
  }, []);

  useEffect(() => {
    const abort = new AbortController();
    const load = () =>
      get(base, abort.signal)
        .then((r) => r.json())
        .then((got) => setPreview((was) => was ?? (got as Preview)))
        .catch(fail);
    void load();
    // approved meanwhile, or the hour is over: say so when they come back to this tab
    const back = () => document.visibilityState === "visible" && void load();
    document.addEventListener("visibilitychange", back);
    const clock = setInterval(() => setNow(Date.now()), 15_000);
    return () => {
      abort.abort();
      document.removeEventListener("visibilitychange", back);
      clearInterval(clock);
    };
  }, [base, fail]);

  const page = preview?.pages[at];
  const file = page?.file;
  useEffect(() => {
    if (!file) return;
    const abort = new AbortController();
    get(`${base}/${file}`, abort.signal)
      .then((r) => r.text())
      .then((text) => setHtml({ file, text }))
      .catch(fail);
    return () => abort.abort();
  }, [base, file, fail]);

  const left = preview?.expiresAt
    ? Math.min(60, Math.ceil((Date.parse(preview.expiresAt) - now) / 60_000))
    : null;
  const over =
    failed ?? (left !== null && left <= 0 ? "This preview has ended. Open it again from Kohda." : null);

  const pages = preview?.pages;
  const go = useCallback(
    (address: string) => {
      const to = pages?.findIndex((p) => pathOf(p.path) === pathOf(address)) ?? -1;
      if (to < 0) return;
      hash.current = address.split("#")[1] ?? "";
      setAt(to);
    },
    [pages],
  );

  const scrollTo = (id: string) => {
    if (id) frame.current?.contentDocument?.getElementById(decodeURIComponent(id))?.scrollIntoView();
  };
  // its scripts are off, so this page listens to its clicks
  const onLoad = () => {
    const doc = frame.current?.contentDocument;
    if (!doc) return;
    doc.addEventListener("click", (e) => {
      const link = (e.target as Element | null)?.closest?.("a,area");
      if (!link) return;
      e.preventDefault();
      const href = link.getAttribute("data-kohda-href") ?? "";
      if (!href.startsWith("/") && !href.startsWith("#")) return; // another website
      const same = href.startsWith("#") || pathOf(href) === pathOf(page?.path ?? "/");
      if (same) scrollTo(href.split("#")[1] ?? "");
      else go(href);
    });
    scrollTo(hash.current);
    hash.current = "";
  };

  // the website's own chat, working: the same script the website will load
  const chat = page?.chat ?? null;
  const chatId = !over && chat?.kind === "visitors" && preview?.chatPass ? chat.id : null;
  const pass = preview?.chatPass;
  const low = chat?.offset ?? LOW;
  const here = page?.path ?? "/";
  const wanted = useRef({ go, low, here: "/" });
  useEffect(() => {
    wanted.current = { go, low, here };
    panel.KohdaPanel?.offset?.(low);
  }, [go, low, here]);
  useEffect(() => {
    if (!chatId || !pass) return;
    panel.KohdaPanel = { navigate: (path) => wanted.current.go(path), page: () => wanted.current.here };
    const script = document.createElement("script");
    script.src = `${window.location.origin}/kohda-panel.js`;
    script.dataset.visitors = chatId;
    script.dataset.pass = pass;
    script.onload = () => panel.KohdaPanel?.offset?.(wanted.current.low);
    document.body.appendChild(script);
    return () => {
      script.remove();
      panel.KohdaPanel?.remove?.();
      delete panel.KohdaPanel;
    };
  }, [chatId, pass]);

  const copy = async (e: ReactMouseEvent) => {
    e.preventDefault();
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // the address bar has it too
    }
  };

  const source =
    html &&
    html.file === file &&
    html.text.replace(/<head\b[^>]*>/i, (head) => `${head}<base href="${base}/"><style>${STILL}</style>`);

  return (
    <div className="flex h-dvh flex-col bg-background text-foreground">
      <meta name="robots" content="noindex, nofollow" />
      <title>{preview?.name ? `Preview of ${preview.name}` : "Preview · Kohda"}</title>
      <header className="flex min-h-12 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b px-3 py-1.5 text-sm">
        <span
          className="grid size-7 place-items-center rounded-full bg-primary/10 text-[0.75rem]"
          aria-hidden
        >
          <KohdaFace />
        </span>
        <h1 className="min-w-0 truncate font-medium">{preview?.name || "Preview"}</h1>
        {!over && preview && (
          <>
            <p className="text-xs text-muted-foreground">
              Preview, only to look at{page?.sample && ", with made-up data"}
              {left !== null && ` · ends in ${left} min`}
            </p>
            <div className="ml-auto flex items-center gap-2">
              {preview.pages.length > 1 && (
                <select
                  aria-label="Page"
                  className="h-8 max-w-48 rounded-md border border-input bg-background px-2 text-xs"
                  value={at}
                  onChange={(e) => setAt(Number(e.target.value))}
                >
                  {preview.pages.map((p, i) => (
                    <option key={p.file} value={i}>
                      {p.path === "/" ? "Home" : p.path}
                    </option>
                  ))}
                </select>
              )}
              <Button size="sm" variant="outline" onClick={copy}>
                {copied ? <Check className="size-3.5" /> : <Link2 className="size-3.5" />}
                {copied ? "Copied" : "Copy link"}
              </Button>
            </div>
          </>
        )}
      </header>
      <main className="relative min-h-0 flex-1">
        {over ? (
          <p role="alert" className="mx-auto max-w-md px-4 py-24 text-center text-sm text-muted-foreground">
            {over}
          </p>
        ) : source ? (
          <iframe
            key={file}
            ref={frame}
            title={page?.title || page?.path || "The page"}
            sandbox="allow-same-origin"
            srcDoc={source}
            onLoad={onLoad}
            className="size-full border-0 bg-white"
          />
        ) : (
          <Loader2 className="mx-auto mt-24 size-6 animate-spin" aria-label="Opening the preview" />
        )}
        {!over && source && chat?.kind === "panel" && <PanelPlace low={low} />}
      </main>
    </div>
  );
}

/** Where the app's own chat button will be. It answers only people signed in to the app, so not here. */
function PanelPlace({ low }: { low: number }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="fixed right-8 z-10 flex flex-col items-end gap-2" style={{ bottom: low }}>
      {open && (
        <p role="status" className="max-w-64 rounded-xl border bg-card p-3 text-sm shadow-lg">
          The chat button goes here. It answers once this is approved and in your app, for people signed in
          there.
        </p>
      )}
      <button
        type="button"
        aria-label="About the chat button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="grid size-14 place-items-center rounded-full bg-foreground text-xl text-background shadow-lg"
      >
        <KohdaFace />
      </button>
    </div>
  );
}
