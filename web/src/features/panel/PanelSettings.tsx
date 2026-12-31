import { Copy, KeyRound, Loader2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { CollapsibleCard } from "@/components/common/CollapsibleCard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import {
  type PanelSave,
  type PanelSettings as Settings,
  useNewPanelSecretMutation,
  usePanelQuery,
  useSavePanelMutation,
} from "@/features/panel/panelApi";

type Props = {
  workspaceId: string;
  projectId: string;
  canManage: boolean;
  /** An app that connected itself: its script, address and secret are already in place. */
  app?: boolean;
};

const copy = (text: string) =>
  navigator.clipboard.writeText(text).then(
    () => toast.success("Copied"),
    () => toast.error("Couldn't copy"),
  );

/** Project › Chat panel: put Kohda inside the app, for the app's own users. */
export function PanelSettings(props: Props) {
  const panel = usePanelQuery({ workspaceId: props.workspaceId, projectId: props.projectId });
  if (panel.isLoading) return null;
  if (panel.error || !panel.data)
    return (
      <Alert variant="destructive">
        <AlertDescription>{errorMessage(panel.error)}</AlertDescription>
      </Alert>
    );
  return (
    <PanelForm
      key={panel.data.publicId + String(panel.data.hasSecret) + (panel.data.install?.taskId ?? "")}
      {...props}
      data={panel.data}
    />
  );
}

