import { z } from "zod";

/** The invite form. The server checks the address again (and lowercases it). */
export const inviteSchema = z.object({
  email: z
    .string()
    .trim()
    .min(1, "Enter an email address.")
    .max(254)
    .pipe(z.email("That doesn't look like an email address.")),
  role: z.enum(["member", "admin"]),
});

export type InviteValues = z.infer<typeof inviteSchema>;
