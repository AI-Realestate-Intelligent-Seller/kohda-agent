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

/** Kohda on the project's public website: adding it, what it knows, its limits, and the messages visitors left. */
export function VisitorsCard(props: Props) {
  const { workspaceId, projectId } = props;
  const site = useVisitorsQuery({ workspaceId, projectId });
  return (
    <CollapsibleCard title="Public website" hint={site.data?.enabled ? "On" : "For visitors, no sign-in"}>
      {site.error ? (
        <p className="text-sm text-destructive">{errorMessage(site.error)}</p>
      ) : site.data ? (
        <Settings
          key={`${site.data.enabled}-${site.data.origins.join()}`}
          {...props}
          data={site.data}
          refetch={site.refetch}
        />
      ) : (
        <Loader2 className="size-4 animate-spin" aria-label="Loading" />
      )}
    </CollapsibleCard>
  );
}

function Settings({
  workspaceId,
  projectId,
  canManage,
  data,
  refetch,
}: Props & { data: VisitorSite; refetch: () => unknown }) {
  const at = { workspaceId, projectId };
  const [save, saving] = useSaveVisitorsMutation();
  const [read, reading] = useReadWebsiteMutation();
  const [install, installing] = useInstallVisitorsMutation();
  const [form, setForm] = useState({
    origins: data.origins.join("\n"),
    notes: data.notes,
    contactUrl: data.contactUrl,
    perVisitor: String(data.perVisitor),
    perDay: String(data.perDay),
  });
  const running = data.install && OPEN.includes(data.install.status) ? data.install : null;

  const attempt = async (work: () => Promise<unknown>, done?: string) => {
    try {
      await work();
      if (done) toast.success(done);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const put = (change: Partial<VisitorSave> = {}, done = "Saved") =>
    attempt(
      () =>
        save({
          ...at,
          body: {
            enabled: data.enabled,
            origins: form.origins.split(/\s+/).filter(Boolean),
            notes: form.notes,
            contactUrl: form.contactUrl,
            perVisitor: Number(form.perVisitor) || 15,
            perDay: Number(form.perDay) || 300,
            ...change,
          },
        }).unwrap(),
      done,
    );

  return (
    <div className="space-y-6 text-sm">
      <p className="text-muted-foreground">
        Kohda for people who aren't signed in. It answers only from your website's public pages and your notes
        below, and can take a message for your team. It never sees your code, your database or anyone's
        account.
      </p>

      {canManage && (
        <section className="space-y-2 rounded-md border p-3">
          {running ? (
            <Installing
              {...at}
              taskId={running.taskId}
              status={running.status}
              onMoved={() => void refetch()}
            />
          ) : (
            <>
              <p className="text-muted-foreground">
                {data.enabled
                  ? "Added. If the website changed a lot, or the button is missing, add it again."
                  : "One click. Kohda adds the chat button to your public pages and finds where messages should go. You see the change and approve it."}
              </p>
              <Button
                size="sm"
                variant={data.enabled ? "outline" : "default"}
                disabled={installing.isLoading}
                onClick={() =>
                  attempt(() => install(at).unwrap(), "Kohda is adding the chat to your website")
                }
              >
                {installing.isLoading && <Loader2 className="size-4 animate-spin" />}
                {data.enabled ? "Add it again" : "Add to the public website"}
              </Button>
            </>
          )}
        </section>
      )}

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
        <h3 className="font-medium">What it knows</h3>
        <p className="text-muted-foreground">
          {data.pages.length
            ? `${data.pages.length} page${data.pages.length > 1 ? "s" : ""} of your website, read ${data.pagesAt ? new Date(data.pagesAt).toLocaleString() : ""}. It reads them again every day.`
            : "It hasn't read your website yet."}
        </p>
        {data.pagesError && <p className="text-destructive">{data.pagesError}</p>}
        {!!data.pages.length && (
          <details>
            <summary className="cursor-pointer">Show the pages</summary>
            <ul className="mt-2 max-h-48 space-y-1 overflow-auto">
              {data.pages.map((p) => (
                <li key={p.url} className="truncate">
                  <a className="underline" href={p.url} target="_blank" rel="noreferrer">
                    {p.title || p.url}
                  </a>
                </li>
              ))}
            </ul>
          </details>
        )}
        {canManage && !!data.origins.length && (
          <Button
            size="sm"
            variant="outline"
            disabled={reading.isLoading}
            onClick={() => attempt(() => read(at).unwrap())}
          >
            {reading.isLoading && <Loader2 className="size-4 animate-spin" />} Read the website again
          </Button>
        )}
      </section>

      <fieldset disabled={!canManage} className="space-y-4">
        <Field id="visitor-origins" label="Website address (one per line, the main one first)">
          <Textarea
            id="visitor-origins"
            rows={2}
            value={form.origins}
            placeholder="https://www.example.com"
            onChange={(e) => setForm({ ...form, origins: e.target.value })}
          />
        </Field>
        <Field id="visitor-notes" label="Notes for the assistant (visitors may hear these)">
          <Textarea
            id="visitor-notes"
            rows={4}
            maxLength={8000}
            value={form.notes}
            placeholder="Opening hours, delivery areas, how it should talk…"
            onChange={(e) => setForm({ ...form, notes: e.target.value })}
          />
        </Field>
        <Field id="visitor-contact" label="Contact page (shown when a limit is reached)">
          <Input
            id="visitor-contact"
            value={form.contactUrl}
            placeholder="https://www.example.com/contact"
            onChange={(e) => setForm({ ...form, contactUrl: e.target.value })}
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field id="visitor-each" label="Questions per visitor a day">
            <Input
              id="visitor-each"
              type="number"
              min={1}
              max={200}
              value={form.perVisitor}
              onChange={(e) => setForm({ ...form, perVisitor: e.target.value })}
            />
          </Field>
          <Field id="visitor-all" label={`For the whole website a day (${data.usedToday} used today)`}>
            <Input
              id="visitor-all"
              type="number"
              min={1}
              max={10000}
              value={form.perDay}
              onChange={(e) => setForm({ ...form, perDay: e.target.value })}
            />
          </Field>
        </div>
        {canManage && (
          <div className="flex flex-wrap items-center gap-4">
            <Button size="sm" disabled={saving.isLoading} onClick={() => put()}>
              Save
            </Button>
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
        )}
      </fieldset>

      {canManage && <Messages at={at} data={data} attempt={attempt} />}

      <details>
        <summary className="cursor-pointer text-muted-foreground">Add it by hand</summary>
        <pre className="mt-2 overflow-auto rounded-md bg-muted p-3 text-xs">{data.scriptTag}</pre>
      </details>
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
      {!data.messages.length && <p>None yet.</p>}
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
