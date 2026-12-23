import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { workspaceSchema, type WorkspaceValues } from "@/features/workspaces/workspaceSchema";

type Props = {
  defaultName?: string;
  submitLabel: string;
  busy?: boolean;
  onSubmit: (values: WorkspaceValues) => void;
};

/** The name field shared by "create a workspace" and "rename". */
export function WorkspaceForm({ defaultName = "", submitLabel, busy, onSubmit }: Props) {
  const form = useForm<WorkspaceValues>({
    resolver: zodResolver(workspaceSchema),
    defaultValues: { name: defaultName },
  });
  const error = form.formState.errors.name?.message;
  return (
    <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4" noValidate>
      <div className="space-y-2">
        <Label htmlFor="workspace-name">Workspace name</Label>
        <Input
          id="workspace-name"
          placeholder="e.g. Todo app, Acme team"
          autoComplete="off"
          autoFocus
          aria-invalid={!!error}
          aria-describedby={error ? "workspace-name-error" : undefined}
          {...form.register("name")}
        />
        {error && (
          <p id="workspace-name-error" className="text-xs text-destructive">
            {error}
          </p>
        )}
      </div>
      <Button type="submit" className="w-full" disabled={busy}>
        {submitLabel}
      </Button>
    </form>
  );
}
