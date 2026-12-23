import type { Message } from "@/api/types";
import { chatFiles } from "@/features/files/types";

const at = "2026-12-23T10:00:00Z";

describe("chatFiles", () => {
  it("lists what Kohda made and what was attached, newest first, each once", () => {
    const messages: Message[] = [
      {
        role: "user",
        text: "see this",
        at,
        files: [{ id: "up:1", name: "brief.pdf", mimeType: "application/pdf" }],
      },
      {
        role: "assistant",
        text: "done",
        at,
        steps: [],
        images: [{ id: "up:2", name: "chart.png", mimeType: "image/png" }],
      },
      {
        role: "user",
        text: "again",
        at,
        files: [{ id: "up:1", name: "brief.pdf", mimeType: "application/pdf" }],
      },
      {
        role: "assistant",
        text: "here",
        at,
        steps: [],
        files: [
          {
            id: "up:3",
            name: "report.docx",
            mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          },
          { name: "no-id.txt", mimeType: "text/plain" },
        ],
      },
    ];
    const { made, attached } = chatFiles(messages);
    expect(made.map((f) => f.id)).toEqual(["up:3", "up:2"]);
    expect(made.every((f) => f.source === "kohda")).toBe(true);
    expect(attached.map((f) => f.id)).toEqual(["up:1"]);
  });
});
