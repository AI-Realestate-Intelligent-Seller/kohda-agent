import { useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import type { Workspace, WorkspaceSettings } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { parseLimit } from "@/features/settings/limits";
import {
  useSaveWorkspaceSettingsMutation,
  useWorkspaceSettingsQuery,
} from "@/features/workspaces/workspacesApi";

type Toggle = "webSearch" | "webFetch" | "sandbox" | "images" | "voice";
type Limit = "messagesPerDay" | "messagesPerChat";

const TOGGLES: { key: Toggle; label: string; hint: string }[] = [
  { key: "webSearch", label: "Search the web", hint: "Kohda looks things up and lists its sources." },
  { key: "webFetch", label: "Read web pages", hint: "Kohda opens links you give it, or pages it found." },
  {
    key: "sandbox",
    label: "Run code and make files",
    hint: "Spreadsheets, charts and documents you can download.",
  },
  {
    key: "images",
    label: "Make images",
    hint: "New pictures and edits to attached ones, each after you confirm.",
  },
  { key: "voice", label: "Voice", hint: "Talk to Kohda, and have its answers read aloud." },
];

const LIMITS: { key: Limit; label: string; hint: string }[] = [
  { key: "messagesPerDay", label: "Messages per person per day", hint: "Over a rolling 24 hours." },
  { key: "messagesPerChat", label: "Messages per chat", hint: "Then a new chat is needed." },
];

/** Every limit as text for the inputs ("" = no limit). */
type Draft = Record<Limit, string>;
const draftOf = (s: WorkspaceSettings): Draft => ({
  messagesPerDay: s.messagesPerDay?.toString() ?? "",
  messagesPerChat: s.messagesPerChat?.toString() ?? "",
});

/** The workspace's own Kohda settings. Every option starts on and no limits are set. */
export function KohdaSettingsCard({ workspace }: { workspace: Workspace }) {
  const canEdit = workspace.role === "owner" || workspace.role === "admin";
  const query = useWorkspaceSettingsQuery(workspace.id);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Kohda</CardTitle>
        <CardDescription>
          {canEdit
            ? "What Kohda can do here, and how much each person can ask."
            : "What Kohda can do here. Owners and admins change these."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {query.data ? (
          <SettingsForm
            key={JSON.stringify(query.data)}
            workspace={workspace}
            saved={query.data}
            canEdit={canEdit}
          />
        ) : query.isError ? (
          <p className="text-sm text-destructive">{errorMessage(query.error)}</p>
        ) : (
          <Skeleton className="h-40 w-full" />
        )}
      </CardContent>
    </Card>
  );
}

function SettingsForm({
  workspace,
  saved,
  canEdit,
}: {
  workspace: Workspace;
  saved: WorkspaceSettings;
  canEdit: boolean;
}) {
  const [toggles, setToggles] = useState<Record<Toggle, boolean>>({
    webSearch: saved.webSearch,
    webFetch: saved.webFetch,
    sandbox: saved.sandbox,
    images: saved.images,
    voice: saved.voice,
  });
  const [limits, setLimits] = useState<Draft>(draftOf(saved));
  const [save, state] = useSaveWorkspaceSettingsMutation();

  const parsed = {
    messagesPerDay: parseLimit(limits.messagesPerDay),
    messagesPerChat: parseLimit(limits.messagesPerChat),
  };
  const invalid = Object.values(parsed).some((v) => typeof v === "string");
  const next: WorkspaceSettings | null = invalid
    ? null
    : {
        ...toggles,
        messagesPerDay: parsed.messagesPerDay as number | null,
        messagesPerChat: parsed.messagesPerChat as number | null,
      };
  const changed =
    !!next && (Object.keys(next) as (keyof WorkspaceSettings)[]).some((k) => next[k] !== saved[k]);

  const onSave = async () => {
    if (!next) return;
    try {
      await save({ id: workspace.id, settings: next }).unwrap();
      toast.success("Settings saved");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <form
      className="space-y-6"
      onSubmit={(e) => {
        e.preventDefault();
        void onSave();
      }}
      noValidate
    >
      <div className="space-y-4">
        {TOGGLES.map((t) => (
          <div key={t.key} className="flex items-start justify-between gap-4">
            <div className="space-y-0.5">
              <Label htmlFor={`setting-${t.key}`} className="text-sm font-medium">
                {t.label}
              </Label>
              <p className="text-xs text-muted-foreground">{t.hint}</p>
            </div>
            <Switch
              id={`setting-${t.key}`}
              checked={toggles[t.key]}
              disabled={!canEdit}
              onCheckedChange={(on) => setToggles((s) => ({ ...s, [t.key]: on }))}
            />
          </div>
        ))}
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        {LIMITS.map((l) => {
          const error = typeof parsed[l.key] === "string" ? (parsed[l.key] as string) : null;
          return (
            <div key={l.key} className="space-y-1.5">
              <Label htmlFor={`setting-${l.key}`}>{l.label}</Label>
              <Input
                id={`setting-${l.key}`}
                inputMode="numeric"
                placeholder="No limit"
                value={limits[l.key]}
                disabled={!canEdit}
                aria-invalid={!!error}
                aria-describedby={`setting-${l.key}-hint`}
                onChange={(e) => setLimits((s) => ({ ...s, [l.key]: e.target.value }))}
              />
              <p
                id={`setting-${l.key}-hint`}
                className={error ? "text-xs text-destructive" : "text-xs text-muted-foreground"}
              >
                {error ?? `${l.hint} Leave empty for no limit.`}
              </p>
            </div>
          );
        })}
      </div>

      {canEdit && (
        <div className="flex justify-end">
          <Button type="submit" disabled={!changed || state.isLoading}>
            {state.isLoading ? "Saving…" : "Save"}
          </Button>
        </div>
      )}
    </form>
  );
}
