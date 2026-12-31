import { Loader2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { CollapsibleCard } from "@/components/common/CollapsibleCard";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { Installing } from "@/features/panel/AddChatbot";
import { OPEN } from "@/features/panel/panelApi";
import {
  useDeleteVisitorMessageMutation,
  useInstallVisitorsMutation,
  useReadWebsiteMutation,
  useRetryVisitorMessageMutation,
  useSaveVisitorsMutation,
  useVisitorsQuery,
  type VisitorSave,
  type VisitorSite,
} from "@/features/visitors/visitorsApi";

type Props = { workspaceId: string; projectId: string; canManage: boolean };

/** The chat on a public website, start to finish in one place: what Kohda learned, try it, add it, approve it. */
export function WebsiteCard(props: Props) {
  const at = { workspaceId: props.workspaceId, projectId: props.projectId };
  const site = useVisitorsQuery(at, { refetchOnMountOrArgChange: true });
  const data = site.data;
  const reading = !!data && !data.pages.length && !data.pagesError && !!data.origins.length;
  useVisitorsQuery(at, { pollingInterval: 4000, skip: !reading });
  return (
    <CollapsibleCard
      title="Chat for your website"
      hint={!data ? "" : data.enabled ? "Live" : data.install ? "Being added" : "Not on your website yet"}
      defaultOpen
    >
      {site.error ? (
        <p className="text-sm text-destructive">{errorMessage(site.error)}</p>
      ) : data ? (
        <Website {...props} data={data} reading={reading} refetch={site.refetch} />
      ) : (
        <Loader2 className="size-4 animate-spin" aria-label="Loading" />
      )}
    </CollapsibleCard>
  );
}

const count = (n: number) => `${n} page${n === 1 ? "" : "s"}`;

function Website({
  workspaceId,
  projectId,
  canManage,
  data,
  reading,
  refetch,
}: Props & { data: VisitorSite; reading: boolean; refetch: () => unknown }) {
  const at = { workspaceId, projectId };
  const [save, saving] = useSaveVisitorsMutation();
  const [readAgain, readingAgain] = useReadWebsiteMutation();
  const [install, installing] = useInstallVisitorsMutation();
  const [pass] = useState(data.tryPass); // every answer carries a new one: keep the first, or the chat would reload
  const [typed, setTyped] = useState<
    Partial<Record<"origins" | "notes" | "contactUrl" | "perVisitor" | "perDay", string>>
  >({});
  const form = {
    origins: data.origins.join("\n"),
    notes: data.notes,
    contactUrl: data.contactUrl,
    perVisitor: String(data.perVisitor),
    perDay: String(data.perDay),
    ...typed,
  };
  const running = data.install && OPEN.includes(data.install.status) ? data.install : null;
  const knows = !!data.pages.length || !!data.notes.trim();
  const live = data.origins[0];

  const attempt = async (work: () => Promise<unknown>, done?: string) => {
    try {
      await work();
      if (done) toast.success(done);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const put = (change: Partial<VisitorSave> = {}, done = "Saved") =>
    attempt(async () => {
      await save({
        ...at,
        body: {
          enabled: data.enabled,
          origins: form.origins.split(/\s+/).filter(Boolean),
          notes: form.notes,
          contactUrl: form.contactUrl,
          perVisitor: Number(form.perVisitor) || data.perVisitor,
          perDay: Number(form.perDay) || data.perDay,
          ...change,
        },
      }).unwrap();
      setTyped({});
    }, done);
  const add = () => attempt(() => install(at).unwrap(), "Kohda is adding the chat to your website");

  return (
    <div className="space-y-6 text-sm">
      {canManage &&
        data.waitingOrigins.map((origin) => (
          <div key={origin} className="flex flex-wrap items-center gap-2 rounded-md border p-3">
            <span className="min-w-0 flex-1 break-all">
              Someone opened the chat on <strong>{origin}</strong>. Is that your website?
            </span>
            <Button
              size="sm"
              disabled={saving.isLoading}
              onClick={() => put({ enabled: true, origins: [...data.origins, origin] }, "Allowed")}
            >
              Yes, allow it
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={saving.isLoading}
              onClick={() => put({ origins: data.origins, dismiss: [origin] }, "Dismissed")}
            >
              No
            </Button>
          </div>
        ))}

      <section className="space-y-2">
        {data.pages.length ? (
          <>
            <p>
              Kohda read {count(data.pages.length)} of {data.name}
              {data.fromCode && " from its code"} and answers visitors from them. You don't need to explain
              anything.
            </p>
            <details>
              <summary className="cursor-pointer text-muted-foreground">Show the pages</summary>
              <ul className="mt-2 max-h-48 space-y-1 overflow-auto">
                {data.pages.map((p) => (
                  <li key={p.url} className="truncate">
                    {/^https?:/.test(p.url) ? (
                      <a className="underline" href={p.url} target="_blank" rel="noreferrer">
                        {p.title || p.url}
                      </a>
                    ) : (
                      p.title || p.url
                    )}
                  </li>
                ))}
              </ul>
            </details>
          </>
        ) : reading ? (
          <p role="status" className="flex items-center gap-2">
            <Loader2 className="size-4 animate-spin" aria-hidden /> Kohda is reading your website
          </p>
        ) : (
          <>
            <p>Kohda hasn't read your website yet.</p>
            {canManage && (
              <form
                className="flex flex-wrap items-end gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  void put({}, "Kohda is reading your website");
                }}
              >
                <Field id="website-address" label="Its address">
                  <Input
                    id="website-address"
                    value={form.origins}
                    placeholder="https://www.example.com"
                    onChange={(e) => setTyped({ ...typed, origins: e.target.value })}
                  />
                </Field>
                <Button size="sm" disabled={saving.isLoading || !form.origins.trim()}>
                  Read it
                </Button>
              </form>
            )}
          </>
        )}
        {data.pagesError && <p className="text-destructive">{data.pagesError}</p>}
      </section>

      {canManage && (
        <section className="space-y-3 rounded-md border p-3">
          {running ? (
            <Installing
              {...at}
              taskId={running.taskId}
              status={running.status}
              onMoved={() => void refetch()}
            />
          ) : data.enabled && !data.missing ? (
            <p>
              The chat is on{" "}
              {live ? (
                <a className="font-medium underline" href={live} target="_blank" rel="noreferrer">
                  {new URL(live).host}
                </a>
              ) : (
                "your website"
              )}
              . It shows once your website runs the newest code.
            </p>
          ) : (
            <>
              {data.enabled && (
                <p>
                  The branch this project is on now doesn't have the chat button. If your website runs that
                  branch, add it there too.
                </p>
              )}
              <Button disabled={installing.isLoading} onClick={add}>
                {installing.isLoading && <Loader2 className="size-4 animate-spin" />} Add to my website
              </Button>
              <p className="text-muted-foreground">
                One click. Kohda adds the chat button, shows you a preview, and it goes live when you approve.
              </p>
            </>
          )}
        </section>
      )}

      {canManage && (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void put();
          }}
        >
          <Label htmlFor="visitor-each">Questions each visitor can ask a day</Label>
          <Input
            id="visitor-each"
            className="w-20"
            type="number"
            min={1}
            max={200}
            value={form.perVisitor}
            onChange={(e) => setTyped({ ...typed, perVisitor: e.target.value })}
          />
          {form.perVisitor !== String(data.perVisitor) && (
            <Button size="sm" disabled={saving.isLoading}>
              Save
            </Button>
          )}
        </form>
      )}

      {knows && (
        <section className="space-y-2">
          <h3 className="font-medium">Try it</h3>
          <p className="text-muted-foreground">This is what your visitors get. Ask it something.</p>
          <iframe
            title="Try the chat"
            allow="microphone; clipboard-write; autoplay"
            src={`/visit/${encodeURIComponent(data.publicId)}?${new URLSearchParams({ pass, bare: "1" })}`}
            className="mx-auto block h-[480px] max-h-[70vh] w-full max-w-[480px] rounded-xl border"
          />
        </section>
      )}

      {canManage && !!data.messages.length && <Messages at={at} data={data} attempt={attempt} />}

      {canManage && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">More settings</summary>
          <div className="mt-4 space-y-4">
            <Field id="visitor-origins" label="Website address (one per line, the main one first)">
              <Textarea
                id="visitor-origins"
                rows={2}
                value={form.origins}
                placeholder="https://www.example.com"
                onChange={(e) => setTyped({ ...typed, origins: e.target.value })}
              />
            </Field>
            <Field
              id="visitor-notes"
              label="Anything to add that isn't on the website (visitors may hear it)"
            >
              <Textarea
                id="visitor-notes"
                rows={3}
                maxLength={8000}
                value={form.notes}
                onChange={(e) => setTyped({ ...typed, notes: e.target.value })}
              />
            </Field>
            <Field id="visitor-contact" label="Contact page (shown when a limit is reached)">
              <Input
                id="visitor-contact"
                value={form.contactUrl}
                placeholder="https://www.example.com/contact"
                onChange={(e) => setTyped({ ...typed, contactUrl: e.target.value })}
              />
            </Field>
            <Field
              id="visitor-all"
              label={`Questions a day for the whole website (${data.usedToday} used today)`}
            >
              <Input
                id="visitor-all"
                type="number"
                min={1}
                max={10000}
                value={form.perDay}
                onChange={(e) => setTyped({ ...typed, perDay: e.target.value })}
              />
            </Field>
            <div className="flex flex-wrap items-center gap-3">
              <Button size="sm" disabled={saving.isLoading} onClick={() => put()}>
                Save
              </Button>
              {!!data.origins.length && (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={readingAgain.isLoading}
                  onClick={() => attempt(() => readAgain(at).unwrap())}
                >
                  {readingAgain.isLoading && <Loader2 className="size-4 animate-spin" />} Read the website
                  again
                </Button>
              )}
              {data.enabled && !running && (
                <Button size="sm" variant="outline" disabled={installing.isLoading} onClick={add}>
                  Add the button again
                </Button>
              )}
              <div className="flex items-center gap-2">
                <Switch
                  id="visitor-on"
                  checked={data.enabled}
                  disabled={saving.isLoading}
                  onCheckedChange={(enabled) => put({ enabled }, enabled ? "Switched on" : "Switched off")}
                />
                <Label htmlFor="visitor-on">{data.enabled ? "On" : "Off"}</Label>
              </div>
            </div>
            <details>
              <summary className="cursor-pointer text-muted-foreground">Add it by hand</summary>
              <pre className="mt-2 overflow-auto rounded-md bg-muted p-3 text-xs">{data.scriptTag}</pre>
            </details>
          </div>
        </details>
      )}
    </div>
  );
}

