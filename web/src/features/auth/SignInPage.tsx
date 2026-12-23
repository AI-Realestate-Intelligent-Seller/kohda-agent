import { Navigate, useSearchParams } from "react-router";

import { KohdaMark } from "@/components/common/KohdaMark";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { signInUrl, useMeQuery, useProvidersQuery } from "@/features/auth/authApi";
import { DevSignIn } from "@/features/auth/DevSignIn";
import { GitHubIcon, GoogleIcon } from "@/features/auth/ProviderIcons";

const OFFLINE = "Can't reach Kohda right now. Check your connection and try again.";

export function SignInPage() {
  const [params] = useSearchParams();
  const next = params.get("next") ?? "/";
  const error = params.get("error");
  const me = useMeQuery();
  const providers = useProvidersQuery();

  if (me.data) return <Navigate to={next} replace />;
  const none = providers.data && !providers.data.google && !providers.data.github && !providers.data.dev;

  return (
    <main className="relative flex min-h-full items-center justify-center overflow-hidden p-6">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(60rem_40rem_at_50%_-10%,color-mix(in_oklch,var(--primary)_14%,transparent),transparent)]"
      />
      <div className="relative w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center gap-4 text-center">
          <KohdaMark className="size-11 rounded-xl" />
          <div className="space-y-1.5">
            <h1 className="text-2xl font-semibold tracking-tight">Sign in to Kohda</h1>
            <p className="text-sm text-muted-foreground">Your AI teammate for every project.</p>
          </div>
        </div>

        {error && (
          <Alert variant="destructive" className="mb-4">
            <AlertDescription>{error === "offline" ? OFFLINE : error}</AlertDescription>
          </Alert>
        )}

        <div className="space-y-3 rounded-xl border bg-card p-5 shadow-sm">
          <Button asChild variant="outline" size="lg" className="w-full" disabled={!providers.data?.google}>
            <a
              href={providers.data?.google ? signInUrl("google", next) : undefined}
              aria-disabled={!providers.data?.google}
            >
              <GoogleIcon className="size-4" />
              Continue with Google
            </a>
          </Button>
          <Button asChild variant="outline" size="lg" className="w-full" disabled={!providers.data?.github}>
            <a
              href={providers.data?.github ? signInUrl("github", next) : undefined}
              aria-disabled={!providers.data?.github}
            >
              <GitHubIcon className="size-4" />
              Continue with GitHub
            </a>
          </Button>
          {none && (
            <p className="pt-1 text-center text-xs text-muted-foreground">
              Sign-in isn't set up on this Kohda yet (KOHDA_GOOGLE_CLIENT_ID / KOHDA_GITHUB_CLIENT_ID).
            </p>
          )}
          {providers.data?.dev && <DevSignIn />}
          {providers.isError && <p className="pt-1 text-center text-xs text-destructive">{OFFLINE}</p>}
        </div>

        <p className="mt-6 text-center text-xs text-muted-foreground">
          Kohda only reads your name, email and picture to sign you in.
        </p>
      </div>
    </main>
  );
}
