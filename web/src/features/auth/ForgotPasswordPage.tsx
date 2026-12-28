import { type FormEvent, useState } from "react";
import { Link, Navigate } from "react-router";

import { errorMessage } from "@/api/errors";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useForgotPasswordMutation, useMeQuery, useResetPasswordMutation } from "@/features/auth/authApi";
import { AuthField } from "@/features/auth/AuthField";
import { AuthShell } from "@/features/auth/AuthShell";
import { PASSWORD_HINT, passwordProblem } from "@/features/auth/nextPath";

/** /forgot-password: a code by email, then a new password. */
export function ForgotPasswordPage() {
  const me = useMeQuery();
  const [ask, asking] = useForgotPasswordMutation();
  const [reset, resetting] = useResetPasswordMutation();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [tried, setTried] = useState(false);
  if (me.data) return <Navigate to="/" replace />;
  const id = asking.data?.id;
  const weak = passwordProblem(password);
  const problem = resetting.error ?? asking.error;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!id) return void ask({ email: email.trim() });
    setTried(true);
    if (!weak) void reset({ id, code, password });
  };

  return (
    <AuthShell
      title={id ? "Choose a new password" : "Forgot your password?"}
      text={
        id
          ? `If ${email.trim()} has an account, we just sent it a code.`
          : "Enter your email and we'll send you a code."
      }
      footer={
        <Link className="underline underline-offset-4" to="/sign-in">
          Back to sign in
        </Link>
      }
    >
      {problem && (
        <Alert variant="destructive">
          <AlertDescription>{errorMessage(problem)}</AlertDescription>
        </Alert>
      )}
      <form onSubmit={submit} className="space-y-4">
        {id ? (
          <>
            <AuthField
              key="code"
              label="Code"
              inputMode="numeric"
              autoComplete="one-time-code"
              autoFocus
              maxLength={6}
              required
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
            />
            <AuthField
              label="New password"
              type="password"
              autoComplete="new-password"
              maxLength={128}
              required
              hint={PASSWORD_HINT}
              error={tried ? weak : undefined}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </>
        ) : (
          <AuthField
            key="email"
            label="Email"
            type="email"
            autoComplete="email"
            autoFocus
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        )}
        <Button
          type="submit"
          size="lg"
          className="w-full"
          disabled={asking.isLoading || resetting.isLoading || (!!id && code.length !== 6)}
        >
          {id ? "Save and sign in" : "Send me a code"}
        </Button>
        {id && (
          <Button
            type="button"
            variant="ghost"
            className="w-full"
            onClick={() => {
              setCode("");
              resetting.reset();
              asking.reset();
            }}
          >
            Start again
          </Button>
        )}
      </form>
    </AuthShell>
  );
}
