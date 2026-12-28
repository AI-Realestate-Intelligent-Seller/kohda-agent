/** Where to go after signing in: a page of this app only, never another site. */
export function nextPath(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.includes("\\") ? next : "/";
}

/** As Kohda checks it (cloud/routes/email_sign_in.py). */
export function passwordProblem(password: string): string | undefined {
  if (password.length < 8) return "Use at least 8 characters.";
  if (/^\d+$/.test(password) || /^\p{L}+$/u.test(password))
    return "Add at least one number or symbol, and a letter.";
  return undefined;
}

export const PASSWORD_HINT = "At least 8 characters, with a letter and a number or symbol.";
