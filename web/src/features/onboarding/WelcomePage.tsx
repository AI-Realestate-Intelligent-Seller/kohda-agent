import { ArrowLeft, ArrowRight } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";

import { errorMessage } from "@/api/errors";
import type { About, Me } from "@/api/types";
import { KohdaMark } from "@/components/common/KohdaMark";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useFinishOnboardingMutation, useMeQuery } from "@/features/auth/authApi";
import { nextPath } from "@/features/auth/nextPath";
import { Choices } from "@/features/onboarding/Choices";
import {
  CODING,
  firstSteps,
  GOALS,
  INDUSTRIES,
  MAX_GOALS,
  ROLES,
  TEAM_SIZES,
  toolsFor,
} from "@/features/onboarding/questions";
import { useCreateWorkspace } from "@/features/workspaces/useCreateWorkspace";
import { WorkspaceForm } from "@/features/workspaces/WorkspaceForm";
import { cn } from "@/lib/utils";

/** /welcome: the questions after signing up. Someone already welcomed but without a workspace only makes one. */
export function WelcomePage() {
  const { data } = useMeQuery();
  const [params] = useSearchParams();
  if (!data) return null;
  if (data.user.onboarded === false) return <Questions me={data} />;
  if (data.workspaces.length) return <Navigate to={nextPath(params.get("next"))} replace />;
  return <NewWorkspace />;
}

function NewWorkspace() {
  const { submit, busy } = useCreateWorkspace();
  return (
    <Page>
      <h1 className="text-2xl font-semibold tracking-tight">Make a workspace</h1>
      <p className="mt-2 mb-8 text-sm leading-relaxed text-muted-foreground">
        One for each project or team. Kohda keeps its chats, connections and what it learns inside it.
      </p>
      <div className="max-w-sm">
        <WorkspaceForm submitLabel="Create workspace" busy={busy} onSubmit={submit} />
      </div>
    </Page>
  );
}

function Page({ children }: { children: ReactNode }) {
  return (
    <main className="flex min-h-full justify-center px-6 py-10 sm:py-16">
      <div className="w-full max-w-xl">
        <KohdaMark className="mb-8 size-10 rounded-xl" />
        {children}
      </div>
    </main>
  );
}

type StepId = "you" | "work" | "goals" | "apps" | "workspace" | "plan";

const EMPTY: About = { role: "", coding: "", industry: "", goals: [], timeSink: "", tools: [] };

