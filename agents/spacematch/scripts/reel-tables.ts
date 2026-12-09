// Prints the Reel Studio choice tables for skills/reels.md from the app's own definitions.
// Rerun after frontend/src/lib/reelStudioDefinitions.ts changes, and paste the output under "## Choices" in skills/reels.md:
//   backend/node_modules/.bin/tsx kohda/agents/spacematch/scripts/reel-tables.ts
import * as d from "../../../../frontend/src/lib/reelStudioDefinitions";

const cell = (c: unknown) => String(c ?? "").split("|").join("/");
const row = (cells: unknown[]) => `| ${cells.map(cell).join(" | ")} |`;
const table = (head: string[], rows: unknown[][]) => [row(head), row(head.map(() => "---")), ...rows.map(row)].join("\n");

const out: string[] = [];
out.push("### Purposes (options.purpose)\n" + table(["key", "label"], d.PURPOSES.map(p => [p.key, p.label])));
out.push(
  "### Styles (options.style; copy its font, weight, upper, caption and motion into renderStyle)\n" +
    table(
      ["key", "label", "suits", "font", "weight", "upper", "caption", "motion", "look"],
      d.STYLES.map(s => [s.key, s.label, s.for.join(", "), s.font, s.weight, s.upper, s.caption, s.motion, s.hint]),
    ),
);
out.push(
  "### Palettes (options.palette; copy bg, accent and text into renderStyle)\n" +
    table(["key", "label", "bg", "accent", "text"], d.PALETTES.map(p => [p.key, p.label, p.bg, p.accent, p.text])),
);
out.push(
  '### Calls to action (options.cta; "custom" needs ctaText)\n' +
    table(["key", "label", "suits"], d.CTAS.map(c => [c.key, c.label, c.for.join(", ")])),
);
out.push("### Clip roles (clips[].role)\n" + table(["key", "label"], d.CLIP_ROLES.map(c => [c.key, c.label])));
out.push("### B-roll (options.broll: one or more keys)\n" + table(["key", "label"], d.BROLL_PICKS.map(c => [c.key, c.label])));
out.push("### Formats (options.formats: one or more)\n" + table(["key", "label", "size"], d.FORMATS.map(f => [f.key, f.label, f.size])));
out.push(
  "### Packages (tier)\n" +
    table(
      ["key", "name", "price", "clips", "length", "revisions"],
      d.REEL_TIERS.map(t => [t.key, t.name, `$${t.price}`, `up to ${t.maxClips}`, t.maxSeconds ? `up to ${t.maxSeconds} s` : "full length, or 15-60 s", t.revisions]),
    ),
);
console.log(out.join("\n\n"));
