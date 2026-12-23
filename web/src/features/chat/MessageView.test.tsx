import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Message } from "@/api/types";
import { MessageView } from "@/features/chat/MessageView";
import { type Reader, ReaderContext } from "@/features/voice/reader";

const answer: Message = {
  role: "assistant",
  text: "Your **showing** is booked.",
  at: "2026-12-23T10:00:00Z",
  steps: [],
};

function setup(reader: Partial<Reader>) {
  const value: Reader = {
    available: true,
    speakingKey: null,
    loading: false,
    read: vi.fn(),
    stop: vi.fn(),
    ...reader,
  };
  render(
    <ReaderContext.Provider value={value}>
      <MessageView
        message={answer}
        readKey="t1:1"
        onReply={vi.fn()}
        busy={false}
        workspaceId="ws:1"
        onOpenFile={vi.fn()}
      />
    </ReaderContext.Provider>,
  );
  return value;
}

describe("MessageView read aloud", () => {
  it("reads the answer in Kohda's voice", async () => {
    const reader = setup({});
    await userEvent.click(screen.getByRole("button", { name: /read aloud/i }));
    expect(reader.read).toHaveBeenCalledWith("t1:1", "Your **showing** is booked.");
  });

  it("stops it while it's being read, and says when the voice is on its way", async () => {
    const reader = setup({ speakingKey: "t1:1", loading: true });
    expect(screen.getByText("Getting the voice ready…")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /getting the voice ready/i }));
    expect(reader.stop).toHaveBeenCalled();
  });

  it("has no button when nothing can read aloud", () => {
    setup({ available: false });
    expect(screen.queryByRole("button", { name: /read aloud/i })).not.toBeInTheDocument();
  });
});
