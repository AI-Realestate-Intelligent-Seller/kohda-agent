import { ExternalLink, Eye, Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import type { AppCoding, ChatButton } from "@/api/types";
import { Button } from "@/components/ui/button";
import { MessageButtons } from "@/features/chat/MessageButtons";
import { callApp, inPanel } from "@/lib/panel";
import { cn } from "@/lib/utils";

/*
 * A plan or task on the app's own coding desk (the SpaceMatch Hub's), live under the answer that started it: what the AI
 * is doing, then the plan, then the finished work with its preview. The app's page asks the app, as the person, so this
 * card shows only in the app's chat. Deciding goes through Kohda (Approve asks for Confirm), as if they had typed it.
 */

type Plan = {
  stage: "starting" | "reading" | "writing" | "ready" | "failed";
  note?: string;
  steps?: string[];
  filesRead?: number;
  costCents?: number;
  plan?: string;
  error?: string;
};
type Task = {
  number: number;
  title: string;
  status: "working" | "checking" | "ready" | "attention" | "deploying" | "live" | "rejected";
  note?: string | null;
  summary?: string | null;
  spentCents: number;
  budgetCents: number;
  preview?: { state: "ready" | "none"; note?: string | null };
  pullUrl?: string | null;
  targetRepo?: string | null;
  log?: { text: string }[];
};

const STAGE: Record<Task["status"], string> = {
  working: "Building it…",
  checking: "Built. Running the automatic checks…",
  ready: "Ready. Look it over, then approve.",
  attention: "It stopped and needs you.",
  deploying: "Approved. Going live…",
  live: "Live.",
  rejected: "Rejected. Nothing changed.",
};
const dollars = (cents = 0) => `$${(cents / 100).toFixed(2)}`;
const reply = (label: string, value = label): ChatButton => ({ label, kind: "reply", value });

class AppError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function ask<T>(method: "GET" | "POST", path: string): Promise<T> {
  const r = await callApp({ method, path, ...(method === "POST" ? { body: {} } : {}) });
  let body: unknown = null;
  try {
    body = JSON.parse(r.body ?? "null");
  } catch {
    // said below
  }
  if (r.status < 200 || r.status >= 300 || !body)
    throw new AppError(
      (body as { error?: { message?: string } } | null)?.error?.message ??
        r.error ??
        "The app didn't answer.",
      r.status,
    );
  return body as T;
}

/** Asks the app again every `every(answer)` ms while the tab is looked at; null = that was the last time. */
function useLive<T>(path: string, every: (answer: T) => number | null) {
  const [state, setState] = useState<{ value?: T; error?: string }>({});
  useEffect(() => {
    let stopped = false;
    let timer = 0;
    const again = (ms: number) => void (timer = window.setTimeout(run, ms));
    async function run() {
      if (document.hidden) return again(3000);
      try {
        const value = await ask<T>("GET", path);
        if (stopped) return;
        setState({ value });
        const wait = every(value);
        if (wait !== null) again(wait);
      } catch (e) {
        if (stopped) return;
        setState((was) => ({ ...was, error: (e as Error).message }));
        if (![403, 404, 409].includes((e as AppError).status)) again(15_000);
      }
    }
    void run();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- one loop per plan or task
  }, [path]);
  return state;
}

type Props = { onReply: (text: string) => void; busy: boolean };

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="mt-3 space-y-3 rounded-xl border bg-background p-3.5 text-sm">
      <p className="font-medium">{title}</p>
      {children}
    </section>
  );
}

function Now({ text, step, working }: { text: string; step?: string; working: boolean }) {
  return (
    <div role="status">
      <p className="flex items-center gap-2">
        {working && <Loader2 className="size-4 shrink-0 animate-spin text-primary" aria-hidden />}
        {text}
      </p>
      {working && step && <p className="mt-0.5 truncate pl-6 text-xs text-muted-foreground">{step}</p>}
    </div>
  );
}

function More({ title, open, children }: { title: string; open?: boolean; children: React.ReactNode }) {
  return (
    <details open={open}>
      <summary className="cursor-pointer text-xs font-medium text-muted-foreground hover:text-foreground">
        {title}
      </summary>
      <div className="mt-1.5 max-h-64 overflow-y-auto rounded-md bg-muted p-3 whitespace-pre-wrap">
        {children}
      </div>
    </details>
  );
}

