import { type FormEvent, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useMeQuery, useProvidersQuery, useSignUpMutation, useVerifyMutation } from "@/features/auth/authApi";
import { AuthField } from "@/features/auth/AuthField";
import { AuthShell } from "@/features/auth/AuthShell";
import { nextPath, PASSWORD_HINT, passwordProblem } from "@/features/auth/nextPath";
import { ProviderButtons } from "@/features/auth/ProviderButtons";

/** /sign-up: name, email, password and the terms, then the code from the email. */
export function SignUpPage() {
  const [params] = useSearchParams();
  const next = nextPath(params.get("next"));
  const me = useMeQuery();
  const providers = useProvidersQuery();
  const [signUp, starting] = useSignUpMutation();
  const [verify, verifying] = useVerifyMutation();
  const [form, setForm] = useState({
    firstName: "",
    lastName: "",
    email: params.get("email") ?? "",
    password: "",
    acceptTerms: false,
  });
  const [tried, setTried] = useState(false);
  const [codeId, setCodeId] = useState<string | null>(null);
  const [code, setCode] = useState("");

  if (me.data) return <Navigate to={next} replace />;
  const text = (key: "firstName" | "lastName" | "email" | "password") => ({
    value: form[key],
    onChange: (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value })),
    required: true,
  });
  const weak = passwordProblem(form.password);

  const send = async () => {
    try {
      setCodeId((await signUp(form).unwrap()).id);
      setCode("");
      return true;
    } catch {
      return false; // shown above the form
    }
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (!weak && form.acceptTerms) void send();
  };

  if (codeId) {
    const problem = verifying.error ?? starting.error;
    return (
      <AuthShell
        title="Check your email"
        text={
          <>
            We sent a 6-digit code to <span className="font-medium text-foreground">{form.email}</span>. It
            works for 15 minutes.
          </>
        }
        footer={
          <button
            type="button"
            className="underline underline-offset-4"
            onClick={() => {
              verifying.reset();
              setCodeId(null);
            }}
          >
            Use a different email
          </button>
        }
      >
        {problem && (
          <Alert variant="destructive">
            <AlertDescription>{errorMessage(problem)}</AlertDescription>
          </Alert>
        )}
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            void verify({ id: codeId, code: code.trim() });
          }}
        >
          <AuthField
            label="Code"
            inputMode="numeric"
            autoComplete="one-time-code"
            autoFocus
            maxLength={6}
            required
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
          />
          <Button
            type="submit"
            size="lg"
            className="w-full"
            disabled={code.length !== 6 || verifying.isLoading}
          >
            {verifying.isLoading ? "Checking…" : "Create my account"}
          </Button>
          <Button
            type="button"
            variant="ghost"
            className="w-full"
            disabled={starting.isLoading}
            onClick={async () => {
              verifying.reset();
              if (await send()) toast.success("A new code is on its way. The old one no longer counts here.");
            }}
          >
            Send a new code
          </Button>
        </form>
      </AuthShell>
    );
  }

  return (
    <AuthShell
      title="Create your account"
      text="It takes about two minutes."
      footer={
        <>
          Already have an account?{" "}
          <Link
            className="font-medium text-foreground underline underline-offset-4"
            to={`/sign-in?${new URLSearchParams({ next })}`}
          >
            Sign in
          </Link>
        </>
      }
    >
      {starting.error && (
        <Alert variant="destructive">
          <AlertDescription>{errorMessage(starting.error)}</AlertDescription>
        </Alert>
      )}
      <ProviderButtons next={next} />
      {providers.data?.email && (
        <form onSubmit={submit} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <AuthField label="First name" autoComplete="given-name" maxLength={60} {...text("firstName")} />
            <AuthField label="Last name" autoComplete="family-name" maxLength={60} {...text("lastName")} />
          </div>
          <AuthField label="Email" type="email" autoComplete="email" {...text("email")} />
          <AuthField
            label="Password"
            type="password"
            autoComplete="new-password"
            maxLength={128}
            hint={PASSWORD_HINT}
            error={tried ? weak : undefined}
            {...text("password")}
          />
          <div>
            <label className="flex items-start gap-2.5 text-sm">
              <input
                type="checkbox"
                className="mt-0.5 size-4 accent-primary"
                checked={form.acceptTerms}
                onChange={(e) => setForm((f) => ({ ...f, acceptTerms: e.target.checked }))}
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
            {tried && !form.acceptTerms && (
              <p className="mt-1.5 text-xs text-destructive">Accept the terms to create an account.</p>
            )}
          </div>
          <Button type="submit" size="lg" className="w-full" disabled={starting.isLoading}>
            {starting.isLoading ? "Sending your code…" : "Continue"}
          </Button>
        </form>
      )}
    </AuthShell>
  );
}