function PanelForm({ workspaceId, projectId, canManage, app = false, data }: Props & { data: Settings }) {
  const [form, setForm] = useState<PanelSave>({
    enabled: data.enabled,
    origins: data.origins,
    apiBase: data.apiBase,
    roles: data.roles,
    roleSwitches: data.roleSwitches,
  });
  const [origins, setOrigins] = useState(data.origins.join("\n"));
  const [newRole, setNewRole] = useState("");
  const [secret, setSecret] = useState<string | null>(null);
  const [save, saving] = useSavePanelMutation();
  const [makeSecret, making] = useNewPanelSecretMutation();
  const args = { workspaceId, projectId };
  const roles = Array.from(new Set([...data.roles, ...form.roles]));
  const actions = data.actions.filter((a) => a.on);

  const allowed = (key: string, role: string) => {
    const chosen = form.roleSwitches[role]?.[key];
    return chosen ?? data.actions.find((a) => a.key === key)?.roles[role] ?? true;
  };
  const setAllowed = (key: string, role: string, value: boolean) =>
    setForm((f) => ({
      ...f,
      roleSwitches: { ...f.roleSwitches, [role]: { ...f.roleSwitches[role], [key]: value } },
    }));

  const onSave = async () => {
    try {
      const body = { ...form, origins: origins.split(/\s+/).filter(Boolean), roles };
      await save({ ...args, body }).unwrap();
      toast.success("Saved");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const onSecret = async () => {
    try {
      setSecret((await makeSecret(args).unwrap()).secret);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const total = data.usage.reduce(
    (t, d) => ({
      people: Math.max(t.people, d.people),
      chats: t.chats + d.chats,
      messages: t.messages + d.messages,
      actions: t.actions + d.actions,
    }),
    { people: 0, chats: 0, messages: 0, actions: 0 },
  );

  return (
    <CollapsibleCard
      title="Chat panel"
      hint={
        data.waitingOrigins.length > 0 && canManage ? (
          <Badge>Waiting for your answer</Badge>
        ) : data.enabled ? (
          data.openToUsers ? (
            "On, for all its users"
          ) : (
            "On, for your team"
          )
        ) : (
          "Off"
        )
      }
    >
      <div className="space-y-5 text-sm">
        <div className="flex items-center gap-2">
          <Switch
            id="panel-on"
            checked={form.enabled}
            disabled={!canManage}
            onCheckedChange={(v) => setForm((f) => ({ ...f, enabled: v }))}
          />
          <Label htmlFor="panel-on">{form.enabled ? "On" : "Off"}</Label>
        </div>
        <p className="text-muted-foreground">
          {app
            ? "Kohda inside this app, for the app's own users. The app's admin decides who sees it. "
            : "Put Kohda inside this app for the app's own users. "}
          It answers about the app, uses the app as them (reads at once, changes after Confirm, with their own
          session), and offers everything Kohda has: their own connected apps, files, voice and images. You
          see usage counts only, never their chats.
        </p>
        <OpenToUsers
          workspaceId={workspaceId}
          projectId={projectId}
          form={form}
          data={data}
          canManage={canManage}
        />
        {!data.approved && (
          <Alert>
            <AlertDescription>
              Approve the project's profile first: the panel uses the approved one.
            </AlertDescription>
          </Alert>
        )}

        {data.waitingOrigins.length > 0 && canManage && (
          <WaitingOrigins workspaceId={workspaceId} projectId={projectId} form={form} data={data} />
        )}
        {data.signIn && (
          <SignInNote
            workspaceId={workspaceId}
            projectId={projectId}
            form={form}
            data={data}
            canManage={canManage}
          />
        )}

        {!app && (
          <details className="space-y-3 rounded-md border p-3">
            <summary className="cursor-pointer font-medium">Set it up by hand (for developers)</summary>
            <div className="mt-3 space-y-5">
              <section className="space-y-2">
                <h4 className="font-medium">Where the app is</h4>
                <Label htmlFor="panel-origins">The app's addresses (one per line)</Label>
                <Textarea
                  id="panel-origins"
                  rows={2}
                  value={origins}
                  disabled={!canManage}
                  onChange={(e) => setOrigins(e.target.value)}
                  placeholder="https://app.example.com"
                />
                <Label htmlFor="panel-api">Its API, from its pages (empty = the same address)</Label>
                <Input
                  id="panel-api"
                  value={form.apiBase}
                  disabled={!canManage}
                  onChange={(e) => setForm((f) => ({ ...f, apiBase: e.target.value }))}
                  placeholder="/api"
                />
              </section>

              <section className="space-y-2">
                <h4 className="font-medium">The signing secret</h4>
                <p className="text-muted-foreground">
                  The app's server signs who is signed in with it. Keep it on the server only.
                </p>
                {secret && (
                  <div className="flex items-center gap-2 rounded-md border bg-muted p-2 font-mono text-xs">
                    <span className="truncate">{secret}</span>
                    <Button
                      size="icon"
                      variant="ghost"
                      onClick={() => copy(secret)}
                      aria-label="Copy the secret"
                    >
                      <Copy className="size-4" />
                    </Button>
                  </div>
                )}
                {secret && (
                  <p className="text-xs text-destructive">
                    Shown once. Put it in the app's server settings now.
                  </p>
                )}
                {canManage && (
                  <Button size="sm" variant="outline" disabled={making.isLoading} onClick={onSecret}>
                    {making.isLoading ? (
                      <Loader2 className="size-4 animate-spin" />
                    ) : (
                      <KeyRound className="size-4" />
                    )}
                    {data.hasSecret ? "Make a new secret (the old one stops working)" : "Make the secret"}
                  </Button>
                )}
              </section>
              <section className="space-y-2">
                <h4 className="font-medium">Add it to the app</h4>
                <p className="text-muted-foreground">On every page, before &lt;/body&gt;:</p>
                <Snippet text={data.scriptTag} />
                <p className="text-muted-foreground">
                  And one endpoint on the app's server, at /api/kohda-token, for the signed-in person (use the
                  app's own session check). KOHDA_PANEL_SECRET is the secret above.
                </p>
                <Snippet text={expressSnippet(data.publicId)} />
                <Snippet text={pythonSnippet(data.publicId)} />
              </section>
            </div>
          </details>
        )}

        <section className="space-y-2">
          <h4 className="font-medium">What each role may do</h4>
          <p className="text-muted-foreground">
            The actions switched on in the review. Roles come from the app, or add your own. The app still
            checks every call itself.
          </p>
          {canManage && (
            <div className="flex gap-2">
              <Input
                value={newRole}
                onChange={(e) => setNewRole(e.target.value)}
                placeholder="Add a role, e.g. agent"
                className="max-w-60"
              />
              <Button
                size="sm"
                variant="outline"
                disabled={!newRole.trim()}
                onClick={() => {
                  const role = newRole.trim().toLowerCase();
                  setForm((f) => ({ ...f, roles: Array.from(new Set([...f.roles, role])) }));
                  setNewRole("");
                }}
              >
                Add
              </Button>
            </div>
          )}
          {actions.length === 0 ? (
            <p className="text-muted-foreground">No actions are switched on yet.</p>
          ) : (
            <div className="overflow-x-auto rounded-md border">
              <table className="w-full text-xs">
                <thead className="bg-muted/50 text-left">
                  <tr>
                    <th className="p-2">Action</th>
                    {roles.map((r) => (
                      <th key={r} className="p-2 capitalize">
                        {r}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {actions.map((a) => (
                    <tr key={a.key} className="border-t">
                      <td className="p-2">
                        <div>{a.summary || a.key}</div>
                        <div className="font-mono text-muted-foreground">{a.key}</div>
                        {a.learnedRoles.length > 0 && (
                          <Badge variant="outline" className="mt-1">
                            code allows: {a.learnedRoles.join(", ")}
                          </Badge>
                        )}
                      </td>
                      {roles.map((r) => (
                        <td key={r} className="p-2">
                          <Switch
                            checked={allowed(a.key, r)}
                            disabled={!canManage}
                            onCheckedChange={(v) => setAllowed(a.key, r, v)}
                            aria-label={`${r} may ${a.key}`}
                          />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {canManage && (
          <Button size="sm" disabled={saving.isLoading} onClick={onSave}>
            {saving.isLoading && <Loader2 className="size-4 animate-spin" />} Save
          </Button>
        )}

        <section className="space-y-1">
          <h4 className="font-medium">Usage, last 30 days</h4>
          <p className="text-muted-foreground">
            {total.chats} chats · {total.messages} messages · {total.actions} changes made · up to{" "}
            {total.people} people a day
          </p>
        </section>
      </div>
    </CollapsibleCard>
  );
}

function Snippet({ text }: { text: string }) {
  return (
    <div className="relative">
      <pre className="overflow-x-auto rounded-md bg-muted p-3 pr-10 text-xs">{text}</pre>
      <Button
        size="icon"
        variant="ghost"
        className="absolute top-1 right-1"
        onClick={() => copy(text)}
        aria-label="Copy"
      >
        <Copy className="size-4" />
      </Button>
    </div>
  );
}

const expressSnippet = (publicId: string) => `// Express / Next.js (npm i jsonwebtoken)
import jwt from "jsonwebtoken";
app.get("/api/kohda-token", requireSignIn, (req, res) => {
  const u = req.user; // your signed-in user
  const token = jwt.sign(
    { sub: String(u.id), name: u.name, email: u.email, role: u.role, aud: "${publicId}" },
    process.env.KOHDA_PANEL_SECRET, { algorithm: "HS256", expiresIn: "10m" });
  res.json({ token });
});`;

const pythonSnippet = (publicId: string) => `# FastAPI / Django (pip install pyjwt)
import time, os, jwt
def kohda_token(user):  # call from your signed-in view, return {"token": ...}
    now = int(time.time())
    return jwt.encode({"sub": str(user.id), "name": user.name, "email": user.email, "role": user.role,
                       "aud": "${publicId}", "iat": now, "exp": now + 600},
                      os.environ["KOHDA_PANEL_SECRET"], algorithm="HS256")`;

/** Who may use the chat inside the app. Saved at once: it lets people in, or keeps them out, from this moment. */
function OpenToUsers({
  workspaceId,
  projectId,
  form,
  data,
  canManage,
}: {
  workspaceId: string;
  projectId: string;
  form: PanelSave;
  data: Settings;
  canManage: boolean;
}) {
  const [save, saving] = useSavePanelMutation();
  const change = async (openToUsers: boolean) => {
    try {
      // only this: what else was changed on the form waits for its own Save
      const body = {
        ...form,
        enabled: data.enabled,
        origins: data.origins,
        apiBase: data.apiBase,
        roles: data.roles,
        roleSwitches: data.roleSwitches,
        openToUsers,
      };
      await save({ workspaceId, projectId, body }).unwrap();
      toast.success(
        openToUsers ? "All the app's users can use Kohda now" : "Only your team can use Kohda now",
      );
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  return (
    <div className="flex items-start gap-3 rounded-md border p-3">
      <Switch
        id="panel-open"
        className="mt-0.5"
        checked={data.openToUsers}
        disabled={!canManage || saving.isLoading}
        onCheckedChange={change}
        aria-describedby="panel-open-help"
      />
      <div className="space-y-1">
        <Label htmlFor="panel-open">Allow other users to use Kohda in this project</Label>
        <p id="panel-open-help" className="text-muted-foreground">
          {data.openToUsers
            ? "Everyone who can sign in to the app can use Kohda there. They don't need an invite to this workspace."
            : "Only members of this workspace who also have an account in the app, with the same email, can use Kohda there. Nobody else sees the chat button."}
        </p>
      </div>
    </div>
  );
}

/** Addresses the chat was opened on that Kohda didn't know: the owner says yes or no. */
function WaitingOrigins({
  workspaceId,
  projectId,
  form,
  data,
}: {
  workspaceId: string;
  projectId: string;
  form: PanelSave;
  data: Settings;
}) {
  const [save, saving] = useSavePanelMutation();
  const answer = async (origin: string, yes: boolean) => {
    try {
      const body = {
        ...form,
        enabled: data.enabled,
        origins: yes ? [...data.origins, origin] : data.origins,
        roles: data.roles,
        dismiss: yes ? [] : [origin],
      };
      await save({ workspaceId, projectId, body }).unwrap();
      toast.success(yes ? "The chat now works there" : "Ignored");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  return (
    <Alert>
      <AlertDescription className="space-y-2">
        {data.waitingOrigins.map((o) => (
          <div key={o} className="flex flex-wrap items-center gap-2">
            <span>
              Someone opened the chat on <b>{o}</b>. Is this your app?
            </span>
            <Button size="sm" disabled={saving.isLoading} onClick={() => answer(o, true)}>
              Yes, allow it
            </Button>
            <Button size="sm" variant="ghost" disabled={saving.isLoading} onClick={() => answer(o, false)}>
              No
            </Button>
          </div>
        ))}
      </AlertDescription>
    </Alert>
  );
}

const SERVICE: Record<string, string> = {
  clerk: "Clerk",
  auth0: "Auth0",
  supabase: "Supabase",
  firebase: "Firebase",
};

/** The hosted sign-in service the panel trusts: the app's own people, checked with the service's public keys. */
function SignInNote({
  workspaceId,
  projectId,
  form,
  data,
  canManage,
}: {
  workspaceId: string;
  projectId: string;
  form: PanelSave;
  data: Settings;
  canManage: boolean;
}) {
  const [save, saving] = useSavePanelMutation();
  const sign = data.signIn!;
  const name = SERVICE[sign.provider] ?? sign.provider;
  const reset = async () => {
    try {
      const body = {
        ...form,
        enabled: data.enabled,
        origins: data.origins,
        roles: data.roles,
        resetSignIn: true,
      };
      await save({ workspaceId, projectId, body }).unwrap();
      toast.success("Kohda will trust the next sign-in's service");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  return (
    <p className="text-muted-foreground">
      People sign in with your app's {name}
      {sign.issuer ? (
        <>
          {" "}
          (<span className="font-mono text-xs">{sign.issuer}</span>)
        </>
      ) : (
        " (Kohda trusts it from the first sign-in)"
      )}
      .{" "}
      {canManage && sign.issuer && (
        <Button size="sm" variant="link" className="h-auto p-0" disabled={saving.isLoading} onClick={reset}>
          Not yours? Reset
        </Button>
      )}
    </p>
  );
}
