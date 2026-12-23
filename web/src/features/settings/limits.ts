/** "" → no limit (null); a whole number from 1 to 10,000; anything else is an error message. */
export function parseLimit(text: string): number | null | string {
  const t = text.trim();
  if (!t) return null;
  if (!/^\d+$/.test(t)) return "Use a whole number, or leave it empty for no limit.";
  const n = Number(t);
  return n >= 1 && n <= 10_000 ? n : "Use a number from 1 to 10,000, or leave it empty.";
}