function PlanCard({ work, onReply, busy }: Props & { work: Extract<AppCoding, { kind: "plan" }> }) {
  const { value: p, error } = useLive<Plan>(
    `/coding/plans/${encodeURIComponent(work.session)}?file=${encodeURIComponent(work.file)}`,
    (v) => (v.stage === "ready" || v.stage === "failed" ? null : 4000),
  );
  const title = work.title ? `Plan: ${work.title}` : "Plan";
  if (!p)
    return (
      <Card title={title}>
        <Now
          working={!error}
          text={
            /already became a task/i.test(error ?? "") ? "This plan became a task." : (error ?? "Loading…")
          }
        />
      </Card>
    );
  const working = p.stage !== "ready" && p.stage !== "failed";
  return (
    <Card title={title}>
      <Now
        working={working}
        text={
          p.stage === "ready"
            ? "The plan is ready. Build it?"
            : p.stage === "failed"
              ? (p.error ?? "Planning stopped.")
              : p.stage === "writing"
                ? "Writing the plan…"
                : `Reading the code…${p.filesRead ? ` (${p.filesRead} files)` : ""}`
        }
        step={p.steps?.at(-1)}
      />
      {p.stage === "ready" && p.plan && (
        <More title="The plan" open>
          {p.plan}
        </More>
      )}
      <p className="text-xs text-muted-foreground">
        {work.repo ? `${work.repo} · ` : ""}
        {dollars(p.costCents)} so far · nothing changes until it's built and approved
      </p>
      {!working && (
        <MessageButtons
          buttons={
            p.stage === "ready"
              ? [
                  reply("Build it"),
                  { label: "Change the plan", kind: "ask", value: "What should be different in the plan?" },
                ]
              : [reply("Plan it again")]
          }
          onReply={onReply}
          disabled={busy}
        />
      )}
    </Card>
  );
}

function OpenPreview({ id }: { id: string }) {
  const [opening, setOpening] = useState(false);
  const open = async () => {
    const tab = window.open("", "_blank"); // now, while the click counts: browsers block one that opens later
    setOpening(true);
    try {
      const { url } = await ask<{ url: string }>("POST", `/coding/tasks/${encodeURIComponent(id)}/preview`);
      if (!/^https?:\/\//.test(url)) throw new Error("The app sent no link.");
      if (tab) {
        tab.opener = null;
        tab.location.href = url;
      } else toast.error("Your browser blocked the new tab. Allow pop-ups for this site, then try again.");
    } catch (e) {
      tab?.close();
      toast.error((e as Error).message);
    } finally {
      setOpening(false);
    }
  };
  return (
    <Button size="sm" disabled={opening} onClick={open}>
      {opening ? <Loader2 className="size-4 animate-spin" /> : <Eye className="size-4" />} Open preview
    </Button>
  );
}

function TaskCard({ work, onReply, busy }: Props & { work: Extract<AppCoding, { kind: "task" }> }) {
  const { value: t, error } = useLive<Task>(`/coding/tasks/${encodeURIComponent(work.id)}`, (v) =>
    ["working", "checking", "deploying"].includes(v.status)
      ? 6000
      : v.status === "ready" || v.status === "attention"
        ? 30_000
        : null,
  );
  const number = t?.number ?? work.number;
  const title = `${number ? `#${number} ` : ""}${t?.title ?? work.title}`;
  if (!t)
    return (
      <Card title={title}>
        <Now working={!error} text={error ?? "Loading the task…"} />
      </Card>
    );
  const working = ["working", "checking", "deploying"].includes(t.status);
  const ready = t.status === "ready";
  return (
    <Card title={title}>
      <Now
        working={working}
        text={t.targetRepo && t.status === "live" ? "Merged." : STAGE[t.status]}
        step={t.log?.at(-1)?.text}
      />
      {t.status === "attention" && t.note && <p className={cn("text-destructive")}>{t.note}</p>}
      {ready && t.summary && (
        <More title="What changed" open>
          {t.summary}
        </More>
      )}
      {ready && (
        <div className="flex flex-wrap items-center gap-2">
          {t.preview?.state === "ready" ? (
            <>
              <OpenPreview id={work.id} />
              <span className="text-xs text-muted-foreground">No sign-in. The link works for one hour.</span>
            </>
          ) : (
            <span className="text-muted-foreground">
              No preview{t.preview?.note ? `: ${t.preview.note}` : " for this one."}
            </span>
          )}
          {t.pullUrl?.startsWith("https://github.com/") && (
            <Button asChild size="sm" variant="outline">
              <a href={t.pullUrl} target="_blank" rel="noreferrer">
                <ExternalLink className="size-4" /> Open pull request
              </a>
            </Button>
          )}
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        {t.targetRepo ? `${t.targetRepo} · ` : ""}
        {dollars(t.spentCents)} of {dollars(t.budgetCents)} used
      </p>
      {ready && (
        <MessageButtons
          buttons={[
            reply("Approve", `Approve task #${t.number}`),
            { label: `Ask for changes to #${t.number}`, kind: "ask", value: "What should be different?" },
            reply("Reject", `Reject task #${t.number}`),
          ]}
          onReply={onReply}
          disabled={busy}
        />
      )}
      {t.status === "attention" && (
        <MessageButtons
          buttons={[reply("What does it need?", `What does task #${t.number} need from me?`)]}
          onReply={onReply}
          disabled={busy}
        />
      )}
    </Card>
  );
}

export function AppCodingCard({ work, ...props }: Props & { work: AppCoding }) {
  if (!inPanel()) return null; // only the app's page can ask the app
  return work.kind === "plan" ? <PlanCard work={work} {...props} /> : <TaskCard work={work} {...props} />;
}
