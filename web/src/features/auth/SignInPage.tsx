import { type FormEvent, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";

import { errorMessage } from "@/api/errors";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useMeQuery, useProvidersQuery, useSignInMutation } from "@/features/auth/authApi";
import { AuthField } from "@/features/auth/AuthField";
import { AuthShell } from "@/features/auth/AuthShell";
import { ProviderButtons } from "@/features/auth/ProviderButtons";
import { nextPath } from "@/features/auth/nextPath";

const OFFLINE = "Can't reach Kohda right now. Check your connection and try again.";

export function SignInPage() {
  const [params] = useSearchParams();
  const next = nextPath(params.get("next"));
  const me = useMeQuery();
  const providers = useProvidersQuery();
  const [signIn, state] = useSignInMutation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  if (me.data) return <Navigate to={next} replace />;
  const fromUrl = params.get("error");
  const problem = state.error
    ? errorMessage(state.error)
    : fromUrl === "offline" || providers.isError
      ? OFFLINE
      : fromUrl;
  const p = providers.data;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void signIn({ email: email.trim(), password });
  };

  return (
    <AuthShell
      title="Sign in to Kohda"
      text="Your AI teammate for every project."
      footer={
        <>
          New to Kohda?{" "}
          <Link
            className="font-medium text-foreground underline underline-offset-4"
            to={`/sign-up?${new URLSearchParams({ next })}`}
          >
            Create an account
          </Link>
        </>
      }
    >
      {problem && (
        <Alert variant="destructive">
          <AlertDescription>{problem}</AlertDescription>
        </Alert>
      )}
      <ProviderButtons next={next} />
      {p?.email && (
        <form onSubmit={submit} className="space-y-4">
          <AuthField
            label="Email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
          <AuthField
            label="Password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <Button type="submit" size="lg" className="w-full" disabled={state.isLoading}>
            {state.isLoading ? "Signing in…" : "Sign in"}
          </Button>
          <p className="text-center text-sm">
            <Link className="text-muted-foreground underline underline-offset-4" to="/forgot-password">
              Forgot your password?
            </Link>
          </p>
        </form>
      )}
      {p && !p.google && !p.github && !p.email && (
        <p className="text-center text-sm text-muted-foreground">Sign-in isn't set up on this Kohda yet.</p>
      )}
    </AuthShell>
  );
}
