import { z } from "zod";

/** A workspace's name, as Kohda accepts it (1-80 characters, cloud/routes/workspaces.py). */
export const workspaceSchema = z.object({
  name: z.string().trim().min(1, "Give it a name.").max(80, "80 characters at most."),
});

export type WorkspaceValues = z.infer<typeof workspaceSchema>;
