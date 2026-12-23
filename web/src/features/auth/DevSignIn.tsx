import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useDevSignInMutation } from "@/features/auth/authApi";

/** Local development only: sign in with any email, without a Google or GitHub app. Kohda refuses it elsewhere. */
export function DevSignIn() {
  const [email, setEmail] = useState("");
  const [signIn, state] = useDevSignInMutation();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await signIn({ email: email.trim() }).unwrap();
    } catch (error) {
      toast.error(errorMessage(error));
    }
  };
  return (
    <form onSubmit={submit} className="space-y-2 border-t border-dashed pt-4">
      <Label htmlFor="dev-email" className="text-xs text-muted-foreground">
        Local development: sign in with any email
      </Label>
      <div className="flex gap-2">
        <Input
          id="dev-email"
          type="email"
          required
          placeholder="you@example.com"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Button type="submit" variant="secondary" disabled={state.isLoading}>
          Sign in
        </Button>
      </div>
    </form>
  );
}