function Questions({ me }: { me: Me }) {
  const [finish, saving] = useFinishOnboardingMutation();
  const [about, setAbout] = useState<About>(EMPTY);
  const [workspaceName, setWorkspaceName] = useState("");
  const [teamSize, setTeamSize] = useState("");
  const [terms, setTerms] = useState(me.user.termsAccepted ?? false);
  const [at, setAt] = useState(0);
  const joined = me.workspaces[0]; // an invite brought them here: no workspace to make
  const steps: StepId[] = joined
    ? ["you", "work", "goals", "apps", "plan"]
    : ["you", "work", "goals", "apps", "workspace", "plan"];
  const step = steps[at]!;
  const set = (change: Partial<About>) => setAbout((a) => ({ ...a, ...change }));
  const first = me.user.name.split(" ")[0];
  const blocked = (step === "you" && !terms) || (step === "workspace" && !workspaceName.trim());

  const next = (e: FormEvent) => {
    e.preventDefault();
    if (blocked) return;
    if (at < steps.length - 1) return setAt(at + 1);
    void finish({ about, workspaceName: workspaceName.trim(), teamSize, acceptTerms: terms });
  };

  const TITLES: Record<StepId, [string, string]> = {
    you: [`Welcome${first ? `, ${first}` : ""}`, "A few quick questions, so Kohda fits how you work."],
    work: ["What's your line of work?", "Kohda uses the right words and examples for your industry."],
    goals: ["What should Kohda help with?", `Pick up to ${MAX_GOALS}. You can ask for anything later.`],
    apps: ["Which apps do you use most?", "We'll suggest which ones to connect. Nothing is connected yet."],
    workspace: ["Name your workspace", "Your chats, projects and connected apps live here."],
    plan: ["Here's a good way to start", "These will be waiting on your Home page."],
  };
  const [title, text] = TITLES[step];

  return (
    <Page>
      <p className="text-xs font-medium text-muted-foreground">
        Step {at + 1} of {steps.length}
      </p>
      <div className="mt-2 mb-8 flex gap-1.5" aria-hidden>
        {steps.map((s, i) => (
          <span key={s} className={cn("h-1 flex-1 rounded-full", i <= at ? "bg-primary" : "bg-border")} />
        ))}
      </div>
      <form onSubmit={next}>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-2 mb-8 text-sm leading-relaxed text-muted-foreground">{text}</p>

        <div className="space-y-8">
          {step === "you" && (
            <>
              <Choices
                legend="What do you do?"
                options={ROLES}
                chosen={about.role ? [about.role] : []}
                onChange={([role = ""]) => set({ role })}
                other="Something else"
              />
              <fieldset>
                <legend className="mb-3 text-sm font-medium">How do you feel about code?</legend>
                <div className="grid gap-2 sm:grid-cols-3">
                  {CODING.map((c) => (
                    <button
                      key={c.value}
                      type="button"
                      aria-pressed={about.coding === c.value}
                      onClick={() => set({ coding: about.coding === c.value ? "" : c.value })}
                      className={cn(
                        "rounded-xl border p-3.5 text-left transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring",
                        about.coding === c.value ? "border-primary bg-primary/10" : "hover:bg-accent/60",
                      )}
                    >
                      <span className="block text-sm font-medium">{c.label}</span>
                      <span className="mt-1 block text-xs leading-relaxed text-muted-foreground">
                        {c.text}
                      </span>
                    </button>
                  ))}
                </div>
              </fieldset>
              {!me.user.termsAccepted && (
                <label className="flex items-start gap-2.5 text-sm">
                  <input
                    type="checkbox"
                    className="mt-0.5 size-4 accent-primary"
                    checked={terms}
                    onChange={(e) => setTerms(e.target.checked)}
                  />
                  <span>
                    I accept the{" "}
                    <Link className="underline underline-offset-4" to="/terms" target="_blank">
                      Terms and Conditions
                    </Link>{" "}
                    and have read the{" "}
                    <Link className="underline underline-offset-4" to="/privacy" target="_blank">
                      Privacy Policy
                    </Link>
                  </span>
                </label>
              )}
            </>
          )}
          {step === "work" && (
            <Choices
              key="work"
              legend="Your industry"
              options={INDUSTRIES}
              chosen={about.industry ? [about.industry] : []}
              onChange={([industry = ""]) => set({ industry })}
              other="Something else"
            />
          )}
          {step === "goals" && (
            <>
              <Choices
                key="goals"
                legend="Your goals"
                options={GOALS}
                chosen={about.goals}
                onChange={(goals) => set({ goals })}
                max={MAX_GOALS}
              />
              <div className="space-y-2">
                <Label htmlFor="time-sink">What takes up most of your time each week? (optional)</Label>
                <Textarea
                  id="time-sink"
                  rows={3}
                  maxLength={300}
                  placeholder="e.g. Answering the same customer questions by email"
                  value={about.timeSink}
                  onChange={(e) => set({ timeSink: e.target.value })}
                />
              </div>
            </>
          )}
          {step === "apps" && (
            <Choices
              key="apps"
              legend="Your apps"
              options={toolsFor(about.industry)}
              chosen={about.tools}
              onChange={(tools) => set({ tools })}
              max={20}
              other="Another app"
            />
          )}
          {step === "workspace" && (
            <>
              <div className="max-w-sm space-y-2">
                <Label htmlFor="workspace-name">Workspace name</Label>
                <Input
                  id="workspace-name"
                  autoFocus
                  autoComplete="organization"
                  maxLength={80}
                  placeholder="e.g. your company or project"
                  value={workspaceName}
                  onChange={(e) => setWorkspaceName(e.target.value)}
                />
              </div>
              <Choices
                key="team"
                legend="How many people will use it?"
                options={TEAM_SIZES.map((t) => t.value)}
                labels={Object.fromEntries(TEAM_SIZES.map((t) => [t.value, t.label]))}
                chosen={teamSize ? [teamSize] : []}
                onChange={([size = ""]) => setTeamSize(size)}
              />
            </>
          )}
          {step === "plan" && (
            <ol className="space-y-2.5">
              {firstSteps(about, teamSize).map((s, i) => (
                <li key={s.title} className="flex gap-3 rounded-xl border bg-card p-4">
                  <span className="text-sm font-semibold text-primary">{i + 1}</span>
                  <div>
                    <p className="text-sm font-medium">{s.title}</p>
                    <p className="mt-0.5 text-sm text-muted-foreground">{s.text}</p>
                  </div>
                </li>
              ))}
            </ol>
          )}
          {saving.error && (
            <Alert variant="destructive">
              <AlertDescription>{errorMessage(saving.error)}</AlertDescription>
            </Alert>
          )}
        </div>

        <div className="mt-10 flex items-center justify-between">
          {at > 0 ? (
            <Button type="button" variant="ghost" onClick={() => setAt(at - 1)}>
              <ArrowLeft aria-hidden /> Back
            </Button>
          ) : (
            <span />
          )}
          <Button type="submit" size="lg" disabled={blocked || saving.isLoading}>
            {step === "plan" ? (saving.isLoading ? "Setting up…" : "Open Kohda") : "Continue"}
            {step !== "plan" && <ArrowRight aria-hidden />}
          </Button>
        </div>
      </form>
    </Page>
  );
}
