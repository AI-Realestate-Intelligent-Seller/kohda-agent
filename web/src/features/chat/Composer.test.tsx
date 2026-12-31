import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { TooltipProvider } from "@/components/ui/tooltip";
import { Composer } from "@/features/chat/Composer";
import { renderAt } from "@/test/render";
import { api, server } from "@/test/server";

// jsdom has no microphone: pretend this browser can record, so GET /voice decides what's shown.
vi.mock("@/hooks/useRecorder", async (original) => ({
  ...(await original<typeof import("@/hooks/useRecorder")>()),
  recorderSupported: true,
}));

function setup(onVoice?: () => void) {
  const onSend = vi.fn();
  renderAt("/", [
    {
      path: "/",
      element: (
        <TooltipProvider>
          <Composer workspaceId="ws:1" onSend={onSend} onVoice={onVoice} />
        </TooltipProvider>
      ),
    },
  ]);
  return onSend;
}

describe("Composer", () => {
  it("takes and sends a text of any length", async () => {
    const onSend = setup();
    const long = "word ".repeat(20_000) + "end";
    await userEvent.click(screen.getByLabelText("Your message"));
    await userEvent.paste(long);
    expect(screen.getByLabelText("Your message")).toHaveValue(long);
    await userEvent.click(screen.getByRole("button", { name: /send/i }));
    expect(onSend).toHaveBeenCalledWith(long, expect.anything());
  });

  it("uploads an attached file and sends it with the question", async () => {
    let workspace: string | null = null;
    server.use(
      http.post(api("/uploads"), ({ request }) => {
        workspace = request.headers.get("X-Kohda-Workspace");
        return HttpResponse.json({
          id: "up:9",
          name: "notes.md",
          mimeType: "text/markdown",
          size: 5,
          source: "upload",
          createdAt: "2026-12-23T10:00:00Z",
        });
      }),
    );
    const onSend = setup();
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    await userEvent.upload(input, new File(["# Hi"], "notes.md", { type: "text/markdown" }));
    await waitFor(() => expect(screen.getByText("notes.md")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(workspace).toBe("ws:1");
    expect(onSend).toHaveBeenCalledWith("Please take a look at the attached files.", [
      { id: "up:9", name: "notes.md", mimeType: "text/markdown", size: 5 },
    ]);
    expect(screen.queryByText("notes.md")).not.toBeInTheDocument();
  });

  it("shows why an upload failed and doesn't send it", async () => {
    server.use(
      http.post(api("/uploads"), () =>
        HttpResponse.json({ error: { code: "too_big", message: "The workspace is full." } }, { status: 413 }),
      ),
    );
    const onSend = setup();
    await userEvent.upload(
      document.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File(["x"], "a.txt", { type: "text/plain" }),
    );
    expect(await screen.findByText("The workspace is full.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Your message"), "hello{Enter}");
    expect(onSend).toHaveBeenCalledWith("hello", []);
  });

  it("shows the mic and voice chat when Kohda can write out speech", async () => {
    server.use(http.get(api("/voice"), () => HttpResponse.json({ transcribe: true, speak: true })));
    const onVoice = vi.fn();
    setup(onVoice);
    expect(await screen.findByRole("button", { name: "Dictate" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Voice chat" }));
    expect(onVoice).toHaveBeenCalledOnce();
  });

  it("hides the mic and voice chat when nothing can hear", async () => {
    setup(vi.fn()); // GET /voice: not set up, and jsdom has no speech recognition
    await waitFor(() => expect(screen.getByRole("button", { name: "Attach files" })).toBeInTheDocument());
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole("button", { name: "Dictate" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Voice chat" })).not.toBeInTheDocument();
  });
});
