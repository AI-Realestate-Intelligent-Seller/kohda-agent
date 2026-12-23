import { speakable } from "@/hooks/useSpeechSynthesis";

describe("speakable", () => {
  it("reads Markdown as plain words", () => {
    const md =
      "## Plan\n\n- **Ship** the [docs](https://x.test)\n- Run `npm test`\n\n```ts\nconst a = 1;\n```\n![chart](c.png)";
    expect(speakable(md)).toBe("Plan Ship the docs Run npm test (code shown on screen)");
  });

  it("has nothing to say for an empty answer", () => {
    expect(speakable("  \n ")).toBe("");
  });
});
