import { CheckCircle2, Info } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useApproveProfileMutation, useEditProfileMutation } from "@/features/projects/projectsApi";
import type { ProfileReview, SkillFile, Source } from "@/features/projects/types";
import { cn } from "@/lib/utils";

type Tab = "changes" | "summary" | "endpoints" | "data" | "pages" | "skills" | "ideas" | "colours";

type Props = {
  workspaceId: string;
  projectId: string;
  review: ProfileReview;
  canEdit: boolean;
  runActive: boolean;
  /** The app sends its own files: its words are read-only here; the switches are the owner's. */
  app?: boolean;
};

function Inferred({ source }: { source: Source }) {
  return source === "inferred" ? (
    <Badge
      variant="outline"
      className="text-[10px] font-normal"
      title="Claude worked this out from the files; check it"
    >
      inferred
    </Badge>
  ) : null;
}

function Where({ file, line }: { file: string; line: number | null }) {
  return file ? (
    <span className="font-mono text-[11px] text-muted-foreground">
      {file}
      {line ? `:${line}` : ""}
    </span>
  ) : null;
}

/**
 * What onboarding learned, for the owner to check: edit what's wrong, switch endpoints on or off for the chat panel
 * (Phase 5), then "Looks right". Members see the same, read-only.
 */
export function ReviewPanel({ workspaceId, projectId, review, canEdit, runActive, app = false }: Props) {
  const canWrite = canEdit && !app;
  const latest = review.latest;
  const profile = latest.profile;
  const approvedHere = review.approved?.id === latest.id;
  // closed until someone picks a part; picking the open one closes it
  const changes = review.changes && !review.changes.first ? review.changes : null;
  const [tab, setTab] = useState<Tab | null>(null);
  const [summary, setSummary] = useState(profile.summary);
  const [domain, setDomain] = useState(profile.domain.label);
  const [ideas, setIdeas] = useState(profile.prompt_ideas.join("\n"));
  const [skills, setSkills] = useState<SkillFile[]>(profile.skills);
  const [switches, setSwitches] = useState<Record<string, boolean>>(latest.switches);
  const [allowDeletes, setAllowDeletes] = useState(!!latest.allowDeletes);
  const [asking, setAsking] = useState<"all" | "deletes" | null>(null);
  const [edit, editState] = useEditProfileMutation();
  const [approve, approveState] = useApproveProfileMutation();

  const ideaList = useMemo(
    () =>
      ideas
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean),
    [ideas],
  );
  const dirty =
    summary !== profile.summary ||
    domain !== profile.domain.label ||
    ideaList.join("\n") !== profile.prompt_ideas.join("\n") ||
    JSON.stringify(skills) !== JSON.stringify(profile.skills) ||
    JSON.stringify(switches) !== JSON.stringify(latest.switches) ||
    allowDeletes !== !!latest.allowDeletes;

  const save = async () => {
    await edit({
      workspaceId,
      projectId,
      profileId: latest.id,
      edits: {
        ...(app ? {} : { summary, domain, promptIdeas: ideaList.slice(0, 6), skills }),
        endpointSwitches: switches,
        allowDeletes,
      },
    }).unwrap();
  };

  const onSave = async () => {
    try {
      await save();
      toast.success("Saved");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const risky = (e: { method: string; blocked: boolean }) => e.blocked || e.method === "DELETE";

  /** "Turn all on" and "Allow deletes": confirmed in a dialog, then saved at once. */
  const saveSwitches = async (next: Record<string, boolean>, allow: boolean, done: string) => {
    try {
      const out = await edit({
        workspaceId,
        projectId,
        profileId: latest.id,
        edits: { endpointSwitches: next, allowDeletes: allow },
      }).unwrap();
      setSwitches(out.switches);
      setAllowDeletes(!!out.allowDeletes);
      setAsking(null);
      toast.success(done);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const turnAllOn = () =>
    saveSwitches(
      Object.fromEntries(
        profile.endpoints.map((e) => {
          const key = `${e.method} ${e.path}`;
          return [key, risky(e) ? allowDeletes || !!switches[key] : true];
        }),
      ),
      allowDeletes,
      "Every action is on",
    );
  const setDeletes = (on: boolean) => {
    if (on) return setAsking("deletes");
    const next = { ...switches };
    for (const e of profile.endpoints) if (risky(e)) next[`${e.method} ${e.path}`] = false;
    void saveSwitches(next, false, "Deletes and blocked actions are off");
  };
  const allowAll = () => {
    const next = { ...switches };
    for (const e of profile.endpoints)
      if (e.method === "DELETE" && !e.blocked) next[`${e.method} ${e.path}`] = true;
    void saveSwitches(next, true, "Deletes are allowed");
  };
  const counts = {
    all: profile.endpoints.length,
    risky: profile.endpoints.filter(risky).length,
    blocked: profile.endpoints.filter((e) => e.blocked).length,
    deletes: profile.endpoints.filter((e) => e.method === "DELETE" && !e.blocked).length,
  };

  const onApprove = async () => {
    try {
      if (dirty) await save();
      await approve({ workspaceId, projectId, profileId: latest.id }).unwrap();
      toast.success("Approved. Kohda now uses this profile.");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const tabs: { id: Tab; label: string; count?: number }[] = [
    ...(changes ? [{ id: "changes" as Tab, label: "What changed" }] : []),
    { id: "summary", label: "Summary" },
    { id: "endpoints", label: app ? "Actions" : "Endpoints", count: profile.endpoints.length },
    ...(app
      ? []
      : [
          { id: "data" as Tab, label: "Data", count: profile.entities.length },
          { id: "pages" as Tab, label: "Pages", count: profile.pages.length },
        ]),
    { id: "skills", label: "Skills", count: skills.length },
    { id: "ideas", label: "Prompt ideas" },
    { id: "colours", label: "Colours" },
  ];

  return (
    <section className="space-y-4" aria-label="Review">
      {approvedHere ? (
        <Alert>
          <CheckCircle2 className="size-4 text-emerald-600" />
          <AlertDescription>
            {app
              ? "Approved. The chat inside the app works from these skills."
              : "Approved. Kohda uses this profile when anyone asks about the project."}
          </AlertDescription>
        </Alert>
      ) : (
        <Alert>
          <Info className="size-4" />
          <AlertDescription>
            {app ? (
              review.approved ? (
                "The app sent new skills. Kohda keeps using the approved ones until you approve these."
              ) : (
                "These skills came from the app itself. Check what Kohda may do there, then approve. The chat inside the app starts working after that."
              )
            ) : (
              <>
                {review.approved
                  ? "A newer profile is ready. Kohda keeps using the approved one until you approve this."
                  : "Check what Kohda learned. Until it's approved, Kohda only answers questions about the code."}{" "}
                Items marked <em>inferred</em> were worked out by Claude: check them first.
              </>
            )}
          </AlertDescription>
        </Alert>
      )}
      {!!review.access?.length && (
        <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm dark:border-amber-800 dark:bg-amber-950/40">
          <p className="font-medium">With these, Kohda could do more than before</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {review.access.map((line) => (
              <li key={line} className="break-words">
                {line}
              </li>
            ))}
          </ul>
        </div>
      )}
      {app && canEdit && !allowDeletes && counts.deletes > 0 && (
        <p className="text-sm text-muted-foreground">
          {counts.deletes} delete actions are off. To let people remove things from the chat (after they
          Confirm), open Actions and turn on “Allow deletes and blocked actions”.
        </p>
      )}
      {profile.notes.map((n) => (
        <p key={n} className="text-xs text-muted-foreground">
          {n}
        </p>
      ))}

      <div role="tablist" aria-label="Profile" className="flex flex-wrap gap-1 border-b">
        {tabs.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            aria-selected={tab === t.id}
            onClick={() => setTab(tab === t.id ? null : t.id)}
            className={cn(
              "-mb-px border-b-2 px-3 py-2 text-sm transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
              tab === t.id
                ? "border-primary font-medium text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {t.label}
            {t.count !== undefined && (
              <span className="ml-1 text-xs text-muted-foreground tabular-nums">{t.count}</span>
            )}
          </button>
        ))}
      </div>

      <div role="tabpanel" hidden={!tab}>
        {tab === "changes" && changes && (
          <div className="space-y-3 text-sm">
            {changes.summaryChanged && <p>The summary was rewritten.</p>}
            {(
              [
                ["Endpoints added", changes.endpointsAdded],
                ["Endpoints removed", changes.endpointsRemoved],
                ["Endpoints changed", changes.endpointsChanged],
                ["Data models added", changes.entitiesAdded],
                ["Data models removed", changes.entitiesRemoved],
                ["Pages added", changes.pagesAdded],
                ["Pages removed", changes.pagesRemoved],
              ] as const
            )
              .filter(([, items]) => items.length)
              .map(([label, items]) => (
                <div key={label}>
                  <p className="font-medium">{label}</p>
                  <ul className="mt-1 space-y-0.5 font-mono text-xs">
                    {items.map((i) => (
                      <li key={i}>{i}</li>
                    ))}
                  </ul>
                </div>
              ))}
            {!changes.summaryChanged &&
              ![
                changes.endpointsAdded,
                changes.endpointsRemoved,
                changes.endpointsChanged,
                changes.entitiesAdded,
                changes.entitiesRemoved,
                changes.pagesAdded,
                changes.pagesRemoved,
              ].some((x) => x.length) && (
                <p className="text-muted-foreground">Nothing important changed since the approved profile.</p>
              )}
          </div>
        )}

        {tab === "summary" && (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="summary">What the app is</Label>
              <Textarea
                id="summary"
                value={summary}
                onChange={(e) => setSummary(e.target.value)}
                readOnly={!canWrite}
                rows={9}
                className="text-sm leading-relaxed"
              />
            </div>
            {!app && (
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="domain">Business</Label>
                  <Input
                    id="domain"
                    value={domain}
                    onChange={(e) => setDomain(e.target.value)}
                    readOnly={!canEdit}
                  />
                  <p className="text-xs text-muted-foreground">
                    Kohda's guess: {profile.domain.confidence} confidence
                    {profile.domain.why ? ` (${profile.domain.why})` : ""}.
                  </p>
                </div>
                <div className="space-y-1 text-sm">
                  <p className="font-medium">Built with</p>
                  <p className="text-muted-foreground">
                    {[
                      ...profile.stack.languages.slice(0, 4).map((l) => l.name),
                      ...profile.stack.frameworks.slice(0, 8),
                    ].join(" · ") || "—"}
                  </p>
                  {profile.audience && (
                    <>
                      <p className="pt-2 font-medium">Used by</p>
                      <p className="text-muted-foreground">{profile.audience}</p>
                    </>
                  )}
                </div>
              </div>
            )}
            {profile.features.length > 0 && (
              <div>
                <p className="text-sm font-medium">Main features</p>
                <ul className="mt-1.5 space-y-1 text-sm">
                  {profile.features.map((f) => (
                    <li key={f.title}>
                      <span className="font-medium">{f.title}</span>
                      {f.summary && <span className="text-muted-foreground"> — {f.summary}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {tab === "endpoints" && (
          <div className="space-y-2">
            <p className="text-xs text-muted-foreground">
              The switch decides whether the chat inside the app may use an endpoint. Reads and changes start
              on (each change still needs Confirm). Deletes and blocked ones stay off until you allow them.
            </p>
            {canEdit && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border bg-muted/40 p-3">
                <div className="flex items-center gap-2">
                  <Switch
                    id="allow-deletes"
                    checked={allowDeletes}
                    disabled={editState.isLoading}
                    onCheckedChange={setDeletes}
                  />
                  <Label htmlFor="allow-deletes" className="text-sm">
                    Allow deletes and blocked actions
                  </Label>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={editState.isLoading || !counts.all}
                  onClick={() => setAsking("all")}
                >
                  Turn all on
                </Button>
              </div>
            )}
            <ConfirmDialog
              open={asking === "all"}
              title="Turn every action on?"
              description={
                allowDeletes
                  ? `The chat may use all ${counts.all} actions of this app, including deletes and the ${counts.blocked} blocked ones (like sign-in or admin actions). Each change still asks the person to Confirm first, and runs with their own sign-in.`
                  : `The chat may use every read and change of this app. Each change still asks the person to Confirm first, and runs with their own sign-in. Deletes and blocked actions stay off: allow them first to include them.`
              }
              confirmLabel="Turn all on"
              busy={editState.isLoading}
              onConfirm={turnAllOn}
              onOpenChange={(open) => !open && setAsking(null)}
            />
            <ConfirmDialog
              open={asking === "deletes"}
              title="Allow deletes and blocked actions?"
              description={`The chat may then delete things in the app (after the person confirms each one), and you can switch on the ${counts.blocked} blocked actions too. Kohda marked those blocked because a chat assistant usually shouldn't call them (sign-in, admin, bulk or internal actions).`}
              confirmLabel="Allow them"
              busy={editState.isLoading}
              onConfirm={allowAll}
              onOpenChange={(open) => !open && setAsking(null)}
            />
            <ul className="divide-y rounded-md border">
              {profile.endpoints.map((e) => {
                const key = `${e.method} ${e.path}`;
                return (
                  <li key={key} className="flex items-start gap-3 px-3 py-2.5">
                    <span
                      className={cn(
                        "mt-0.5 w-14 shrink-0 font-mono text-xs font-semibold",
                        e.change
                          ? "text-amber-700 dark:text-amber-300"
                          : "text-emerald-700 dark:text-emerald-300",
                      )}
                    >
                      {e.method}
                    </span>
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <p className="flex flex-wrap items-center gap-1.5 font-mono text-sm break-all">
                        {e.path}
                        <Inferred source={e.source} />
                        {e.blocked && (
                          <Badge variant="secondary" className="text-[10px]">
                            blocked
                          </Badge>
                        )}
                      </p>
                      {e.summary && <p className="text-sm text-muted-foreground">{e.summary}</p>}
                      {e.inputs && <p className="text-xs text-muted-foreground">Takes: {e.inputs}</p>}
                      <Where file={e.file} line={e.line} />
                    </div>
                    <Switch
                      aria-label={`Allow ${key} in the chat panel`}
                      checked={!!switches[key]}
                      disabled={!canEdit || (risky(e) && !allowDeletes)}
                      onCheckedChange={(on) => setSwitches((s) => ({ ...s, [key]: on }))}
                    />
                  </li>
                );
              })}
              {!profile.endpoints.length && (
                <li className="p-3 text-sm text-muted-foreground">No endpoints found.</li>
              )}
            </ul>
          </div>
        )}

        {tab === "data" && (
          <ul className="divide-y rounded-md border">
            {profile.entities.map((e) => (
              <li key={e.name} className="space-y-1 px-3 py-2.5">
                <p className="flex items-center gap-1.5 text-sm font-medium">
                  {e.name}
                  <Inferred source={e.source} />
                </p>
                {e.summary && <p className="text-sm text-muted-foreground">{e.summary}</p>}
                {e.fields.length > 0 && (
                  <p className="font-mono text-xs text-muted-foreground">{e.fields.join(", ")}</p>
                )}
                <Where file={e.file} line={e.line} />
              </li>
            ))}
            {!profile.entities.length && (
              <li className="p-3 text-sm text-muted-foreground">No data models found.</li>
            )}
          </ul>
        )}

        {tab === "pages" && (
          <ul className="divide-y rounded-md border">
            {profile.pages.map((p) => (
              <li key={p.route} className="space-y-0.5 px-3 py-2.5">
                <p className="flex items-center gap-1.5 font-mono text-sm">
                  {p.route}
                  <Inferred source={p.source} />
                </p>
                {p.summary && <p className="text-sm text-muted-foreground">{p.summary}</p>}
                <Where file={p.file} line={p.line} />
              </li>
            ))}
            {!profile.pages.length && <li className="p-3 text-sm text-muted-foreground">No pages found.</li>}
          </ul>
        )}

        {tab === "skills" && (
          <div className="space-y-4">
            <p className="text-xs text-muted-foreground">
              One skill per area of the app: what the chat panel may read and change there.
              {app && " They come from the app: change them there, and it sends them again."}
            </p>
            {skills.map((s, i) => (
              <div key={s.name} className="space-y-1.5 rounded-md border p-3">
                <p className="text-sm font-medium">
                  {s.title}{" "}
                  {s.staff_only && (
                    <Badge variant="outline" className="text-[10px] font-normal">
                      staff only
                    </Badge>
                  )}{" "}
                  <span className="font-mono text-xs text-muted-foreground">({s.name})</span>
                </p>
                <p className="text-sm text-muted-foreground">{s.description}</p>
                {s.endpoints.length > 0 && (
                  <p className="font-mono text-xs text-muted-foreground">{s.endpoints.join(" · ")}</p>
                )}
                <Textarea
                  aria-label={`${s.title} skill`}
                  value={s.body}
                  readOnly={!canWrite}
                  rows={5}
                  className="font-mono text-xs"
                  onChange={(e) =>
                    setSkills((all) => all.map((x, j) => (j === i ? { ...x, body: e.target.value } : x)))
                  }
                />
              </div>
            ))}
            {!skills.length && <p className="text-sm text-muted-foreground">No skills written.</p>}
          </div>
        )}

        {tab === "ideas" && (
          <div className="space-y-1.5">
            <Label htmlFor="ideas">Prompt ideas (one per line, up to 6)</Label>
            <Textarea
              id="ideas"
              value={ideas}
              onChange={(e) => setIdeas(e.target.value)}
              readOnly={!canWrite}
              rows={6}
            />
            <p className="text-xs text-muted-foreground">
              Shown when someone starts a chat about this project.
            </p>
          </div>
        )}

        {tab === "colours" && (
          <div className="space-y-3">
            {profile.colours.found ? (
              <>
                <div className="flex flex-wrap gap-3">
                  {Object.entries(profile.colours.light).map(([name, value]) => (
                    <div key={name} className="flex items-center gap-2 text-xs">
                      <span className="size-6 rounded border" style={{ background: value }} aria-hidden />
                      <span>
                        <span className="block font-medium">{name}</span>
                        <span className="font-mono text-muted-foreground">{value}</span>
                      </span>
                    </div>
                  ))}
                </div>
                {profile.colours.font && (
                  <p className="text-xs text-muted-foreground">Font: {profile.colours.font}</p>
                )}
                <p className="text-xs text-muted-foreground">
                  {profile.colours.note} The chat panel will use these colours.
                </p>
              </>
            ) : (
              <p className="text-sm text-muted-foreground">No colours found. {profile.colours.note}</p>
            )}
          </div>
        )}
      </div>

      {canEdit && (dirty || !approvedHere) && (
        <div className="flex flex-wrap items-center justify-end gap-2 border-t pt-4">
          {dirty && (
            <Button variant="outline" onClick={onSave} disabled={editState.isLoading}>
              {editState.isLoading ? "Saving…" : "Save changes"}
            </Button>
          )}
          {!approvedHere && (
            <Button onClick={onApprove} disabled={approveState.isLoading || editState.isLoading || runActive}>
              <CheckCircle2 className="size-4" />
              {approveState.isLoading ? "Approving…" : "Looks right"}
            </Button>
          )}
        </div>
      )}
    </section>
  );
}
