import { askQuestion, chatSlice, liveUpdated, openedHandled } from "@/features/chat/chatSlice";

const reducer = chatSlice.reducer;
const start = reducer(undefined, { type: "init" });
const arg = { workspaceId: "w", threadId: null, text: "hi" };
const thread = { id: "t9", title: "Hi", messages: [], pending: [] };

describe("chatSlice", () => {
  it("tracks a new chat from question to saved thread", () => {
    let s = reducer(start, askQuestion.pending("r1", arg));
    expect(s).toMatchObject({ status: "answering", question: "hi", threadId: null });
    s = reducer(s, liveUpdated({ text: "Hel", steps: [] }));
    expect(s.live.text).toBe("Hel");
    s = reducer(s, askQuestion.fulfilled(thread, "r1", arg));
    expect(s).toMatchObject({ status: "idle", opened: "t9", question: null });
    expect(reducer(s, openedHandled()).opened).toBeNull();
  });

  it("keeps the error when asking fails", () => {
    const s = reducer(start, askQuestion.rejected(null, "r1", arg, "Too many questions."));
    expect(s).toMatchObject({ status: "failed", error: "Too many questions." });
  });

  it("does not jump anywhere after an answer in an existing chat", () => {
    const inThread = { ...arg, threadId: "t1" };
    expect(reducer(start, askQuestion.fulfilled(thread, "r1", inThread)).opened).toBeNull();
  });
});
