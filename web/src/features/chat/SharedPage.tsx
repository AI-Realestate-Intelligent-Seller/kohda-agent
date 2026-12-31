import { Download, Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";

import { apiErrorFrom, ApiError } from "@/api/errors";
import type { FileRef, Source } from "@/api/types";
import { KohdaFace } from "@/components/kohda/KohdaFace";
import { Button } from "@/components/ui/button";
import { Markdown } from "@/features/chat/Markdown";
import { FileIcon } from "@/features/files/FileIcon";
import { config } from "@/lib/config";

type MadeFile = Required<FileRef>;
type SharedMessage =
  | { role: "user"; text: string; files: FileRef[] }
  | { role: "assistant"; text: string; sources: Source[]; images: MadeFile[]; files: MadeFile[] };
type Shared = { title: string; sharedAt: string; messages: SharedMessage[] };

/** What a chat's share link opens: a read-only copy, without the rest of the app. */
export function SharedPage() {
  const { shareId = "" } = useParams();
  const [chat, setChat] = useState<Shared>();
  const [failed, setFailed] = useState<ApiError>();
  const base = `${config.apiUrl}/shared/${encodeURIComponent(shareId)}`;

  useEffect(() => {
    const abort = new AbortController();
    fetch(base, { credentials: "include", signal: abort.signal })
      .then(async (res) => {
        const body: unknown = await res.json().catch(() => null);
        if (!res.ok) throw apiErrorFrom(res.status, body);
        setChat(body as Shared);
      })
      .catch((e: unknown) => {
        if (!abort.signal.aborted)
          setFailed(
            e instanceof ApiError ? e : new ApiError("Couldn't reach Kohda. Please try again.", 0, "network"),
          );
      });
    return () => abort.abort();
  }, [base]);

  const file = (id: string, download = false) =>
    `${base}/files/${encodeURIComponent(id)}/content${download ? "?download=1" : ""}`;

  return (
    <div className="flex h-dvh flex-col bg-background text-foreground">
      <meta name="robots" content="noindex, nofollow" />
      <title>{chat ? `${chat.title} · Kohda` : "Shared chat · Kohda"}</title>
      <header className="flex h-14 shrink-0 items-center gap-3 border-b px-4">
        <span
          className="grid size-8 place-items-center rounded-full bg-primary/10 text-[0.85rem]"
          aria-hidden
        >
          <KohdaFace />
        </span>
        <div className="min-w-0">
          <h1 className="truncate text-sm font-medium">{chat?.title ?? "Shared chat"}</h1>
          {chat && (
            <p className="text-xs text-muted-foreground">
              A copy of a chat with Kohda, shared {new Date(chat.sharedAt).toLocaleDateString()}
            </p>
          )}
        </div>
      </header>
      <main className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl space-y-6 px-4 py-8">
          {failed ? (
            <div className="py-16 text-center">
              <p className="text-sm text-muted-foreground" role="alert">
                {failed.message}
              </p>
              {failed.status === 401 && (
                <Button asChild className="mt-4">
                  <Link to={`/sign-in?${new URLSearchParams({ next: `/share/${shareId}` })}`}>Sign in</Link>
                </Button>
              )}
            </div>
          ) : !chat ? (
            <Loader2 className="mx-auto mt-16 size-6 animate-spin" aria-label="Opening the chat" />
          ) : (
            chat.messages.map((m, i) =>
              m.role === "user" ? (
                <div key={i} className="flex flex-col items-end gap-1.5">
                  {m.files.map((f, n) => (
                    <span
                      key={n}
                      className="flex max-w-[85%] items-center gap-2 rounded-lg border bg-card px-2.5 py-1.5 text-xs"
                    >
                      <FileIcon
                        mimeType={f.mimeType}
                        name={f.name}
                        className="size-3.5 text-muted-foreground"
                      />
                      <span className="truncate">{f.name}</span>
                    </span>
                  ))}
                  <div
                    dir="auto"
                    className="max-w-[85%] rounded-2xl rounded-br-md bg-secondary px-4 py-2.5 text-[0.95rem] leading-relaxed break-words whitespace-pre-wrap text-secondary-foreground"
                  >
                    {m.text}
                  </div>
                </div>
              ) : (
                <div
                  key={i}
                  dir="auto"
                  className="rounded-2xl border bg-card px-4 py-3 text-[0.95rem] shadow-xs"
                >
                  <Markdown text={m.text} />
                  {m.images.map((f) => (
                    <img
                      key={f.id}
                      src={file(f.id)}
                      alt={f.name}
                      loading="lazy"
                      className="mt-3 max-h-96 max-w-full rounded-xl border object-contain"
                    />
                  ))}
                  {!!m.files.length && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {m.files.map((f) => (
                        <Button key={f.id} asChild variant="outline" size="sm" className="max-w-full">
                          <a href={file(f.id, true)}>
                            <Download className="size-3.5" aria-hidden />
                            <span className="truncate">{f.name}</span>
                          </a>
                        </Button>
                      ))}
                    </div>
                  )}
                  {!!m.sources.length && (
                    <div className="mt-3 flex flex-wrap gap-1.5">
                      {m.sources.map((s) => (
                        <a
                          key={s.url}
                          href={s.url}
                          target="_blank"
                          rel="noreferrer noopener"
                          className="max-w-64 truncate rounded-full bg-muted px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground"
                        >
                          {s.title}
                        </a>
                      ))}
                    </div>
                  )}
                </div>
              ),
            )
          )}
        </div>
      </main>
    </div>
  );
}