function Messages({
  at,
  data,
  attempt,
}: {
  at: { workspaceId: string; projectId: string };
  data: VisitorSite;
  attempt: (work: () => Promise<unknown>, done?: string) => Promise<void>;
}) {
  const [retry, retrying] = useRetryVisitorMessageMutation();
  const [remove, removing] = useDeleteVisitorMessageMutation();
  const busy = retrying.isLoading || removing.isLoading;
  return (
    <section className="space-y-2">
      <h3 className="font-medium">Messages from visitors</h3>
      <p className="text-muted-foreground">
        {data.inquiryUrl
          ? `They also go to your app's own inquiries (${new URL(data.inquiryUrl).hostname}).`
          : "They are kept here. Kohda hasn't found a public inquiry form in your app to pass them to."}
      </p>
      <ul className="space-y-2">
        {data.messages.map((m) => (
          <li key={m.id} className="space-y-1 rounded-md border p-3">
            <p>
              <strong>{m.name}</strong> · <a href={`mailto:${m.email}`}>{m.email}</a>
              {m.createdAt && (
                <span className="text-muted-foreground"> · {new Date(m.createdAt).toLocaleString()}</span>
              )}
            </p>
            <p className="break-words whitespace-pre-wrap" dir="auto">
              {m.message}
            </p>
            {m.delivered && <p className="text-muted-foreground">Reached your app's inquiries</p>}
            {m.error && <p className="text-destructive">Not in your app yet: {m.error}</p>}
            <div className="flex gap-2">
              {!m.delivered && data.inquiryUrl && (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy}
                  onClick={() => attempt(() => retry({ ...at, id: m.id }).unwrap())}
                >
                  Try again
                </Button>
              )}
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => attempt(() => remove({ ...at, id: m.id }).unwrap(), "Deleted")}
              >
                Delete
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

const Field = ({ id, label, children }: { id: string; label: string; children: ReactNode }) => (
  <div className="space-y-1.5">
    <Label htmlFor={id}>{label}</Label>
    {children}
  </div>
);
