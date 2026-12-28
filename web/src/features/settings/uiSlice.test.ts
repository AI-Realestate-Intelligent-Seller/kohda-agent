import {
  fileOpened,
  filesPanelToggled,
  filesTabChosen,
  micLanguageChosen,
  readAloudToggled,
  uiSlice,
  voiceClosed,
  voiceOpened,
} from "@/features/settings/uiSlice";

const reduce = uiSlice.reducer;

describe("uiSlice", () => {
  it("opens a file and goes back to where it was opened from: the chat, or the list", () => {
    const start = uiSlice.reducer(undefined, { type: "init" });
    let s = uiSlice.reducer(start, fileOpened("up:1")); // straight from the chat
    expect(s.files).toMatchObject({ open: true, tab: "chat", fileId: "up:1" });
    s = uiSlice.reducer(s, fileOpened(null));
    expect(s.files).toMatchObject({ open: false, fileId: null });
    s = uiSlice.reducer(s, filesPanelToggled(true));
    s = uiSlice.reducer(s, fileOpened("up:1")); // from the list
    s = uiSlice.reducer(s, fileOpened(null));
    expect(s.files).toMatchObject({ open: true, fileId: null });
    s = uiSlice.reducer(s, fileOpened("up:2"));
    s = uiSlice.reducer(s, filesTabChosen("all")); // another tab: its list, not the file
    expect(s.files).toMatchObject({ open: true, tab: "all", fileId: null });
    s = uiSlice.reducer(s, fileOpened("up:2"));
    s = uiSlice.reducer(s, filesPanelToggled(false));
    expect(s.files).toMatchObject({ open: false, fileId: null });
  });

  it("remembers which chat voice chat continues", () => {
    const s = reduce(undefined, voiceOpened("t1"));
    expect(s.voice).toEqual({ open: true, threadId: "t1" });
    expect(reduce(s, voiceClosed()).voice).toEqual({ open: false, threadId: null });
  });

  it("remembers the mic's language and read-aloud on this device", () => {
    let s = reduce(undefined, micLanguageChosen("ur"));
    expect(s.micLanguage).toBe("ur");
    expect(localStorage.getItem("kohda.mic-language")).toBe("ur");
    expect(s.readAloud).toBe(true); // on by default, like the Hub
    s = reduce(s, readAloudToggled());
    expect(s.readAloud).toBe(false);
    expect(localStorage.getItem("kohda.read-aloud")).toBe("0");
  });
});
