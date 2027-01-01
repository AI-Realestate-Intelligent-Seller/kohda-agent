/** "$0.38"; tiny amounts keep enough digits to not read as free. "—" when nothing was recorded (an older task). */
export function formatCost(usd: number | null | undefined): string {
  if (usd == null) return "—";
  if (usd <= 0) return "$0.00";
  if (usd < 0.01) return `$${usd.toFixed(4)}`;
  return `$${usd.toFixed(2)}`;
}

/** "45s", "4m 32s", "1h 12m"; "—" when nothing was recorded (an older task). */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null) return "—";
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}

/** A GitHub link (owner/name, https://github.com/owner/name[/tree/branch], git@github.com:owner/name.git) → its
 * owner/name and branch, or null when it isn't one. The server checks again; this only drives the pickers. */
export function parseRepoLink(text: string): { repo: string; branch: string | null } | null {
  const raw = text.trim();
  let m = raw.match(/^git@github\.com:([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/);
  if (m) return { repo: `${m[1]}/${m[2]}`, branch: null };
  m = raw.match(
    /^(?:https?:\/\/)?(?:www\.)?github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?(?:\/tree\/([^?#]+?))?\/?(?:[?#].*)?$/,
  );
  if (m) return { repo: `${m[1]}/${m[2]}`, branch: m[3] ?? null };
  m = raw.match(/^([\w.-]+)\/([\w.-]+)$/);
  if (m) return { repo: `${m[1]}/${m[2]}`, branch: null };
  return null;
}

/** Where a project comes from, in a few words: its repo, or its app's address. */
export const projectSource = (p: { repo: string; appUrl?: string }) =>
  p.repo || (p.appUrl ?? "").replace(/^https?:\/\//, "");

/** Turn repository slugs into readable labels while preserving mixed-case names. */
export function projectName(name: string) {
  return (
    name
      .replace(/[-_]+/g, " ")
      .trim()
      .replace(/(^|\s)[a-z]/g, (s) => s.toUpperCase()) || name
  );
}
